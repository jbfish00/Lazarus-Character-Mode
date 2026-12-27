#!/bin/sh
# Full live regression suite for Lazarus Character Mode (headless mGBA).
# Runs every savestate-driven e2e against build/lazarus_cm.gba and prints a
# PASS/FAIL summary. ~2 min wall (harness os.exit-s at finish). Exit 0 = everything green.
#
# Layers not covered here (run separately):
#   python3 tools/tests/shim_unit_test.py      # GDB decision-table unit tests
#   python3 tools/tests/verify_artifacts.py    # static artifact verification
cd "$(dirname "$0")/../.."

MGBA="${MGBA_HEADLESS:-tools/mgba_src/build/mgba-headless}"
[ -x "$MGBA" ] || { echo "no headless mGBA at $MGBA -- build it with 'sh tools/build_mgba.sh', or set MGBA_HEADLESS"; exit 2; }
ROM=build/lazarus_cm.gba
fail=0

# ⭐ Every layer declares the number of assertions it MUST run, as the 4th
# argument. It reaches the script as CM_EXPECT_CHECKS, and H.finish() turns
# both "ran zero assertions" and "ran a different number than declared" into
# RESULT: FAIL -- so the grep below catches them with no extra plumbing
# (../game_plans/rowe_parity.md §1; proved by tools/tests/harness_guard_test.sh).
#
# Why: until 2026-08-20 H.finish() emitted RESULT: PASS whenever nothing had
# FAILED, and the pass count was printed and never read. A layer that
# mis-navigated, lost its savestate, or had its checks edited away was
# indistinguishable here from one that passed, so "LIVE SUITE: ALL PASS" was
# consistent with any number of these layers asserting nothing. Seaglass turned
# out to have exactly that (its boot layer checked nothing at all).
# If you change a layer's assertions, update its number; a changed tally is a
# regression until a human says otherwise.
run() { # name savestate script expected_checks
    name=$1; state=$2; script=$3; expect=$4
    log=build/live_$name.log
    if [ -n "$state" ]; then
        CM_EXPECT_CHECKS="$expect" timeout 110 "$MGBA" -t "$state" --script "$script" "$ROM" > "$log" 2>&1 || true
    else
        CM_EXPECT_CHECKS="$expect" timeout 110 "$MGBA" --script "$script" "$ROM" > "$log" 2>&1 || true
    fi
    if grep -aq "HARNESS RESULT: PASS" "$log"; then
        echo "[PASS] $name ($expect checks)"
    else
        echo "[FAIL] $name (see $log)"
        grep -a "HARNESS" "$log" | tail -6
        fail=1
    fi
}

# Injection addresses the Lua tests need, parsed from the injector rather than
# copied into them. build/ is gitignored, so this must be regenerated per run.
mkdir -p build
python3 - > build/cm_layout.lua <<'PYEOF'
import pathlib, re
src = pathlib.Path("tools/inject_character_mode.py").read_text()
def addr(name):
    m = re.search(r"^%s\s*=\s*(0x[0-9A-Fa-f]+)" % name, src, re.M)
    if not m:
        raise SystemExit("could not parse %s out of the injector" % name)
    return int(m.group(1), 16)
print("return {mugshot_addr=%d, bitmaps_addr=%d, hidden_addr=%d}"
      % (addr("CM_MUGSHOT_ADDR"), addr("BITMAPS_ADDR"), addr("HIDDEN_ADDR")))
PYEOF

run boot_smoke "" tools/mgba_scripts/boot_smoke.lua 4

echo 'return {cm_on=true}'  > build/cm_test_mode.lua
run catch_gate_on  tools/savestates/battle_bag.ss tools/mgba_scripts/cm_gate_test.lua 3
run starter_on     tools/savestates/spawn.ss      tools/mgba_scripts/cm_starter_test.lua 2
echo 'return {cm_on=false}' > build/cm_test_mode.lua
run catch_gate_off tools/savestates/battle_bag.ss tools/mgba_scripts/cm_gate_test.lua 1
run starter_off    tools/savestates/spawn.ss      tools/mgba_scripts/cm_starter_test.lua 1

# cheat-UI activation (also regenerates cm_red_active.ss for the tests below)
echo 'return {code="red", expect="activate_red"}' > build/cm_ui_code.lua
run ui_activate_red tools/savestates/naming.ss tools/mgba_scripts/cm_cheat_ui_test.lua 9

echo 'return {code="cmdbggive2", expect="give2", open_desk=true}' > build/cm_ui_code.lua
run ui_give2_boxing tools/savestates/cm_red_active.ss tools/mgba_scripts/cm_cheat_ui_test.lua 3

run save_load tools/savestates/cm_red_active.ss tools/mgba_scripts/cm_saveload_test.lua 4

# In-game roster display (2026-09-27, ported from Seaglass). AFTER
# ui_activate_red, which regenerates cm_red_active.ss (player at the desk, CM
# on). These layers break on engine addresses, so the debugger stub is needed.
# CM_CHAR 10 (Misty) is deliberately NOT #1: a per-character test on the first
# record cannot catch an indexing error. Rows are derived from the manifest.
export MGBA_HEADLESS_DEBUGGER=1 CM_CHAR=10
eval "$(python3 tools/tests/roster_menu_env.py 10)" || fail=1
run mon_icon_path tools/savestates/cm_red_active.ss tools/mgba_scripts/mon_icon_path_probe.lua 7
MODE=roster; export MODE
run roster_menu tools/savestates/cm_red_active.ss tools/mgba_scripts/cm_roster_menu_test.lua 10
MODE=code; export MODE
run roster_code tools/savestates/cm_red_active.ss tools/mgba_scripts/cm_roster_menu_test.lua 3
MODE=off; export MODE
run roster_off tools/savestates/cm_red_active.ss tools/mgba_scripts/cm_roster_menu_test.lua 3
unset MODE CM_CHAR

sh tools/tests/run_trade_e2e.sh || fail=1
sh tools/tests/run_egg_e2e.sh || fail=1
sh tools/tests/run_pc_e2e.sh || fail=1
sh tools/tests/run_pc_guard_e2e.sh || fail=1
sh tools/tests/run_link_trade_sweep_e2e.sh || fail=1

# 100% catch for on-roster species (2026-10-09). Wild Hoppip at full HP:
# Erika (12) has it, Red (1) does not: his ball is refused. The odds are read at the hooked
# decision's successors. Seed 2 breaks out with CM off, so the sure runs on it
# are the hook's doing; a copy with the compare restored must FAIL "sure".
export MGBA_HEADLESS_DEBUGGER=1
for seed in 1 2 3; do
    CM_ON=1 CM_CHAR=12 SEED=$seed EXPECT=sure; export CM_ON CM_CHAR SEED EXPECT
    run sure_catch_$seed tools/savestates/battle_bag.ss tools/mgba_scripts/cm_sure_catch_test.lua 2
done
CM_ON=1 CM_CHAR=1 SEED=1 EXPECT=dodged; export CM_ON CM_CHAR SEED EXPECT
run sure_catch_offroster tools/savestates/battle_bag.ss tools/mgba_scripts/cm_sure_catch_test.lua 2
CM_ON=0 SEED=2 EXPECT=miss; export CM_ON SEED EXPECT
run sure_catch_cmoff tools/savestates/battle_bag.ss tools/mgba_scripts/cm_sure_catch_test.lua 2
python3 - "$ROM" build/lazarus_cm_nosure.gba <<'PY'
import sys
d = bytearray(open(sys.argv[1], "rb").read())
d[0x0A7354:0x0A7358] = bytes.fromhex("fe2e05d8")   # the base ROM's cmp r6,#254 ; bhi
open(sys.argv[2], "wb").write(d)
PY
CM_ON=1 CM_CHAR=12 SEED=2 EXPECT=sure; export CM_ON CM_CHAR SEED EXPECT
CM_EXPECT_CHECKS=2 timeout 110 "$MGBA" -t tools/savestates/battle_bag.ss \
    --script tools/mgba_scripts/cm_sure_catch_test.lua build/lazarus_cm_nosure.gba \
    > build/live_sure_catch_nohook.log 2>&1 || true
if grep -aq "HARNESS RESULT: PASS" build/live_sure_catch_nohook.log; then
    echo "[FAIL] sure_catch_nohook: the no-hook ROM passed 'sure'"; fail=1
else
    echo "[PASS] sure_catch_nohook (negative control: the no-hook ROM fails 'sure')"
fi
unset CM_ON CM_CHAR SEED EXPECT MGBA_HEADLESS_DEBUGGER
python3 tools/tests/sure_catch_negative_test.py || fail=1

# QoL 2026-10-17: egg moves in the relearner. The desk runs the real special ChooseMonForMoveRelearner; picking the
# lead sets VAR_0x8005 = the relearnable count. Shipped: its egg moves (> 0); CM_NO_EGGRELEARN control: 0.
# QoL A2 (2026-10-24): every level-up move too; the CM_NO_ANYLEVEL control (egg moves only) must count fewer.
# This lead's egg moves alone fill all 24 slots, so A2 is measured on test builds without them (CM_TEST_NO_EGG): the
# any-level list must count more than the same build with the level cut (CM_NO_ANYLEVEL): 24 (the cap) vs 16 here.
python3 tools/tests/build_relearn_testrom.py >/dev/null && python3 tools/tests/build_relearn_testrom.py --control >/dev/null \
    && python3 tools/tests/build_relearn_testrom.py --noegg >/dev/null \
    && python3 tools/tests/build_relearn_testrom.py --noegg --anylevel-control >/dev/null || fail=1
for c in "reltest pos" "reltest_ctl zero" "reltest_noegg pos" "reltest_noegg_lv less"; do
    set -- $c
    [ "$2" = less ] && set -- $1 "less:$(grep -ao 'RELEARN count=[0-9]*' build/live_relearn_reltest_noegg.log | tail -1 | cut -d= -f2)"
    CM_EXPECT_CHECKS=2 TAG=$1 WANT=$2 MGBA_HEADLESS_DEBUGGER=1 timeout 200 "$MGBA" -t tools/savestates/cm_red_active.ss \
        --script tools/mgba_scripts/cm_relearn_test.lua build/lazarus_cm_$1.gba > build/live_relearn_$1.log 2>&1 || true
    if grep -aq "HARNESS RESULT: PASS" build/live_relearn_$1.log; then
        echo "[PASS] relearner $1 ($(grep -ao 'RELEARN count=[0-9]*' build/live_relearn_$1.log | tail -1))"
    else
        echo "[FAIL] relearner $1 (build/live_relearn_$1.log)"; fail=1
    fi
done

# Early party-wide Exp. Share with CM OFF (user, 2026-10-21). Native and CM-independent:
# (1) the base game's own pre-gym-1 Rotom Phone give (0x08382D5F) run from the desk with CM off
#     sets flag 0x495 and adds item 461; the control ROM enters after the setflag and must FAIL;
# (2) a real battle with CM off: with 0x495 set a bench mon gains EXP; with it clear it doesn't.
python3 tools/tests/build_expshare_testrom.py >/dev/null && python3 tools/tests/build_expshare_testrom.py --control >/dev/null || fail=1
for c in "expgive PASS" "expgive_ctl FAIL"; do
    set -- $c
    CM_EXPECT_CHECKS=4 CM_SHOTS=build/live_$1 timeout 110 "$MGBA" -t tools/savestates/cm_red_active.ss \
        --script tools/mgba_scripts/cm_exp_share_give_test.lua build/lazarus_cm_$1.gba > build/live_$1.log 2>&1 || true
    if grep -aq "HARNESS RESULT: $2" build/live_$1.log; then
        echo "[PASS] exp_share give $1 (want $2)"
    else
        echo "[FAIL] exp_share give $1 (want $2, see build/live_$1.log)"; fail=1
    fi
done
for sh in 1 0; do
    SHARE=$sh CM_EXPECT_CHECKS=4 timeout 110 "$MGBA" -t tools/savestates/battle_menu.ss \
        --script tools/mgba_scripts/cm_exp_share_test.lua "$ROM" > build/live_exp_share_$sh.log 2>&1 || true
    if grep -aq "HARNESS RESULT: PASS" build/live_exp_share_$sh.log; then
        echo "[PASS] exp_share battle share=$sh ($(grep -ao 'slot1 exp [0-9]* -> [0-9]*' build/live_exp_share_$sh.log | tail -1))"
    else
        echo "[FAIL] exp_share battle share=$sh (see build/live_exp_share_$sh.log)"; fail=1
    fi
done

# overworld sprite (2026-10-22): five cases + a no-hook negative control
if bash tools/tests/run_ow_sprite_test.sh > build/live_ow_sprite.log 2>&1; then
    echo "[PASS] overworld sprite ($(grep -c '  PASS' build/live_ow_sprite.log) cases incl. negative control)"
else
    echo "[FAIL] overworld sprite (see build/live_ow_sprite.log)"; grep -a '  FAIL' build/live_ow_sprite.log; fail=1
fi

# battle back sprite (2026-12-25): five characters / modes, the Safari draw, two no-hook negative controls
if bash tools/tests/run_back_pic_test.sh > build/live_back_pic.log 2>&1; then
    echo "[PASS] battle back sprite ($(grep -c '  PASS' build/live_back_pic.log) cases incl. negative controls)"
else
    echo "[FAIL] battle back sprite (see build/live_back_pic.log)"; grep -a '  FAIL' build/live_back_pic.log; fail=1
fi

# front picture (2026-12-26): trainer card, Hall of Fame, Elite Four transition, Continue screen, every call site, no-hook controls
if bash tools/tests/run_newgame_name_test.sh > build/live_newgame_name.log 2>&1; then
    echo "[PASS] new game's name screen ($(grep -c '  PASS' build/live_newgame_name.log) cases incl. a control)"
else
    echo "[FAIL] new game's name screen (see build/live_newgame_name.log)"; grep -a '  FAIL' build/live_newgame_name.log; fail=1
fi
if bash tools/tests/run_front_pic_test.sh > build/live_front_pic.log 2>&1; then
    echo "[PASS] front picture ($(grep -c '  PASS' build/live_front_pic.log) cases incl. negative controls)"
else
    echo "[FAIL] front picture (see build/live_front_pic.log)"; grep -a '  FAIL' build/live_front_pic.log; fail=1
fi

# QoL A3 (2026-10-28): a new game starts with battle animations off (cold boot, real intro); control = CM_NO_ANIMDEFAULT
CM_NO_ANIMDEFAULT=1 python3 tools/inject_character_mode.py > build/anim_ctl_build.log 2>&1 \
    && python3 tools/inject_character_mode.py > build/anim_build.log 2>&1 || { echo "[FAIL] A3 builds"; fail=1; }
for c in "lazarus_cm 1" "lazarus_cm_noanim 0" "lazarus_cm_noanim 1"; do
    set -- $c
    WANT=$2 CM_EXPECT_CHECKS=3 MGBA_HEADLESS_DEBUGGER=1 timeout 600 "$MGBA" \
        --script tools/mgba_scripts/cm_anim_default_test.lua build/$1.gba > build/live_anim_$1_$2.log 2>&1 || true
    want=PASS; [ "$1 $2" = "lazarus_cm_noanim 1" ] && want=FAIL     # the control must not pass as 'off'
    if grep -aq "HARNESS RESULT: $want" build/live_anim_$1_$2.log; then
        echo "[PASS] new game battle animations: $1 WANT=$2 -> $want"
    else
        echo "[FAIL] new game battle animations: $1 WANT=$2 (want $want, see build/live_anim_$1_$2.log)"; fail=1
    fi
done

# QoL A3 instant HP bar (2026-10-28): a full-HP foe KO'd by Pound (battle_menu.ss) drains its bar in <= 4 frames an
# update on the shipped ROM, more on the CM_NO_INSTANTHP control, and the control asked for instant must FAIL
CM_NO_INSTANTHP=1 python3 tools/inject_character_mode.py > build/hp_ctl_build.log 2>&1 \
    && python3 tools/inject_character_mode.py > build/hp_build.log 2>&1 || { echo "[FAIL] instant HP builds"; fail=1; }
for c in "lazarus_cm 1" "lazarus_cm_nohp 0" "lazarus_cm_nohp 1"; do
    set -- $c
    WANT_INSTANT=$2 CM_EXPECT_CHECKS=2 MGBA_HEADLESS_DEBUGGER=1 timeout 200 "$MGBA" -t tools/savestates/battle_menu.ss \
        --script tools/mgba_scripts/cm_instant_hp_test.lua build/$1.gba > build/live_hp_$1_$2.log 2>&1 || true
    want=PASS; [ "$1 $2" = "lazarus_cm_nohp 1" ] && want=FAIL     # the control must not pass as 'instant'
    if grep -aq "HARNESS RESULT: $want" build/live_hp_$1_$2.log; then
        echo "[PASS] instant HP bar: $1 WANT_INSTANT=$2 -> $want"
    else
        echo "[FAIL] instant HP bar: $1 WANT_INSTANT=$2 (want $want, see build/live_hp_$1_$2.log)"; fail=1
    fi
done

# 2026-11-14 (user: bars low and red at battle start): a low-max-HP foe hit by Pound (it survives) has its bar drawn at
# floor(hp*48/max) on the shipped ROM and on the CM_NO_INSTANTHP control; the 10-28 patch (CM_OLD_HPBAR) draws it short
CM_OLD_HPBAR=1 python3 tools/inject_character_mode.py > build/hp_old_build.log 2>&1 || { echo "[FAIL] old HP-bar build"; fail=1; }
for c in "lazarus_cm 1 1" "lazarus_cm_oldhp 1 0" "lazarus_cm_nohp 0 1"; do
    set -- $c
    WANT_INSTANT=$2 WANT_DRAWN=$3 CM_EXPECT_CHECKS=3 MGBA_HEADLESS_DEBUGGER=1 timeout 200 "$MGBA" -t tools/savestates/battle_menu.ss \
        --script tools/mgba_scripts/cm_instant_hp_test.lua build/$1.gba > build/live_hpdrawn_$1.log 2>&1 || true
    if grep -aq "HARNESS RESULT: PASS" build/live_hpdrawn_$1.log; then
        echo "[PASS] HP bar drawn at its value: $1 WANT_DRAWN=$3"
    else
        echo "[FAIL] HP bar drawn at its value: $1 WANT_DRAWN=$3 (see build/live_hpdrawn_$1.log)"; fail=1
    fi
done

# EXP rate (QoL, user 2026-10-29): the Exp. Share battle (CM off) at every rate gives x1 * N / 2 to the battler and
# the bench mon (pinned below); the CM_NO_EXPRATE control ignores the rate, so asked for x2 it must FAIL, and its shim
# fails verify_artifacts' compiled-code check. START > Exp. Rate: three chooser cases, and the same ROM with the input
# handler's original bytes back (it fades to black first) must FAIL the "opened over the field" check.
CM_NO_EXPRATE=1 python3 tools/inject_character_mode.py > build/er_ctl_build.log 2>&1 || { echo "[FAIL] EXP rate control build"; fail=1; }
if python3 tools/tests/verify_artifacts.py 2>&1 | grep -aq "\[FAIL\] compiled CM_ApplyExpMultipliers"; then
    echo "[PASS] EXP rate: verify_artifacts' compiled-code check FAILS on the CM_NO_EXPRATE shim"
else
    echo "[FAIL] EXP rate: the compiled-code check did not fail on the control shim"; fail=1
fi
python3 tools/inject_character_mode.py > build/er_build.log 2>&1 || { echo "[FAIL] EXP rate build"; fail=1; }
for c in "lazarus_cm 0 35 18 PASS" "lazarus_cm 1 52 27 PASS" "lazarus_cm 2 70 36 PASS" "lazarus_cm 3 105 54 PASS" \
         "lazarus_cm 4 17 9 PASS" "lazarus_cm_noexprate 2 70 36 FAIL" "lazarus_cm_noexprate 2 35 18 PASS"; do
    set -- $c
    RATE=$2 WANT0=$3 WANT1=$4 CM_EXPECT_CHECKS=4 timeout 110 "$MGBA" -t tools/savestates/battle_menu.ss \
        --script tools/mgba_scripts/cm_exp_rate_test.lua build/$1.gba > build/live_er_$1_$2_$3.log 2>&1 || true
    if grep -aq "HARNESS RESULT: $5" build/live_er_$1_$2_$3.log; then
        echo "[PASS] EXP rate: $1 rate $2 -> +$3 / +$4 is $5 ($(grep -ao 'battler +[0-9]*, bench +[0-9]*' build/live_er_$1_$2_$3.log | tail -1))"
    else
        echo "[FAIL] EXP rate: $1 rate $2 want +$3 / +$4 $5 (see build/live_er_$1_$2_$3.log)"; fail=1
    fi
done
python3 - <<'PY'
d = bytearray(open("build/lazarus_cm.gba", "rb").read())
o = 0x21BE54
d[o:o + 56] = bytes.fromhex("2c4a9a1a511e8a412b49591a481e814111402a4a9a1a501e82410a40"
                            "2849591a481e81411142d7d0264a9342d4d00021012029f71bf9cfe7")
open("build/lazarus_cm_erfade.gba", "wb").write(d)
PY
for c in "lazarus_cm DDA 2 PASS" "lazarus_cm UA 4 PASS" "lazarus_cm B 0 PASS" "lazarus_cm_erfade DDA 2 FAIL"; do
    set -- $c
    KEYS=$2 WANT=$3 CM_EXPECT_CHECKS=4 timeout 60 "$MGBA" -t tools/savestates/cm_red_active.ss \
        --script tools/mgba_scripts/cm_exp_rate_ui_test.lua build/$1.gba > build/live_erui_$1_$2.log 2>&1 || true
    if grep -aq "HARNESS RESULT: $4" build/live_erui_$1_$2.log \
       && { [ "$4" = PASS ] || grep -aq "FAIL the chooser opened over the field" build/live_erui_$1_$2.log; }; then
        echo "[PASS] EXP rate START row: $1 keys $2 -> $3 is $4"
    else
        echo "[FAIL] EXP rate START row: $1 keys $2 want $4 (see build/live_erui_$1_$2.log)"; fail=1
    fi
done

# Extras (QoL round 2 item 3, 2026-11-11): START > Extras = Exp. Rate / Heal party / PC. Heal, PC, cancel; with
# FLAG_SYS_POKEMON_GET clear the row opens the rate chooser at once; the CM_NO_EXTRAS build (rate chooser only) asked
# for the heal must FAIL on the heal assert.
CM_NO_EXTRAS=1 python3 tools/inject_character_mode.py > build/ex_ctl_build.log 2>&1 && cp build/lazarus_cm.gba build/lazarus_cm_noextras.gba \
  && python3 tools/inject_character_mode.py > build/ex_build.log 2>&1 || { echo "[FAIL] Extras builds"; fail=1; }
for c in "lazarus_cm heal DA 1 0 0 0 PASS" "lazarus_cm pc DDA 0 1 0 0 PASS" "lazarus_cm cancel B 0 0 0 0 PASS" \
         "lazarus_cm nomon DA 0 0 1 1 PASS" "lazarus_cm_noextras heal DA 1 0 1 0 FAIL"; do
    set -- $c
    MGBA_HEADLESS_DEBUGGER=1 KEYS=$3 WANT_HEAL=$4 WANT_PC=$5 WANT_RATE=$6 NO_MON_FLAG=$7 CM_EXPECT_CHECKS=6 timeout 110 "$MGBA" -t tools/savestates/cm_red_active.ss \
        --script tools/mgba_scripts/cm_extras_test.lua build/$1.gba > build/live_extras_$1_$2.log 2>&1 || true
    if grep -aq "HARNESS RESULT: $8" build/live_extras_$1_$2.log \
       && { [ "$8" = PASS ] || grep -aq "FAIL lead healed" build/live_extras_$1_$2.log; }; then
        echo "[PASS] Extras: $1 $2 (keys $3) is $8"
    else
        echo "[FAIL] Extras: $1 $2 (keys $3) want $8 (see build/live_extras_$1_$2.log)"; fail=1
    fi
done

# QoL C11/C16 starter kit (2026-11-07): a cold-boot intro with CM never on. Shipped ROM -> granted; the
# CM_NO_STARTKIT=1 build (BL untouched) -> none, and asked for "granted" it must FAIL.
CM_NO_STARTKIT=1 python3 tools/inject_character_mode.py > build/kit_build.log 2>&1 && cp build/lazarus_cm.gba build/lazarus_cm_nokit.gba \
  && python3 tools/inject_character_mode.py > build/kit_build.log 2>&1 || { echo "[FAIL] starter kit builds"; fail=1; }
for c in "lazarus_cm granted 7 PASS" "lazarus_cm_nokit none 6 PASS" "lazarus_cm_nokit granted 7 FAIL"; do
    set -- $c
    MGBA_HEADLESS_DEBUGGER=1 EXPECT=$2 SHOT=build/live_kit_$1_$2.png CM_EXPECT_CHECKS=$3 timeout 600 "$MGBA" \
        --script tools/mgba_scripts/cm_newgame_kit_test.lua build/$1.gba > build/live_kit_$1_$2.log 2>&1 || true
    if grep -aq "HARNESS RESULT: $4" build/live_kit_$1_$2.log; then
        echo "[PASS] starter kit: $1 expect $2 is $4"
    else
        echo "[FAIL] starter kit: $1 expect $2 want $4 (see build/live_kit_$1_$2.log)"; fail=1
    fi
done

# QoL B9 wild-intro roster hint (2026-11-08): from del_end.ss, walk into grass; the species is forced to
# Hoppip (187: off Red's roster (1), on Erika's (12)) at the wild trampoline with CM off, and CM is set
# just before the first battle string. The intro text is decoded from BattleStringExpandPlaceholders' dst.
# Also the first live proof that the "destined for" marker reaches a real battle here.
CM_NO_OFFROSTER=1 python3 tools/inject_character_mode.py > build/hint_build.log 2>&1 \
  && python3 tools/inject_character_mode.py >> build/hint_build.log 2>&1 || { echo "[FAIL] intro hint builds"; fail=1; }
for c in "lazarus_cm 1 1 offroster PASS" "lazarus_cm 1 12 marker PASS" "lazarus_cm 0 1 vanilla PASS" \
         "lazarus_cm_nooffroster 1 1 vanilla PASS" "lazarus_cm_nooffroster 1 1 offroster FAIL"; do
    set -- $c
    MGBA_HEADLESS_DEBUGGER=1 CM_ON=$2 CM_CHAR=$3 FORCE_SPECIES=187 EXPECT=$4 CM_EXPECT_CHECKS=2 \
        CM_SHOT=build/live_hint_$1_$3_$4.png timeout 400 "$MGBA" -t tools/savestates/del_end.ss \
        --script tools/mgba_scripts/cm_intro_hint_test.lua build/$1.gba > build/live_hint_$1_$3_$4.log 2>&1 || true
    if grep -aq "HARNESS RESULT: $5" build/live_hint_$1_$3_$4.log; then
        echo "[PASS] intro hint: $1 CM_ON=$2 char $3 expect $4 is $5"
    else
        echo "[FAIL] intro hint: $1 CM_ON=$2 char $3 expect $4 want $5 (see build/live_hint_$1_$3_$4.log)"; fail=1
    fi
done

# Solo Mode (2026-12-05; src/solo_mode.c). Each layer runs on the shipping ROM and, as its negative control, on the
# CM_NO_SOLO build (= the previous release), where it must FAIL. Order matters: solo_pick saves solo_active.ss, which
# the gift layer starts from; solo_refused starts from cm_red_active.ss (ui_activate_red above).
CM_NO_SOLO=1 python3 tools/inject_character_mode.py > build/solo_build.log 2>&1 \
  && python3 tools/inject_character_mode.py >> build/solo_build.log 2>&1 || { echo "[FAIL] Solo builds"; fail=1; }
solo_case() { # name want(PASS|FAIL) rom savestate script checks [VAR=value ...]
    n=$1; want=$2; rom=$3; ss=$4; sc=$5; ck=$6; shift 6
    env "$@" CM_EXPECT_CHECKS=$ck timeout 500 "$MGBA" -t "$ss" --script "$sc" "build/$rom.gba" > "build/live_solo_$n.log" 2>&1 || true
    if grep -aq "HARNESS RESULT: $want" "build/live_solo_$n.log"; then
        echo "[PASS] solo $n is $want"
    else
        echo "[FAIL] solo $n want $want (see build/live_solo_$n.log)"; grep -a "HARNESS" "build/live_solo_$n.log" | tail -4; fail=1
    fi
}
# the code at the real naming screen: SOLO25 -> the form list -> Pikachu Lv5 alone, the starter to the PC
echo 'return {code="solo25", expect="solo_pick"}' > build/cm_ui_code.lua
solo_case pick_ctl FAIL lazarus_cm_nosolo tools/savestates/naming.ss tools/mgba_scripts/cm_cheat_ui_test.lua 9
solo_case pick PASS lazarus_cm tools/savestates/naming.ss tools/mgba_scripts/cm_cheat_ui_test.lua 9
echo 'return {code="solo1", expect="solo_invalid"}' > build/cm_ui_code.lua
solo_case invalid PASS lazarus_cm tools/savestates/naming.ss tools/mgba_scripts/cm_cheat_ui_test.lua 5
echo 'return {code="solo25", expect="solo_refused", open_desk=true}' > build/cm_ui_code.lua
solo_case refused PASS lazarus_cm tools/savestates/cm_red_active.ss tools/mgba_scripts/cm_cheat_ui_test.lua 5
solo_case refused_ctl FAIL lazarus_cm_nosolo tools/savestates/cm_red_active.ss tools/mgba_scripts/cm_cheat_ui_test.lua 5
# battles: [Popplio, Pikachu] with VAR_SOLO = Pikachu -> a wild battle fields Pikachu alone; the party merges back
solo_case battle PASS lazarus_cm tools/savestates/del_end.ss tools/mgba_scripts/cm_solo_battle_test.lua 8 \
    MGBA_HEADLESS_DEBUGGER=1 SOLO=25 CM_SHOT=build/live_solo_battle
solo_case battle_off PASS lazarus_cm tools/savestates/del_end.ss tools/mgba_scripts/cm_solo_battle_test.lua 4 \
    MGBA_HEADLESS_DEBUGGER=1 SOLO=0
solo_case battle_ctl FAIL lazarus_cm_nosolo tools/savestates/del_end.ss tools/mgba_scripts/cm_solo_battle_test.lua 8 \
    MGBA_HEADLESS_DEBUGGER=1 SOLO=25
# blackout (2026-12-20): the battler at 1 HP, the foe made to hit first. Solo: Pikachu faints with Popplio alive -> a lost
# battle (gBattleOutcome 2), Popplio never sent out, [Popplio, Pikachu] back with Pikachu healed. Solo off: Popplio faints,
# the battle goes on (outcome 0). The CM_NO_SOLO build fields the whole party: FAILS.
solo_case white PASS lazarus_cm tools/savestates/del_end.ss tools/mgba_scripts/cm_solo_battle_test.lua 9 \
    MGBA_HEADLESS_DEBUGGER=1 SOLO=25 WHITE=1
solo_case white_off PASS lazarus_cm tools/savestates/del_end.ss tools/mgba_scripts/cm_solo_battle_test.lua 3 \
    MGBA_HEADLESS_DEBUGGER=1 SOLO=0 WHITE=1
solo_case white_ctl FAIL lazarus_cm_nosolo tools/savestates/del_end.ss tools/mgba_scripts/cm_solo_battle_test.lua 9 \
    MGBA_HEADLESS_DEBUGGER=1 SOLO=25 WHITE=1
# evolution (2026-12-20): slot 1 re-encoded as Caterpie Lv6, 1 EXP short of Lv7; Solo Caterpie wins a wild battle alone and
# the REAL slot 1 evolves into Metapod, Popplio untouched (gLeveledUpInBattle remapped from battle to real slots). Solo off:
# Popplio fights, slot 1 is Metapod exactly when it reached Lv7. CM_SOLO_OLD_EVO (bits left on battle slots) FAILS.
CM_SOLO_OLD_EVO=1 python3 tools/inject_character_mode.py > build/solo_oldevo_build.log 2>&1 || { echo "[FAIL] Solo oldevo control build"; fail=1; }
solo_case evo PASS lazarus_cm tools/savestates/del_end.ss tools/mgba_scripts/cm_solo_battle_test.lua 8 \
    MGBA_HEADLESS_DEBUGGER=1 SOLO=10 EVO=1
solo_case evo_off PASS lazarus_cm tools/savestates/del_end.ss tools/mgba_scripts/cm_solo_battle_test.lua 4 \
    MGBA_HEADLESS_DEBUGGER=1 SOLO=0 EVO=1
solo_case evo_ctl FAIL lazarus_cm_oldevo tools/savestates/del_end.ss tools/mgba_scripts/cm_solo_battle_test.lua 8 \
    MGBA_HEADLESS_DEBUGGER=1 SOLO=10 EVO=1
# catching: CM off, VAR_SOLO = Popplio, Hoppip at full HP, seed 2 (it breaks out without the guarantee)
solo_case catch PASS lazarus_cm tools/savestates/battle_bag.ss tools/mgba_scripts/cm_sure_catch_test.lua 2 \
    MGBA_HEADLESS_DEBUGGER=1 CM_ON=0 SOLO=728 SEED=2 EXPECT=sure
solo_case catch_ctl FAIL lazarus_cm_nosolo tools/savestates/battle_bag.ss tools/mgba_scripts/cm_sure_catch_test.lua 2 \
    MGBA_HEADLESS_DEBUGGER=1 CM_ON=0 SOLO=728 SEED=2 EXPECT=sure
# gifts: a native give through a real give site's word, from solo_active.ss (Solo on as Pikachu)
python3 -I tools/tests/build_solo_gift_testrom.py > build/solo_gift_build.log 2>&1 \
  && python3 -I tools/tests/build_solo_gift_testrom.py --control >> build/solo_gift_build.log 2>&1 \
  || { echo "[FAIL] Solo gift test ROMs"; fail=1; }
solo_case gift PASS lazarus_cm_sologift tools/savestates/solo_active.ss tools/mgba_scripts/cm_solo_gift_test.lua 3 WANT=pc
solo_case gift_off PASS lazarus_cm_sologift tools/savestates/solo_active.ss tools/mgba_scripts/cm_solo_gift_test.lua 3 \
    WANT=party SOLO_OFF=1
solo_case gift_ctl FAIL lazarus_cm_sologift_ctl tools/savestates/solo_active.ss tools/mgba_scripts/cm_solo_gift_test.lua 3 WANT=pc
# Solo gifts tier 2 (2026-12-10; ruling 2026-12-08): the Daycare egg and an in-game trade's Pokemon go to the PC; the
# CM_SOLO_OLD_GIFTS build (the wrappers' moves dropped) must FAIL. A lone mon is never moved.
CM_SOLO_OLD_GIFTS=1 python3 tools/inject_character_mode.py > build/solo_oldgifts_build.log 2>&1 \
  && CM_SOLO_OLD_TWO=1 python3 tools/inject_character_mode.py > build/solo_oldtwo_build.log 2>&1 \
  && for m in egg trade; do python3 -I tools/tests/build_solo_gifts2_testrom.py $m lazarus_cm.gba lazarus_cm_solo$m.gba \
     && python3 -I tools/tests/build_solo_gifts2_testrom.py $m lazarus_cm_oldgifts.gba lazarus_cm_solo${m}_ctl.gba; done \
     > build/solo_gifts2_build.log 2>&1 || { echo "[FAIL] Solo gifts 2 test ROMs"; fail=1; }
solo_case egg PASS lazarus_cm_soloegg tools/savestates/solo_active.ss tools/mgba_scripts/cm_solo_gifts2_test.lua 2 MODE=egg WANT=pc
solo_case egg_off PASS lazarus_cm_soloegg tools/savestates/solo_active.ss tools/mgba_scripts/cm_solo_gifts2_test.lua 2 \
    MODE=egg WANT=party SOLO_OFF=1
solo_case egg_ctl FAIL lazarus_cm_soloegg_ctl tools/savestates/solo_active.ss tools/mgba_scripts/cm_solo_gifts2_test.lua 2 MODE=egg WANT=pc
solo_case trade PASS lazarus_cm_solotrade tools/savestates/solo_active.ss tools/mgba_scripts/cm_solo_gifts2_test.lua 2 MODE=trade WANT=pc
solo_case trade_lone PASS lazarus_cm_solotrade tools/savestates/solo_active.ss tools/mgba_scripts/cm_solo_gifts2_test.lua 2 \
    MODE=trade LONE=1
solo_case trade_ctl FAIL lazarus_cm_solotrade_ctl tools/savestates/solo_active.ss tools/mgba_scripts/cm_solo_gifts2_test.lua 2 MODE=trade WANT=pc
# 1-vs-2 (2026-12-10; ruling 2026-12-08): two trainers vs one family member still get the family copy; CM_SOLO_OLD_TWO FAILS
solo_case two PASS lazarus_cm tools/savestates/del_end.ss tools/mgba_scripts/cm_solo_battle_test.lua 8 \
    MGBA_HEADLESS_DEBUGGER=1 SOLO=25 TWO=1
solo_case two_ctl FAIL lazarus_cm_oldtwo tools/savestates/del_end.ss tools/mgba_scripts/cm_solo_battle_test.lua 8 \
    MGBA_HEADLESS_DEBUGGER=1 SOLO=25 TWO=1
# Behaviour round 3 (2026-12-11): Disable 4-7 / Encore 4-8 / Taunt 3-5 stubs, and Flail's own 48ths, run on the emulated CPU
# from the real hook sites (cm_beh3_test.lua); the CM_NO_BEH3 build (the previous release) must FAIL.
CM_NO_BEH3=1 python3 tools/inject_character_mode.py > build/beh3_ctl_build.log 2>&1 || { echo "[FAIL] CM_NO_BEH3 build"; fail=1; }
solo_case beh3 PASS lazarus_cm tools/savestates/del_end.ss tools/mgba_scripts/cm_beh3_test.lua 5 MGBA_HEADLESS_DEBUGGER=1
solo_case beh3_ctl FAIL lazarus_cm_nobeh3 tools/savestates/del_end.ss tools/mgba_scripts/cm_beh3_test.lua 5 MGBA_HEADLESS_DEBUGGER=1

echo
[ $fail -eq 0 ] && echo "LIVE SUITE: ALL PASS" || echo "LIVE SUITE: FAILURES"
exit $fail
