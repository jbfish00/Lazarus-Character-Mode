#!/bin/bash
# LIVE: the small figure on "Your name?" when a new game is started over a save that has a character (2026-12-26): the game's own hero in
# the professor's speech, the character on the player's other naming screens. See tools/mgba_scripts/cm_newgame_name_test.lua.
# NEGATIVE CONTROL: a copy whose guard finds no naming screen (it reads a zero instead of sNamingScreen), which must FAIL the speech case.
set -u
cd "$(dirname "$0")/../.." || exit 1
MGBA="${MGBA_HEADLESS:-tools/mgba_src/build/mgba-headless}"; ROM=build/lazarus_cm.gba; SS=tools/savestates/have_starter.ss; OUT=$(mktemp -d)
[ -x "$MGBA" ] && [ -f "$ROM" ] && [ -f "$SS" ] || { echo "need mgba-headless, the build and $SS"; exit 2; }
eval "$(python3 - "$OUT/noguard.gba" <<'P'
import json, struct, sys
sys.path.insert(0, "tools/character_mode")
import lazarus_ow_player as owp
d = bytearray(open("build/lazarus_cm.gba", "rb").read())
names = [c["character"] for c in json.load(open("tools/character_mode/characters_manifest.json"))["characters"]]
a = owp.R(owp.OW_CODE_ADDR)
print(f"CM_CHAR={names.index('Misty') + 1} CM_HEROES={owp.INFO_TABLE:#x}")
# the walking table: the one literal of ow_sprite.c with a graphics info of the free tail at 4 * Misty's number (gcc keeps "table - 4", ids start at 1)
lit = [struct.unpack_from("<I", d, a + o)[0] for o in range(0, owp.OW_CODE_MAX, 4)]
t = [v for v in dict.fromkeys(lit) if 0x09800000 <= v < 0x09A80000 and v % 4 == 0
     and 0x09800400 <= struct.unpack_from("<I", d, v - 0x08000000 + 4 * names.index("Misty") + 4)[0] < 0x09A80000]
assert len(t) == 1, [hex(x) for x in t]
print(f"CM_INFOS={t[0] + 4:#x}")
g = [o for o in range(0, owp.OW_CODE_MAX, 4) if struct.unpack_from("<I", d, a + o)[0] == 0x0201ADF0]     # sNamingScreen, read by the guard only
assert len(g) == 1, "no guard in the build"
zero = next(o for o in range(0x200, len(d), 4) if d[o:o + 4] == bytes(4))
struct.pack_into("<I", d, a + g[0], 0x08000000 + zero)
open(sys.argv[1], "wb").write(d)
P
)" || exit 1
[ -n "${CM_INFOS:-}" ] || exit 1
export CM_CHAR CM_HEROES CM_INFOS
one() {  # label char return want rom expect
    CM_CHAR=$2 CM_BACK=$3 CM_WANT=$4 CM_SHOT="$OUT/$1.png" MGBA_HEADLESS_DEBUGGER=1 timeout 100 "$MGBA" --script tools/mgba_scripts/cm_newgame_name_test.lua -t "$SS" "$5" > "$OUT/$1.log" 2>&1
    if [ "$6" = PASS ] && grep -aq "HARNESS PASSED 3, FAILED 0" "$OUT/$1.log"; then echo "  PASS $1"
    elif [ "$6" = FAIL ] && grep -aq "HARNESS PASSED 2, FAILED 1" "$OUT/$1.log"; then echo "  PASS $1 (want FAIL)"
    else echo "  FAIL $1"; grep -a "HARNESS\|attempt" "$OUT/$1.log" | tail -5; fi
}
( one speech          $CM_CHAR speech hero      "$ROM" PASS & one elsewhere $CM_CHAR field character "$ROM" PASS &
  one speech_no_guard $CM_CHAR speech hero "$OUT/noguard.gba" FAIL & wait ) > "$OUT/res"
cat "$OUT/res"; [ -n "${CM_KEEP:-}" ] && echo "$OUT" || true
if [ "$(grep -c "  PASS" "$OUT/res")" = 3 ]; then echo "NEW GAME NAME SCREEN: PASS 3"; else echo "NEW GAME NAME SCREEN: FAIL"; exit 1; fi
