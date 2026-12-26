#!/usr/bin/env python3
"""Independent static verification of the built Lazarus Character Mode artifacts.

Deliberately does NOT reuse tools/inject_character_mode.py's build-time
assertions — it re-derives everything from the finished artifacts, so a bug
in the injector's own bookkeeping can't hide itself:

  1. rom/lazarus-v2.gba matches rom.sha1 (all pinned addresses valid).
  2. BPS round-trip: flips-apply build/lazarus_cm.bps onto a fresh copy of
     the original -> byte-identical to build/lazarus_cm.gba.
  3. Patched ROM differs from the original ONLY inside the intended regions:
     6 free-block payloads (shim/bitmaps/codes/starters/confirm script/trade
     wrappers), the 8-byte trampoline, 2 BLs, the specials-table slot, the
     112 callnative give pointers, the branch-0 goto pointer, and the 4
     five-byte trade-junction overlays. Nothing else moved.
  4. BL patches decode (independent decoder) to the trampoline; the original
     BLs decoded to GiveMonToPlayer; the trampoline decodes to
     ldr r3,[pc]; bx r3 with a Thumb literal inside the shim.
  5. Bitmaps in-ROM == rosters_expanded.bin; every character's manifest
     roster ids are set in their own bitmap; bitmaps are per-character
     distinct and not degenerate.
  6. Codes table decodes (charmap) to independently recomputed codes for all
     179 characters — unique case-folded, no native-code clash. Starters
     table == signature (or roster[0]) and each starter is on-bitmap.
  7. Specials slot 0x222: originally the native matcher, now a Thumb pointer
     into the shim (CM_CheatDispatchHook).
  8. All 112 callnative give sites (found independently in the ORIGINAL by
     the 0x23+ptr idiom) now share one Thumb shim pointer
     (CM_GiveMonNativeGated); no un-retargeted site remains in the patched
     ROM outside our own confirm script.
  9. Confirm-script walk: branch-0 pointer retargeted from the original
     invalid-code handler to our script; every opcode of entry/activation/
     off-handler decodes, internal pointers land where expected, and both
     message texts decode via the charmap.
 10. Trade gates: original 17-byte junctions verified, overlaid gotos ->
     wrapper scripts that decode fully (copyvars, callnative CM_TradeCheck,
     refusal path, resume goto == junction+17); refusal text decodes; the
     sIngameTrades species fields are sane.
 11. Wild-encounter override (new, 2026-07-17): all 9 BL callers of
     CreateWildMon 0x0824AA54 (grass/cave, surf, rock smash, all fishing
     rods) originally targeted CreateWildMon and now target the wild
     trampoline -> CM_CreateWildMonGated; exhaustive whole-ROM BL scan
     confirms exactly 9 callers pre-patch and 0 un-retargeted callers
     post-patch (so static/scripted gifts, which never call this function,
     are untouched by construction and nothing was missed); wildmons.bin in
     ROM byte-matches the pipeline output; every entry's species is NEVER
     one of that character's legendary/mythical roster members (cross-
     checked against emit_characters.LEGENDARY_BASES directly, not
     re-derived); every family's stage windows are gapless, monotonic, and
     confined to [1,100].

Usage: verify_artifacts.py   (exit 0 = all pass)
"""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cm_tally import assert_tally  # noqa: E402

HERE = Path(__file__).parent
ROOT = HERE.parent.parent

ROM_IN = ROOT / "rom" / "lazarus-v2.gba"
ROM_OUT = ROOT / "build" / "lazarus_cm.gba"
BPS = ROOT / "build" / "lazarus_cm.bps"
FLIPS = ROOT / "tools" / "bin" / "flips"

def _resolve_charmap():
    """Path to this repo's vendored game-text charmap (tools/charmap.txt).

    This was a hardcoded absolute path into the unrelated "Pokemon Rowe
    Alteration" working tree, which made this repo unbuildable and
    unverifiable from a fresh clone. The charmap is now vendored here
    (byte-identical, md5 b31d142ca98103d64d707f9894fa42e3). Resolution is
    anchored to this file's own location, never the cwd.

    Override with the CM_CHARMAP environment variable.
    """
    import os
    from pathlib import Path
    override = os.environ.get("CM_CHARMAP")
    if override:
        p = Path(override)
        if not p.is_file():
            raise SystemExit("CM_CHARMAP=%s is not a file" % override)
        return p
    # Walk up to the REPO ROOT only. An unbounded walk would keep climbing past
    # the repo into ~ and could silently pick up an unrelated tools/charmap.txt
    # -- reading the wrong charmap presents as "this game encodes text
    # differently", not as a missing file. Bound it at the .git directory.
    for parent in Path(__file__).resolve().parents:
        cand = parent / "tools" / "charmap.txt"
        if cand.is_file():
            return cand
        if (parent / ".git").exists():
            break
    raise SystemExit(
        "charmap.txt not found. Expected it vendored at <repo>/tools/charmap.txt; "
        "set CM_CHARMAP to override.")

CHARMAP = _resolve_charmap()

ROM_SHA1 = "7dcdc7e280bc4631487e13dd37e6e0cea04adea6"

NUM_CHARACTERS = len(__import__("json").loads((Path(__file__).parent.parent.parent / "tools" / "character_mode" / "characters_manifest.json").read_text())["characters"])  # derived (2026-07-25, Volo); was a hardcoded literal

# Engine flag bookkeeping (the 0x945 daily-sweep bug, fixed 2026-07-24).
SB1_FLAGS_OFF = 0x12E8           # SaveBlock1.flags (docs/ROUTINE_MAP.md)
TEMP_FLAGS_START, TEMP_FLAGS_END = 0x000, 0x01F
DAILY_FLAGS_START, DAILY_FLAGS_END = 0x920, 0x95F
SCR_SETFLAG, SCR_CLEARFLAG, SCR_CHECKFLAG = 0x29, 0x2A, 0x2B
NUM_SPECIES = 1561
STRIDE = 196
CODE_LEN = 11

# Data placement is PARSED out of the injector, not copied. These are choices,
# not findings, and they move whenever the character count grows -- the 238-char
# audit rebase moved five of them at once. A copy here would not fail as "the
# addresses moved": it fails as "stray modified bytes outside the intended
# regions", which reads like a corrupt build. (The RE-derived addresses below
# are findings about the ROM and stay written down.)
_INJ_SRC = (Path(__file__).parent.parent / "inject_character_mode.py").read_text()


def _inj_addr(name):
    m = re.search(r"^%s\s*=\s*(0x[0-9A-Fa-f]+)" % name, _INJ_SRC, re.M)
    if not m:
        raise SystemExit("verify_artifacts: could not parse %s out of "
                         "inject_character_mode.py" % name)
    return int(m.group(1), 16)


SHIM_ADDR = _inj_addr("SHIM_ADDR")
# The shim's slot ends where the confirm script begins. This used to be spelled
# BITMAPS_ADDR, which WAS the slot end until the data blobs moved out of the
# 0x095Fxxxx window -- after which every "points into the shim" bound below
# silently accepted ~190KB of unrelated ROM. Do not spell it as another blob's
# base again.
BITMAPS_ADDR = _inj_addr("BITMAPS_ADDR")
CODES_ADDR = _inj_addr("CODES_ADDR")
STARTERS_ADDR = _inj_addr("STARTERS_ADDR")
HIDDEN_ADDR = _inj_addr("HIDDEN_ADDR")
SCRIPT_ADDR = _inj_addr("SCRIPT_ADDR")
TRADE_SCRIPT_ADDR = _inj_addr("TRADE_SCRIPT_ADDR")
CM_MUGSHOT_ADDR = _inj_addr("CM_MUGSHOT_ADDR")   # src/character_sprite.c
WILDMONS_ADDR = _inj_addr("WILDMONS_ADDR")
LEGENDARY_ADDR = _inj_addr("LEGENDARY_ADDR")
CM_SPRITE_PTRS_ADDR = _inj_addr("CM_SPRITE_PTRS_ADDR")
CM_SPRITE_BLOBS_ADDR = _inj_addr("CM_SPRITE_BLOBS_ADDR")

# The four trampolines sit over the DEAD standalone IsRemovingLastPartyMon
# (section 17). Until 2026-09-29 the first three were in "0xFF runs" that were
# trainer back-sprite pixels; section 17 now asserts those bytes are untouched.
TRAMPOLINE_BLOCK = 0x081DD61C
TRAMPOLINE_ADDR = TRAMPOLINE_BLOCK
WILD_TRAMPOLINE_ADDR = TRAMPOLINE_BLOCK + 8
MARKER_TRAMPOLINE_ADDR = TRAMPOLINE_BLOCK + 16
PSS_GUARD_TRAMPOLINE_ADDR = TRAMPOLINE_BLOCK + 24
OLD_SCAVENGE_RUNS = ((0x08470A5A, 22), (0x0847125A, 22))   # back-sprite pixels
PSS_COUNT_ALIVE_EXCEPT = 0x081D4EDC
PSS_GUARD_BL_SITES = (0x1D662E, 0x1D66E8, 0x1D6BC8, 0x1D6C04, 0x1D6C3A)
PSS_CANSHIFT_BL = 0x1DD718
PSS_CANSHIFT_TAIL = 0x1DD71C
# Link-trade sweep (rowe_parity.md §13.53, 2026-09-30): bytes 32..39 of the same
# dead function, and the expand BL at state 0 of each trade ender.
LINK_TRADE_TRAMPOLINE_ADDR = TRAMPOLINE_BLOCK + 32
LINK_TRADE_BL_SITES = (0x22744A, 0x227B28)
STRING_EXPAND_PLACEHOLDERS = 0x080061C0
SAVE_AND_END_TRADE, SAVE_AND_END_WIRELESS = 0x08227424, 0x08227A98
STANDBY_TEXT = 0x08CF9B00
PSS_SPECIAL_ANCHOR = 0x88
BL_SITES = (0x0A7BDA, 0x20D416)
GIVEMON_ADDR = 0x081C40BC
CREATEWILDMON_ADDR = 0x0824AA54
BL_SITES_WILD = (0x1036FE, 0x103876, 0x24AC24, 0x24ACF0, 0x24AD50,
                 0x24ADC8, 0x24ADF6, 0x24B4E2, 0x24B504)
SPECIALS_SLOT_222 = 0x28D47C
ORIG_DISPATCH = 0x0813F86D
GIVE_NATIVE = 0x0820DF41
BRANCH0_PTR_OFF = 0x3287D7
ORIG_INVALID = 0x08328994
RECEIVED_MSG_SUB = 0x083289DB

VAR_CM_STARTER = 0x40E4

TRADE_JUNCTIONS = (0x2B61E5, 0x2C8442, 0x2C8E00, 0x319684)
TRADE_JUNCTION_BYTES = bytes([0x19, 0x04, 0x80, 0x08, 0x80,
                              0x19, 0x05, 0x80, 0x0A, 0x80,
                              0x25, 0x00, 0x01, 0x25, 0x01, 0x01, 0x27])
TRADE_TABLE_OFF = 0xE4D578
TRADE_STRIDE = 60

NATIVE_CODES = {"9RARECANDY", "JUSTCATCH", "WORLDCHAMP", "WATCHPHAUN",
                "ILOVEALOLA", "ILOVEKALOS", "IWANTMONKE", "ILOVPALDEA",
                "NEMOSFAVE", "JUSTSHOWME", "WISHINGSTR", "GIMMENUGS",
                "IMISSJOHTO", "MASKEDOGRE", "LEGENDSZA", "HOUSESTARK",
                "DRESSUP", "HYLIANFIT", "WILDNATURE", "PORTABLEPC",
                "MOSEY", "BATTLEPASS"} | {f"MONO{t}" for t in
                ("BUG", "DARK", "DRAGN", "ELECT", "FAIRY", "FIGHT", "FIRE",
                 "FLYIN", "GHOST", "GRASS", "GROUN", "ICE", "NORML", "POISN",
                 "PSYCH", "ROCK", "STEEL", "WATER")}

failures = []
checks_run = 0

# How many checks this layer must run. A deliberate LITERAL, never a total
# recomputed from the data the checks iterate: such a total drifts in lockstep
# with what it is meant to pin and therefore cannot fail. Bump it in the same
# commit that adds or removes a check. See tools/tests/cm_tally.py.
# The egg-hatch hook's own constants, read from the module the injector uses,
# so the two cannot drift apart. EGG_TAIL_ADDR is duplicated from the injector
# on purpose: this file shares no code with it.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "character_mode"))
import egg_hook  # noqa: E402
import pc_hook  # noqa: E402
import lazarus_ow_player as owp  # noqa: E402

EGG_TAIL_ADDR = 0x09670000
PC_TAIL_ADDR = 0x09671000
PC_TAIL_SPACING = 0x20

EXPECT_CHECKS = 235  # +5 front picture (2026-12-26); +4 battle back sprite (2026-12-25); +2 every player state (2026-12-25); +2 off-roster intro record (QoL B9, 2026-11-08); +1: section 20, the starter kit veneer (QoL C11/C16, 2026-11-07); +6: section 24, EXP rate (2026-10-29); +1: section 23, instant HP bar (2026-10-28); +1: section 23, battle animations off on new games (2026-10-28); +5: section 22, the overworld sprite (2026-10-22); +2: section 21, the native Exp. Share give + share test intact, CM off too (2026-10-21); +3: section 20, free tutors + egg relearner (2026-10-17); +1: section 19 off-roster refused (2026-10-09); +6: section 19, 100% roster catch (2026-10-09); +3: section 15, the roster header + hint (2026-10-02); +7: section 18, the link-trade sweep (2026-09-30); +9: section 17, the trampoline block + PC second guard (2026-09-29); +7: section 16, the build fingerprint; +1: section 13 reads the compiled guard (2026-09-28); +23: section 15, the roster display; +1 roster_display.c takes NUM_CHARACTERS (2026-09-27)
                     # +10: the PC-exit sweep, 5 checks x 2 sites (2026-09-06)


# --- roster display (section 15). Layout comes from the injector; the facts
# about the BASE ROM (the table, its literals, the four loads, the desk) are
# restated on purpose -- they are what the injector must agree with.
ROSTER_ROOTS_ADDR = _inj_addr("ROSTER_ROOTS_ADDR")
DYN_EVENT_TABLE_ADDR = _inj_addr("DYN_EVENT_TABLE_ADDR")
ROSTER_MENU_ADDR = _inj_addr("ROSTER_MENU_ADDR")
ROSTER_SCRIPT_ADDR = _inj_addr("ROSTER_SCRIPT_ADDR")
ROSTER_SCRIPT_WINDOW = 0x200
# The header's names (2026-10-02): NUM_CHARACTERS x stride, by table index.
ROSTER_NAMES_ADDR = _inj_addr("ROSTER_NAMES_ADDR")
_INJ_SRC = (ROOT / "tools" / "inject_character_mode.py").read_text()
ROSTER_NAME_STRIDE = int(re.search(r"^ROSTER_NAME_STRIDE\s*=\s*(\d+)", _INJ_SRC, re.M).group(1))
ROSTER_LIST_TOP = int(re.search(r"^ROSTER_LIST_TOP\s*=\s*(\d+)", _INJ_SRC, re.M).group(1))
_ROOTS = json.loads((ROOT / "tools" / "character_mode" / "roster_roots_manifest.json").read_text())
DYN_EVENT_TABLE_ORIG = 0x08CEBB04
DYN_EVENT_TABLE_REFS = (0x20BAA8, 0x20BD64, 0x20C078)
DYN_EVENT_TABLE_LOADS = ((0x0820BA6C, 0x0820BAA8), (0x0820BBCA, 0x0820BD64),
                         (0x0820BC80, 0x0820BD64), (0x0820BF8E, 0x0820C078))
DYN_EVENT_ENTRY_SIZE, DYN_EVENT_ORIG_ENTRIES, DYN_EVENT_SLOTS, ROSTER_CB_SET = 12, 2, 3, 2
DESK_BG_PTR_OFFS = (0xEA28A0, 0xEA28AC, 0xEAAD54, 0xEAB010)
DESK_ORIG_SCRIPT = 0x083287A7
DESK_AFTER_PROMPT = 0x083287BE
FLAG_CHARACTER_MODE = 0x2B0
# 100% catch for on-roster species (section 19, 2026-10-09; injector CATCH_*). Restated.
CATCH_ODDS_SITE = 0x0A7354           # Cmd_handleballthrow: cmp r6,#254 ; bhi 0x080A7364
CATCH_VENEER_ADDR = 0x081DD644       # the dead IsRemovingLastPartyMon's tail
# EXP rate (section 24, QoL 2026-10-29; injector EXPRATE_* / START_*). RE facts restated; the data block's place is
# parsed from the injector.
EXPRATE_ADDR = _inj_addr("EXPRATE_ADDR")
EXPRATE_VENEER_ADDR = 0x081DD64C     # the dead IsRemovingLastPartyMon's last 8 bytes (its literal pool)
EXPRATE_BL_SITE = 0x0809562E         # Cmd_getexp: bl ApplyExperienceMultipliers(&gBattleMoveDamage, mon, fainted)
APPLY_EXP_MULTIPLIERS = 0x080A90F8
START_ITEMS, START_ITEMS_LITS = 0x08CF0CBC, (0x0821BC08, 0x0821BEFC)
START_BUILD_TAIL, START_INPUT_SITE = 0x0821B5D8, 0x0821BE54


def _elf_syms(elf):
    out = subprocess.run(["arm-none-eabi-nm", str(ROOT / "build" / elf)],
                         check=True, capture_output=True, text=True).stdout
    return {m.group(2): int(m.group(1), 16)
            for m in re.finditer(r"^([0-9a-f]+) [Tt] (\w+)$", out, re.M)}


def check(name, ok, detail=""):
    global checks_run
    checks_run += 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def find_all(buf, pat):
    """Every offset of `pat` in `buf`, UNALIGNED and overlapping -- the same
    set a `for i in range(len(buf) - 3)` unpack loop yields, in C instead of
    ~33M Python iterations (measured 6.5 s -> 0.01 s per scan, 2026-09-28)."""
    out, i = [], buf.find(pat)
    while i >= 0:
        out.append(i)
        i = buf.find(pat, i + 1)
    return out


# A BL's first halfword has 0xF0-0xF7 in its high byte and its second 0xF8-0xFF.
# The regex finds candidates in C; bl_callers still decodes every one.
_BL_CANDIDATE = re.compile(rb"(?=[\x00-\xff][\xf0-\xf7][\x00-\xff][\xf8-\xff])", re.S)


# QoL 2026-10-17 (section 20): free relearner + Frontier tutors, egg moves in the relearner
FT_GATE, FT_BP_CONFIRM, FT_TEXT = 0x082B3865, 0x08319D08, 0x09FF0000
EGG_COUNT_FN, EGG_LIST_SITE, EGG_GMRM = 0x081C73D0, 0x08181CBC, 0x081C71E8
_FT_BP = re.compile(rb"\x16\x08\x80(..)(?:\x16\x05\x80..)?\x05" + re.escape(struct.pack("<I", FT_BP_CONFIRM)), re.S)


def _free_tutor_regions(orig):
    g = FT_GATE - 0x08000000
    pm = re.search(rb"\x21\x04\x80\x00\x00\x06\x01(.{4})(?:\x28\x02\x00)?(\x0f\x00.{4}\x09\x04\x45\x98\x00\x01\x00)",
                   bytes(orig[g:g + 0x100]), re.S)
    bye = struct.unpack_from("<I", orig, g + 12)[0] - 0x08000000
    r = [(g, g + 16), (g + pm.start(2), g + pm.start(2) + 13), (FT_TEXT - 0x08000000, FT_TEXT - 0x08000000 + 0x100),
         (EGG_COUNT_FN - 0x08000000, EGG_COUNT_FN - 0x08000000 + 20), (EGG_LIST_SITE - 0x08000000, EGG_LIST_SITE - 0x08000000 + 4),
         (EGG_COUNT_FN + 0x20 - 0x08000000, EGG_COUNT_FN + 0x28 - 0x08000000), (0x189842, 0x189846)]   # QoL C11/C16 kit
    r += [(i + 2, i + 6) for i in list(range(g - 0x40, g + 0x100)) + list(range(bye, bye + 8))
          if orig[i] == 0x0F and orig[i + 1] == 0]
    r += [(m.start() + 3, m.start() + 5) for m in _FT_BP.finditer(bytes(orig))]
    return r


def decode_bl(halfwords_bytes, site_rom_addr):
    hw1, hw2 = struct.unpack("<HH", halfwords_bytes)
    if (hw1 & 0xF800) != 0xF000 or (hw2 & 0xF800) != 0xF800:
        return None
    off = ((hw1 & 0x7FF) << 11) | (hw2 & 0x7FF)
    if off & 0x200000:
        off -= 0x400000
    return site_rom_addr + 4 + (off << 1)


def load_charmap():
    enc, dec = {}, {}
    pat = re.compile(r"^'(.)'\s*=\s*([0-9A-Fa-f]{2})\s*$")
    with open(CHARMAP, encoding="utf-8") as f:
        for line in f:
            m = pat.match(line.rstrip("\n"))
            if not m:
                continue
            ch, b = m.group(1), int(m.group(2), 16)
            if ch not in enc:
                enc[ch] = b
            # several chars share a byte -> prefer the ASCII one for decoding
            if b not in dec or (not dec[b].isascii() and ch.isascii()):
                dec[b] = ch
    return enc, dec


def code_for(display):
    n = unicodedata.normalize("NFKD", display)
    n = "".join(ch for ch in n if not unicodedata.combining(ch))
    return "".join(ch for ch in n if ch.isalnum())[:10]


def main():
    orig = ROM_IN.read_bytes()
    patched = ROM_OUT.read_bytes()
    _, dec = load_charmap()

    def text_at(rom, addr, maxlen=96):
        raw = rom[addr - 0x08000000: addr - 0x08000000 + maxlen]
        end = raw.find(0xFF)
        if end < 0:
            return None
        return "".join("\n" if b == 0xFE else dec.get(b, "?") for b in raw[:end])

    def u32(rom, off):
        return struct.unpack_from("<I", rom, off)[0]

    print("== 1. baseline ==")
    check("original ROM sha1 pinned", hashlib.sha1(orig).hexdigest() == ROM_SHA1)
    check("patched ROM same size as original", len(patched) == len(orig))

    print("== 2. BPS round-trip ==")
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "roundtrip.gba"
        r = subprocess.run([str(FLIPS), "--apply", str(BPS), str(ROM_IN), str(out)],
                           capture_output=True, text=True)
        applied = out.read_bytes() if out.exists() else b""
    check("flips applies patch cleanly", b"" != applied, r.stdout + r.stderr)
    check("round-trip byte-identical to built ROM", applied == patched)
    sys.path.insert(0, str(ROOT / "tools"))   # Pokemon Legacy (2026-11-28): the checks below pin every CM byte; Legacy's
    import legacy                              # are checked by tools/tests/check_legacy.py, so check the Legacy-off view
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import check_solo                          # Solo Mode (2026-12-05) is newer: its words / blobs are pinned by check_solo.py
    patched = legacy.legacy_off_view(bytes(check_solo.solo_off_view(patched, orig)))

    # independently locate the 112 callnative give sites in the ORIGINAL
    pat = struct.pack("<I", GIVE_NATIVE)
    native_sites = []
    i = orig.find(pat)
    while i != -1:
        if orig[i - 1] == 0x23:
            native_sites.append(i)
        i = orig.find(pat, i + 1)
    check("112 callnative give sites found in original", len(native_sites) == 112,
          f"found {len(native_sites)}")

    bitmaps = (ROOT / "tools" / "character_mode" / "rosters_expanded.bin").read_bytes()
    check("rosters_expanded.bin is 179 x 196", len(bitmaps) == NUM_CHARACTERS * STRIDE)
    wildmons = (ROOT / "tools" / "character_mode" / "wildmons.bin").read_bytes()
    check(f"wildmons.bin length is a multiple of {NUM_CHARACTERS}", len(wildmons) % NUM_CHARACTERS == 0)
    legendaries = (ROOT / "tools" / "character_mode" / "legendaries.bin").read_bytes()
    check(f"legendaries.bin length is a multiple of {NUM_CHARACTERS}",
          len(legendaries) % NUM_CHARACTERS == 0)
    wildmon_stride = len(wildmons) // NUM_CHARACTERS if len(wildmons) % NUM_CHARACTERS == 0 else 0

    print("== 3. diff confined to intended regions ==")

    _spr_blobs = (ROOT / "tools" / "character_mode" / "cm_sprite_blobs.bin").read_bytes() if (ROOT / "tools" / "character_mode" / "cm_sprite_blobs.bin").is_file() else b""
    _spr_offs = (ROOT / "tools" / "character_mode" / "cm_sprite_offsets.bin").read_bytes() if (ROOT / "tools" / "character_mode" / "cm_sprite_offsets.bin").is_file() else b""
    _spr_ptrs = bytearray()
    for _i in range(len(_spr_offs) // 8):
        _gof, _pof = struct.unpack_from("<II", _spr_offs, _i * 8)
        _spr_ptrs += (struct.pack("<II", 0, 0) if _gof == 0xFFFFFFFF else
                      # from 0x08000000 up: a picture the game draws itself, referenced where it is (2026-12-26)
                      struct.pack("<II", *(_v if _v >= 0x08000000 else CM_SPRITE_BLOBS_ADDR + _v for _v in (_gof, _pof))))

    # renderer blob length: scan forward from its base to the next 0xFF run
    _m = CM_MUGSHOT_ADDR - 0x08000000
    _mend = _m
    while not all(b == 0xFF for b in patched[_mend:_mend + 32]):
        _mend += 32
    _mugshot_len = _mend - _m

    # The shim's own length, measured the same way the renderer's is. It used to
    # be declared as the whole slot up to BITMAPS_ADDR; once the bitmaps moved
    # out of that window in 2026-09-02 that would have declared ~190KB of ROM
    # "intended" and swallowed any stray byte in it.
    _s = SHIM_ADDR - 0x08000000
    _send = _s
    while not all(b == 0xFF for b in patched[_send:_send + 32]):
        _send += 32

    _OW = owp.build(bytes(orig), json.loads(owp.CHAR_MANIFEST.read_text())["characters"])
    import back_checks   # battle back sprite (2026-12-25): tables, art, code, readers, hook
    _BACK = back_checks.windows(orig, json.loads(owp.CHAR_MANIFEST.read_text())["characters"], ROOT / "build")
    # move best-version (2026-11-23): the exact bytes of each applied move_changes.json row (literal geometry, not the
    # injector's) + the new effect-array block after the free-tutor text; tools/tests/check_move_best.py checks values
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import movepatch
    _mg = dict(stride=52, pri=(20, 0), effptr=36, neff=(20, 18))
    _sl = json.load(open(Path(__file__).resolve().parents[1] / "character_mode" / "move_changes.json"))
    _mb = [movepatch.touched_bytes("exp", 0x8CFAC8, _c["hack_move_id"], _c["field"], movepatch.slice_geom(_sl, _mg))
           for _c in movepatch.plan(_sl, "exp")[0]]   # medium tier: the slice carries flagbits / tgt
    intended = [
        (_s, _send),
        (BITMAPS_ADDR - 0x08000000, BITMAPS_ADDR - 0x08000000 + len(bitmaps)),
        (CODES_ADDR - 0x08000000, CODES_ADDR - 0x08000000 + NUM_CHARACTERS * CODE_LEN),
        (STARTERS_ADDR - 0x08000000, STARTERS_ADDR - 0x08000000 + NUM_CHARACTERS * 2),
        (HIDDEN_ADDR - 0x08000000,
         HIDDEN_ADDR - 0x08000000 + (NUM_CHARACTERS + 7) // 8),
        (SCRIPT_ADDR - 0x08000000, TRADE_SCRIPT_ADDR - 0x08000000),
        (TRADE_SCRIPT_ADDR - 0x08000000, TRADE_SCRIPT_ADDR - 0x08000000 + 0x400),
        (WILDMONS_ADDR - 0x08000000, WILDMONS_ADDR - 0x08000000 + len(wildmons)),
        (LEGENDARY_ADDR - 0x08000000, LEGENDARY_ADDR - 0x08000000 + len(legendaries)),
        (CM_SPRITE_BLOBS_ADDR - 0x08000000, CM_SPRITE_BLOBS_ADDR - 0x08000000 + len(_spr_blobs)),
        (CM_SPRITE_PTRS_ADDR - 0x08000000, CM_SPRITE_PTRS_ADDR - 0x08000000 + len(_spr_ptrs)),
        (CM_MUGSHOT_ADDR - 0x08000000, CM_MUGSHOT_ADDR - 0x08000000 + _mugshot_len),
        # the five trampolines: one 40-byte block over the dead function
        (TRAMPOLINE_BLOCK - 0x08000000, TRAMPOLINE_BLOCK - 0x08000000 + 40),
        *[(s, s + 4) for s in LINK_TRADE_BL_SITES],
        # 100% roster catch (section 19): the odds compare and its veneer
        (CATCH_ODDS_SITE, CATCH_ODDS_SITE + 4),
        (CATCH_VENEER_ADDR - 0x08000000, CATCH_VENEER_ADDR - 0x08000000 + 8),
        *[(s, s + 4) for s in PSS_GUARD_BL_SITES + (PSS_CANSHIFT_BL, PSS_CANSHIFT_TAIL)],
        # encounter marker: the per-character intro strings, its own trampoline
        # (a different 22-byte scavenge run from the two above), and the single
        # BL inside BufferStringBattle that it retargets.
        (0x09650000 - 0x08000000, 0x09650000 - 0x08000000 + (NUM_CHARACTERS + 1) * 64),  # + B9 record
        (0x0880B6, 0x0880B6 + 4),
        *[(s, s + 4) for s in BL_SITES],
        *[(s, s + 4) for s in BL_SITES_WILD],
        (SPECIALS_SLOT_222, SPECIALS_SLOT_222 + 4),
        (BRANCH0_PTR_OFF, BRANCH0_PTR_OFF + 4),
        *[(s, s + 4) for s in native_sites],
        *[(j, j + 5) for j in TRADE_JUNCTIONS],
        # egg-hatch sweep: the 11-byte replayed tail, and the 6-byte overlay on
        # the hatch script that jumps to it
        (EGG_TAIL_ADDR - 0x08000000, EGG_TAIL_ADDR - 0x08000000 + 11),
        (egg_hook.SPLICE_FILE_OFF,
         egg_hook.SPLICE_FILE_OFF + len(egg_hook.SPLICE_ORIG)),
        # PC-exit sweep: two 14-byte replayed tails and two 9-byte overlays.
        (PC_TAIL_ADDR - 0x08000000,
         PC_TAIL_ADDR - 0x08000000 + PC_TAIL_SPACING + pc_hook.TAIL_LEN),
        (pc_hook.SITES[0][1], pc_hook.SITES[0][1] + len(pc_hook.SITES[0][2])),
        (pc_hook.SITES[1][1], pc_hook.SITES[1][1] + len(pc_hook.SITES[1][2])),
        # roster display: roots (sized from the manifest and NUM_CHARACTERS,
        # not the .bin), the relocated table, its 3 literals, the code (its
        # .bin, which section 15 proves is what the ROM holds), the scripts,
        # and the four desk BG pointers.
        (ROSTER_ROOTS_ADDR - 0x08000000, ROSTER_ROOTS_ADDR - 0x08000000
         + NUM_CHARACTERS * _ROOTS["entry_size_bytes"] + _ROOTS["total_roots"] * 2),
        (DYN_EVENT_TABLE_ADDR - 0x08000000,
         DYN_EVENT_TABLE_ADDR - 0x08000000 + DYN_EVENT_SLOTS * DYN_EVENT_ENTRY_SIZE),
        *[(r, r + 4) for r in DYN_EVENT_TABLE_REFS],
        (ROSTER_MENU_ADDR - 0x08000000, ROSTER_MENU_ADDR - 0x08000000
         + len((ROOT / "build" / "roster_display.bin").read_bytes())),
        (ROSTER_SCRIPT_ADDR - 0x08000000,
         ROSTER_SCRIPT_ADDR - 0x08000000 + ROSTER_SCRIPT_WINDOW),
        (ROSTER_NAMES_ADDR - 0x08000000,
         ROSTER_NAMES_ADDR - 0x08000000 + NUM_CHARACTERS * ROSTER_NAME_STRIDE),
        *[(r, r + 4) for r in DESK_BG_PTR_OFFS],
        *_free_tutor_regions(orig),
        *[(_r.start, _r.stop) for _r in _mb], (0x09FF0100 - 0x08000000, 0x09FF0400 - 0x08000000),
        # behaviour cards (2026-11-25): the exact bytes of each tools/character_mode/behaviour_cards.json edit;
        # tools/tests/check_behaviour.py checks their values against the CM_NO_BEHAVIOUR control and decodes them
        *[(int(_e["addr"], 16) - 0x08000000, int(_e["addr"], 16) - 0x08000000 + len(_e["to"]) // 2)
          for _e in json.load(open(Path(__file__).resolve().parents[1] / "character_mode" / "behaviour_cards.json"))["edits"]],
        # overworld sprite (2026-10-22): the hook unit, the planner's data
        # (replayed against the base ROM; section 22 checks the CONTENT against
        # the source art), the palette-table literals and the entry trampoline.
        (owp.OW_CODE_ADDR - 0x08000000, owp.OW_CODE_ADDR - 0x08000000
         + len((ROOT / "build" / "ow_sprite.bin").read_bytes())),
        *[(o, o + len(b)) for o, b in _OW[0]],
        *[(o, o + 4) for o, _old, _new in _OW[1]],
        *[(o, o + n) for o, n in _BACK],
        (owp.R(owp.GET_INFO), owp.R(owp.GET_INFO) + 8),
        (0x189612, 0x189616),   # QoL A3 (2026-10-28): SetDefaultOptions' two shifts (section 23 pins the bytes)
        (0x7D5E8, 0x7D5EE), (0x7D9BA, 0x7D9BE),   # QoL A3 instant HP bar: toAdd 255 + branch; the fixed-point step (2026-11-14) (section 23)
        # EXP rate (section 24): veneer, getexp BL, data block (table + strings, script at +0x100), the two
        # sStartMenuItems literals, the builder tail and the input handler's compare block (rewritten in place)
        (EXPRATE_VENEER_ADDR - 0x08000000, EXPRATE_VENEER_ADDR - 0x08000000 + 8),
        (EXPRATE_BL_SITE - 0x08000000, EXPRATE_BL_SITE - 0x08000000 + 4),
        (EXPRATE_ADDR - 0x08000000, EXPRATE_ADDR - 0x08000000 + 0x200),   # table + strings + the Extras script (2026-11-11)
        *[(a - 0x08000000, a - 0x08000000 + 4) for a in START_ITEMS_LITS],
        (START_BUILD_TAIL - 0x08000000, START_BUILD_TAIL - 0x08000000 + 28),
        (START_INPUT_SITE - 0x08000000, START_INPUT_SITE - 0x08000000 + 56),
    ]
    _in = bytearray(len(orig))             # 1 = inside an intended region (a map: there are thousands of regions)
    for a, b in intended:
        _in[a:b] = b"\x01" * (b - a)
    assert len(_in) == len(orig)
    stray = []
    CHUNK = 4096
    for base in range(0, len(orig), CHUNK):
        if orig[base:base + CHUNK] == patched[base:base + CHUNK]:
            continue
        for k in range(base, min(base + CHUNK, len(orig))):
            if orig[k] != patched[k] and not _in[k]:
                stray.append(k)
                if len(stray) > 5:
                    break
        if len(stray) > 5:
            break
    check("no stray modified bytes outside the intended regions",
          not stray, f"first strays at {[hex(x) for x in stray]}")

    print("== 4. BL patches + trampoline ==")
    for site in BL_SITES:
        old = decode_bl(orig[site:site + 4], 0x08000000 + site)
        check(f"BL at {site:#x} originally -> GiveMonToPlayer", old == GIVEMON_ADDR,
              f"decoded {old and hex(old)}")
        tgt = decode_bl(patched[site:site + 4], 0x08000000 + site)
        check(f"BL at {site:#x} -> trampoline", tgt == TRAMPOLINE_ADDR,
              f"decoded {tgt and hex(tgt)}")
    toff = TRAMPOLINE_ADDR - 0x08000000
    hw1, hw2 = struct.unpack_from("<HH", patched, toff)
    gate = u32(patched, toff + 4)
    check("trampoline = ldr r3,[pc]; bx r3", (hw1, hw2) == (0x4B00, 0x4718))
    check("trampoline literal is Thumb ptr into shim",
          (gate & 1) == 1 and SHIM_ADDR <= (gate & ~1) < SCRIPT_ADDR, hex(gate))
    check("shim code present at gate target",
          patched[(gate & ~1) - 0x08000000] != 0xFF)
    # NOT "were 0xFF": that criterion is what put this trampoline in a trainer
    # back sprite's pixels. It overwrites the dead function (section 17).
    check("trampoline bytes were the dead IsRemovingLastPartyMon in original",
          bytes(orig[toff:toff + 8]) == bytes.fromhex("00b50a4b1b781b0600201b16012b03d1074b1b78002b01d002bc0847054b1878")[0:8])

    # exhaustive GiveMonToPlayer caller scan — the DexNav coverage proof.
    # DexNav (and every other in-battle acquisition) can only reach the
    # player's party through a BL to GiveMonToPlayer; if the patched ROM
    # contains no such BL outside the 2 gated sites + the deliberately
    # exempt daycare caller, no bypass path exists.
    DAYCARE_SITE = 0x19FC8E
    def bl_callers(rom, target):
        sites = []
        for _m in _BL_CANDIDATE.finditer(rom):     # same set as a 2-byte walk
            off = _m.start()
            if off & 1 or off > len(rom) - 4:
                continue
            if decode_bl(rom[off:off + 4], 0x08000000 + off) == target:
                sites.append(off)
        return sites
    orig_callers = bl_callers(orig, GIVEMON_ADDR)
    check("original ROM: exactly 3 GiveMonToPlayer BL callers",
          sorted(orig_callers) == sorted([*BL_SITES, DAYCARE_SITE]),
          f"found {[hex(x) for x in orig_callers]}")
    left = bl_callers(patched, GIVEMON_ADDR)
    check("patched ROM: only the exempt daycare caller still BLs GiveMonToPlayer "
          "(DexNav/battle funnel fully gated)", left == [DAYCARE_SITE],
          f"found {[hex(x) for x in left]}")

    print("== 5. bitmaps ==")
    boff = BITMAPS_ADDR - 0x08000000
    check("bitmaps in ROM == rosters_expanded.bin",
          patched[boff:boff + len(bitmaps)] == bitmaps)
    with open(ROOT / "tools" / "character_mode" / "characters_manifest.json") as f:
        manifest = json.load(f)
    chars = manifest["characters"]
    # NOT `len(chars) == NUM_CHARACTERS` -- NUM_CHARACTERS is DERIVED from this
    # very manifest at the top of this file, so that comparison is a tautology
    # that cannot fail. What is worth checking is that nothing in the build
    # chain has REINTRODUCED a hardcoded count: the injector and both C shims
    # must derive it (the injector from the manifest, the shims from the
    # injector's -DNUM_CHARACTERS). A stale literal is this workspace's most
    # repeated bug and never presents as a count error.
    check("injector derives NUM_CHARACTERS from the manifest",
          re.search(r"^NUM_CHARACTERS\s*=\s*\d+", _INJ_SRC, re.M) is None
          and "_derive_num_characters()" in _INJ_SRC)
    for _src in ("character_mode.c", "character_sprite.c", "roster_display.c"):
        _txt = (ROOT / "src" / _src).read_text()
        check(f"{_src} takes NUM_CHARACTERS from the injector",
              re.search(r"^#define\s+NUM_CHARACTERS\s+\d+", _txt, re.M) is None
              and "#ifndef NUM_CHARACTERS" in _txt)
    check(f"injector passes -DNUM_CHARACTERS to all four shims (incl. ow_sprite.c, which #errors without it)",
          _INJ_SRC.count('f"-DNUM_CHARACTERS={NUM_CHARACTERS}"') == 4
          and "!defined(NUM_CHARACTERS)" in (ROOT / "src" / "ow_sprite.c").read_text())

    # --- the playability threshold, read back out of the built ROM ---------
    with open(ROOT / "tools" / "character_mode" / "character_drops.json") as f:
        _drops = set(json.load(f)["unselectable"])
    _hoff = HIDDEN_ADDR - 0x08000000
    _hbits = patched[_hoff:_hoff + (NUM_CHARACTERS + 7) // 8]
    _rom_hidden = {chars[i]["character"] for i in range(NUM_CHARACTERS)
                   if _hbits[i >> 3] & (1 << (i & 7))}
    _man_hidden = {c["character"] for c in chars if c.get("hidden")}
    check(f"hidden bitmap in ROM matches the manifest ({len(_man_hidden)} hidden)",
          _rom_hidden == _man_hidden)
    check("hidden bitmap in ROM matches character_drops.json",
          {re.sub(r"\s*\(anime\)$", "", c) for c in _rom_hidden} == _drops)
    # Hiding must not disable enforcement: a save already on one of these
    # characters keeps loading, and its bitmap must still be there to enforce.
    check("hidden characters still carry a non-empty allow-bitmap where their "
          "roster is non-empty",
          all(any(patched[boff + i * STRIDE:boff + (i + 1) * STRIDE])
              for i, c in enumerate(chars)
              if c.get("hidden") and c["roster_species_ids"]))

    def bit(ci, sp):
        return (patched[boff + ci * STRIDE + (sp >> 3)] >> (sp & 7)) & 1

    bad_roster = 0
    degenerate = 0
    for ci, c in enumerate(chars):
        ids = c["roster_species_ids"]
        if not all(0 < sp < NUM_SPECIES and bit(ci, sp) for sp in ids):
            bad_roster += 1
            if bad_roster <= 3:
                miss = [sp for sp in ids if not (0 < sp < NUM_SPECIES and bit(ci, sp))]
                print(f"    roster bits missing [{ci}] {c['character']}: {miss}")
        pop = sum(bin(b).count("1")
                  for b in patched[boff + ci * STRIDE: boff + (ci + 1) * STRIDE])
        if pop < len(ids) or pop > NUM_SPECIES // 2:
            degenerate += 1
    check("every character's manifest roster ids set in own bitmap (in ROM)",
          bad_roster == 0, f"{bad_roster} bad")
    check("no degenerate bitmaps (empty / half-full)", degenerate == 0, str(degenerate))
    distinct = len({bytes(patched[boff + i * STRIDE: boff + (i + 1) * STRIDE])
                    for i in range(NUM_CHARACTERS)})
    check("bitmaps mostly distinct across characters", distinct > NUM_CHARACTERS * 3 // 4,
          f"only {distinct} distinct")

    print("== 6. codes + starters ==")
    coff = CODES_ADDR - 0x08000000
    soff = STARTERS_ADDR - 0x08000000
    bad_code = bad_starter = 0
    seen = set()
    for ci, c in enumerate(chars):
        raw = patched[coff + ci * CODE_LEN: coff + (ci + 1) * CODE_LEN]
        end = raw.find(0xFF)
        decoded = "".join(dec.get(b, "?") for b in (raw[:end] if end >= 0 else raw))
        want = code_for(c["character"])
        key = decoded.upper()
        ok = (decoded == want and 1 <= len(decoded) <= 10
              and key not in seen and key not in NATIVE_CODES)
        seen.add(key)
        if not ok:
            bad_code += 1
            if bad_code <= 3:
                print(f"    code mismatch [{ci}] {c['character']}: {decoded!r} != {want!r}")
        starter = struct.unpack_from("<H", patched, soff + ci * 2)[0]
        if c.get("has_signature") and c.get("signature_id"):
            sig = c["signature_id"]
        elif c["roster_species_ids"]:
            sig = c["roster_species_ids"][0]
        else:
            # Empty roster: the record exists only to hold its index stable and
            # the threshold hides it, so the injector writes SPECIES_NONE, which
            # is correctly OFF the bitmap. Checking `bit(ci, 0)` would demand
            # the opposite.
            if starter != 0 or not c.get("hidden"):
                bad_starter += 1
                print(f"    empty roster [{ci}] {c['character']}: starter "
                      f"{starter} (want 0), hidden={c.get('hidden')}")
            continue
        if starter != sig or not bit(ci, starter):
            bad_starter += 1
            if bad_starter <= 3:
                print(f"    starter mismatch [{ci}] {c['character']}: "
                      f"{starter} (want {sig}, on-bitmap={bit(ci, starter)})")
    check("all codes decode to recomputed names, unique, no native clash",
          bad_code == 0, f"{bad_code} bad")
    check("all starters == signature/roster[0] and on own bitmap",
          bad_starter == 0, f"{bad_starter} bad")

    print("== 7. specials slot (selection hook) ==")
    check("slot 0x222 originally -> native matcher",
          u32(orig, SPECIALS_SLOT_222) == ORIG_DISPATCH)
    disp = u32(patched, SPECIALS_SLOT_222)
    check("slot 0x222 -> Thumb ptr into shim (CM_CheatDispatchHook)",
          (disp & 1) == 1 and SHIM_ADDR <= (disp & ~1) < SCRIPT_ADDR, hex(disp))

    print("== 8. callnative give sites ==")
    vals = {u32(patched, s) for s in native_sites}
    hook_native = vals.pop() if len(vals) == 1 else None
    check("all 112 sites share one retargeted pointer", hook_native is not None,
          f"{len(vals) + 1} distinct values")
    if hook_native is not None:
        check("retargeted give ptr is Thumb ptr into shim",
              (hook_native & 1) == 1 and SHIM_ADDR <= (hook_native & ~1) < SCRIPT_ADDR,
              hex(hook_native))
        leftovers = []
        i = patched.find(pat)
        while i != -1:
            if patched[i - 1] == 0x23:
                leftovers.append(i)
            i = patched.find(pat, i + 1)
        check("no un-retargeted callnative give site remains", not leftovers,
              f"at {[hex(x) for x in leftovers]}")

    print("== 9. confirm script walk ==")
    check("branch-0 ptr originally -> invalid-code handler",
          u32(orig, BRANCH0_PTR_OFF) == ORIG_INVALID)
    check("branch-0 ptr retargeted to confirm script",
          u32(patched, BRANCH0_PTR_OFF) == SCRIPT_ADDR)

    p = SCRIPT_ADDR - 0x08000000

    def expect(desc, blob):
        nonlocal p
        got = patched[p:p + len(blob)]
        ok = got == blob
        if not ok:
            check(f"script: {desc}", False, f"@ +{p - (SCRIPT_ADDR - 0x08000000):#x}: "
                  f"{bytes(got).hex()} != {blob.hex()}")
        p += len(blob)
        return ok

    def take_u32():
        nonlocal p
        v = u32(patched, p)
        p += 4
        return v

    ok = True
    # entry: compare VAR_CM_STARTER,0; goto_if NE -> act; goto ORIG_INVALID
    ok &= expect("compare(VAR_CM_STARTER, 0)",
                 bytes([0x21]) + struct.pack("<HH", VAR_CM_STARTER, 0))
    ok &= expect("goto_if 5 (NE)", bytes([0x06, 5]))
    act_addr = take_u32()
    ok &= expect("goto", bytes([0x05]))
    ok &= take_u32() == ORIG_INVALID
    check("entry block decodes (incl. fallthrough -> orig invalid handler)",
          ok and act_addr == 0x08000000 + p)

    # activation handler: mode msgbox FIRST, marker consumed BEFORE the give,
    # then goto (never call) into the ROM's own received-mon tail — the tail
    # ends every path with releaseall/end and cannot return.
    ok = expect("compare(VAR_CM_STARTER, 0xFFFF)",
                bytes([0x21]) + struct.pack("<HH", VAR_CM_STARTER, 0xFFFF))
    ok &= expect("goto_if 1 (EQ)", bytes([0x06, 1]))
    off_addr = take_u32()
    ok &= expect("delay", bytes([0x28]) + struct.pack("<H", 2))
    # The mugshot bracket: show before the message, hide after callstd 4
    # returns (it blocks until A). Operands are checked below rather than here,
    # since nothing in this file should know the renderer's internal layout.
    ok &= expect("callnative show-mugshot", bytes([0x23]))
    show_mugshot = take_u32()
    ok &= expect("loadword", bytes([0x0F, 0x00]))
    txt_on_addr = take_u32()
    ok &= expect("callstd 4 (mode msgbox)", bytes([0x09, 4]))
    ok &= expect("callnative hide-mugshot", bytes([0x23]))
    hide_mugshot = take_u32()
    ok &= expect("copyvar(0x8000, VAR_CM_STARTER)",
                 bytes([0x19]) + struct.pack("<HH", 0x8000, VAR_CM_STARTER))
    ok &= expect("bufferspecies(0, var 0x8000)",
                 bytes([0x7D, 0x00]) + struct.pack("<H", 0x8000))
    ok &= expect("setvar(0x4001, 0x8000)",
                 bytes([0x16]) + struct.pack("<HH", 0x4001, 0x8000))
    ok &= expect("setvar(VAR_CM_STARTER, 0) before the give",
                 bytes([0x16]) + struct.pack("<HH", VAR_CM_STARTER, 0))
    ok &= expect("callnative give", bytes([0x23]))
    give_ptr = take_u32()
    ok &= give_ptr == hook_native
    ok &= expect("give args (species=var 0x8000, L5)",
                 bytes([0x00, 0x06]) + struct.pack("<HHI", 0x8000, 5, 0))
    # The activation sweep, and its ORDER is the whole point: it must come after
    # the give. Before it, the party holds only the vanilla starter, which is
    # off-roster, and the never-empty rule would keep it and box nothing. This
    # decodes positionally, so an edit that moved it before the give fails here.
    ok &= expect("callnative sweep-party (AFTER the give)", bytes([0x23]))
    sweep_ptr = take_u32()
    # Since 2026-10-22 that callnative is src/ow_sprite.c's CM_SweepThenRefresh,
    # which calls the sweep and then refreshes the player's sprite. The sweep is
    # the ONE shim routine its compiled code carries; everything below keeps
    # checking against that.
    _wo = (sweep_ptr & ~1) - 0x08000000
    _wcode = bytes(patched[_wo:_wo + 0x60])
    _wl = {struct.unpack_from("<I", _wcode, k)[0] for k in range(0, len(_wcode) - 3, 4)}
    _shim_l = sorted(v for v in _wl if (v & 1) and SHIM_ADDR <= (v & ~1) < SCRIPT_ADDR)
    ok &= ((sweep_ptr & 1) == 1
           and sweep_ptr == _elf_syms("ow_sprite.elf")["CM_SweepThenRefresh"] | 1
           and len(_shim_l) == 1)
    sweep_ptr = _shim_l[0] if len(_shim_l) == 1 else sweep_ptr
    ok &= sweep_ptr != hook_native
    ok &= expect("goto received-msg tail",
                 bytes([0x05]) + struct.pack("<I", RECEIVED_MSG_SUB))
    check("activation handler decodes (incl. give via shim ptr; the sweep via the overworld wrapper)", ok)

    # --- the egg-hatch sweep (../game_plans/rowe_parity.md §13.16/§13.18) ----
    # Checked here because the strongest assertion available is that the hatch
    # tail calls THE SAME native the activation handler just called: a tail
    # pointing anywhere else would satisfy every "looks like a callnative" test
    # while jumping into the middle of another routine on every hatch.
    #
    # Pinned in BOTH directions. Checking only the patched bytes would pass
    # just as happily if the base ROM had always held a goto here, which would
    # mean the injector was doing nothing.
    print("\n== egg-hatch sweep ==")
    _eo = egg_hook.SPLICE_FILE_OFF
    _n = len(egg_hook.SPLICE_ORIG)
    check("base ROM still holds the stock hatch tail at the splice site",
          bytes(orig[_eo:_eo + _n]) == egg_hook.SPLICE_ORIG,
          f"{bytes(orig[_eo:_eo + _n]).hex()} != {egg_hook.SPLICE_ORIG.hex()}")
    _spl = bytes(patched[_eo:_eo + _n])
    check("hatch script tail overlaid with `goto <egg tail>`",
          _spl[0] == 0x05
          and struct.unpack_from("<I", _spl, 1)[0] == EGG_TAIL_ADDR,
          _spl.hex())
    _to = EGG_TAIL_ADDR - 0x08000000
    _tail = bytes(patched[_to:_to + 11])
    check("egg tail replays hatch/waitstate/releaseall, then callnative, then end",
          _tail[0] == 0x25
          and struct.unpack_from("<H", _tail, 1)[0] == egg_hook.SPECIAL_HATCH
          and _tail[3] == 0x27                                  # waitstate
          and _tail[4] == egg_hook.OPCODE_RELEASEALL
          and _tail[5] == 0x23                                  # callnative
          and _tail[10] == 0x02,                                # end
          _tail.hex())
    # ORDERING IS LOAD-BEARING, exactly as in the activation handler above: the
    # sweep must run after the waitstate or it sees an egg, and the sweep's own
    # egg exemption then keeps the off-roster hatchling.
    check("the egg tail's native IS the activation sweep, and runs after the "
          "hatch's waitstate",
          struct.unpack_from("<I", _tail, 6)[0] == sweep_ptr
          and _tail.index(b"\x27") < 5,
          f"tail sweep={struct.unpack_from('<I', _tail, 6)[0]:#x}, "
          f"handler sweep={sweep_ptr:#x}")
    check("the field-control hatch caller still points at the hooked script",
          struct.unpack_from("<I", patched, egg_hook.CALLER_POOL_OFF)[0]
          == egg_hook.SCRIPT_ENTRY,
          f"{struct.unpack_from('<I', patched, egg_hook.CALLER_POOL_OFF)[0]:#x}")

    # --- the PC-exit sweep (game_plans/rowe_parity.md §13.24/§13.26c) ---
    # Same shape as the egg hook, pinned the same way, in BOTH directions, and
    # for BOTH PC access scripts -- checking only one would leave the other free
    # to be unhooked or to point at the wrong tail.
    for _i, (_pr, _pf, _porig, _ptxt) in enumerate(pc_hook.SITES):
        _pn = len(_porig)
        check(f"[PC{_i}] base ROM still holds the stock PC script tail",
              bytes(orig[_pf:_pf + _pn]) == _porig,
              f"{bytes(orig[_pf:_pf + _pn]).hex()} != {_porig.hex()}")
        _pspl = bytes(patched[_pf:_pf + _pn])
        _want_tail = PC_TAIL_ADDR + _i * PC_TAIL_SPACING
        check(f"[PC{_i}] PC script tail overlaid with `goto <PC tail>`",
              _pspl[0] == 0x05
              and struct.unpack_from("<I", _pspl, 1)[0] == _want_tail,
              _pspl.hex())
        _pto = _want_tail - 0x08000000
        _pt = bytes(patched[_pto:_pto + pc_hook.TAIL_LEN])
        # ORDERING IS LOAD-BEARING: the sweep must run AFTER the waitstate.
        # Before it the storage UI has not opened, so the sweep would see the
        # party the player walked IN with -- a silent no-op that still passes
        # any "the callnative is present" check.
        # ⭐ And the goto must rejoin THIS site's own caller: a tail that
        # rejoined the other one would look perfectly well-formed and would send
        # the player to the wrong menu.
        check(f"[PC{_i}] PC tail replays special/waitstate, then callnative, "
              f"then a goto back into its OWN caller",
              _pt[0] == 0x25
              and struct.unpack_from("<H", _pt, 1)[0] == pc_hook.SPECIAL_PC
              and _pt[3] == 0x27                                # waitstate
              and _pt[4] == 0x23                                # callnative
              and _pt[9] == 0x05                                # goto
              and struct.unpack_from("<I", _pt, 10)[0]
                  == struct.unpack_from("<I", _porig, 5)[0],
              _pt.hex())
        check(f"[PC{_i}] the PC tail's native IS the activation sweep, and runs "
              f"after the PC's waitstate",
              struct.unpack_from("<I", _pt, 5)[0] == sweep_ptr
              and _pt.index(b"\x27") < 4,
              f"tail sweep={struct.unpack_from('<I', _pt, 5)[0]:#x}, "
              f"handler sweep={sweep_ptr:#x}")
        check(f"[PC{_i}] the hooked script is still the PC access script",
              struct.unpack_from("<I", patched, _ptxt)[0] == pc_hook.PC_TEXT_PTR,
              f"{struct.unpack_from('<I', patched, _ptxt)[0]:#x}")

    # off handler
    ok = (0x08000000 + p) == off_addr
    ok &= expect("off: setvar(VAR_CM_STARTER, 0)",
                 bytes([0x16]) + struct.pack("<HH", VAR_CM_STARTER, 0))
    ok &= expect("off: delay", bytes([0x28]) + struct.pack("<H", 2))
    ok &= expect("off: loadword", bytes([0x0F, 0x00]))
    txt_off_addr = take_u32()
    ok &= expect("off: callstd 4; releaseall; end", bytes([0x09, 4, 0x6B, 0x02]))
    check("off handler decodes at goto_if target", ok)

    t_on = text_at(patched, txt_on_addr)
    t_off = text_at(patched, txt_off_addr)
    check("activation text decodes",
          t_on == "Character Mode is now active!\nOnly roster Pokémon are caught.",
          repr(t_on))
    check("off text decodes", t_off == "Character Mode is now off.", repr(t_off))

    print("== 10. trade gates ==")
    for k, j in enumerate(TRADE_JUNCTIONS):
        check(f"junction {k} original bytes intact",
              orig[j:j + 17] == TRADE_JUNCTION_BYTES)
    wrapper_addrs = []
    for k, j in enumerate(TRADE_JUNCTIONS):
        got = patched[j:j + 5]
        ok = got[0] == 0x05
        wa = u32(patched, j + 1) if ok else 0
        ok = ok and TRADE_SCRIPT_ADDR <= wa < TRADE_SCRIPT_ADDR + 0x400
        check(f"junction {k} overlaid with goto wrapper", ok, bytes(got).hex())
        check(f"junction {k} tail untouched",
              patched[j + 5:j + 17] == TRADE_JUNCTION_BYTES[5:])
        wrapper_addrs.append(wa)

    hook_trade = None
    for k, (j, wa) in enumerate(zip(TRADE_JUNCTIONS, wrapper_addrs)):
        w = wa - 0x08000000
        ok = patched[w:w + 10] == TRADE_JUNCTION_BYTES[:10]  # the 2 copyvars
        ok = ok and patched[w + 10] == 0x23
        tptr = u32(patched, w + 11)
        if hook_trade is None:
            hook_trade = tptr
        ok = ok and tptr == hook_trade and (tptr & 1) == 1 \
            and SHIM_ADDR <= (tptr & ~1) < SCRIPT_ADDR
        ok = ok and patched[w + 15] == 0x21 \
            and struct.unpack_from("<HH", patched, w + 16) == (0x800D, 0)
        ok = ok and patched[w + 20] == 0x06 and patched[w + 21] == 1
        refuse_addr = u32(patched, w + 22)
        ok = ok and refuse_addr == TRADE_SCRIPT_ADDR
        ok = ok and patched[w + 26:w + 33] == TRADE_JUNCTION_BYTES[10:]  # specials+waitstate
        ok = ok and patched[w + 33] == 0x05 \
            and u32(patched, w + 34) == 0x08000000 + j + 17
        check(f"wrapper {k} decodes (check, refuse-on-0, resume at junction+17)", ok)

    r = TRADE_SCRIPT_ADDR - 0x08000000
    ok = patched[r:r + 3] == bytes([0x28]) + struct.pack("<H", 2)
    ok = ok and patched[r + 3:r + 5] == bytes([0x0F, 0x00])
    refuse_txt_addr = u32(patched, r + 5)
    ok = ok and patched[r + 9:r + 13] == bytes([0x09, 4, 0x6C, 0x02])
    msg = text_at(patched, refuse_txt_addr) if ok else None
    check("refusal script decodes", ok)
    check("refusal text decodes",
          msg == "Character Mode:\nthis trade is not in your roster.", repr(msg))

    n_bad_species = 0
    for k in range(4):
        sp = struct.unpack_from("<H", orig, TRADE_TABLE_OFF + k * TRADE_STRIDE + 14)[0]
        if not (0 < sp < NUM_SPECIES):
            n_bad_species += 1
    check("sIngameTrades received-species fields sane (4 trades)", n_bad_species == 0)

    print("== 11. wild-encounter override ==")
    for site in BL_SITES_WILD:
        old = decode_bl(orig[site:site + 4], 0x08000000 + site)
        check(f"wild BL at {site:#x} originally -> CreateWildMon", old == CREATEWILDMON_ADDR,
              f"decoded {old and hex(old)}")
        tgt = decode_bl(patched[site:site + 4], 0x08000000 + site)
        check(f"wild BL at {site:#x} -> wild trampoline", tgt == WILD_TRAMPOLINE_ADDR,
              f"decoded {tgt and hex(tgt)}")
    wtoff = WILD_TRAMPOLINE_ADDR - 0x08000000
    whw1, whw2 = struct.unpack_from("<HH", patched, wtoff)
    hook_wild = u32(patched, wtoff + 4)
    check("wild trampoline = ldr r3,[pc]; bx r3", (whw1, whw2) == (0x4B00, 0x4718))
    check("wild trampoline literal is Thumb ptr into shim",
          (hook_wild & 1) == 1 and SHIM_ADDR <= (hook_wild & ~1) < SCRIPT_ADDR, hex(hook_wild))
    check("shim code present at wild gate target",
          patched[(hook_wild & ~1) - 0x08000000] != 0xFF)
    check("wild trampoline bytes were the dead IsRemovingLastPartyMon in original",
          bytes(orig[wtoff:wtoff + 8]) == bytes.fromhex("00b50a4b1b781b0600201b16012b03d1074b1b78002b01d002bc0847054b1878")[8:16])

    # exhaustive CreateWildMon caller scan: every random-roll wild table
    # (land/cave, surf, rock smash, fishing) funnels species+level through
    # this one function; static/scripted gifts never call it, so gating it
    # exclusively cannot touch them, and exhaustion proves no 10th site was
    # missed.
    orig_wild_callers = bl_callers(orig, CREATEWILDMON_ADDR)
    check("original ROM: exactly 9 CreateWildMon BL callers",
          sorted(orig_wild_callers) == sorted(BL_SITES_WILD),
          f"found {[hex(x) for x in orig_wild_callers]}")
    left_wild = bl_callers(patched, CREATEWILDMON_ADDR)
    check("patched ROM: no un-retargeted CreateWildMon BL caller remains",
          not left_wild, f"found {[hex(x) for x in left_wild]}")

    check("wildmons.bin in ROM == pipeline output",
          patched[WILDMONS_ADDR - 0x08000000: WILDMONS_ADDR - 0x08000000 + len(wildmons)]
          == wildmons)

    # ---- the 1% legendary pool (game_plans/legendary_encounters.md) ---------
    print("== the 1% legendary wild pool ==")

    check("legendaries.bin in ROM == pipeline output",
          patched[LEGENDARY_ADDR - 0x08000000: LEGENDARY_ADDR - 0x08000000 + len(legendaries)]
          == legendaries)

    leg_stride = len(legendaries) // NUM_CHARACTERS

    # THE CHECK SEAGLASS DOES NOT HAVE. Its WILDPOOL_STRIDE is 104 in the shim
    # and 176 in the data, so every character but the first reads a misaligned
    # slice of someone else's pool -- and it shipped precisely because its
    # verifier validates the .bin and never the COMPILED constant. The shim
    # materialises LEGENDARY_ADDR in a literal pool, so its presence proves the
    # shim in the ROM was built against the address the data was spliced to.
    _shim = (ROOT / "build" / "character_mode.bin").read_bytes()
    check("the compiled shim carries the LEGENDARY_ADDR literal "
          "(shim and data agree on placement)",
          struct.pack("<I", LEGENDARY_ADDR) in _shim,
          f"{LEGENDARY_ADDR:#x} not found in the {len(_shim)} B shim")

    # Every entry has to decode, or the shim walks garbage.
    _bad, _fams, _species = [], 0, set()
    for c in range(NUM_CHARACTERS):
        base = c * leg_stride
        for off in range(0, leg_stride, 4):
            raw = int.from_bytes(legendaries[base + off: base + off + 2], "little")
            lo, hi = legendaries[base + off + 2], legendaries[base + off + 3]
            if raw == 0:
                # the rest of this character's region must be zero padding
                if any(legendaries[base + off: base + leg_stride]):
                    _bad.append(f"char {c}: data after terminator")
                break
            sp = raw & 0x7FFF
            if raw & 0x8000:
                _fams += 1
            if not (0 < sp < NUM_SPECIES):
                _bad.append(f"char {c}: species {sp} out of range")
            if not (1 <= lo <= hi <= 100):
                _bad.append(f"char {c}: bad level window {lo}-{hi}")
            _species.add(sp)
    check("every legendary entry decodes (species in range, lo<=hi, padded)",
          not _bad, "; ".join(_bad[:5]))
    check("the legendary pool is not empty", _fams > 0)

    # The pool must describe exactly the manifest's legendary slice -- the same
    # cross-check emit_legendaries.py makes, re-made here against the ROM.
    _man = __import__("json").loads(
        (ROOT / "tools" / "character_mode" / "characters_manifest.json").read_text())
    _mismatch = []
    for c, rec in enumerate(_man["characters"]):
        has_blob = any(legendaries[c * leg_stride: c * leg_stride + 2])
        has_man = bool(rec.get("roster_species_ids", [])[rec.get("starter_count", 0):])
        if has_blob != has_man:
            _mismatch.append(rec.get("character", str(c)))
    check("blob agrees with the manifest on who has a legendary",
          not _mismatch, f"disagree: {_mismatch[:5]}")

    # Every species in the pool must be one emit_characters calls legendary --
    # otherwise the 1% roll is quietly handing out ordinary Pokemon.
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location(
        "_ec", ROOT / "tools" / "character_mode" / "emit_characters.py")
    _ec = _ilu.module_from_spec(_spec)
    try:
        _spec.loader.exec_module(_ec)
    except SystemExit:
        pass
    _rom_tbl = __import__("json").loads(
        (ROOT / "tools" / "character_mode" / "rom_species_table.json").read_text())["species"]
    _legend_names = {n.replace("SPECIES_", "").replace("_", "").lower()
                     for n in getattr(_ec, "LEGENDARY_BASES", set())}
    check("emit_characters.LEGENDARY_BASES extracted (not silently empty)",
          len(_legend_names) > 90, f"got {len(_legend_names)}")
    _not_legend = [sp for sp in sorted(_species)
                   if _rom_tbl.get(str(sp), "?").replace(" ", "").replace("-", "").replace(".", "").lower()
                   not in _legend_names]
    check("every species in the legendary pool is actually a legendary",
          not _not_legend,
          f"non-legendary: {[(sp, _rom_tbl.get(str(sp))) for sp in _not_legend[:5]]}")

    sys.path.insert(0, str(ROOT / "tools" / "character_mode"))
    import emit_characters  # noqa: E402
    LEGENDARY_BASES = emit_characters.LEGENDARY_BASES
    sp_table = json.loads((ROOT / "tools" / "character_mode" / "rom_species_table.json").read_text())["species"]
    from map_species import load_donor, MACRO_FORM_CONST_OVERRIDES  # noqa: E402
    name_to_const, _ = load_donor()
    for nm, c in MACRO_FORM_CONST_OVERRIDES.items():
        name_to_const.setdefault(nm, c)
    const_by_norm = {}
    for nm, c in name_to_const.items():
        n = unicodedata.normalize("NFD", nm)
        n = "".join(ch for ch in n if unicodedata.category(ch) != "Mn")
        n = re.sub(r"[^a-z0-9]", "", n.lower())
        const_by_norm.setdefault(n, c)

    def const_for_species_id(sid):
        nm = sp_table.get(str(sid))
        if not nm:
            return None
        n = unicodedata.normalize("NFD", nm)
        n = "".join(ch for ch in n if unicodedata.category(ch) != "Mn")
        n = re.sub(r"[^a-z0-9]", "", n.lower())
        return const_by_norm.get(n)

    legendary_leaks = []
    window_bad = 0
    zero_entry_chars = 0
    # A zero stride means wildmons.bin is malformed. Guarding the scan on it
    # made the two guarantees below ("no legendary anywhere", "windows gapless")
    # report success having examined ZERO bytes. Fail loudly instead, then skip.
    check("wildmon stride is usable (a 0 stride would silently void the two "
          "wild-encounter guarantees below)", wildmon_stride > 0, str(wildmon_stride))
    if wildmon_stride:
        woff = WILDMONS_ADDR - 0x08000000
        for ci in range(NUM_CHARACTERS):
            base = woff + ci * wildmon_stride
            i = 0
            n_entries = 0
            fam_lo = fam_hi = None
            while i + 4 <= wildmon_stride:
                raw, lo, hi = struct.unpack_from("<HBB", patched, base + i)
                if raw == 0:
                    break
                n_entries += 1
                sid = raw & 0x7FFF
                is_start = bool(raw & 0x8000)
                const = const_for_species_id(sid)
                if const and const in LEGENDARY_BASES:
                    legendary_leaks.append((ci, sid))
                if not (1 <= lo <= hi <= 100):
                    window_bad += 1
                elif is_start:
                    fam_lo, fam_hi = lo, hi
                else:
                    if fam_hi is not None and lo != fam_hi + 1:
                        window_bad += 1
                    fam_lo, fam_hi = lo, hi
                i += 4
            if n_entries == 0:
                zero_entry_chars += 1
    check("no legendary/mythical species anywhere in wildmons.bin",
          not legendary_leaks, f"{len(legendary_leaks)} leaks, e.g. {legendary_leaks[:5]}")
    check("every family's stage windows are gapless/monotonic within [1,100]",
          window_bad == 0, f"{window_bad} bad windows")
    if zero_entry_chars:
        print(f"    NOTE: {zero_entry_chars} characters have 0 wild-override entries "
              f"(override no-ops for them) — expected for all-legendary/unresolved rosters")

    distinct_hooks = {gate & ~1, (disp & ~1),
                      (hook_native or 0) & ~1, (hook_trade or 0) & ~1, hook_wild & ~1}
    check("5 shim entry points are distinct", len(distinct_hooks) == 5,
          str([hex(x) for x in distinct_hooks]))

    print("\n== CM flag id survives the engine's sweeps ==")
    # ClearTempFieldEventData() wipes flags 0x000-0x01F on every map load;
    # ClearDailyFlags() wipes 0x920-0x95F on every RTC day rollover. A flag in
    # either range silently deactivates Character Mode mid-save -- that was the
    # 0x945 bug (fixed 2026-07-24; Seaglass had it too). Re-derived from the
    # ROM here rather than trusted as a constant.
    src = (ROOT / "src" / "character_mode.c").read_text()
    m = re.search(r"#define\s+FLAG_CHARACTER_MODE\s+(0x[0-9A-Fa-f]+)", src)
    check("FLAG_CHARACTER_MODE parsed from src/character_mode.c", m is not None)
    flag = int(m.group(1), 16) if m else -1
    check(f"flag {flag:#x} outside the temp-flag sweep (0x0-0x1f)",
          not (TEMP_FLAGS_START <= flag <= TEMP_FLAGS_END))
    check(f"flag {flag:#x} outside the daily-flag sweep (0x920-0x95f)",
          not (DAILY_FLAGS_START <= flag <= DAILY_FLAGS_END))
    # ClearDailyFlags: `ldr r0,[gSaveBlock1Ptr]; ldr r3,=off; mov ip,r3;
    # push {lr}; movs r2,#8; movs r1,#0; add r0,ip; bl memset`.
    sig = bytes.fromhex("9c4600b5082200216044")
    i = orig.find(sig)
    check("ClearDailyFlags located in the original ROM", i != -1)
    if i != -1:
        swept = struct.unpack_from("<I", orig, i + 22)[0]
        check(f"ClearDailyFlags wipes SB1+{swept:#x} == flags[{DAILY_FLAGS_START:#x}] (8 B); "
              f"our flag byte is SB1+{SB1_FLAGS_OFF + flag // 8:#x}",
              swept == SB1_FLAGS_OFF + DAILY_FLAGS_START // 8)
    refs = sum(orig.count(bytes([op]) + struct.pack("<H", flag))
               for op in (SCR_SETFLAG, SCR_CLEARFLAG, SCR_CHECKFLAG))
    check(f"no script setflag/clearflag/checkflag references flag {flag:#x}", refs == 0, str(refs))

    print("\n== mugshot renderer (Phase 3 render surface) ==")
    mb = ROOT / "build" / "character_sprite.bin"
    if mb.is_file():
        blob = mb.read_bytes()
        check("renderer blob in ROM == build/character_sprite.bin",
              patched[_m:_m + len(blob)] == blob, f"{len(blob)} bytes")
    check("renderer starts with push {..,lr}", patched[_m + 1] == 0xB5)

    # The two callnative operands the confirm script names are re-derived here
    # from the ROM alone -- no build artifact says what they should be.
    check("mugshot callnative operands are Thumb pointers into the renderer",
          all(a & 1 and CM_MUGSHOT_ADDR <= (a & ~1) < CM_MUGSHOT_ADDR + _mugshot_len
              for a in (show_mugshot, hide_mugshot)),
          f"show={show_mugshot:#x} hide={hide_mugshot:#x} "
          f"blob=[{CM_MUGSHOT_ADDR:#x},{CM_MUGSHOT_ADDR + _mugshot_len:#x})")
    check("show and hide are distinct entry points", show_mugshot != hide_mugshot,
          f"both {show_mugshot:#x}")

    # Re-locate the SpriteTemplate in the ROM and check every pointer it hands
    # the engine. A template that assembles cleanly but names a wrong address
    # draws garbage rather than crashing, so it is worth pinning here.
    GDUMMY_ANIM, GDUMMY_AFFINE = 0x08E68F18, 0x08E68F1C
    SPRITE_CB_DUMMY = 0x08004141
    tmpl = None
    for o in range(_m, _mend - 24, 4):
        w = struct.unpack_from("<5I", patched, o + 4)
        if w[1] == GDUMMY_ANIM and w[3] == GDUMMY_AFFINE and w[4] == SPRITE_CB_DUMMY:
            tmpl = o
            break
    check("SpriteTemplate located in the renderer blob", tmpl is not None)
    if tmpl is not None:
        tile_tag, pal_tag = struct.unpack_from("<HH", patched, tmpl)
        oam_ptr, _a, images, _b, _c = struct.unpack_from("<5I", patched, tmpl + 4)
        check("template tile/palette tags are distinct and non-TAG_NONE",
              tile_tag != pal_tag and 0xFFFF not in (tile_tag, pal_tag),
              f"{tile_tag:#x}/{pal_tag:#x}")
        check("template images == NULL (required when tileTag != TAG_NONE)",
              images == 0, hex(images))
        check("template oam pointer lands inside the renderer blob",
              CM_MUGSHOT_ADDR <= oam_ptr < CM_MUGSHOT_ADDR + _mugshot_len, hex(oam_ptr))
        if CM_MUGSHOT_ADDR <= oam_ptr < CM_MUGSHOT_ADDR + _mugshot_len:
            attr0, attr1, attr2, _d = struct.unpack_from("<4H", patched,
                                                         oam_ptr - 0x08000000)
            # 64x64 = square shape (attr0 bits 14-15 == 0) + size 3 (attr1 bits
            # 14-15 == 3), 4bpp, priority 0.
            check("OAM describes a 64x64 4bpp square sprite at priority 0",
                  (attr0 >> 14) == 0 and ((attr0 >> 13) & 1) == 0
                  and (attr1 >> 14) == 3 and ((attr2 >> 10) & 3) == 0,
                  f"attr0={attr0:#06x} attr1={attr1:#06x} attr2={attr2:#06x}")

    # == Battle Pyramid guard ==
    # CM_CreateWildMonGated refuses to roll inside the Battle Pyramid, because
    # the pyramid's wild table stores INDICES (ids 1..4) in the species field
    # and GenerateBattlePyramidWildMon does `wildMons[species - 1]` on a
    # 12-byte stride. The guard calls the ROM's own predicate at 0x0808C264 by
    # hardcoded address, so pin the bytes there: if that address ever means
    # something else, the shim would be asking a different question and the
    # override would silently come back inside the pyramid.
    #
    # The body is, exactly:
    #   ldr r3,[pc,#24] / ldrh r3,[r3,#18] / mov r0,r3
    #   subs r3,#123 / subs r0,#106 / subs r0,#255 / subs r3,#255
    #   negs r2,r0 / adcs r0,r2 / negs r2,r3 / adcs r3,r2 / orrs r0,r3 / bx lr
    # i.e. r0 = (mapLayoutId == 361) | (mapLayoutId == 378).
    print("== 13. Battle Pyramid guard ==")
    INBP = 0x0808C264
    # Read out of this ROM 2026-08-20; do NOT hand-transcribe it from a
    # disassembly listing -- the first attempt at exactly that was wrong in two
    # bytes (offsets 6 and 18) and would have pinned a signature that never
    # matches, i.e. a check that always fails for the wrong reason.
    _sig = bytes.fromhex("064b5b8a18007b3b6a38ff38ff3b424250415a42534118437047")
    _got = patched[INBP - 0x08000000: INBP - 0x08000000 + len(_sig)]
    check("InBattlePyramid signature intact at 0x0808C264", _got == _sig,
          _got.hex())
    _lit = struct.unpack_from("<I", patched, 0x0808C280 - 0x08000000)[0]
    check("its gMapHeader literal is 0x0200B06C", _lit == 0x0200B06C, hex(_lit))
    _src = (ROOT / "src" / "character_mode.c").read_text()
    check("the wild override still calls InBattlePyramid",
          "!InBattlePyramid()" in _src)
    check("the guard is in the same condition as gateActive() (no RNG burned "
          "inside the pyramid)",
          "gateActive() && !InBattlePyramid()" in _src)
    # ⭐⭐ 2026-09-28 -- THE TWO CHECKS ABOVE ARE SUBSTRING TESTS STANDING IN FOR
    # AN EXPRESSION (Platinum's lesson #2). They cannot tell a live guard from
    # one that is commented out: the text is still there. This reads what the
    # COMPILER baked in. The shim is ~22 MB from the predicate, far outside
    # Thumb BL range, so it must reach it through a literal, and that literal
    # occurs nowhere in the original ROM (measured: 0 there, 1 in the built
    # shim), so its presence in the shim blob is an exact discriminator.
    # Ported from Seaglass's [17].
    _bp_lit = struct.pack("<I", INBP | 1)
    _bp_n = bytes(patched[_s:_send]).count(_bp_lit)
    check(f"the COMPILED shim carries InBattlePyramid's address as a literal "
          f"({_bp_n} in the blob) -- a source-text check passes on a guard that "
          f"is commented out; this one does not", _bp_n == 1)

    # == 14. Encounter marker ==
    print("== 14. encounter marker ==")
    _MK_ADDR, _MK_STRIDE = 0x09650000, 64
    _MK_BL, _MK_EXPAND, _MK_TRAMP = 0x0880B6, 0x08088928, MARKER_TRAMPOLINE_ADDR
    _MK_STRS = (0x08575304, 0x08575318)
    _mk = (HERE.parent / "character_mode" / "marker_strings.bin").read_bytes()
    check("marker_strings.bin is (NUM_CHARACTERS + 1 off-roster record) x 64",
          len(_mk) == (NUM_CHARACTERS + 1) * _MK_STRIDE, str(len(_mk)))
    check("marker strings in ROM == marker_strings.bin",
          bytes(patched[_MK_ADDR - 0x08000000:
                        _MK_ADDR - 0x08000000 + len(_mk)]) == _mk)
    # The shim compares src against both addresses; if either string moved the
    # marker would silently never fire for that branch of the switch.
    _want = bytes.fromhex("d1dde0d800fd0600d5e4e4d9d5e6d9d8abfbff")
    for _a in _MK_STRS:
        check(f"wild-intro string intact at {_a:#x}",
              bytes(patched[_a - 0x08000000:
                            _a - 0x08000000 + len(_want)]) == _want)
    check("the intro BL now points at the marker trampoline",
          decode_bl(bytes(patched[_MK_BL:_MK_BL + 4]),
                    0x08000000 + _MK_BL) == _MK_TRAMP)
    check("and originally pointed at BattleStringExpandPlaceholders",
          decode_bl(bytes(orig[_MK_BL:_MK_BL + 4]),
                    0x08000000 + _MK_BL) == _MK_EXPAND)
    check("marker trampoline is ldr r3,[pc]; bx r3",
          bytes(patched[_MK_TRAMP - 0x08000000:_MK_TRAMP - 0x08000000 + 4])
          == struct.pack("<HH", 0x4B00, 0x4718))
    _mh = struct.unpack_from("<I", patched, _MK_TRAMP - 0x08000000 + 4)[0]
    check("its literal is a Thumb pointer into the shim", _mh & 1, hex(_mh))
    # Its own 8-byte slot in the trampoline block, not the catch/wild ones.
    check("marker trampoline is clear of the catch/wild trampoline slots",
          not (TRAMPOLINE_ADDR <= _MK_TRAMP < TRAMPOLINE_ADDR + 16))
    _bad = [i for i in range(NUM_CHARACTERS + 1)
            if 0xFF not in _mk[i * _MK_STRIDE:(i + 1) * _MK_STRIDE]]
    check("every marker slot is 0xFF-terminated", not _bad, str(len(_bad)))
    # QoL B9 (2026-11-08): the shared off-roster record, and the shim's use of it.
    _off_want = bytes.fromhex("d1dde0d800fd0600d5e4e4d9d5e6d9d8abfe"
                              "c3e800dde700e2e3e800e3e200ede3e9e600e6e3e7e8d9e6adfbff")
    check("the off-roster record reads 'Wild X appeared! / It is not on your roster.'",
          _mk[NUM_CHARACTERS * _MK_STRIDE:NUM_CHARACTERS * _MK_STRIDE + len(_off_want)] == _off_want)
    check("the shim loads the off-roster record's address (MARKER_ADDR + N*64)",
          struct.pack("<I", _MK_ADDR + NUM_CHARACTERS * _MK_STRIDE)
          in bytes(patched[SHIM_ADDR - 0x08000000:SHIM_ADDR - 0x08000000 + 0x2000]))


    print("== 15. roster display (roots, relocated callback table, desk entry, code) ==")
    # Ported 2026-09-27 from Seaglass's [19]/[20]/[21]. EVERY check reads the
    # BUILT ROM; expected values come from the manifest, the base ROM, or the
    # linked ELF -- never from the .bin the ROM was built from.
    _rr_file = (ROOT / "tools" / "character_mode" / "roster_roots.bin").read_bytes()
    _rr_off = ROSTER_ROOTS_ADDR - 0x08000000
    check("roster roots in-ROM == roster_roots.bin",
          patched[_rr_off:_rr_off + len(_rr_file)] == _rr_file, f"{len(_rr_file)} B")
    _rr_blob = patched[_rr_off:_rr_off + len(_rr_file)]
    _rr_esz = _ROOTS["entry_size_bytes"]
    _rr_rootoff = NUM_CHARACTERS * _rr_esz
    check("roots[] offset re-derived from NUM_CHARACTERS == manifest",
          _rr_rootoff == _ROOTS["roots_offset_bytes"])
    check("roster_roots.bin size == entry table + one u16 per root",
          len(_rr_file) == _rr_rootoff + _ROOTS["total_roots"] * 2)
    _rr_nb = int(_ROOTS["species_table_base"], 16)
    _rr_st = _ROOTS["species_table_stride"]
    _rr_bad_e, _rr_bad_n, _rr_cur = [], [], 0
    for _ci, _c in enumerate(chars):
        _want = list(dict.fromkeys(_c["roster_species_ids"]))
        _f, _n = struct.unpack_from("<HH", _rr_blob, _ci * _rr_esz)
        if (_f, _n) != (_rr_cur, len(_want)):
            _rr_bad_e.append((_c["character"], _f, _n))
        _lo = _rr_rootoff + _f * 2
        _got = (list(struct.unpack_from(f"<{_n}H", _rr_blob, _lo))
                if _n and _lo + _n * 2 <= len(_rr_blob) else ([] if not _n else None))
        if _got != _want:
            _rr_bad_e.append((_c["character"], "roots differ"))
        for _sp in (_got or []):
            _nm = patched[_rr_nb + _sp * _rr_st:_rr_nb + _sp * _rr_st + 12]
            if not _nm or _nm[0] in (0xFF, 0x00):
                _rr_bad_n.append((_c["character"], _sp))
        _rr_cur += len(_want)
    check("every character's (first,count) and root slice re-derive from the manifest",
          not _rr_bad_e, str(_rr_bad_e[:3]))
    _rr_t, _rr_gap = 0, []
    for _ci in range(NUM_CHARACTERS):
        _f, _n = struct.unpack_from("<HH", _rr_blob, _ci * _rr_esz)
        if _f != _rr_t:
            _rr_gap.append(_ci)
        _rr_t += _n
    check("entries tile roots[] exactly, no gap and no overlap",
          not _rr_gap and _rr_t == _ROOTS["total_roots"], f"{_rr_t} {_rr_gap[:3]}")
    check("every root resolves to a non-empty name in the BUILT ROM's species table",
          not _rr_bad_n, str(_rr_bad_n[:5]))
    _late = NUM_CHARACTERS - 1
    _lf, _lc = struct.unpack_from("<HH", _rr_blob, _late * _rr_esz)
    _lw = list(dict.fromkeys(chars[_late]["roster_species_ids"]))
    check(f"late probe: character #{_late + 1} reads back its own roots",
          _lc == len(_lw) and (not _lc or list(struct.unpack_from(
              f"<{_lc}H", _rr_blob, _rr_rootoff + _lf * 2)) == _lw))
    _empty = [c["character"] for ci, c in enumerate(chars)
              if struct.unpack_from("<HH", _rr_blob, ci * _rr_esz)[1] == 0]
    check("characters with zero roots in-ROM == the emitter's list",
          _empty == _ROOTS["empty_roster"], f"{_empty}")
    check("every zero-root character is hidden, so the screen never opens empty",
          all(chars[ci]["hidden"] for ci in range(NUM_CHARACTERS)
              if struct.unpack_from("<HH", _rr_blob, ci * _rr_esz)[1] == 0))

    # -- relocated callback table --
    _dy_new = DYN_EVENT_TABLE_ADDR - 0x08000000
    _dy_old = DYN_EVENT_TABLE_ORIG - 0x08000000
    _dy_n = DYN_EVENT_ORIG_ENTRIES * DYN_EVENT_ENTRY_SIZE
    check("callback table entries [0..1] == the base ROM's table",
          patched[_dy_new:_dy_new + _dy_n] == orig[_dy_old:_dy_old + _dy_n])
    _dy_rs = _elf_syms("roster_display.elf")
    _dy_want = b"".join(struct.pack("<I", _dy_rs[n] | 1) for n in (
        "CM_RosterMenu_OnInit", "CM_RosterMenu_OnSelectionChanged", "CM_RosterMenu_OnDestroy"))
    check("slot [2] == the roster set's OnInit/OnSelectionChanged/OnDestroy from the ELF",
          patched[_dy_new + ROSTER_CB_SET * 12:_dy_new + (ROSTER_CB_SET + 1) * 12] == _dy_want)
    for _r in DYN_EVENT_TABLE_REFS:
        _v = struct.unpack_from("<I", patched, _r)[0]
        check(f"table literal {_r + 0x08000000:#x} -> the relocated table",
              _v == DYN_EVENT_TABLE_ADDR, hex(_v))
    _old_refs = find_all(patched, struct.pack("<I", DYN_EVENT_TABLE_ORIG))
    _new_refs = find_all(patched, struct.pack("<I", DYN_EVENT_TABLE_ADDR))
    check("no reference to the old table remains; the new one has exactly the 3 literals",
          not _old_refs and sorted(_new_refs) == sorted(DYN_EVENT_TABLE_REFS),
          f"old {[hex(a) for a in _old_refs]} new {[hex(a) for a in _new_refs]}")
    _badld = []
    for _ia, _lit in DYN_EVENT_TABLE_LOADS:
        _h = struct.unpack_from("<H", patched, _ia - 0x08000000)[0]
        if _h >> 11 != 0b01001 or ((_ia + 4) & ~3) + (_h & 0xFF) * 4 != _lit:
            _badld.append(hex(_ia))
    check("all 4 table loads are pc-relative ldr's of the repointed literals", not _badld, str(_badld))
    _nocmp = [hex(_ia) for _ia, _ in DYN_EVENT_TABLE_LOADS
              if not any(struct.unpack_from("<H", patched, _ia - 0x08000000 - k)[0] == 0x29FF
                         for k in range(2, 18, 2))]
    check("every table load is gated by `cmp r1, #255` (NONE = 0xFF), so slot [2] is a real set",
          not _nocmp, str(_nocmp))

    # -- desk entry + code --
    _rd_bin = (ROOT / "build" / "roster_display.bin").read_bytes()
    _rd_off = ROSTER_MENU_ADDR - 0x08000000
    _rd_code = patched[_rd_off:_rd_off + len(_rd_bin)]
    check("roster code in-ROM == roster_display.bin", _rd_code == _rd_bin)
    _lits = {struct.unpack_from("<I", _rd_code, i)[0] for i in range(0, len(_rd_code) - 3, 4)}
    _hws = {struct.unpack_from("<H", _rd_code, i)[0] for i in range(0, len(_rd_code) - 1, 2)}
    check("compiled roster code carries ROSTER_ROOTS_ADDR, roots[] start, and cmp #NUM_CHARACTERS-1",
          ROSTER_ROOTS_ADDR in _lits
          and ROSTER_ROOTS_ADDR + _ROOTS["roots_offset_bytes"] in _lits
          and any((h & 0xF8FF) == (0x2800 | (NUM_CHARACTERS - 1)) for h in _hws))
    _desk_pat = struct.pack("<I", DESK_ORIG_SCRIPT)
    _desk_left = [i for i in find_all(patched, _desk_pat)
                  if not (ROSTER_SCRIPT_ADDR - 0x08000000 <= i
                           < ROSTER_SCRIPT_ADDR - 0x08000000 + ROSTER_SCRIPT_WINDOW)]
    check("all 4 desk BG events -> the pre-entry, and no other reference to the stock desk script",
          all(struct.unpack_from("<I", patched, o)[0] == ROSTER_SCRIPT_ADDR for o in DESK_BG_PTR_OFFS)
          and not _desk_left
          and all(struct.unpack_from("<I", orig, o)[0] == DESK_ORIG_SCRIPT for o in DESK_BG_PTR_OFFS),
          f"left {[hex(a) for a in _desk_left]}")
    _o = ROSTER_SCRIPT_ADDR - 0x08000000
    _d = patched
    _pre_ok = (_d[_o:_o + 5] == bytes([0x2B, 0xB0, 0x02, 0x06, 0x00])
               and struct.unpack_from("<I", _d, _o + 5)[0] == DESK_ORIG_SCRIPT
               and _d[_o + 9] == 0x69 and _d[_o + 10] == 0xE3
               and _d[_o + 10 + 10] == 0xFF and _d[_o + 10 + 11] == 2)
    _rows = _o + 10 + 12 + 2 * 4
    _tgt = []
    for _row in range(2):
        _seg = _d[_rows + _row * 11:_rows + _row * 11 + 11]
        if _seg[:7] != bytes([0x21, 0x0D, 0x80]) + struct.pack("<H", _row) + bytes([0x06, 0x01]):
            _pre_ok = False
        _tgt.append(struct.unpack_from("<I", _seg, 7)[0])
    check("pre-entry: CM off -> stock desk; lockall; menu (set NONE, 2 rows); rows compared 0,1", _pre_ok)
    _ap = DESK_AFTER_PROMPT - 0x08000000
    check("'Enter a code' -> right after the desk's own yes/no (`delay 2; loadword \"Please enter the code.\"`)",
          len(_tgt) == 2 and _tgt[1] == DESK_AFTER_PROMPT
          and _d[_ap:_ap + 9] == bytes([0x28, 0x02, 0x00, 0x0F, 0x00]) + struct.pack("<I", 0x0832B579))
    _rb = (_tgt[0] if _tgt else 0) - 0x08000000
    _push = _dy_rs["CM_RosterPushRows"] | 1
    check(f"roster block: callnative CM_RosterPushRows, skip on 0 rows, STACK form with set {ROSTER_CB_SET}",
          0 <= _rb < len(_d) - 32
          and _d[_rb] == 0x23 and struct.unpack_from("<I", _d, _rb + 1)[0] == _push
          and _d[_rb + 5:_rb + 12] == bytes([0x21, 0x0D, 0x80, 0, 0, 0x06, 0x01])
          and _d[_rb + 16] == 0xE3 and _d[_rb + 26] == ROSTER_CB_SET and _d[_rb + 27] == 1
          and _d[_rb + 28:_rb + 32] == bytes(4))

    # -- the header (user ruling 2026-10-02: a hint line under "<name>'s roster") --
    _rdn_names = (ROOT / "tools" / "character_mode" / "names.bin").read_bytes()
    _rdn_chars = json.loads((ROOT / "tools" / "character_mode"
                             / "characters_manifest.json").read_text())["characters"]
    _rdn_off = ROSTER_NAMES_ADDR - 0x08000000
    _rdn_bad = []
    for _rdn_i, _rdn_c in enumerate(_rdn_chars):
        _rdn_n = _rdn_names[_rdn_c["name_offset"]:_rdn_names.index(b"\xff", _rdn_c["name_offset"])]
        _rdn_rec = patched[_rdn_off + _rdn_i * ROSTER_NAME_STRIDE:
                           _rdn_off + (_rdn_i + 1) * ROSTER_NAME_STRIDE]
        if _rdn_rec[:len(_rdn_n)] != _rdn_n or _rdn_rec[len(_rdn_n)] != 0xFF:
            _rdn_bad.append(_rdn_c["character"])
    check("every header name record matches names.bin for its character",
          len(_rdn_chars) == NUM_CHARACTERS and not _rdn_bad, str(_rdn_bad[:3]))
    # GCC folds (id - 1) * stride into a base of ROSTER_NAMES_ADDR - stride.
    _rdn_hint = bytes.fromhex("bfeae3e0e9e8dde3e2e700d7e3e9e2e800e8e3e3adff")
    check("compiled roster code carries the names blob, AddTextPrinterParameterized and the 'Evolutions count too.' hint",
          (ROSTER_NAMES_ADDR in _lits or ROSTER_NAMES_ADDR - ROSTER_NAME_STRIDE in _lits)
          and 0x080066A5 in _lits and _rdn_hint in _rd_code)
    check(f"the list opens at top {ROSTER_LIST_TOP}, under the 4-row header",
          0 <= _rb < len(_d) - 32 and struct.unpack_from("<H", _d, _rb + 19)[0] == ROSTER_LIST_TOP)

    # ⚠️ Every local below is _fp*-prefixed on purpose: a bare name here can
    # shadow a module-level counter the summary reads (Seaglass once printed
    # "135160 passed" that way).
    print("\n== 16. compiled shim constants (read back out of the built ROM) ==")
    # Every section above checks an emitted .bin, a patched byte range, or the
    # C source TEXT. None reads the value the COMPILER baked into the shim --
    # the gap that let Seaglass ship WILDPOOL_STRIDE 104 against 176-byte data
    # and a stale TOBIAS_CHAR_ID for four days behind a green suite.
    # src/character_mode.c exports CM_BuildFingerprint into its own .text.*
    # slice, last in the file; found here by its magic, inside the shim blob.
    _fp_magic = struct.pack("<I", 0x4D435346)
    _fp_region = bytes(patched[_s:_send])
    _fp_n = _fp_region.count(_fp_magic)
    check(f"exactly one build fingerprint in the shim blob ({_fp_n} found)", _fp_n == 1)
    if _fp_n == 1:
        (_fp_sig, _fp_nchars, _fp_wstride, _fp_lstride, _fp_bstride,
         _fp_mstride, _fp_tobias) = struct.unpack_from(
            "<7I", _fp_region, _fp_region.find(_fp_magic))
        _fp_manifest = json.loads((HERE.parent / "character_mode" /
                                   "characters_manifest.json").read_text())["characters"]
        _fp_tob = next((i + 1 for i, c in enumerate(_fp_manifest)
                        if c["character"] == "Tobias"), 0)
        _fp_mk = (HERE.parent / "character_mode" / "marker_strings.bin").read_bytes()
        check(f"shim compiled NUM_CHARACTERS={_fp_nchars} == manifest {NUM_CHARACTERS}",
              _fp_nchars == NUM_CHARACTERS)
        check(f"shim compiled WILDMON_STRIDE={_fp_wstride}: x{_fp_nchars} == "
              f"wildmons.bin ({len(wildmons)} B)",
              _fp_wstride * _fp_nchars == len(wildmons))
        check(f"shim compiled LEGENDARY_STRIDE={_fp_lstride}: x{_fp_nchars} == "
              f"legendaries.bin ({len(legendaries)} B)",
              _fp_lstride * _fp_nchars == len(legendaries))
        check(f"shim compiled BITMAP_STRIDE={_fp_bstride}: x{_fp_nchars} == "
              f"rosters_expanded.bin ({len(bitmaps)} B)",
              _fp_bstride * _fp_nchars == len(bitmaps))
        check(f"shim compiled MARKER_STRIDE={_fp_mstride}: x{_fp_nchars} == "
              f"marker_strings.bin ({len(_fp_mk)} B)",
              _fp_mstride * (_fp_nchars + 1) == len(_fp_mk))
        check(f"shim compiled TOBIAS_CHAR_ID={_fp_tobias} == manifest index of "
              f"Tobias ({_fp_tob}; 0 = trimmed from this roster)",
              _fp_tobias == _fp_tob)

    print("\n== 17. trampoline block + PC second guard ==")
    _tb = TRAMPOLINE_BLOCK - 0x08000000
    # The block overwrites a function: safe only if nothing calls it or points
    # at its entry. Both checked on the BASE ROM.
    check(f"base: the dead function at {TRAMPOLINE_BLOCK:#x} has no BL callers",
          not bl_callers(orig, TRAMPOLINE_BLOCK))
    check("base: and no pointer to its entry",
          not find_all(orig, struct.pack("<I", TRAMPOLINE_BLOCK | 1))
          and not find_all(orig, struct.pack("<I", TRAMPOLINE_BLOCK)))
    # ⭐ The defect this block exists to fix: the old runs were pixels of a
    # trainer back sprite. They must now be byte-identical to the base ROM.
    check("the two old 0xFF runs (back-sprite pixels) are untouched",
          all(bytes(patched[a - 0x08000000:a - 0x08000000 + n])
              == bytes(orig[a - 0x08000000:a - 0x08000000 + n])
              for a, n in OLD_SCAVENGE_RUNS))
    _syms = _elf_syms("character_mode.elf")
    _guard = _syms["CM_PSSLastMonGuard"]
    check("guard trampoline is ldr r3,[pc]; bx r3 -> CM_PSSLastMonGuard",
          bytes(patched[PSS_GUARD_TRAMPOLINE_ADDR - 0x08000000:
                        PSS_GUARD_TRAMPOLINE_ADDR - 0x08000000 + 8])
          == struct.pack("<HHI", 0x4B00, 0x4718, _guard | 1))
    _sp88 = struct.unpack_from("<I", orig, 0x28CBF4 + 4 * PSS_SPECIAL_ANCHOR)[0]
    check(f"base: special {PSS_SPECIAL_ANCHOR:#x}'s wrapper calls {PSS_COUNT_ALIVE_EXCEPT:#x}",
          any(decode_bl(bytes(orig[(_sp88 & ~1) - 0x08000000 + k:(_sp88 & ~1) - 0x08000000 + k + 4]),
                        (_sp88 & ~1) + k) == PSS_COUNT_ALIVE_EXCEPT for k in range(0, 12, 2)))
    _sites = PSS_GUARD_BL_SITES + (PSS_CANSHIFT_BL,)
    check(f"base: all {len(_sites)} guard sites call CountPartyAliveNonEggMonsExcept",
          all(decode_bl(bytes(orig[x:x + 4]), 0x08000000 + x) == PSS_COUNT_ALIVE_EXCEPT
              for x in _sites))
    check(f"built: all {len(_sites)} sites call the guard trampoline",
          all(decode_bl(bytes(patched[x:x + 4]), 0x08000000 + x) == PSS_GUARD_TRAMPOLINE_ADDR
              for x in _sites))
    check("CanShiftMon tail: cmp r0,#0 ; bne  ->  b <epilogue> ; nop",
          bytes(orig[PSS_CANSHIFT_TAIL:PSS_CANSHIFT_TAIL + 4]) == bytes.fromhex("0028f4d1")
          and bytes(patched[PSS_CANSHIFT_TAIL:PSS_CANSHIFT_TAIL + 4])
          == struct.pack("<HH", 0xE7F8, 0x46C0))
    _g0 = (_guard & ~1) - 0x08000000
    _gcode = bytes(patched[_g0:_g0 + 0x200])
    _glits = {struct.unpack_from("<I", _gcode, k)[0] for k in range(0, len(_gcode) - 3, 4)}
    check("compiled guard carries 0x081DD71C, sStorage 0x0201BE44 and the count routine",
          {0x081DD71C, 0x0201BE44, PSS_COUNT_ALIVE_EXCEPT | 1} <= _glits)

    print("\n== 18. link-trade sweep (rowe_parity.md §13.53, 2026-09-30) ==")
    _std = bytes(orig[STANDBY_TEXT - 0x08000000:STANDBY_TEXT - 0x08000000 + 23])

    def _ender_ok(site, ldr_r1):
        h = struct.unpack_from("<H", orig, ldr_r1)[0]
        lit = struct.unpack_from("<I", orig, ((ldr_r1 + 4) & ~3) + (h & 0xFF) * 4)[0]
        return ((h & 0xFF00) == 0x4900 and lit == STANDBY_TEXT
                and decode_bl(bytes(orig[site:site + 4]), 0x08000000 + site)
                == STRING_EXPAND_PLACEHOLDERS)
    check("base: the text is \"Communication standby…\" (0xB0 0xFF after it)",
          _std == bytes([0xBD, 0xE3, 0xE1, 0xE1, 0xE9, 0xE2, 0xDD, 0xD7, 0xD5, 0xE8,
                         0xDD, 0xE3, 0xE2, 0x00, 0xE7, 0xE8, 0xD5, 0xE2, 0xD8, 0xD6,
                         0xED, 0xB0, 0xFF]))
    check("base: both enders' state 0 load it into r1 and BL StringExpandPlaceholders at the sites",
          _ender_ok(LINK_TRADE_BL_SITES[0], 0x227444) and _ender_ok(LINK_TRADE_BL_SITES[1], 0x227B24))
    check("base: each ender has exactly one pointer to it (CB2_TryLinkTradeEvolution's "
          "pool, 0x08226D08 / 0x08226D24) and no BL callers",
          find_all(orig, struct.pack("<I", SAVE_AND_END_TRADE | 1)) == [0x226D08]
          and find_all(orig, struct.pack("<I", SAVE_AND_END_WIRELESS | 1)) == [0x226D24]
          and not bl_callers(orig, SAVE_AND_END_TRADE)
          and not bl_callers(orig, SAVE_AND_END_WIRELESS))
    _lto = LINK_TRADE_TRAMPOLINE_ADDR - 0x08000000
    check(f"base: bytes 32..39 of the dead function are vanilla and nothing branches or "
          f"points to {LINK_TRADE_TRAMPOLINE_ADDR:#x}",
          bytes(orig[_lto:_lto + 8]) == bytes.fromhex("f7f74efc43425841")
          and not bl_callers(orig, LINK_TRADE_TRAMPOLINE_ADDR)
          and not find_all(orig, struct.pack("<I", LINK_TRADE_TRAMPOLINE_ADDR | 1)))
    check("built: both sites call the link trampoline",
          all(decode_bl(bytes(patched[x:x + 4]), 0x08000000 + x) == LINK_TRADE_TRAMPOLINE_ADDR
              for x in LINK_TRADE_BL_SITES))
    _lshim = _syms["CM_LinkTradeSweepThenExpand"]
    check("link trampoline is ldr r3,[pc]; bx r3 -> CM_LinkTradeSweepThenExpand",
          bytes(patched[_lto:_lto + 8]) == struct.pack("<HHI", 0x4B00, 0x4718, _lshim | 1))
    _l0 = (_lshim & ~1) - 0x08000000
    _lcode = bytes(patched[_l0:_l0 + 0x20])
    _lbls = {decode_bl(_lcode[k:k + 4], (_lshim & ~1) + k) for k in range(0, 0x1C, 2)}
    _llits = {struct.unpack_from("<I", _lcode, k)[0] for k in range(0, 0x1D, 4)}
    check("compiled link shim (read from the ROM) BLs CM_SweepPartyToPCNative and "
          "carries StringExpandPlaceholders",
          (_syms["CM_SweepPartyToPCNative"] & ~1) in _lbls
          and (STRING_EXPAND_PLACEHOLDERS | 1) in _llits)

    print("\n== 19. 100% catch for on-roster species (2026-10-09) ==")
    check("base: Cmd_handleballthrow's `cmp r6,#254 ; bhi 0x080A7364` is at the site, "
          "followed by the sure-catch flag test",
          bytes(orig[CATCH_ODDS_SITE:CATCH_ODDS_SITE + 4]) == bytes.fromhex("fe2e05d8")
          and decode_bl(bytes(orig[CATCH_ODDS_SITE + 6:CATCH_ODDS_SITE + 10]),
                        0x08000000 + CATCH_ODDS_SITE + 6) == 0x081148A0)
    _lo, _hi = 0x081DD640, 0x081DD654
    _ldrs = []
    for _a in range(_lo - 1024, _hi, 2):
        _h = struct.unpack_from("<H", orig, _a - 0x08000000)[0]
        if _h >> 11 == 0b01001 and not (TRAMPOLINE_BLOCK <= _a < _hi):
            if _lo <= ((_a + 4) & ~3) + (_h & 0xFF) * 4 < _hi:
                _ldrs.append(_a)
    check("base: nothing points, BLs or pc-loads into the dead function's tail 0x081DD640..53",
          not _ldrs and not bl_callers(orig, CATCH_VENEER_ADDR)
          and not any(find_all(orig, struct.pack("<I", v)) for v in range(_lo, _hi)))
    check("built: the odds compare is a BL to the catch veneer",
          decode_bl(bytes(patched[CATCH_ODDS_SITE:CATCH_ODDS_SITE + 4]),
                    0x08000000 + CATCH_ODDS_SITE) == CATCH_VENEER_ADDR)
    _stub, _fn = _syms["CM_CatchOddsStub"], _syms["CM_CatchOdds"]
    _cv = CATCH_VENEER_ADDR - 0x08000000
    check(f"built: the veneer is ldr r3,[pc]; bx r3 -> CM_CatchOddsStub {_stub | 1:#x}",
          bytes(patched[_cv:_cv + 8]) == struct.pack("<HHI", 0x4B00, 0x4718, _stub | 1))
    _so = (_stub & ~1) - 0x08000000
    _sh = struct.unpack_from("<12H", patched, _so)
    check("built: the stub passes r6 to CM_CatchOdds, writes it back, and returns to "
          "0x080A7364 when it is above 254, else to 0x080A7358; CATCH_BLOCKED exits via the "
          "epilogue 0x080A725A",
          _sh[0] == 0xB500 and _sh[1] == 0x1C30
          and decode_bl(bytes(patched[_so + 4:_so + 8]), (_stub & ~1) + 4) == (_fn & ~1)
          and _sh[4] == 0xBC02 and _sh[5] == 0x1C42 and _sh[6] == 0xD004
          and _sh[7] == 0x1C06 and _sh[8] == 0x2EFE and _sh[9] == 0xD900
          and _sh[10] == 0x310C and _sh[11] == 0x4708
          and struct.unpack_from("<I", patched, _so + 28)[0] == 0x080A725B
          and CATCH_ODDS_SITE + 0x08000000 + 4 + 12 == 0x080A7364)
    _fc2 = bytes(patched[(_fn & ~1) - 0x08000000:_so])
    _fl2 = {struct.unpack_from("<I", _fc2, k)[0] for k in range(0, len(_fc2) - 3, 4)}
    _dsc = [v for v in _fl2 if 0x08000000 <= v < 0x0A000000
            and bytes(patched[v - 0x08000000:v - 0x08000000 + 10]) == bytes.fromhex("123000100501123000f6")]
    check("built: an off-roster target is refused: CM_CatchOdds calls EmitBallThrowAnim and "
          "MarkBattlerForControllerExec for gBattlerAttacker and sets gBattlescriptCurrInstr to a "
          "script printing string 0x105 (\"It dodged the thrown BALL!\")",
          {0x08064D6D, 0x080BC209, 0x02000508, 0x02000510} <= _fl2 and len(_dsc) == 1)
    _fo = (_fn & ~1) - 0x08000000
    _fc = bytes(patched[_fo:_so])
    _fl = {struct.unpack_from("<I", _fc, k)[0] for k in range(0, len(_fc) - 3, 4)}
    check("built: CM_CatchOdds reads gBattlerTarget, gBattlerPartyIndexes, gEnemyParty via "
          "GetMonData and returns 255",
          {0x02000509, 0x02000348, 0x0201BBB8, 0x081C2FB9} <= _fl
          and any(struct.unpack_from("<H", _fc, k)[0] == 0x20FF for k in range(0, len(_fc) - 1, 2)))

    print("== 20. free move tutors + egg moves in the relearner (QoL 2026-10-17) ==")
    _g = FT_GATE - 0x08000000
    check("relearner: Heart Scale gate -> goto, no removeitem HEART_SCALE left (base: both)",
          patched[_g] == 0x05 and bytes(orig[_g:_g + 5]) == bytes.fromhex("4798000100")
          and b"\x45\x98\x00\x01\x00" not in bytes(patched[_g:_g + 0x100]))
    _pr = [struct.unpack("<H", m.group(1))[0] for m in _FT_BP.finditer(bytes(patched))]
    _pb = sorted({struct.unpack("<H", m.group(1))[0] for m in _FT_BP.finditer(bytes(orig))})
    check("20 Battle Frontier tutor prices are 0 BP (base 16/24/48)", len(_pr) == 20 and set(_pr) == {0} and _pb == [16, 24, 48])
    _es = _elf_syms("character_mode.elf")
    _c = EGG_COUNT_FN - 0x08000000
    _s = EGG_LIST_SITE - 0x08000000
    check("egg moves: GetNumberOfRelearnableMoves -> CM_NumRelearnable; the list BL -> veneer -> CM_RelearnerMoves",
          bytes(patched[_c:_c + 4]) == bytes.fromhex("004b1847")
          and struct.unpack_from("<I", patched, _c + 4)[0] == _es["CM_NumRelearnable"] | 1
          and decode_bl(bytes(patched[_s:_s + 4]), EGG_LIST_SITE) == EGG_COUNT_FN + 8
          and struct.unpack_from("<I", patched, _c + 16)[0] == _es["CM_RelearnerMoves"] | 1
          and decode_bl(bytes(orig[_s:_s + 4]), EGG_LIST_SITE) == EGG_GMRM)

    _k, _kv = 0x189842, EGG_COUNT_FN + 0x20 - 0x08000000
    check("starter kit (QoL C11/C16 2026-11-07): NewGameInitData's last BL (base: bl 0x0818E8C4) -> veneer in the dead "
          "GetNumberOfRelearnableMoves body (+0x20) -> CM_NewGameKit",
          decode_bl(bytes(orig[_k:_k + 4]), 0x08189842) == 0x0818E8C4
          and decode_bl(bytes(patched[_k:_k + 4]), 0x08189842) == EGG_COUNT_FN + 0x20
          and bytes(patched[_kv:_kv + 4]) == bytes.fromhex("004b1847")
          and struct.unpack_from("<I", patched, _kv + 4)[0] == _es["CM_NewGameKit"] | 1)

    print("== 21. early party-wide Exp. Share, CM on or off (native; 2026-10-21) ==")
    # The pre-gym-1 Rotom Phone scene gives it to every player: delay 5; additem 461 (Exp. Share), 1;
    # setflag 0x495; additem 0x33C, 1. No Character Mode check is involved, so CM off gets it too
    # (live: cm_exp_share_give_test.lua / cm_exp_share_test.lua in run_live_suite.sh).
    _eg = 0x382D5F
    _egb = bytes.fromhex("280500" "44cd010100" "299504" "443c030100")
    check("built: the Rotom Phone scene still gives the Exp. Share and sets flag 0x495 (bytes = base)",
          bytes(patched[_eg:_eg + len(_egb)]) == _egb == bytes(orig[_eg:_eg + len(_egb)]))
    _ie = 0x0D1270
    _iec = [o + 0x08000000 for o in (0x0951B6, 0x0953A4, 0x095610, 0x095700)]
    check("built: IsExpShareEnabled 0x080D1270 is FlagGet(0x495) and its 4 getexp callers still call it",
          bytes(patched[_ie:_ie + 4]) == bytes.fromhex("00b50248")
          and decode_bl(bytes(patched[_ie + 4:_ie + 8]), 0x080D1274) == 0x081148A0
          and struct.unpack_from("<I", patched, _ie + 12)[0] == 0x495
          and all(decode_bl(bytes(patched[a - 0x08000000:a - 0x08000000 + 4]), a) == 0x080D1270 for a in _iec)
          and bytes(patched[_ie:_ie + 16]) == bytes(orig[_ie:_ie + 16]))

    print("== 22. overworld sprite follows the character (2026-10-22) ==")
    # Expected art from sprites/ow_player/ and the BASE ROM, not the planner's
    # output: a build that wrote the wrong bytes fails here. Live:
    # tools/tests/run_ow_sprite_test.sh (with a no-hook negative control).
    _R = owp.R
    _osyms = _elf_syms("ow_sprite.elf")
    _hook = _osyms["CM_GetObjectEventGraphicsInfo"]
    try:
        owp.check_engine(bytes(orig))
        _eng = True
    except AssertionError as _e:
        _eng = f"{_e}"
    check("base: GetObjectEventGraphicsInfo, its one table reader, ObjectEventSetGraphicsId and the palette readers",
          _eng is True, f"{_eng}")
    _gi = _R(owp.GET_INFO)
    check("built: GetObjectEventGraphicsInfo's entry is ldr r3,[pc]; bx r3 -> CM_GetObjectEventGraphicsInfo",
          bytes(patched[_gi:_gi + 8]) == struct.pack("<HHI", 0x4B00, 0x4718, _hook | 1))
    _chars = json.loads(owp.CHAR_MANIFEST.read_text())["characters"]
    _sheets = owp.sheets()
    _feet = {(k, g): i for k, g, i in owp.outfit_on_foot(bytes(orig))}
    _tab = _OW[2]
    _ptrs = struct.unpack_from(f"<{len(_chars)}I", patched, _R(_tab))
    _want = [None if c.get("hidden") else "native" if c["character"] in owp.NATIVE
             else "sheet" if c["character"] in _sheets else None for c in _chars]
    check(f"built: the info table gives every offered character with art an info, and no one else "
          f"({sum(1 for p in _ptrs if p)} infos; natives = their outfit's base-ROM info)",
          all((p != 0) == (k is not None) for p, k in zip(_ptrs, _want))
          and all(p == owp.info_ptr(orig, _feet[owp.NATIVE[c["character"]]])
                  for p, k, c in zip(_ptrs, _want, _chars) if k == "native"))
    _prefs = {struct.unpack_from("<I", patched, _R(r))[0] for r in owp.PAL_TABLE_REFS}
    _pt = _R(next(iter(_prefs)))
    _bpt = bytes(orig[_R(owp.PAL_TABLE):_R(owp.PAL_TABLE) + owp.PAL_TABLE_ENTRIES * 8])
    _pals, _i = {}, 0
    while struct.unpack_from("<IH", patched, _pt + 8 * _i)[1] != owp.PAL_TAG_NONE and _i < 400:
        _pp, _tt = struct.unpack_from("<IH", patched, _pt + 8 * _i)
        _pals[_tt] = _pp
        _i += 1
    check("built: every palette reader shares one copy that starts with the base table verbatim",
          len(_prefs) == 1 and bytes(patched[_pt:_pt + len(_bpt)]) == _bpt)
    _bad = []
    for p, k, c in zip(_ptrs, _want, _chars):
        if k != "sheet" or p == 0:
            continue
        e = _sheets[c["character"]]
        fb = e["width"] * e["height"] // 2
        gfx = (owp.SHEETS / f"{e['stem']}.4bpp").read_bytes()
        pal = (owp.SHEETS / f"{e['stem']}.gbapal").read_bytes()
        tag, refl, size, w, h = struct.unpack_from("<HHHhh", patched, _R(p) + 2)
        oam, sub, anims, imgs = struct.unpack_from("<IIII", patched, _R(p) + 0x10)
        good = ((w, h, size) == (e["width"], e["height"], 512) and anims == owp.PLAYER_ANIMS
                and (oam, sub) == owp.OAM_SUB[(w, h)] and tag in _pals
                and bytes(patched[_R(_pals[tag]):_R(_pals[tag]) + 32]) == pal)
        for f in range(18):
            d, sz = struct.unpack_from("<IH", patched, _R(imgs) + 8 * f)
            good = good and sz == fb and bytes(patched[_R(d):_R(d) + fb]) == gfx[f * fb:(f + 1) * fb]
        if not good:
            _bad.append(c["character"])
    check(f"built: every sheet character's info, 18 frames and palette equal the source sheet (bad: {_bad[:5]})",
          not _bad and sum(1 for k in _want if k == "sheet") > 0)
    import ow_states
    for _lab, _okk, _det in ow_states.check(orig, patched, owp, _chars, _sheets, _tab, ow_states.NATIVES):
        check(f"{_lab} {_det}", _okk)
    for _lab, _okk, _det in back_checks.check(orig, patched, _chars):
        check(f"{_lab} {_det}", _okk)
    import front_checks   # front picture (2026-12-26): trainer card, Hall of Fame, transition, picker
    for _lab, _okk, _det in front_checks.check(orig, patched, _chars):
        check(f"{_lab} {_det}", _okk)

    print("== 23. new games start with battle animations off; instant HP bar (QoL A3, 2026-10-28) ==")
    _a3 = 0x189604
    check("SetDefaultOptions ORs 0x402 (text speed fast + battle scene off): `movs r3,#0x80 ; lsls r3,#3` replaces "
          "`lsrs r3,#12 ; lsls r3,#12` (base bytes pinned)",
          bytes(orig[_a3:_a3 + 24]) == bytes.fromhex("10b5e5f7b9f902220c4c2068838a1b0b1b03134383820422")
          and bytes(patched[_a3:_a3 + 24]) == bytes.fromhex("10b5e5f7b9f902220c4c2068838a8023db00134383820422"))
    _hp = 0x7D5E8
    check("instant HP bar (fixed 2026-11-14): MoveBattleBar's toAdd = 255 (`movs r0,#255 ; b` past the maxHP/24 "
          "division), scale stays 6, CalcNewBarValue's fixed-point step (max HP < 48) is a whole bar (base bytes pinned)",
          bytes(orig[_hp:_hp + 20]) == bytes.fromhex("0120172e05dd18213000cef199ff0004000c0622")
          and bytes(patched[_hp:_hp + 20]) == bytes.fromhex("ff2006e0c04618213000cef199ff0004000c0622")
          and bytes(orig[0x7D9BA:0x7D9BE]) == bytes.fromhex("cef1b5fd") and bytes(patched[0x7D9BA:0x7D9BE]) == bytes.fromhex("00000000"))

    print("== 24. EXP rate: START > Exp. Rate, Cmd_getexp scales the award (QoL, 2026-10-29) ==")
    _sy = _elf_syms("character_mode.elf")
    _R = lambda a: a - 0x08000000
    _shim = (ROOT / "build" / "character_mode.bin").read_bytes()
    check("getexp: the BL at 0x0809562E called ApplyExperienceMultipliers and now calls the veneer, whose literal is "
          "CM_ApplyExpMultipliers (ldr r3,[pc]; bx r3; base bytes = the dead function's pool)",
          decode_bl(orig[_R(EXPRATE_BL_SITE):_R(EXPRATE_BL_SITE) + 4], EXPRATE_BL_SITE) == APPLY_EXP_MULTIPLIERS
          and decode_bl(patched[_R(EXPRATE_BL_SITE):_R(EXPRATE_BL_SITE) + 4], EXPRATE_BL_SITE) == EXPRATE_VENEER_ADDR
          and bytes(orig[_R(EXPRATE_VENEER_ADDR):_R(EXPRATE_VENEER_ADDR) + 8]) == bytes.fromhex("b6be0102b5be0102")
          and struct.unpack_from("<HHI", patched, _R(EXPRATE_VENEER_ADDR))
          == (0x4B00, 0x4718, _sy["CM_ApplyExpMultipliers"] | 1))
    _f = _sy["CM_ApplyExpMultipliers"] - SHIM_ADDR
    _body = _shim[_f:_f + 0x60]
    check("compiled CM_ApplyExpMultipliers: calls ApplyExperienceMultipliers (literal 0x080A90F9), reads VAR 0x40E1, "
          "and the shim holds the x/2 table 02 03 04 06 01 (a CM_NO_EXPRATE build has neither the var nor the table)",
          struct.pack("<I", APPLY_EXP_MULTIPLIERS | 1) in _body and struct.pack("<H", 0x40E1) in _body
          and bytes([2, 3, 4, 6, 1]) in _shim)
    _lits = [struct.unpack_from("<I", patched, _R(a))[0] for a in START_ITEMS_LITS]
    _tab = patched[_R(EXPRATE_ADDR):_R(EXPRATE_ADDR) + 17 * 8]
    _t16, _f16 = struct.unpack_from("<II", _tab, 16 * 8)
    _cm_enc, _cm_dec = load_charmap()
    _txt = "".join(_cm_dec.get(b, "?") for b in patched[_R(_t16):_R(_t16) + 12].split(b"\xff")[0])
    check("START: both sStartMenuItems readers point at the copy, whose first 16 rows are the base table verbatim and "
          f"whose row 16 is 'Extras' -> CM_StartMenuExpRate (text '{_txt}')",
          all(struct.unpack_from("<I", orig, _R(a))[0] == START_ITEMS for a in START_ITEMS_LITS)
          and _lits == [EXPRATE_ADDR] * 2 and _tab[:16 * 8] == orig[_R(START_ITEMS):_R(START_ITEMS) + 16 * 8]
          and _txt == "Extras" and _f16 == _sy["CM_StartMenuExpRate"] | 1)
    check("START: BuildNormalStartMenu's tail appends 4, 5, 6, 16 (base: 4, 5, 6; bytes pinned)",
          bytes(orig[_R(START_BUILD_TAIL):_R(START_BUILD_TAIL) + 28])
          == bytes.fromhex("04220521e2545a1c1206120ea1549a1c1206120e013103332b70a154")
          and bytes(patched[_R(START_BUILD_TAIL):_R(START_BUILD_TAIL) + 28])
          == bytes.fromhex("e41804222270052262700622a2701022e27004332b70c046c046c046"))
    check("START: HandleStartMenuInput skips the fade for action 16 and keeps the five no-fade callbacks and the "
          "FadeScreen BL (bytes pinned)",
          bytes(orig[_R(START_INPUT_SITE):_R(START_INPUT_SITE) + 56]) == bytes.fromhex(
              "2c4a9a1a511e8a412b49591a481e814111402a4a9a1a501e82410a402849591a481e81411142d7d0264a9342d4d00021012029f71bf9cfe7")
          and bytes(patched[_R(START_INPUT_SITE):_R(START_INPUT_SITE) + 56]) == bytes.fromhex(
              "3178695c1029e7d02a4a9342e4d02a4a9342e1d0294a9342ded0294a9342dbd0284a9342d8d00021012029f71ff9d3e7"
              "c046c046c046c046"))
    # 2026-11-11: the row's script is the Extras chooser; the rate chooser is its first branch (same bytes, minus lockall)
    _xs = EXPRATE_ADDR + 0x100
    _xh = patched[_R(_xs):_R(_xs) + 0x60]
    _a_rate = struct.unpack_from("<I", _xh, 6)[0]
    _a_heal, _a_pc = struct.unpack_from("<I", _xh, 52)[0], struct.unpack_from("<I", _xh, 63)[0]
    check("the Extras script: lockall; checkflag 0x860; goto_if unset -> rate; dynmultichoice (3 rows); VAR_RESULT 0 -> "
          "rate, 1 -> heal, 2 -> PC; releaseall; end",
          _xh[:6] == bytes.fromhex("692b60080600") and _xh[10] == 0xE3 and _xh[20:22] == bytes([0xFF, 3])
          and _xh[34:41] == bytes.fromhex("210d8000000601") and struct.unpack_from("<I", _xh, 41)[0] == _a_rate
          and _xh[45:52] == bytes.fromhex("210d8001000601") and _xh[56:63] == bytes.fromhex("210d8002000601")
          and _xh[67:69] == bytes([0x6B, 0x02]) and _a_rate == _xs + 69 and _a_rate < _a_heal < _a_pc < _xs + 0x100)
    _sc = b"\x69" + bytes(patched[_R(_a_rate):_R(_a_rate) + 0x40])
    check("the chooser branch: callnative CM_ExpRatePrep; message; waitmessage; dynmultichoice (initial = "
          "VAR_0x8000, 5 rows); callnative CM_ExpRateSet; closemessage; releaseall; end",
          _sc[1] == 0x23 and struct.unpack_from("<I", _sc, 2)[0] == _sy["CM_ExpRatePrep"] | 1
          and _sc[6] == 0x67 and _sc[11] == 0x66 and _sc[12] == 0xE3
          and struct.unpack_from("<H", _sc, 20)[0] == 0x8000 and _sc[22:24] == bytes([0xFF, 5])
          and _sc[44] == 0x23 and struct.unpack_from("<I", _sc, 45)[0] == _sy["CM_ExpRateSet"] | 1
          and _sc[49:52] == bytes([0x68, 0x6B, 0x02]) and _a_heal == _a_rate + 51)
    _hl, _pcs = bytes(patched[_R(_a_heal):_R(_a_heal) + 13]), bytes(patched[_R(_a_pc):_R(_a_pc) + 12])
    check("heal branch: special 0 (HealPlayerParty); message; waitmessage; waitbuttonpress; closemessage; releaseall; end. "
          "PC branch: special 0x3F; waitstate; callnative CM_SweepPartyToPCNative; releaseall; end",
          _hl[:4] == bytes.fromhex("25000067") and _hl[8:13] == bytes.fromhex("666d686b02") and _a_pc == _a_heal + 13
          and _pcs[:5] == bytes.fromhex("253f002723") and struct.unpack_from("<I", _pcs, 5)[0] == _sy["CM_SweepPartyToPCNative"] | 1
          and _pcs[9:11] == bytes([0x6B, 0x02]) and patched[_R(_a_pc) + 11] == 0xFF)

    if assert_tally(checks_run, EXPECT_CHECKS, "verify_artifacts"):
        return 1
    print(f"\n{'ALL PASS' if not failures else 'FAILURES: ' + ', '.join(failures)}"
          f" -- {checks_run} checks ran")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
