#!/usr/bin/env python3
"""Build the Character Mode patched ROM for Pokemon Lazarus v2.0.

Pipeline (all addresses CONFIRMED — docs/ROUTINE_MAP.md +
docs/SELECTION_MECHANISM.md, pinned to rom.sha1):

  1. Compile src/character_mode.c (three entry points) at SHIM_ADDR inside
     the big free block (ROM 0x095F0EA4+). The block is BL-unreachable from
     low ROM, but every reference to it is a full 32-bit pointer except the
     BL call-site patches, which go through 8-byte trampolines written over a
     DEAD function near them (TRAMPOLINE_BLOCK below; until 2026-09-29 they
     sat in 0xFF runs that were really trainer back-sprite pixels).
  2. Splice payloads into a ROM copy (source ROM is never written):
       shim code   @ SHIM_ADDR      confirm script @ SCRIPT_ADDR
       bitmaps     @ BITMAPS_ADDR   codes          @ CODES_ADDR
       starters    @ STARTERS_ADDR  trampoline     @ TRAMPOLINE_ADDR
  3. Patch (verifying original bytes first, refusing otherwise):
       - specials-table slot for special 0x222 (file 0x28D47C):
         0x0813F86D -> CM_CheatDispatchHook   (selection hook)
       - BL @0x0A7BDA (wild catch) and BL @0x20D416 (ScriptGiveMon):
         GiveMonToPlayer -> trampoline -> CM_GiveMonToPlayerGated
       - 112 inline `callnative 0x0820DF41` script pointers ->
         CM_GiveMonNativeGated                (script-gift gate)
       - branch-0 goto_if target of the cheat switch (file 0x3287D7):
         0x08328994 -> confirm script         (confirmation message + give)
       - 9 BL callers of CreateWildMon 0x0824AA54 (grass/cave, surf, rock
         smash, all fishing rods — every random-roll wild table; static/
         scripted gifts never call it) -> wild trampoline ->
         CM_CreateWildMonGated                (wild-encounter roster override)
  4. Write build/lazarus_cm.gba + build/lazarus_cm.bps (BPS against the
     OFFICIAL-PATCH OUTPUT, never clean Emerald — standing rule).

Selection UX: type a character code at the Acrisia University cheat-code
entry (codes = character name, spaces/punctuation stripped, max 10 chars,
case-insensitive). Debug codes: CMDBGOFF, CMDBGGIVE1 (on-roster test give),
CMDBGGIVE2 (off-roster test give).
"""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent
ROM_IN = ROOT / "rom" / "lazarus-v2.gba"
ROM_SHA1 = "7dcdc7e280bc4631487e13dd37e6e0cea04adea6"
BUILD = ROOT / "build"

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

BITMAP_STRIDE = 196
CODE_LEN = 11


def _derive_num_characters():
    """DERIVED, never a literal. A stale hardcoded character count is the most
    repeated bug in this workspace and it never presents as a count error -- on
    the 2026-07-26 Radical Red pass it fired six times, twice reading as a bug
    in the test shim itself because a hardcoded out-of-range index had quietly
    become a real character."""
    with open(HERE / "character_mode" / "characters_manifest.json") as f:
        return len(json.load(f)["characters"])


NUM_CHARACTERS = _derive_num_characters()
with open(HERE / "character_mode" / "characters_manifest.json") as _f:
    TOBIAS_CHAR_ID = next((i + 1 for i, c in enumerate(json.load(_f)["characters"])
                           if c["character"] == "Tobias"), 0)

# --- confirmed layout constants ---
FREE_FILE_BASE = 0x15F0EA4          # big 0xFF block start (file offset)
# Moved down 0x140 on 2026-07-27 to fit the 1% legendary roll. The free block
# starts at FREE_FILE_BASE (0x095F0EA4) and the shim used to start 0x15C into
# it, wasting that head room while the window up to BITMAPS_ADDR was only
# 2048 B -- which the legendary picker overflowed by 43 B. This reclaims it and
# gives the shim 2368 B. splice() asserts the whole target range is still 0xFF,
# so a mistake here fails the build rather than corrupting the ROM.
SHIM_ADDR      = 0x095F0EC0
# Rebased 2026-07-26 for the 238-character roster audit. The 202-char layout
# interleaved blobs (script at 0x95FBC00, wildmons at 0x95FD000, codes way up at
# 0x9610800) and 238-char bitmaps run straight through all three. Everything
# downstream of the bitmaps is now laid out in one ascending, non-interleaved
# order with slack, so the next growth moves one constant instead of three.
# splice() asserts every target is still 0xFF in the working copy, which is what
# actually proves these do not overlap -- keep it that way.
# 2026-09-02: the four data blobs moved out of the 0x095Fxxxx window into the
# wide free area above LEGENDARY_ADDR, because the shim outgrew the 2,368-byte
# slot it had between SHIM_ADDR and the old BITMAPS_ADDR when the activation
# sweep was added. Nothing outside this file hardcodes them -- the C gets them
# as -D, and verify_artifacts.py parses them back out of this file -- and a
# save stores the character INDEX, never an address, so moving them is safe for
# existing saves. SCRIPT_ADDR and TRADE_SCRIPT_ADDR deliberately did NOT move:
# those are the two with pointers patched into shipped ROM regions.
# Above MARKER_ADDR's block (ends 0x09653B80). NOT 0x09620000: that whole
# window through 0x09648000 belongs to the Phase 3 sprite pointer table and
# blobs, and putting the bitmaps there collides -- which surfaces only as
# "target not 0xFF", never as "these two overlap". Hence the overlap check in
# splice() below.
BITMAPS_ADDR   = 0x09660000  # 238*196=46,648B -> ends 0x0966B638
CODES_ADDR     = 0x0966C000  # 238*11=2,618B   -> ends 0x0966CA3A
STARTERS_ADDR  = 0x0966CC00  # 238*2=476B      -> ends 0x0966CDDC
HIDDEN_ADDR    = 0x0966CE00  # (238+7)/8=30B   -> ends 0x0966CE1E
SCRIPT_ADDR    = 0x095FE000
# The shim runs from SHIM_ADDR up to (not into) the confirm script. Explicit,
# because the old guard was "< BITMAPS_ADDR" and silently became meaningless
# the moment the bitmaps moved away.
SHIM_MAX       = SCRIPT_ADDR - SHIM_ADDR
WILDMONS_ADDR  = 0x09600000  # 238*stride      -> must end before LEGENDARY_ADDR
# The 1% legendary wild pool (../game_plans/legendary_encounters.md). Sits in
# the same free run, immediately after wildmons: at 238 chars x stride 16 it is
# 3,808 B, and wildmons currently ends at 0x09613FD0, so this has ~49 KB of
# clearance before the sprite table. Both ends are asserted below.
LEGENDARY_ADDR = 0x09614000  # 238*stride      -> must end before 0x09620000
CM_SPRITE_PTRS_ADDR  = 0x09620000   # Phase 3, separate free run; additive table
CM_SPRITE_BLOBS_ADDR = 0x09680000   # 2026-12-23: 197 KB, moved past the renderer in the same run
# Mugshot renderer (src/character_sprite.c). A SEPARATE compile unit from the
# main shim, which is already 1771 B in the 2048 B window before BITMAPS_ADDR
# -- adding to it would overflow into the bitmaps. Placed past the sprite blobs
# (which end ~0x09643384) in the same free run; the 0xFF precondition in
# splice() is what actually proves it clear. No BL-reach constraint: every
# engine call it makes goes through a function pointer, and the script reaches
# it by an absolute `callnative` operand.
# Moved 0x09644000 -> 0x09648000 on 2026-07-26: the 238-character sprite table
# grew the blobs from 142,156 B to 146,896 B and they now end at 0x096445D0,
# past where the renderer used to sit. Keep it clear of the blob end -- the
# assert below says so in words rather than as a bare "target not 0xFF".
CM_MUGSHOT_ADDR = 0x09648000
FREE_END_ROM   = 0x08000000 + 0x2000000  # 32 MiB ROM end

# ⚠️⚠️ THE TRAMPOLINES USED TO LIVE IN "0xFF RUNS" THAT WERE PIXELS. The
# 22-byte runs at 0x08470A5A / 0x0847125A were white pixels inside frames 114
# and 115 of a 64x64 trainer BACK SPRITE (SpriteFrameImage table 0x084829EC,
# 146 x 0x800; template #32 of the array at 0x08CCB108), so every catch/gift/
# wild/marker build drew code bytes on that trainer's head. Measured
# 2026-09-29 by rendering the frame from the base ROM and the build
# (rowe_parity.md §13.53). A run of 0xFF is not free space unless nothing
# points at it; "scans need a validity criterion".
#
# They now sit over the standalone IsRemovingLastPartyMon at 0x081DD61C. This
# build inlines it at all five call sites, so it has no BL callers and no
# pointer to its entry (verify_artifacts re-checks both on the base ROM), and
# it is 1.4 MB from the farthest hook (the marker's), well inside BL reach.
# The whole block is asserted to be the base ROM's function before it is
# cleared and reused.
TRAMPOLINE_BLOCK      = 0x081DD61C
TRAMPOLINE_BLOCK_ORIG = bytes.fromhex(
    "00b50a4b1b781b060020 1b16012b03d1074b1b78002b01d002bc0847054b1878".replace(" ", ""))
TRAMPOLINE_ADDR        = TRAMPOLINE_BLOCK + 0    # catch + gift gate
WILD_TRAMPOLINE_ADDR   = TRAMPOLINE_BLOCK + 8    # wild-encounter gate
MARKER_TRAMPOLINE_ADDR = TRAMPOLINE_BLOCK + 16   # encounter marker
# ROWE's second guard in the PC (src/character_mode.c CM_PSSLastMonGuard;
# docs/ROUTINE_MAP.md "PC second guard"). Five inlined IsRemovingLastPartyMon
# sites and CanShiftMon's call to CountPartyAliveNonEggMonsExcept (anchor:
# special 0x88's wrapper calls it) are retargeted through one trampoline.
PSS_GUARD_TRAMPOLINE_ADDR = TRAMPOLINE_BLOCK + 24
# Link-trade sweep (src/character_mode.c CM_LinkTradeSweepThenExpand;
# rowe_parity.md §13.53, the user's "sweep after the trade" choice,
# 2026-09-30). The BL to StringExpandPlaceholders at state 0 of each trade
# ender, before its save: CB2_SaveAndEndTrade 0x08227424 (state 2 "Saving"
# branches into the same BL) and CB2_SaveAndEndWirelessTrade. Its trampoline is
# bytes 32..39 of the same dead function (which runs to 0x081DD653).
LINK_TRADE_TRAMPOLINE_ADDR = TRAMPOLINE_BLOCK + 32
LINK_TRADE_DEAD_BYTES      = bytes.fromhex("f7f74efc43425841")   # bl Count; negs; adcs
# 100% catch for on-roster species (2026-10-09). The dead function's tail
# (b, nop, then its literal pool) runs to 0x081DD653 and nothing outside it
# points, BLs or pc-loads into 0x081DD640..0x081DD653 (verify_artifacts §20).
# The veneer takes 0x081DD644..0x081DD64B.
CATCH_VENEER_ADDR = 0x081DD644
CATCH_VENEER_ORIG = bytes.fromhex("f6e7c046b4be0102")
CATCH_ODDS_SITE   = 0x0A7354          # Cmd_handleballthrow: cmp r6,#254 ; bhi 0x080A7364
CATCH_ODDS_ORIG   = bytes.fromhex("fe2e05d8")
LINK_TRADE_BL_SITES        = (0x22744A, 0x227B28)
STRING_EXPAND_PLACEHOLDERS = 0x080061C0
PSS_COUNT_ALIVE_EXCEPT = 0x081D4EDC
PSS_GUARD_BL_SITES = (0x1D662E, 0x1D66E8, 0x1D6BC8, 0x1D6C04, 0x1D6C3A)
PSS_CANSHIFT_BL    = 0x1DD718         # CanShiftMon (0x081DD6F4): bl Count
PSS_CANSHIFT_TAIL  = 0x1DD71C         # cmp r0,#0 ; bne -> b <epilogue 0x081DD710> ; nop
# The BL inside BufferStringBattle that every intro string funnels through:
#   <many> ldr r0, =<string> ; b 0x080880B4
#   0x080880B4: ldr r1, =gDisplayedStringBattle ; bl BattleStringExpandPlaceholders
MARKER_BL_SITE   = 0x0880B6
EXPAND_STRING    = 0x08088928
# TWO byte-identical copies of "Wild {FD}{06} appeared!{FB}", reached from
# different arms of the compiled switch; the shim matches both (see the note in
# src/character_mode.c for why picking one was not safe).
TEXT_WILD_APPEARED = (0x08575304, 0x08575318)
MARKER_ADDR      = 0x09650000   # (238+1)*64 = 15,296 B (+ the B9 off-roster line); verified 0xFF in the
                                # original and clear of the sprite blob (ends
                                # ~0x09646000) and the mugshot (0x09648000)
MARKER_STRIDE    = 64

BL_SITE_CATCH = 0x0A7BDA            # battle-engine catch caller (live-pinned)
BL_SITE_GIFT  = 0x20D416            # ScriptGiveMon's internal call
GIVEMON_ADDR  = 0x081C40BC

# --- egg-hatch sweep (../game_plans/rowe_parity.md §13.16/§13.18) ---
# The injected tail for the hatch script, 11 bytes, in a verified free run
# (0xFF in both the base ROM and every build). Script `goto` operands are
# absolute pointers, so there is no BL-reach constraint on where this lives.
# tools/character_mode/egg_hook.py carries the RE and the byte grammar.
EGG_TAIL_ADDR = 0x9670000

# --- PC-exit sweep (../game_plans/rowe_parity.md §13.24/§13.26c) ---
# Two 14-byte replayed tails, 0x20 apart, one per PC access script (they differ
# only in where their goto rejoins). tools/character_mode/pc_hook.py has the RE.
PC_TAIL_ADDR = 0x9671000

# --- in-game roster display (../game_plans/roster_display.md), PORTED from
# Seaglass 2026-09-27. The design transfers; every address below was
# re-derived from THIS binary (docs/ROUTINE_MAP.md "Roster display"). All of it
# lives in the verified-free run after the PC tails; splice() proves each
# region clear and non-overlapping. No BL-reach constraint anywhere: the table
# is reached through literals, the code through the table and `callnative`,
# the scripts through the desk's BG pointer and `goto`.
#
# The family ROOTS of every character's roster (emit_roster_roots.py).
ROSTER_ROOTS_ADDR = 0x09672000
_ROOTS_MANIFEST = json.loads(
    (HERE / "character_mode" / "roster_roots_manifest.json").read_text())
ROSTER_ROOTS_OFF = _ROOTS_MANIFEST["roots_offset_bytes"]
# sDynamicListMenuEventCollections, RELOCATED so the roster owns set 2. Found
# by its load pattern: four `cmp r1,#255` gated loads (0x0820BA6C, 0x0820BBCA,
# 0x0820BC80, 0x0820BF8E) through these three literals -- the Seaglass shape.
# NONE is 0xFF here too (the donor enum says 2). The 0x08CEBB34 literal at
# 0x0820CC0C is a different object 48 B on, not a table reference.
DYN_EVENT_TABLE_ORIG = 0x08CEBB04
DYN_EVENT_TABLE_REFS = (0x20BAA8, 0x20BD64, 0x20C078)   # literal-pool file offsets
DYN_EVENT_ENTRY_SIZE = 12
DYN_EVENT_ORIG_ENTRIES = 2
DYN_EVENT_SLOTS = 3
ROSTER_CB_SET = 2
DYN_EVENT_TABLE_ADDR = 0x09674000
# src/roster_display.c. 0x09675000 is left free on purpose: the negative test
# uses it as a known-free stray target.
ROSTER_MENU_ADDR = 0x09676000
# The pre-entry + roster block + row strings: their own region, so nothing in
# the pinned SCRIPT_ADDR / TRADE_SCRIPT_ADDR blobs moves.
ROSTER_SCRIPT_ADDR = 0x09677000
# The roster screen's header ("<name>'s roster", plus the user's 2026-10-02
# hint line): NUM_CHARACTERS x 16 B display names, indexed by TABLE index. The
# page after the desk scripts; splice() proves it clear (and that the scripts
# did not grow into it).
ROSTER_NAMES_ADDR = 0x09678000
ROSTER_NAME_STRIDE = 16
# The list opens at top 6 (CreateWindowFromRect adds 1: rows 7-18), under the
# 4-row header window the set-2 OnInit adds at rows 1-4.
ROSTER_LIST_TOP = 6
# The cheat-code desk script is reached from FOUR BG events (whole-ROM scan,
# asserted below): the University desk's two tiles (7,8) and (8,8), and (3,1)
# in two other maps -- the same spot as Seaglass's bedroom cheat device. All
# four are repointed, so every one of them gets the same menu with CM on and
# the unchanged stock script with CM off. (Only (8,8) was repointed at first,
# and the live test caught it: the player faces (7,8) in cm_red_active.ss.)
DESK_BG_PTR_OFFS = (0xEA28A0, 0xEA28AC, 0xEAAD54, 0xEAB010)
# The University desk (8,8): its BG event's script pointer, the stock script,
# and the point right after its "Would you like to enter a code?" yes/no --
# `delay 2; loadword "Please enter the code."` -- where "Enter a code" lands so
# the player is not asked twice.
DESK_BG_PTR_OFF = 0xEA28AC
DESK_ORIG_SCRIPT = 0x083287A7
DESK_AFTER_PROMPT = 0x083287BE
DESK_AFTER_PROMPT_BYTES = bytes([0x28, 0x02, 0x00, 0x0F, 0x00]) + struct.pack("<I", 0x0832B579)

# CreateWildMon(species, level) — live breakpoint-trace-confirmed 2026-07-17
# (docs/ROUTINE_MAP.md): the single choke point every wild table (land/cave,
# surf, rock smash, fishing) funnels species+level through after its roll.
CREATEWILDMON_ADDR = 0x0824AA54
BL_SITES_WILD = (0x1036FE, 0x103876, 0x24AC24, 0x24ACF0, 0x24AD50,
                 0x24ADC8, 0x24ADF6, 0x24B4E2, 0x24B504)

SPECIALS_SLOT_222 = 0x28D47C        # specials table entry for special 0x222
ORIG_DISPATCH = 0x0813F86D

GIVE_NATIVE = 0x0820DF41            # callnative give fn (inline script ptrs)

BRANCH0_PTR_OFF = 0x3287D7          # goto_if target when VAR_RESULT == 0
ORIG_INVALID = 0x08328994           # original "invalid code" branch
RECEIVED_MSG_SUB = 0x083289DB       # fanfare + "received!" script subroutine

FLAG_CHARACTER_MODE = 0x2B0
VAR_CM_CHAR    = 0x40E0
VAR_CM_STARTER = 0x40E4

# In-game trades (docs/ROUTINE_MAP.md): 4 scripts share an identical 17-byte
# "deal confirmed" junction (copyvar 8004,8008; copyvar 8005,800A;
# special 0x100; special 0x101; waitstate). We overlay the first 5 bytes with
# a goto into a per-trade wrapper that asks CM_TradeCheck first.
TRADE_JUNCTIONS = (0x2B61E5, 0x2C8442, 0x2C8E00, 0x319684)
TRADE_JUNCTION_BYTES = bytes([0x19, 0x04, 0x80, 0x08, 0x80,
                              0x19, 0x05, 0x80, 0x0A, 0x80,
                              0x25, 0x00, 0x01, 0x25, 0x01, 0x01, 0x27])
TRADE_SCRIPT_ADDR = 0x095FE800

# --- helpers ---

def load_charmap():
    table = {}
    pat = re.compile(r"^'(.)'\s*=\s*([0-9A-Fa-f]{2})\s*$")
    with open(CHARMAP, encoding="utf-8") as f:
        for line in f:
            m = pat.match(line.rstrip("\n"))
            if m and m.group(1) not in table:
                table[m.group(1)] = int(m.group(2), 16)
    return table


def enc_text(s, cm):
    out = bytearray()
    for ch in s:
        if ch == "\n":
            out.append(0xFE)
            continue
        if ch not in cm:
            raise ValueError(f"char {ch!r} not in charmap: {s!r}")
        out.append(cm[ch])
    out.append(0xFF)
    return bytes(out)


def thumb_bl(src_rom_addr, dst_rom_addr):
    off = dst_rom_addr - (src_rom_addr + 4)
    assert -0x400000 <= off < 0x400000, f"BL out of range: {off:#x}"
    off = (off >> 1) & 0x3FFFFF
    return struct.pack("<HH", 0xF000 | ((off >> 11) & 0x7FF), 0xF800 | (off & 0x7FF))


def code_for(display):
    """Character name -> typed code: strip accents + non-alnum, cap at 10."""
    n = unicodedata.normalize("NFKD", display)
    n = "".join(ch for ch in n if not unicodedata.combining(ch))
    return "".join(ch for ch in n if ch.isalnum())[:10]


# --- script assembly (opcode lengths verified against this ROM's scripts) ---

def op_compare(var, val):   return bytes([0x21]) + struct.pack("<HH", var, val)
def op_goto_if(cond, addr): return bytes([0x06, cond]) + struct.pack("<I", addr)
def op_goto(addr):          return bytes([0x05]) + struct.pack("<I", addr)
def op_call(addr):          return bytes([0x04]) + struct.pack("<I", addr)
def op_copyvar(dst, src):   return bytes([0x19]) + struct.pack("<HH", dst, src)
def op_setvar(var, val):    return bytes([0x16]) + struct.pack("<HH", var, val)
def op_bufferspecies(buf, sp): return bytes([0x7D, buf]) + struct.pack("<H", sp)
def op_loadword(addr):      return bytes([0x0F, 0x00]) + struct.pack("<I", addr)
def op_callstd(n):          return bytes([0x09, n])
def op_delay(n):            return bytes([0x28]) + struct.pack("<H", n)
def op_callnative(fn_thumb): return bytes([0x23]) + struct.pack("<I", fn_thumb)
def op_releaseall():        return bytes([0x6B])
def op_lockall():           return bytes([0x69])
def op_checkflag(flag):     return bytes([0x2B]) + struct.pack("<H", flag)
def op_dynmultichoice(cb_set, names):
    """dynmultichoice, script-pointer form: left 0, top 0, B allowed, default
    rows before scroll, unsorted, initial 0. Layout decoded from THIS ROM's
    handler (0x08209AE9): E3 u16 u16 u8 u8 u8 u16 u8(set) u8(argc) u32[argc]."""
    return (bytes([0xE3]) + struct.pack("<HH", 0, 0) + bytes([0, 0xFF, 0])
            + struct.pack("<H", 0) + bytes([cb_set, len(names)])
            + b"".join(struct.pack("<I", n) for n in names))
def op_dynmultistack(cb_set, top=0):
    """The STACK form: argc 1 and a NULL word, which the handler peeks but does
    not consume; it then runs as four `nop` (opcode 0x00 is 0x08208251,
    `movs r0,#0; bx lr`). top: CreateWindowFromRect adds 1."""
    return (bytes([0xE3]) + struct.pack("<HH", 0, top) + bytes([0, 0xFF, 0])
            + struct.pack("<H", 0) + bytes([cb_set, 1]) + struct.pack("<I", 0))
def op_end():               return bytes([0x02])
def op_callnative_give(fn_thumb, species, level):
    # exact idiom of the ROM's own MONO/starter gives (docs/SELECTION_MECHANISM.md)
    return (bytes([0x23]) + struct.pack("<I", fn_thumb)
            + bytes([0x00, 0x06]) + struct.pack("<HHI", species, level, 0))


CM = HERE / "character_mode"



# ---- QoL (user 2026-10-17): move tutors and the move relearner are free -------------------------------------------
# The Fallarbor relearner (Heart Scale, item 0x98): its gate `checkitem; compare; goto_if` becomes a goto past it, and
# after a lesson the "handed over" message + removeitem become a goto back to ChooseMon (teach another). Its three
# Heart Scale texts are repointed to free-wording copies. The 20 Battle Frontier Lounge 7 tutor prices
# (`setvar VAR_0x8008, price; goto ConfirmMoveSelection`) become 0 BP. CM_NO_FREETUTOR=1 builds the control.
import re as _re


def free_tutors(data, cm, gate, bp_confirm, text_addr):
    if os.environ.get("CM_NO_FREETUTOR") == "1":
        return {}
    o = gate - 0x08000000
    m = _re.match(rb"\x47\x98\x00\x01\x00\x21\x0d\x80\x00\x00\x06\x01(.{4})", bytes(data[o:o + 16]), _re.S)
    assert m, "relearner Heart Scale gate not at %08X" % gate
    bye_lbl = struct.unpack("<I", m.group(1))[0]
    ask_lw = next(i for i in range(o + 16, o + 24) if data[i] == 0x0F and data[i + 1] == 0)
    data[o:o + 16] = bytes([0x05]) + struct.pack("<I", ask_lw + 0x08000000) + b"\x00" * 11
    seg = bytes(data[o:o + 0x100])
    pm = _re.search(rb"\x21\x04\x80\x00\x00\x06\x01(.{4})(?:\x28\x02\x00)?(\x0f\x00.{4}\x09\x04\x45\x98\x00\x01\x00)", seg, _re.S)
    assert pm, "relearner payment not found after %08X" % gate
    p = o + pm.start(2)
    data[p:p + len(pm.group(2))] = bytes([0x05]) + pm.group(1) + b"\x00" * (len(pm.group(2)) - 5)
    bl = bye_lbl - 0x08000000
    bye_lw = next(i for i in range(bl, bl + 8) if data[i] == 0x0F and data[i + 1] == 0)
    intro_lw = [i for i in range(o - 0x40, o) if data[i] == 0x0F and data[i + 1] == 0][-1]
    texts = {intro_lw: "I am the MOVE TUTOR.\nI know all the moves that POKéMON\nlearn, and I teach them for free!",
             ask_lw: "Do you want me to teach a move\nto one of your POKéMON?",
             bye_lw: "If your POKéMON need to learn a move,\ncome back any time."}
    t = text_addr
    for lw, s in texts.items():
        e = enc_text(s, cm)
        assert set(data[t - 0x08000000:t - 0x08000000 + len(e)]) == {0xFF}, "free-tutor text space at %08X not blank" % t
        data[t - 0x08000000:t - 0x08000000 + len(e)] = e
        data[lw + 2:lw + 6] = struct.pack("<I", t)
        t = (t + len(e) + 3) & ~3
    bp = [mm.start() for mm in _re.finditer(rb"\x16\x08\x80..(?:\x16\x05\x80..)?\x05" + _re.escape(struct.pack("<I", bp_confirm)), bytes(data), _re.S)]
    assert len(bp) == 20, "BP tutor price sites: %d" % len(bp)
    for b in bp:
        data[b + 3:b + 5] = b"\x00\x00"
    return {"relearner": 1, "bp_prices": len(bp)}

# ---- QoL A3 (2026-10-28): new games start with battle animations off -----------------------------------------------
# Lazarus's SetDefaultOptions (0x08189604, found by a write watchpoint on SaveBlock2+0x14..0x15 during the real intro)
# clears bits 0-11 of the options halfword (+0x14) and ORs in r2 = 2 (text speed fast). Its `lsrs r3,#12 ; lsls r3,#12`
# becomes `movs r3,#0x80 ; lsls r3,#3`, so the OR stores 0x402: text speed fast + optionsBattleSceneOff (bit 10 =
# +0x15 bit 2, the bit the option menu loads second at 0x0818BC9E). Bits 12-15 are zeroed instead of kept (they read
# 0 at every call seen). The Options menu still turns animations back on. CM_NO_ANIMDEFAULT=1 builds the control.
ANIM_DEFAULT_FN = 0x08189604
ANIM_DEFAULT_ORIG = bytes.fromhex("10b5e5f7b9f902220c4c2068838a1b0b1b03134383820422")
ANIM_DEFAULT_NEW = bytes.fromhex("10b5e5f7b9f902220c4c2068838a8023db00134383820422")


# ---- QoL A3 instant HP bar (2026-10-28, fixed 2026-11-14) -------------------------------------------------------------
# pokeemerald-expansion's MoveBattleBar (entry 0x0807D5A8) computes B_FAST_HP_DRAIN's toAdd = max(maxHP / 24, 1)
# (`movs r0,#1; cmp r6,#23; ble; movs r1,#24; movs r0,r6; bl __divsi3; lsls; lsrs`) and passes scale 6 (`movs r2,#6`).
# toAdd becomes 255 (`movs r0,#255; b past the division; nop`): up to 255 HP a frame, clamped at the target. The scale
# STAYS 6: MoveBattleBarGraphically (0x0807D6C8, CalcBarFilledPixels inlined) reads currValue as Q24.8 when max HP < 48,
# so the 10-28 "scale 0" drew every max-HP<48 bar as (almost) empty and red at battle start (user report 2026-11-14).
# Instead CalcNewBarValue's (0x0807D97C) fixed-point step Q(max)/48 is a whole bar: its `bl __divsi3` at 0x0807D9BA ->
# two `movs r0,r0` (r0 = Q(max) stays). CM_NO_INSTANTHP=1 builds the control (build/lazarus_cm_nohp.gba);
# CM_OLD_HPBAR=1 the 10-28 patch (build/lazarus_cm_oldhp.gba, the red-bar control).
HPBAR_SITE = 0x0807D5E8
HPBAR_ORIG = bytes.fromhex("0120172e05dd18213000cef199ff0004000c0622")
HPBAR_NEW = bytes.fromhex("ff2006e0c04618213000cef199ff0004000c0622")
HPBAR_OLD_NEW = bytes.fromhex("ff2006e0c04618213000cef199ff0004000c0022")    # CM_OLD_HPBAR control only
HPBAR_QSTEP = (0x0807D9BA, bytes.fromhex("cef1b5fd"), bytes.fromhex("00000000"))


def instant_hp(data):
    if os.environ.get("CM_NO_INSTANTHP") == "1":
        return False
    old = os.environ.get("CM_OLD_HPBAR") == "1"
    o = HPBAR_SITE - 0x08000000
    assert bytes(data[o:o + len(HPBAR_ORIG)]) == HPBAR_ORIG, "MoveBattleBar's HP step not at %08X" % HPBAR_SITE
    data[o:o + len(HPBAR_NEW)] = HPBAR_OLD_NEW if old else HPBAR_NEW
    if not old:
        a, b, n = HPBAR_QSTEP
        q = a - 0x08000000
        assert bytes(data[q:q + 4]) == b, "CalcNewBarValue's division not at %08X" % a
        data[q:q + 4] = n
    return True


def anim_default(data):
    if os.environ.get("CM_NO_ANIMDEFAULT") == "1":
        return False
    o = ANIM_DEFAULT_FN - 0x08000000
    assert bytes(data[o:o + len(ANIM_DEFAULT_ORIG)]) == ANIM_DEFAULT_ORIG, "SetDefaultOptions not at %08X" % ANIM_DEFAULT_FN
    data[o:o + len(ANIM_DEFAULT_NEW)] = ANIM_DEFAULT_NEW
    return True


# --- EXP rate (QoL, user 2026-10-29; ../game_plans/EXP_RATE_PLAN.md) ---
# src/character_mode.c "EXP rate" has the design. Everything here is in every build (CM on or off).
EXPRATE_ADDR = 0x0967C000            # relocated START table + strings; base 0xFF, nothing points into it
EXPRATE_SCRIPT_ADDR = EXPRATE_ADDR + 0x100   # the chooser script (src/character_mode.c CM_StartMenuExpRate)
EXPRATE_BL_SITE = 0x0809562E         # Cmd_getexp: bl ApplyExperienceMultipliers(&gBattleMoveDamage, mon, fainted)
EXPRATE_BL_ORIG = bytes.fromhex("13f063fd")
APPLY_EXP_MULTIPLIERS = 0x080A90F8
# The last 8 bytes of the dead IsRemovingLastPartyMon (its literal pool; verify_artifacts section 20 shows nothing
# points, BLs or pc-loads into 0x081DD640..0x081DD653). 1.3 MB from the getexp BL.
EXPRATE_VENEER_ADDR = 0x081DD64C
EXPRATE_VENEER_ORIG = bytes.fromhex("b6be0102b5be0102")
START_ITEMS = 0x08CF0CBC             # sStartMenuItems: 16 x {text, callback}; Exit = 7, DexNav = 14, Quests = 15
START_ITEMS_COUNT = 16
START_ITEMS_LITS = (0x0821BC08, 0x0821BEFC)   # PrintStartMenuActions, HandleStartMenuInput
MENU_ACTION_EXPRATE = 16
FLAG_SYS_POKEMON_GET_EXTRAS = 0x860   # BuildNormalStartMenu shows the Pokemon row on it (ROUTINE_MAP "EXP rate")
EXTRAS_REPORT = {}
# BuildNormalStartMenu (0x0821B594) inlines AddStartMenuAction; its tail appends Name (4), Save (5), Option (6).
# Rewritten in place to append 4, 5, 6, 16 (r4 = sCurrentStartMenuActions, r3 = count, r5 = &count).
START_BUILD_TAIL = 0x0821B5D8
START_BUILD_ORIG = bytes.fromhex("04220521e2545a1c1206120ea1549a1c1206120e013103332b70a154")
# HandleStartMenuInput (A pressed): after `str r3,[gMenuCallback]` (r3 = the row's callback, r5 =
# sCurrentStartMenuActions, r6 = &sStartMenuCursorPos) it fades to black unless the callback is Exit/Save/Debug/
# Retire/Pyramid retire (5 literals at 0x0821BF08..0x0821BF18). Rewritten in place with the same five compares plus
# "the row is action 16", so the EXP rate row opens over the field.
START_INPUT_SITE = 0x0821BE54
START_INPUT_ORIG = bytes.fromhex("2c4a9a1a511e8a412b49591a481e814111402a4a9a1a501e82410a40"
                                 "2849591a481e81411142d7d0264a9342d4d00021012029f71bf9cfe7")
START_INPUT_SKIP = 0x0821BE2C        # return FALSE
START_INPUT_NOFADE_LITS = (0x0821BF08, 0x0821BF0C, 0x0821BF10, 0x0821BF14, 0x0821BF18)
FADE_SCREEN = 0x081450C0


def _t_ldr_pc(rd, at, lit):
    imm = lit - ((at + 4) & ~3)
    assert imm % 4 == 0 and 0 <= imm < 1024, (hex(at), hex(lit))
    return struct.pack("<H", 0x4800 | rd << 8 | imm >> 2)


def _t_beq(at, to):
    off = to - (at + 4)
    assert off % 2 == 0 and -256 <= off < 256, (hex(at), hex(to))
    return struct.pack("<H", 0xD000 | ((off >> 1) & 0xFF))


def _t_b(at, to):
    off = to - (at + 4)
    assert off % 2 == 0 and -2048 <= off < 2048, (hex(at), hex(to))
    return struct.pack("<H", 0xE000 | ((off >> 1) & 0x7FF))


def exp_rate(data, syms, cm, splice):
    """Every build. Returns a one-line summary."""
    def at(a, n):
        return bytes(data[a - 0x08000000:a - 0x08000000 + n])

    def put(a, b):
        data[a - 0x08000000:a - 0x08000000 + len(b)] = b

    # 1. multiply: veneer + the getexp BL
    assert at(EXPRATE_VENEER_ADDR, 8) == EXPRATE_VENEER_ORIG and EXPRATE_VENEER_ADDR % 4 == 0
    put(EXPRATE_VENEER_ADDR, struct.pack("<HHI", 0x4B00, 0x4718, syms["CM_ApplyExpMultipliers"] | 1))
    assert at(EXPRATE_BL_SITE, 4) == EXPRATE_BL_ORIG == thumb_bl(EXPRATE_BL_SITE, APPLY_EXP_MULTIPLIERS)
    put(EXPRATE_BL_SITE, thumb_bl(EXPRATE_BL_SITE, EXPRATE_VENEER_ADDR))

    # 2. data block: chooser script, its strings, the START table with row 16
    # 2026-11-11 (QoL round 2 item 3, user: heal + PC anywhere as a START row, every save, no limit): the row is
    # "Extras". With FLAG_SYS_POKEMON_GET it first shows Exp. Rate / Heal party / PC; without it (and in the
    # CM_NO_EXTRAS control) it goes straight to the rate chooser, as before.
    t_row = enc_text("Extras", cm)
    t_msg = enc_text("Battle EXP rate?", cm)
    t_extra = [enc_text(x, cm) for x in ("Exp. Rate", "Heal party", "PC")]
    t_healed = enc_text("Your party was healed.", cm)
    t_items = [enc_text(x, cm) for x in ("x0.5", "x1", "x1.5", "x2", "x3")]
    table_addr = EXPRATE_ADDR                                  # 17 x 8, word-aligned
    blob = bytearray(b"\0" * (8 * (START_ITEMS_COUNT + 1)))
    strs = {}
    for name, b in ([("row", t_row), ("msg", t_msg), ("healed", t_healed)] + [(f"i{i}", b) for i, b in enumerate(t_items)]
                    + [(f"x{i}", b) for i, b in enumerate(t_extra)]):
        strs[name] = EXPRATE_ADDR + len(blob)
        blob += b
    assert len(blob) <= EXPRATE_SCRIPT_ADDR - EXPRATE_ADDR, len(blob)
    blob += b"\xff" * (EXPRATE_SCRIPT_ADDR - EXPRATE_ADDR - len(blob))
    script_addr = EXPRATE_ADDR + len(blob)
    assert script_addr == EXPRATE_SCRIPT_ADDR, (hex(script_addr), hex(EXPRATE_SCRIPT_ADDR))
    rate = (op_callnative(syms["CM_ExpRatePrep"] | 1)
            + bytes([0x67]) + struct.pack("<I", strs["msg"]) + bytes([0x66])    # message; waitmessage
            + bytes([0xE3]) + struct.pack("<HH", 0, 0) + bytes([0, 0xFF, 0]) + struct.pack("<H", 0x8000)
            + bytes([0xFF, 5]) + b"".join(struct.pack("<I", strs[f"i{i}"]) for i in range(5))
            + op_callnative(syms["CM_ExpRateSet"] | 1)
            + bytes([0x68]) + op_releaseall() + op_end())                    # closemessage
    # heal: the game's own special 0 (HealPlayerParty), then a message. pc: special 0x3F + waitstate, then the same
    # party sweep the two vanilla PC scripts got (an off-roster withdrawal goes back to the box).
    heal = (bytes([0x25, 0x00, 0x00, 0x67]) + struct.pack("<I", strs["healed"]) + bytes([0x66, 0x6D, 0x68])
            + op_releaseall() + op_end())
    pc = (bytes([0x25, 0x3F, 0x00, 0x27]) + op_callnative(syms["CM_SweepPartyToPCNative"] | 1)
          + op_releaseall() + op_end())

    def head(a_rate, a_heal, a_pc):
        if os.environ.get("CM_NO_EXTRAS") == "1":            # control: the rate chooser only
            return op_lockall() + op_goto(a_rate)
        return (op_lockall() + op_checkflag(FLAG_SYS_POKEMON_GET_EXTRAS) + op_goto_if(0, a_rate)
                + op_dynmultichoice(0xFF, [strs[f"x{i}"] for i in range(3)])
                + op_compare(0x800D, 0) + op_goto_if(1, a_rate)
                + op_compare(0x800D, 1) + op_goto_if(1, a_heal)
                + op_compare(0x800D, 2) + op_goto_if(1, a_pc)
                + op_releaseall() + op_end())
    n_head = len(head(0, 0, 0))
    a_rate = script_addr + n_head
    a_heal, a_pc = a_rate + len(rate), a_rate + len(rate) + len(heal)
    blob += head(a_rate, a_heal, a_pc) + rate + heal + pc
    EXTRAS_REPORT.update(script=script_addr, rate=a_rate, heal=a_heal, pc=a_pc, end=script_addr + n_head + len(rate) + len(heal) + len(pc))
    items = at(START_ITEMS, 8 * START_ITEMS_COUNT)
    for i in range(START_ITEMS_COUNT):
        t, f = struct.unpack_from("<II", items, 8 * i)
        assert 0x08000000 <= t < 0x0A000000 and f & 1, f"sStartMenuItems[{i}] = {t:#x}, {f:#x}"
    blob[0:8 * START_ITEMS_COUNT] = items
    blob[8 * START_ITEMS_COUNT:8 * START_ITEMS_COUNT + 8] = struct.pack("<II", strs["row"],
                                                                       syms["CM_StartMenuExpRate"] | 1)
    splice(EXPRATE_ADDR, bytes(blob), "EXP rate block")
    for lit in START_ITEMS_LITS:
        assert struct.unpack_from("<I", data, lit - 0x08000000)[0] == START_ITEMS, hex(lit)
        struct.pack_into("<I", data, lit - 0x08000000, table_addr)

    # 3. BuildNormalStartMenu's tail: append 4, 5, 6, 16
    assert at(START_BUILD_TAIL, len(START_BUILD_ORIG)) == START_BUILD_ORIG
    tail = struct.pack("<11H", 0x18E4, 0x2204, 0x7022, 0x2205, 0x7062, 0x2206, 0x70A2,
                       0x2200 | MENU_ACTION_EXPRATE, 0x70E2, 0x3304, 0x702B)
    tail += b"\xc0\x46" * ((len(START_BUILD_ORIG) - len(tail)) // 2)
    assert len(tail) == len(START_BUILD_ORIG)
    put(START_BUILD_TAIL, tail)

    # 4. HandleStartMenuInput: no fade for action 16
    assert at(START_INPUT_SITE, len(START_INPUT_ORIG)) == START_INPUT_ORIG
    lits = [struct.unpack_from("<I", data, a - 0x08000000)[0] for a in START_INPUT_NOFADE_LITS]
    assert lits == [0x0821C0C5, 0x0821C065, 0x0821C0ED, 0x0821C10D, 0x0821C189], [hex(x) for x in lits]
    code, pc = bytearray(), START_INPUT_SITE

    def emit(b):
        nonlocal pc
        code.extend(b)
        pc += len(b)
    emit(struct.pack("<3H", 0x7831, 0x5C69, 0x2900 | MENU_ACTION_EXPRATE))   # ldrb r1,[r6]; ldrb r1,[r5,r1]; cmp r1,#16
    emit(_t_beq(pc, START_INPUT_SKIP))
    for lit in START_INPUT_NOFADE_LITS:
        emit(_t_ldr_pc(2, pc, lit))
        emit(struct.pack("<H", 0x4293))                                        # cmp r3, r2
        emit(_t_beq(pc, START_INPUT_SKIP))
    emit(struct.pack("<2H", 0x2100, 0x2001))                                   # movs r1,#0; movs r0,#1
    emit(thumb_bl(pc, FADE_SCREEN))
    emit(_t_b(pc, START_INPUT_SKIP))
    code += b"\xc0\x46" * ((len(START_INPUT_ORIG) - len(code)) // 2)
    assert len(code) == len(START_INPUT_ORIG)
    put(START_INPUT_SITE, bytes(code))
    return (f"getexp BL @ {EXPRATE_BL_SITE:#x} -> veneer {EXPRATE_VENEER_ADDR:#x} -> "
            f"{syms['CM_ApplyExpMultipliers'] | 1:#x}; START row {MENU_ACTION_EXPRATE} (table {table_addr:#x}), "
            f"script @ {script_addr:#x}" + (" [CONTROL: rate ignored]" if os.environ.get("CM_NO_EXPRATE") == "1" else ""))


def egg_relearner(data, syms, count_fn, list_site, gmrm):
    """QoL 2026-10-17: GetNumberOfRelearnableMoves -> CM_NumRelearnable at its entry; its dead body holds the veneer the
    relearner list site (CreateLearnableMovesList's BL to GetMoveRelearnerMoves) now calls: CM_RelearnerMoves."""
    if os.environ.get("CM_NO_EGGRELEARN") == "1":
        return False
    o = count_fn - 0x08000000
    assert count_fn % 4 == 0 and data[o + 1] == 0xB5, "GetNumberOfRelearnableMoves entry %08X is not a push" % count_fn
    data[o:o + 8] = struct.pack("<HHI", 0x4B00, 0x4718, syms["CM_NumRelearnable"] | 1)        # ldr r3,[pc]; bx r3
    v = count_fn + 8
    data[v - 0x08000000:v - 0x08000000 + 12] = struct.pack("<HHHHI", 0x4B01, 0x4718, 0x46C0, 0x46C0, syms["CM_RelearnerMoves"] | 1)
    s = list_site - 0x08000000
    assert bytes(data[s:s + 4]) == thumb_bl(list_site, gmrm), "list site %08X does not BL GetMoveRelearnerMoves" % list_site
    data[s:s + 4] = thumb_bl(list_site, v)
    return True


# QoL C11/C16 (2026-11-07): the starter kit for every new game. Lazarus's rewritten NewGameInitData ends with
# `bl 0x0818E8C4` at 0x08189842 -> an 8-byte veneer at GetNumberOfRelearnableMoves+0x20 (that function's entry is
# replaced by egg_relearner, which uses +0x00..+0x13, so its body is dead; nothing branches in from outside) ->
# CM_NewGameKit, which makes the original call first. Needs egg_relearner (else the body is live): the
# CM_NO_EGGRELEARN control build and CM_NO_STARTKIT=1 (the kit's own control) leave the BL alone.
KIT_BL_SITE, KIT_BL_ORIG_TARGET = 0x08189842, 0x0818E8C4
KIT_VENEER_ADDR = 0x081C73D0 + 0x20


def starter_kit(data, syms, relearner_on):
    if os.environ.get("CM_NO_STARTKIT") == "1" or not relearner_on:
        return False
    s, v = KIT_BL_SITE - 0x08000000, KIT_VENEER_ADDR - 0x08000000
    assert bytes(data[s:s + 4]) == thumb_bl(KIT_BL_SITE, KIT_BL_ORIG_TARGET), "NewGameInitData's last BL moved"
    assert KIT_VENEER_ADDR % 4 == 0
    data[v:v + 8] = struct.pack("<HHI", 0x4B00, 0x4718, syms["CM_NewGameKit"] | 1)            # ldr r3,[pc]; bx r3
    data[s:s + 4] = thumb_bl(KIT_BL_SITE, KIT_VENEER_ADDR)
    return True


EGG_COUNT_FN, EGG_LIST_SITE, EGG_GMRM = 0x081C73D0, 0x08181CBC, 0x081C71E8   # QoL 2026-10-17 (symmatch vs expansion; see the shim)
FREE_TUTOR_GATE, FREE_TUTOR_BP_CONFIRM, FREE_TUTOR_TEXT = 0x82b3865, 0x8319d08, 0x9ff0000   # QoL 2026-10-17
# Move best-version (2026-11-23): the live gMovesInfo (260 literal refs), 52-byte MoveInfo; priority nibble = byte 20 low,
# additionalEffects pointer at +36; new effect arrays go in the free-tutor text block after the text (+0x100, 0x300 B).
MOVE_TABLE = 0x088cfac8
MOVE_GEOM = dict(stride=52, pri=(20, 0), effptr=36, neff=(20, 18), alloc=(FREE_TUTOR_TEXT + 0x100, 0x300))


# ---- Solo Mode (2026-12-05; rulings ../game_plans/SOLO_MODE_PLAN.md section 0; design + hooks: src/solo_mode.c) -------
# A separate unit at SOLO_ADDR + its tables (tools/character_mode/data/solo_tables.json, made by the donor tool
# emit_solo_tables.py) + the pre-script. The CM shim is not touched: Solo retargets hook WORDS that point at the shim
# (special 0x222, the catch veneer's literal, the catch / gift trampoline's literal, the 112 native-give operands) and the
# engine's battle words, and the desk's branch-0 pointer goes to the pre-script, which goes on to CM's confirm script.
# Newest tier: CM_NO_SOLO=1 builds build/lazarus_cm_nosolo.gba = the previous release byte for byte, and every older
# tier's control (CM_NO_MOVEBEST / BEHAVIOUR / LEGACY / COMPAT / LEGACY_FORMS / LEGACY_EFFECTS) leaves Solo out too, so each
# still equals its own previous release. The older checkers see the shipping ROM through
# tools/tests/check_solo.py solo_off_view().
SOLO_ADDR = 0x09740000          # code; free in the base ROM (the 0x0967C190.. 0xFF run), clear of the test ROMs' 0x0970xxxx
SOLO_CODE_MAX = 0x2000
SOLO_DATA_ADDR = 0x09742000     # family / numbers / first / entries / labels
SOLO_SCRIPT_ADDR = 0x0974A000   # the pre-script + its texts
VAR_SOLO, VAR_SOLO_HI, VAR_SOLO_LO = 0x40E2, 0x40E3, 0x40E5
SOLO_CB2_INITBATTLE = 0x0807F80D
SOLO_INIT_REFS = (0x080811B8, 0x080AAFB8, 0x080AB050, 0x080ABEB4, 0x080AFC8C, 0x080E6F68, 0x080E70F0, 0x0814BE5C,
                  0x081FBB0C, 0x08241E9C)   # every aligned literal of CB2_InitBattle in the base ROM (pinned)
SOLO_FREERESET = 0x08087771
# HandleEndTurn_FinishBattle's pool word, and the hack's own battle main func at 0x08087831 (if gMain.callback2 is
# 0x08080FD5: gBattleMainFunc = FreeResetData...): both end a battle, both merge the family copy back
SOLO_FINISH_LITS = (0x08087764, 0x08087850)
# Solo gifts (2026-12-08 ruling): gSpecials[0xBB] GiveEggFromDaycare (table 0x0828CBF4 = special 0x222's slot - 0x888;
# EggHatch is 0xC5, the reference's -10 rule; the entry is a thunk to _GiveEggFromDaycare(sb1 + 0x30AC)) -> CM_SoloGiveEgg;
# each in-game trade wrapper's final `goto <resume>` operand -> a Solo stub (callnative CM_SoloTradeToPC; goto <resume>).
SOLO_SPECIAL_EGG_OFF, SOLO_GIVE_EGG = 0x28CEE0, 0x080FC489
# the live layers' negative controls (2026-12-10): own ROM + report names, so they never overwrite the shipping build's
SOLO_CTL_SUFFIX = ("_oldgifts" if os.environ.get("CM_SOLO_OLD_GIFTS") == "1" else "") + \
    ("_oldtwo" if os.environ.get("CM_SOLO_OLD_TWO") == "1" else "") + \
    ("_oldevo" if os.environ.get("CM_SOLO_OLD_EVO") == "1" else "")   # Solo evolution layer's control (2026-12-20)
SOLO_TIER_CONTROLS = ("CM_NO_SOLO", "CM_NO_MOVEBEST", "CM_NO_BEHAVIOUR", "CM_NO_LEGACY", "CM_NO_COMPAT",
                      "CM_NO_LEGACY_FORMS", "CM_NO_LEGACY_EFFECTS")


def beh3_off():
    """Behaviour round 3 left out: its own control, or any older tier's control (they pin earlier releases)."""
    return os.environ.get("CM_NO_BEH3") == "1" or not solo_on()


def solo_on():
    return not any(os.environ.get(k) == "1" for k in SOLO_TIER_CONTROLS)


def solo_mode(data, syms, splice, cm, native_sites, hooks):
    """Returns a report dict, or None when a control leaves Solo out."""
    if not solo_on():
        return None
    t = json.loads((CM / "data" / "solo_tables.json").read_text())
    nsp = t["nsp"]
    assert nsp == 1561 and t["label_stride"] == 18, (nsp, t["label_stride"])
    blobs = [(k, bytes.fromhex(t[k])) for k in ("family", "nums", "first", "species", "labels")]
    addr, at = {}, SOLO_DATA_ADDR
    for k, b in blobs:
        at = (at + 3) & ~3
        addr[k] = at
        at += len(b)
    assert at <= SOLO_SCRIPT_ADDR, "Solo tables overrun the pre-script"
    obj, elf, binf = (BUILD / ("solo_mode" + SOLO_CTL_SUFFIX + e) for e in (".o", ".elf", ".bin"))
    subprocess.run(["arm-none-eabi-gcc", "-c", "-mthumb", "-mcpu=arm7tdmi", "-O2", "-ffreestanding", "-fno-builtin",
                    "-fno-jump-tables", "-Wall", "-Werror",
                    f"-DVAR_SOLO={VAR_SOLO:#x}", f"-DVAR_SOLO_HI={VAR_SOLO_HI:#x}", f"-DVAR_SOLO_LO={VAR_SOLO_LO:#x}",
                    f"-DNUM_SPECIES={nsp}", f"-DSOLO_COUNT={t['count']}",
                    f"-DSOLO_FAMILY_ADDR={addr['family']:#x}", f"-DSOLO_NUMS_ADDR={addr['nums']:#x}",
                    f"-DSOLO_FIRST_ADDR={addr['first']:#x}", f"-DSOLO_SPECIES_ADDR={addr['species']:#x}",
                    f"-DSOLO_LABELS_ADDR={addr['labels']:#x}",
                    f"-DSHIM_DISPATCH={hooks['dispatch']:#x}", f"-DSHIM_GIVE_GATE={hooks['gate']:#x}",
                    f"-DSHIM_GIVE_NATIVE={hooks['native']:#x}", f"-DSHIM_CATCH_STUB={syms['CM_CatchOddsStub'] | 1:#x}",
                    *(["-DCM_SOLO_OLD_EVO"] if os.environ.get("CM_SOLO_OLD_EVO") == "1" else []),   # negative control
                    *(["-DCM_SOLO_OLD_GIFTS"] if os.environ.get("CM_SOLO_OLD_GIFTS") == "1" else []),   # negative control
                    *(["-DCM_SOLO_OLD_TWO"] if os.environ.get("CM_SOLO_OLD_TWO") == "1" else []),       # negative control
                    "-o", str(obj), str(ROOT / "src" / "solo_mode.c")], check=True)
    libgcc = subprocess.run(["arm-none-eabi-gcc", "-mthumb", "-mcpu=arm7tdmi", "-print-libgcc-file-name"],
                            check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run(["arm-none-eabi-ld", "-Ttext", f"{SOLO_ADDR:#x}", "--entry", "CM_SoloDispatch",
                    "-o", str(elf), str(obj), libgcc], check=True)
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", str(elf), str(binf)], check=True)
    code = binf.read_bytes()
    assert len(code) <= SOLO_CODE_MAX, f"solo code {len(code)} B > {SOLO_CODE_MAX}"
    nm = subprocess.run(["arm-none-eabi-nm", str(elf)], check=True, capture_output=True, text=True).stdout
    s = {m.group(2): int(m.group(1), 16) | 1 for m in re.finditer(r"^([0-9a-f]+) [Tt] (\w+)$", nm, re.M)}
    for need in ("CM_SoloDispatch", "CM_SoloCatchOddsStub", "CM_SoloGiveGate", "CM_SoloGiveNative", "CM_CB2_InitBattle",
                 "CM_SoloFinishBattle", "CM_SoloPushForms", "CM_SoloCommit", "CM_SoloStash", "CM_SoloSpecies"):
        assert need in s, f"missing Solo symbol {need}"
    splice(SOLO_ADDR, code, "Solo code")
    for k, b in blobs:
        splice(addr[k], b, f"Solo {k}")

    def retarget(off, old, new, what):
        cur = struct.unpack_from("<I", data, off)[0]
        assert cur == old, f"Solo {what} @ {off + 0x08000000:#x}: {cur:#x} != {old:#x}"
        struct.pack_into("<I", data, off, new)

    retarget(SPECIALS_SLOT_222, hooks["dispatch"], s["CM_SoloDispatch"], "special 0x222")
    retarget(CATCH_VENEER_ADDR + 4 - 0x08000000, syms["CM_CatchOddsStub"] | 1, s["CM_SoloCatchOddsStub"], "catch veneer")
    retarget(TRAMPOLINE_ADDR + 4 - 0x08000000, hooks["gate"], s["CM_SoloGiveGate"], "gift trampoline")
    assert len(native_sites) == 112
    for off in native_sites:
        retarget(off, hooks["native"], s["CM_SoloGiveNative"], "native give")
    own = lambda i: SOLO_ADDR <= i + 0x08000000 < SOLO_ADDR + len(code)     # Solo's own calls (long-call literals)
    refs = [i + 0x08000000 for i in range(0, len(data) - 3, 4)
            if struct.unpack_from("<I", data, i)[0] == SOLO_CB2_INITBATTLE and not own(i)]
    assert tuple(refs) == SOLO_INIT_REFS, f"CB2_InitBattle literals {[hex(r) for r in refs]}"
    for a in refs:
        retarget(a - 0x08000000, SOLO_CB2_INITBATTLE, s["CM_CB2_InitBattle"], "CB2_InitBattle word")
    fl = [i + 0x08000000 for i in range(0, len(data) - 3, 4)
          if struct.unpack_from("<I", data, i)[0] == SOLO_FREERESET and not own(i)]
    assert tuple(fl) == SOLO_FINISH_LITS, f"FreeResetData literals {[hex(r) for r in fl]}"
    for a in fl:
        retarget(a - 0x08000000, SOLO_FREERESET, s["CM_SoloFinishBattle"], "battle-end word")

    # The pre-script (the desk's branch 0 lands here; VAR_CM_STARTER is CM_SoloCode's marker):
    #   0xFFFE -> pick: the number's forms (a list even for one), CM_SoloCommit, the message, the party to the PC, the give
    #   0xFFFD -> refused; anything else -> Character Mode's confirm script, unchanged
    t_on = enc_text("Solo Mode is on! Only this Pokémon\nand its family can battle.", cm)
    t_ref = enc_text("Solo Mode cannot be chosen now:\nCharacter Mode or Solo Mode is on.", cm)

    def script(a):
        b = bytearray()
        b += op_compare(VAR_CM_STARTER, 0xFFFE) + op_goto_if(1, a["pick"])
        b += op_compare(VAR_CM_STARTER, 0xFFFD) + op_goto_if(1, a["refused"])
        b += op_goto(SCRIPT_ADDR)
        a["pick_here"] = len(b)
        b += op_setvar(VAR_CM_STARTER, 0)
        b += op_callnative(s["CM_SoloPushForms"])
        b += op_compare(0x800D, 0) + op_goto_if(1, a["end"])
        b += op_dynmultistack(0xFF)
        b += op_callnative(s["CM_SoloCommit"])
        b += op_compare(0x800D, 0) + op_goto_if(1, a["end"])
        b += op_delay(2) + op_loadword(a["t_on"]) + op_callstd(4)
        b += op_callnative(s["CM_SoloStash"])
        b += op_copyvar(0x8000, VAR_SOLO) + op_bufferspecies(0, 0x8000) + op_setvar(0x4001, 0x8000)
        b += op_callnative_give(s["CM_SoloGiveNative"], 0x8000, 5)
        b += op_goto(RECEIVED_MSG_SUB)
        a["refused_here"] = len(b)
        b += op_setvar(VAR_CM_STARTER, 0) + op_delay(2) + op_loadword(a["t_ref"]) + op_callstd(4)
        a["end_here"] = len(b)
        b += op_releaseall() + op_end()
        a["t_on_here"] = len(b)
        b += t_on
        a["t_ref_here"] = len(b)
        b += t_ref
        return b

    ph = dict(pick=0, refused=0, end=0, t_on=0, t_ref=0)
    script(ph)
    ad = {k: SOLO_SCRIPT_ADDR + ph[k + "_here"] for k in ("pick", "refused", "end", "t_on", "t_ref")}
    sc = bytes(script(ad))
    splice(SOLO_SCRIPT_ADDR, sc, "Solo pre-script")
    retarget(BRANCH0_PTR_OFF, SCRIPT_ADDR, SOLO_SCRIPT_ADDR, "desk branch-0 pointer")
    for need in ("CM_SoloGiveEgg", "CM_SoloTradeToPC"):
        assert need in s, f"missing Solo symbol {need}"
    retarget(SOLO_SPECIAL_EGG_OFF, SOLO_GIVE_EGG, s["CM_SoloGiveEgg"], "special 0xBB (GiveEggFromDaycare)")
    # the trade wrappers (CM's blob at TRADE_SCRIPT_ADDR): each ends `special 0x100; special 0x101; waitstate; goto resume`
    tail = bytes([0x25, 0x00, 0x01, 0x25, 0x01, 0x01, 0x27, 0x05])
    blob_off = TRADE_SCRIPT_ADDR - 0x08000000
    blob = bytes(data[blob_off:blob_off + 0x400])
    trade_words, stub_at = [], (SOLO_SCRIPT_ADDR + len(sc) + 3) & ~3
    for j in TRADE_JUNCTIONS:
        resume = 0x08000000 + j + len(TRADE_JUNCTION_BYTES)
        k = blob.find(tail + struct.pack("<I", resume))
        assert k >= 0 and blob.count(tail + struct.pack("<I", resume)) == 1, f"trade wrapper for {j:#x} not found"
        word = blob_off + k + len(tail)
        stub = op_callnative(s["CM_SoloTradeToPC"]) + op_goto(resume)
        splice(stub_at, stub, f"Solo trade stub {j:#x}")
        retarget(word, resume, stub_at, f"trade wrapper resume {j:#x}")
        trade_words.append((word + 0x08000000, stub_at, resume))
        stub_at += (len(stub) + 3) & ~3
    rep = dict(code=len(code), code_addr=hex(SOLO_ADDR), script=hex(SOLO_SCRIPT_ADDR), script_len=len(sc),
               data={k: hex(v) for k, v in addr.items()}, data_end=hex(at), numbers=t["count"], entries=t["entries"],
               vars=[hex(VAR_SOLO), hex(VAR_SOLO_HI), hex(VAR_SOLO_LO)],
               syms={k: hex(v) for k, v in s.items() if k.startswith("CM_")},
               shim={"dispatch": hex(hooks["dispatch"]), "gate": hex(hooks["gate"]), "native": hex(hooks["native"]),
                     "catch_stub": hex(syms["CM_CatchOddsStub"] | 1)},
               native_sites=[hex(x + 0x08000000) for x in native_sites],
               egg_special=[hex(SOLO_SPECIAL_EGG_OFF + 0x08000000), hex(SOLO_GIVE_EGG)],
               trade_words=[[hex(a), hex(b), hex(c)] for a, b, c in trade_words], stubs_end=hex(stub_at))
    (BUILD / ("solo_report%s.json" % SOLO_CTL_SUFFIX)).write_text(json.dumps(rep, indent=1))
    print(f"Solo Mode: {len(code)} B code @ {SOLO_ADDR:#x}, {t['count']} numbers / {t['entries']} entries, "
          f"pre-script {len(sc)} B @ {SOLO_SCRIPT_ADDR:#x}; hooks: special 0x222, catch veneer, gift trampoline, "
          f"{len(native_sites)} native gives, {len(refs)} CB2_InitBattle words, {len(fl)} battle-end words, branch 0, "
          f"egg special, {len(trade_words)} trade wrappers")
    return rep


def main():
    data = bytearray(ROM_IN.read_bytes())
    got = hashlib.sha1(data).hexdigest()
    if got != ROM_SHA1:
        raise SystemExit(f"ROM sha1 mismatch: {got} (expected {ROM_SHA1})")

    cm = load_charmap()
    with open(HERE / "character_mode" / "characters_manifest.json") as f:
        manifest = json.load(f)
    chars = manifest["characters"]
    assert len(chars) == NUM_CHARACTERS, len(chars)  # derived from this file
    bitmaps = (HERE / "character_mode" / "rosters_expanded.bin").read_bytes()
    assert len(bitmaps) == NUM_CHARACTERS * BITMAP_STRIDE, len(bitmaps)
    hidden_bits = (HERE / "character_mode" / "hidden.bin").read_bytes()
    assert len(hidden_bits) == (NUM_CHARACTERS + 7) // 8, len(hidden_bits)
    wildmons = (HERE / "character_mode" / "wildmons.bin").read_bytes()
    assert len(wildmons) % NUM_CHARACTERS == 0, len(wildmons)
    wildmon_stride = len(wildmons) // NUM_CHARACTERS
    assert WILDMONS_ADDR + len(wildmons) <= LEGENDARY_ADDR, \
        f"wildmons run into the legendary pool: {WILDMONS_ADDR + len(wildmons):#x}"
    legendaries = (HERE / "character_mode" / "legendaries.bin").read_bytes()
    assert len(legendaries) % NUM_CHARACTERS == 0, len(legendaries)
    legendary_stride = len(legendaries) // NUM_CHARACTERS
    assert LEGENDARY_ADDR + len(legendaries) <= CM_SPRITE_PTRS_ADDR, \
        f"legendary pool runs into the sprite table: {LEGENDARY_ADDR + len(legendaries):#x}"

    # --- code + starter tables ---
    codes = bytearray()
    seen = {}
    native_codes = {"9RARECANDY", "JUSTCATCH", "WORLDCHAMP", "WATCHPHAUN",
                    "ILOVEALOLA", "ILOVEKALOS", "IWANTMONKE", "ILOVPALDEA",
                    "NEMOSFAVE", "JUSTSHOWME", "WISHINGSTR", "GIMMENUGS",
                    "IMISSJOHTO", "MASKEDOGRE", "LEGENDSZA", "HOUSESTARK",
                    "DRESSUP", "HYLIANFIT", "WILDNATURE", "PORTABLEPC",
                    "MOSEY", "BATTLEPASS"} | {f"MONO{t}" for t in
                    ("BUG","DARK","DRAGN","ELECT","FAIRY","FIGHT","FIRE","FLYIN",
                     "GHOST","GRASS","GROUN","ICE","NORML","POISN","PSYCH","ROCK",
                     "STEEL","WATER")}
    starters = []
    typed_codes = []
    for c in chars:
        code = code_for(c["character"])
        key = code.upper()
        assert 1 <= len(code) <= 10, (c["character"], code)
        assert key not in seen, f"code collision: {code} ({c['character']} vs {seen[key]})"
        assert key not in native_codes, f"clashes with native code: {code}"
        seen[key] = c["character"]
        typed_codes.append(code)
        enc = enc_text(code, cm)
        assert len(enc) <= CODE_LEN
        codes += enc + b"\xFF" * (CODE_LEN - len(enc))
        if c.get("has_signature") and c.get("signature_id"):
            sig = c["signature_id"]
        elif c["roster_species_ids"]:
            sig = c["roster_species_ids"][0]
        else:
            # Empty roster (the 2026-07-25 audit produced 17 of them once this
            # ROM's curated dex was applied). The record exists only to keep
            # every later character's index stable, and the threshold hides it,
            # so no code can select it. SPECIES_NONE also reads as "nothing to
            # give" to the confirm script, which branches on VAR_CM_STARTER == 0.
            assert c["hidden"], f"{c['character']}: empty roster but selectable"
            sig = 0
        starters.append(sig)
    starters_blob = b"".join(struct.pack("<H", s) for s in starters)

    # off-roster debug species for CMDBGGIVE2: wild-obtainable, off char 1's roster
    enc_json = json.loads((HERE / "character_mode" / "encounters.json").read_text())
    sp_table = json.loads((HERE / "character_mode" / "rom_species_table.json").read_text())
    name_to_id = {v: int(k) for k, v in sp_table["species"].items()}
    wild_ids = sorted(name_to_id[n] for n in enc_json["wild"] if n in name_to_id)
    assert wild_ids, "no wild species resolved"
    bm0 = bitmaps[0:BITMAP_STRIDE]
    def on0(sp): return (bm0[sp >> 3] >> (sp & 7)) & 1
    dbg_give2 = next(sp for sp in wild_ids if not on0(sp))
    give2_name = sp_table["species"][str(dbg_give2)]
    print(f"CMDBGGIVE2 species (off-roster for {chars[0]['character']}): "
          f"{dbg_give2} ({give2_name})")

    # --- 1. compile shim ---
    BUILD.mkdir(exist_ok=True)
    obj = BUILD / "character_mode.o"
    elf = BUILD / "character_mode.elf"
    binf = BUILD / "character_mode.bin"
    subprocess.run(["arm-none-eabi-gcc", "-c", "-mthumb", "-mcpu=arm7tdmi",
                    *(["-DCM_OLD_GIFTGATE"] if os.environ.get("CM_OLD_GIFTGATE") == "1" else []),   # control (2026-11-20): count-only gift gate
                    *(["-DCM_NO_ANYLEVEL"] if os.environ.get("CM_NO_ANYLEVEL") == "1" else []),   # test control (QoL A2)
                    *(["-DCM_TEST_NO_EGG"] if os.environ.get("CM_TEST_NO_EGG") == "1" else []),   # test only (QoL A2)
                    *(["-DCM_NO_EXPRATE"] if os.environ.get("CM_NO_EXPRATE") == "1" else []),     # control (EXP rate)
                    f"-DEXPRATE_SCRIPT_ADDR={EXPRATE_SCRIPT_ADDR:#x}",
                    "-O2", "-ffreestanding", "-fno-builtin", "-fno-jump-tables",
                    f"-DCODES_ADDR={CODES_ADDR:#x}",
                    f"-DSTARTERS_ADDR={STARTERS_ADDR:#x}",
                    f"-DBITMAPS_ADDR={BITMAPS_ADDR:#x}",
                    f"-DHIDDEN_ADDR={HIDDEN_ADDR:#x}",
                    f"-DNUM_CHARACTERS={NUM_CHARACTERS}",
                    f"-DDBG_GIVE2_SPECIES={dbg_give2}",
                    f"-DWILDMONS_ADDR={WILDMONS_ADDR:#x}",
                    f"-DMARKER_ADDR={MARKER_ADDR:#x}",
                    *(["-DCM_NO_OFFROSTER"] if os.environ.get("CM_NO_OFFROSTER") == "1" else []),
                    f"-DLEGENDARY_ADDR={LEGENDARY_ADDR:#x}",
                    f"-DLEGENDARY_STRIDE={legendary_stride}",
                    f"-DWILDMON_STRIDE={wildmon_stride}",
                    f"-DTOBIAS_CHAR_ID={TOBIAS_CHAR_ID}",
                    "-o", str(obj), str(ROOT / "src" / "character_mode.c")],
                   check=True)
    libgcc = subprocess.run(["arm-none-eabi-gcc", "-mthumb", "-mcpu=arm7tdmi",
                             "-print-libgcc-file-name"],
                            check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run(["arm-none-eabi-ld", "-Ttext", f"{SHIM_ADDR:#x}",
                    "--entry", "CM_CheatDispatchHook",
                    "-o", str(elf), str(obj), libgcc], check=True)
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", str(elf), str(binf)],
                   check=True)
    shim = binf.read_bytes()
    sym_out = subprocess.run(["arm-none-eabi-nm", str(elf)], check=True,
                             capture_output=True, text=True).stdout
    syms = {m.group(2): int(m.group(1), 16)
            for m in re.finditer(r"^([0-9a-f]+) [Tt] (\w+)$", sym_out, re.M)}
    for need in ("CM_CheatDispatchHook", "CM_GiveMonToPlayerGated",
                 "CM_GiveMonNativeGated", "CM_TradeCheck", "CM_CreateWildMonGated",
                 "CM_CatchOddsStub", "CM_CatchOdds"):
        assert need in syms, f"missing symbol {need}"
    assert len(shim) <= SHIM_MAX, (
        f"shim too big: {len(shim)} > {SHIM_MAX} -- it would run into "
        f"SCRIPT_ADDR {SCRIPT_ADDR:#x}")

    # --- 1b. compile the mugshot renderer (separate unit + link address; see
    # the CM_MUGSHOT_ADDR comment). Both entry points are resolved from the
    # linked ELF rather than assumed to be in source order -- gcc is free to
    # emit them either way and the `callnative` operands must be exact. ---
    mobj = BUILD / "character_sprite.o"
    melf = BUILD / "character_sprite.elf"
    mbin = BUILD / "character_sprite.bin"
    subprocess.run(["arm-none-eabi-gcc", "-c", "-mthumb", "-mcpu=arm7tdmi",
                    "-O2", "-ffreestanding", "-fno-builtin", "-Wall", "-Wextra",
                    f"-DSPRITE_PTRS_ADDR={CM_SPRITE_PTRS_ADDR:#x}",
                    f"-DNUM_CHARACTERS={NUM_CHARACTERS}",
                    "-o", str(mobj), str(ROOT / "src" / "character_sprite.c")],
                   check=True)
    subprocess.run(["arm-none-eabi-ld", "-Ttext", f"{CM_MUGSHOT_ADDR:#x}",
                    "--entry", "CM_ShowCharacterMugshot",
                    "-o", str(melf), str(mobj)], check=True)
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", str(melf), str(mbin)],
                   check=True)
    mugshot = mbin.read_bytes()
    msym = subprocess.run(["arm-none-eabi-nm", str(melf)], check=True,
                          capture_output=True, text=True).stdout

    def mugshot_sym(name):
        m = re.search(rf"^([0-9a-f]+) [Tt] {name}$", msym, re.M)
        assert m, f"{name} not found in:\n{msym}"
        a = int(m.group(1), 16)
        assert CM_MUGSHOT_ADDR <= a < CM_MUGSHOT_ADDR + len(mugshot), \
            f"{name} at {a:#x} outside the spliced blob"
        return a | 1                    # callnative operands carry the Thumb bit

    SHOW_MUGSHOT = mugshot_sym("CM_ShowCharacterMugshot")
    HIDE_MUGSHOT = mugshot_sym("CM_HideCharacterMugshot")

    # --- roster display: row pusher + callback set 2 (src/roster_display.c) ---
    roster_roots = (CM / "roster_roots.bin").read_bytes()
    assert _ROOTS_MANIFEST["characters"] == NUM_CHARACTERS, (
        "roster_roots.bin was emitted for %d characters, this build has %d -- "
        "re-run emit_roster_roots.py" % (_ROOTS_MANIFEST["characters"], NUM_CHARACTERS))
    assert len(roster_roots) == _ROOTS_MANIFEST["blob_size_bytes"]
    robj, relf, rbin = BUILD / "roster_display.o", BUILD / "roster_display.elf", BUILD / "roster_display.bin"
    subprocess.run(["arm-none-eabi-gcc", "-c", "-mthumb", "-mcpu=arm7tdmi",
                    "-O2", "-ffreestanding", "-fno-builtin", "-Wall", "-Wextra",
                    f"-DNUM_CHARACTERS={NUM_CHARACTERS}",
                    f"-DROSTER_ROOTS_ADDR={ROSTER_ROOTS_ADDR:#x}",
                    f"-DROSTER_ROOTS_OFF={ROSTER_ROOTS_OFF}",
                    f"-DROSTER_NAMES_ADDR={ROSTER_NAMES_ADDR:#x}",
                    f"-DROSTER_NAME_STRIDE={ROSTER_NAME_STRIDE}",
                    "-o", str(robj), str(ROOT / "src" / "roster_display.c")], check=True)
    subprocess.run(["arm-none-eabi-ld", "-Ttext", f"{ROSTER_MENU_ADDR:#x}",
                    "--entry", "CM_RosterPushRows",
                    "-o", str(relf), str(robj)], check=True)
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", str(relf), str(rbin)], check=True)
    roster_menu = rbin.read_bytes()
    assert ROSTER_MENU_ADDR + len(roster_menu) <= ROSTER_SCRIPT_ADDR, (
        f"roster display code ({len(roster_menu)} B) runs into the desk scripts")
    # Header names, fixed stride, indexed by table index (VAR_CM_CHAR - 1).
    _names_bin = (CM / "names.bin").read_bytes()
    _cm_chars = json.loads((CM / "characters_manifest.json").read_text())["characters"]
    assert len(_cm_chars) == NUM_CHARACTERS
    roster_names = bytearray()
    for _c in _cm_chars:
        _nm = _names_bin[_c["name_offset"]:_names_bin.index(b"\xff", _c["name_offset"])]
        assert len(_nm) < ROSTER_NAME_STRIDE, (_c["character"], len(_nm))
        roster_names += _nm + b"\xff" * (ROSTER_NAME_STRIDE - len(_nm))
    rsym = subprocess.run(["arm-none-eabi-nm", str(relf)], check=True,
                          capture_output=True, text=True).stdout

    def roster_sym(name):
        m = re.search(rf"^([0-9a-f]+) [Tt] {name}$", rsym, re.M)
        assert m, f"{name} not found in:\n{rsym}"
        a = int(m.group(1), 16)
        assert ROSTER_MENU_ADDR <= a < ROSTER_MENU_ADDR + len(roster_menu), \
            f"{name} at {a:#x} outside the spliced blob"
        return a | 1

    ROSTER_PUSH = roster_sym("CM_RosterPushRows")
    ROSTER_CALLBACKS = (roster_sym("CM_RosterMenu_OnInit"),
                        roster_sym("CM_RosterMenu_OnSelectionChanged"),
                        roster_sym("CM_RosterMenu_OnDestroy"))
    print(f"roster display: {len(roster_menu)} bytes @ {ROSTER_MENU_ADDR:#x} "
          f"(push {ROSTER_PUSH:#x}, set {ROSTER_CB_SET} = "
          f"{', '.join(f'{c:#x}' for c in ROSTER_CALLBACKS)})")
    print(f"mugshot renderer: {len(mugshot)} bytes @ {CM_MUGSHOT_ADDR:#x} "
          f"(show {SHOW_MUGSHOT:#x}, hide {HIDE_MUGSHOT:#x})")
    print(f"shim: {len(shim)} bytes @ {SHIM_ADDR:#x}; entries: "
          + ", ".join(f"{k}={v:#x}" for k, v in syms.items() if k.startswith("CM_")))

    hook_dispatch = syms["CM_CheatDispatchHook"] | 1
    hook_gate     = syms["CM_GiveMonToPlayerGated"] | 1
    hook_native   = syms["CM_GiveMonNativeGated"] | 1
    hook_trade    = syms["CM_TradeCheck"] | 1
    hook_wild     = syms["CM_CreateWildMonGated"] | 1
    hook_marker   = syms["CM_BattleStringGated"] | 1
    hook_sweep    = syms["CM_SweepPartyToPCNative"] | 1
    hook_pss_guard = syms["CM_PSSLastMonGuard"] | 1
    hook_link_sweep = syms["CM_LinkTradeSweepThenExpand"] | 1

    # --- overworld sprite (2026-10-21, ../game_plans/overworld_sprites.md;
    # Seaglass's design): the data is planned against the BASE ROM (all of it
    # lands in owp.OW_REGIONS, the base ROM's untouched 0xFF tail), then
    # src/ow_sprite.c is linked at OW_CODE_ADDR with the tables' addresses.
    # Spliced at the end (section 4c), each byte re-checked 0xFF. ---
    sys.path.insert(0, str(HERE / "character_mode"))
    import lazarus_ow_player as owp
    (ow_writes, ow_patches, ow_table, ow_ids, ow_nids, ow_ptrs,
     ow_sources) = owp.build(ROM_IN.read_bytes(), chars)
    oobj, oelf, obin = BUILD / "ow_sprite.o", BUILD / "ow_sprite.elf", BUILD / "ow_sprite.bin"
    subprocess.run(["arm-none-eabi-gcc", "-c", "-mthumb", "-mcpu=arm7tdmi",
                    "-O2", "-ffreestanding", "-fno-builtin", "-Wall", "-Wextra",
                    f"-DOW_INFO_TABLE={ow_table:#x}",
                    f"-DOW_IDS={ow_ids:#x}",
                    f"-DNUM_CHARACTERS={NUM_CHARACTERS}",
                    f"-DGET_INFO_RESUME={(owp.GET_INFO + 8) | 1:#x}",
                    f"-DSWEEP_PARTY={hook_sweep:#x}",
                    "-o", str(oobj), str(ROOT / "src" / "ow_sprite.c")], check=True)
    subprocess.run(["arm-none-eabi-ld", "-Ttext", f"{owp.OW_CODE_ADDR:#x}",
                    "--entry", "CM_GetObjectEventGraphicsInfo",
                    "-o", str(oelf), str(oobj)], check=True)
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", str(oelf), str(obin)], check=True)
    ow_code = obin.read_bytes()
    assert len(ow_code) <= owp.OW_CODE_MAX, f"ow_sprite.c grew to {len(ow_code)} B"
    _osym = subprocess.run(["arm-none-eabi-nm", str(oelf)], check=True,
                           capture_output=True, text=True).stdout

    def _ow_sym(name):
        m = re.search(rf"^([0-9a-f]+) [Tt] {name}$", _osym, re.M)
        assert m, f"{name} not found in:\n{_osym}"
        a = int(m.group(1), 16)
        assert owp.OW_CODE_ADDR <= a < owp.OW_CODE_ADDR + len(ow_code), name
        return a | 1

    hook_ow_info = _ow_sym("CM_GetObjectEventGraphicsInfo")
    hook_ow_sweep_refresh = _ow_sym("CM_SweepThenRefresh")
    _ow_off = sum(1 for c in chars if not c.get("hidden"))
    print(f"overworld sprite: {len(ow_code)} B code @ {owp.OW_CODE_ADDR:#x}; "
          f"{sum(1 for v in ow_sources.values() if v == 'sheet')} sheets + "
          f"{sum(1 for v in ow_sources.values() if v == 'native')} native = "
          f"{sum(1 for p in ow_ptrs if p)} infos for {_ow_off} offered, {ow_nids} player ids, "
          f"{sum(len(b) for _, b in ow_writes):,} B data; info table @ {ow_table:#x}")

    # --- 2. confirm script ---
    txt_on  = enc_text("Character Mode is now active!\nOnly roster Pokémon are caught.", cm)
    txt_off = enc_text("Character Mode is now off.", cm)

    # layout: [entry][act][off][txt_on][txt_off] — compute sizes first
    entry_sz = len(op_compare(0, 0) + op_goto_if(5, 0) + op_goto(0))
    # NOTE: RECEIVED_MSG_SUB is a goto-only tail (every path ends in
    # releaseall/end, target 0x083289D9 IS releaseall/end) — it never returns,
    # so everything must happen BEFORE we enter it, and we goto, not call.
    # The mugshot bracket: show before the message, hide after callstd 4
    # returns (it blocks until the player presses A, so the sprite is up for
    # exactly as long as the text). Both are 5 bytes and shift every fixup
    # offset below, so MUG is used there rather than a second literal.
    MUG = len(op_callnative(0))
    act = (op_compare(VAR_CM_STARTER, 0xFFFF) + op_goto_if(1, 0)  # ptr fixed below
           + op_delay(2)
           + op_callnative(SHOW_MUGSHOT)
           + op_loadword(0)  # txt_on ptr fixed below
           + op_callstd(4)
           + op_callnative(HIDE_MUGSHOT)
           + op_copyvar(0x8000, VAR_CM_STARTER)
           + op_bufferspecies(0, 0x8000)
           + op_setvar(0x4001, 0x8000)
           + op_setvar(VAR_CM_STARTER, 0)  # consume the marker before the give
           + op_callnative_give(hook_native, 0x8000, 5)
           # Sweep AFTER the give, never before: beforehand the party holds only
           # the vanilla starter, which is off-roster, and the never-empty rule
           # would keep it and box nothing. See CM_SweepPartyToPCNative.
           # ... then the player takes on the character's look: CM_SweepThenRefresh
           # (src/ow_sprite.c) runs the same sweep first. Same 5 bytes, so the
           # script keeps its length (2026-10-21).
           + op_callnative(hook_ow_sweep_refresh)
           + op_goto(RECEIVED_MSG_SUB))  # fanfare + "received!" + nickname/PC, ends script
    off_h = (op_setvar(VAR_CM_STARTER, 0)
             + op_delay(2) + op_loadword(0)  # txt_off ptr fixed below
             + op_callstd(4) + op_releaseall() + op_end())

    act_addr = SCRIPT_ADDR + entry_sz
    off_addr = act_addr + len(act)
    txt_on_addr = off_addr + len(off_h)
    txt_off_addr = txt_on_addr + len(txt_on)

    script = bytearray()
    script += op_compare(VAR_CM_STARTER, 0)
    script += op_goto_if(5, act_addr)          # != 0 -> we matched something
    script += op_goto(ORIG_INVALID)            # else original invalid-code path
    assert len(script) == entry_sz
    script += act
    script += off_h
    script += txt_on
    script += txt_off
    # fix the two placeholder pointers inside act/off_h
    def fixup(needle_off, addr):
        struct.pack_into("<I", script, needle_off, addr)
    # goto_if EQ ptr inside act: entry_sz + 5(compare) + 2 -> u32
    fixup(entry_sz + 5 + 2, off_addr)
    # loadword ptr inside act: after compare(5) + goto_if(6) + delay(3)
    # + callnative show(MUG), skip "0F 00"
    lw_on_off = entry_sz + 5 + 6 + 3 + MUG + 2
    fixup(lw_on_off, txt_on_addr)
    lw_off_off = entry_sz + len(act) + len(off_h) - (len(op_callstd(4)) + 1 + 1) - 4
    fixup(lw_off_off, txt_off_addr)
    print(f"confirm script: {len(script)} bytes @ {SCRIPT_ADDR:#x}")

    # --- 3. splice payloads ---
    spliced = []

    def splice(rom_addr, payload, label):
        off = rom_addr - 0x08000000
        assert rom_addr + len(payload) <= FREE_END_ROM, f"{label} overruns ROM"
        seg = data[off:off + len(payload)]
        assert all(b == 0xFF for b in seg), f"{label}: target not 0xFF @ {rom_addr:#x}"
        # The 0xFF precondition alone reports an overlap as "target not 0xFF",
        # which reads like a wrong base ROM rather than two blobs colliding --
        # it cost a build when the bitmaps were moved on top of the sprite
        # blobs. Check the regions against each other so the message names both.
        for o_off, o_len, o_label in spliced:
            assert off >= o_off + o_len or off + len(payload) <= o_off, \
                (f"{label} @ {rom_addr:#x} (+{len(payload)}) overlaps "
                 f"{o_label} @ {o_off + 0x08000000:#x} (+{o_len})")
        spliced.append((off, len(payload), label))
        data[off:off + len(payload)] = payload

    splice(SHIM_ADDR, shim, "shim")
    splice(BITMAPS_ADDR, bitmaps, "bitmaps")
    splice(CODES_ADDR, bytes(codes), "codes")
    splice(STARTERS_ADDR, starters_blob, "starters")
    splice(HIDDEN_ADDR, hidden_bits, "hidden bitmap")
    splice(SCRIPT_ADDR, bytes(script), "script")
    splice(WILDMONS_ADDR, wildmons, "wildmons")
    splice(LEGENDARY_ADDR, legendaries, "legendary pool")
    splice(CM_MUGSHOT_ADDR, mugshot, "mugshot renderer")

    # --- roster display: roots blob, relocated callback table, code, scripts ---
    splice(ROSTER_ROOTS_ADDR, roster_roots, "roster roots")
    _dyn_orig_off = DYN_EVENT_TABLE_ORIG - 0x08000000
    _dyn_live = bytes(data[_dyn_orig_off:
                           _dyn_orig_off + DYN_EVENT_ORIG_ENTRIES * DYN_EVENT_ENTRY_SIZE])
    for _w in struct.unpack(f"<{len(_dyn_live) // 4}I", _dyn_live):
        assert 0x08000000 <= _w < 0x0A000000 and _w & 1, (
            f"callback table at {DYN_EVENT_TABLE_ORIG:#x} holds {_w:#x}, not a "
            f"Thumb function pointer -- wrong address or wrong ROM")
    assert DYN_EVENT_SLOTS == ROSTER_CB_SET + 1 == DYN_EVENT_ORIG_ENTRIES + 1
    splice(DYN_EVENT_TABLE_ADDR, _dyn_live + struct.pack("<III", *ROSTER_CALLBACKS),
           "dynmultichoice callback table")
    for _roff in DYN_EVENT_TABLE_REFS:
        _cur = struct.unpack_from("<I", data, _roff)[0]
        assert _cur == DYN_EVENT_TABLE_ORIG, (
            f"callback-table literal {_roff + 0x08000000:#x} holds {_cur:#x}, "
            f"expected {DYN_EVENT_TABLE_ORIG:#x} -- wrong ROM, or already patched")
        struct.pack_into("<I", data, _roff, DYN_EVENT_TABLE_ADDR)
    splice(ROSTER_MENU_ADDR, roster_menu, "roster display code")
    splice(ROSTER_NAMES_ADDR, bytes(roster_names), "roster header names")

    # Pre-entry (the desk's BG pointer lands here) + shared roster block.
    #   checkflag CM; goto_if unset -> the stock desk script, unchanged
    #   lockall; dynmultichoice NONE [View roster, Enter a code]
    #   0 -> roster block; 1 -> the desk right after its yes/no; B -> release
    _o = DESK_AFTER_PROMPT - 0x08000000
    assert bytes(data[_o:_o + len(DESK_AFTER_PROMPT_BYTES)]) == DESK_AFTER_PROMPT_BYTES, (
        f"desk script at {DESK_AFTER_PROMPT:#x} is not `delay 2; loadword "
        f"\"Please enter the code.\"` -- the desk script has moved")
    _t_view = enc_text("View roster", cm)
    _t_code = enc_text("Enter a code", cm)

    def _roster_script(a):
        b = bytearray()
        b += op_checkflag(FLAG_CHARACTER_MODE) + op_goto_if(0, DESK_ORIG_SCRIPT)
        b += op_lockall()
        b += op_dynmultichoice(0xFF, [a["t_view"], a["t_code"]])
        b += op_compare(0x800D, 0) + op_goto_if(1, a["roster"])
        b += op_compare(0x800D, 1) + op_goto_if(1, DESK_AFTER_PROMPT)
        b += op_releaseall() + op_end()                               # B
        a["roster_here"] = len(b)
        b += op_callnative(ROSTER_PUSH)
        b += op_compare(0x800D, 0) + op_goto_if(1, a["roster_end"])   # no rows
        b += op_dynmultistack(ROSTER_CB_SET, ROSTER_LIST_TOP)
        a["roster_end_here"] = len(b)
        b += op_releaseall() + op_end()
        a["t_view_here"] = len(b); b += _t_view
        a["t_code_here"] = len(b); b += _t_code
        return b

    _ph = dict(t_view=0, t_code=0, roster=0, roster_end=0)
    _roster_script(_ph)
    _ra = dict(t_view=ROSTER_SCRIPT_ADDR + _ph["t_view_here"],
               t_code=ROSTER_SCRIPT_ADDR + _ph["t_code_here"],
               roster=ROSTER_SCRIPT_ADDR + _ph["roster_here"],
               roster_end=ROSTER_SCRIPT_ADDR + _ph["roster_end_here"])
    roster_script = bytes(_roster_script(_ra))
    splice(ROSTER_SCRIPT_ADDR, roster_script, "roster display scripts")
    _pat = struct.pack("<I", DESK_ORIG_SCRIPT)
    _all, _i = [], data.find(_pat)
    _own = range(ROSTER_SCRIPT_ADDR - 0x08000000,
                 ROSTER_SCRIPT_ADDR - 0x08000000 + len(roster_script))
    while _i != -1:
        if _i not in _own:          # the pre-entry's own CM-off goto
            _all.append(_i)
        _i = data.find(_pat, _i + 1)
    assert sorted(_all) == sorted(DESK_BG_PTR_OFFS), (
        f"references to the desk script {DESK_ORIG_SCRIPT:#x} are "
        f"{[hex(a) for a in _all]}, expected exactly {[hex(a) for a in DESK_BG_PTR_OFFS]}")
    for _off in DESK_BG_PTR_OFFS:
        struct.pack_into("<I", data, _off, ROSTER_SCRIPT_ADDR)
    print(f"roster display: roots {len(roster_roots)} B @ {ROSTER_ROOTS_ADDR:#x}; "
          f"callback table {DYN_EVENT_SLOTS} slots @ {DYN_EVENT_TABLE_ADDR:#x} "
          f"(was {DYN_EVENT_TABLE_ORIG:#x}, {len(DYN_EVENT_TABLE_REFS)} refs repointed); "
          f"{len(DESK_BG_PTR_OFFS)} desk BG events -> pre-entry @ {ROSTER_SCRIPT_ADDR:#x} "
          f"({len(roster_script)} B)")

    # --- egg-hatch sweep ---
    # The one enforcement hole reachable in ordinary play: eggs are exempt
    # everywhere by design so an egg event cannot block progress, and nothing
    # then looked at what the egg HATCHED INTO. This overlays the hatch
    # script's tail with a goto into a replayed tail that ends by calling the
    # activation sweep -- after the hatch's waitstate, so it sees the finished
    # Pokemon rather than the egg. docs/GIFT_EGGS.md lists the gift eggs this
    # covers; tools/character_mode/egg_hook.py has the RE.
    sys.path.insert(0, str(Path(__file__).resolve().parent / "character_mode"))
    import egg_hook
    egg_entry = struct.unpack_from("<I", data, egg_hook.CALLER_POOL_OFF)[0]
    assert egg_entry == egg_hook.SCRIPT_ENTRY, (
        f"egg-hatch script pointer is {egg_entry:#x}, expected "
        f"{egg_hook.SCRIPT_ENTRY:#x} -- the hatch caller has moved")
    egg_tail, egg_patches = egg_hook.build(EGG_TAIL_ADDR, hook_sweep)
    splice(EGG_TAIL_ADDR, egg_tail, "egg-hatch tail")
    for _eoff, _eorig, _erepl in egg_patches:
        _eseg = bytes(data[_eoff:_eoff + len(_eorig)])
        assert _eseg == _eorig, (
            f"egg splice site {_eoff + 0x08000000:#x} holds {_eseg.hex()}, "
            f"expected {_eorig.hex()} -- wrong ROM, or already patched")
        data[_eoff:_eoff + len(_erepl)] = _erepl
    print(f"egg-hatch sweep: tail {len(egg_tail)} B @ {EGG_TAIL_ADDR:#x}, "
          f"splice @ {egg_hook.SPLICE_ROM_ADDR:#x} -> callnative {hook_sweep:#x}")

    # --- PC-exit sweep ---
    # Enforcement routes off-roster mons INTO the PC and, until 2026-09-06,
    # nothing re-enforced the roster afterwards -- so a mon the catch gate had
    # just boxed could be withdrawn straight back and kept, no exploit required
    # (rowe_parity.md §13.24). The PC is opened from a SCRIPT whose special
    # carries a waitstate, exactly like the egg hatch, so this is the same
    # splice pointed at a different tail: the sweep runs AFTER the waitstate,
    # once the storage UI has closed and the party is whatever the player left.
    # ⚠️ ROWE's Cb2_ExitPSS semantics -- UNDO ON EXIT, not prevention -- and it
    # deliberately does NOT reproduce ROWE's IsRemovingLastAllowedPartyMon.
    # See pc_hook.py's docstring.
    import pc_hook
    for _sr, _sf, _so, _txtoff in pc_hook.SITES:
        _t = struct.unpack_from("<I", data, _txtoff)[0]
        assert _t == pc_hook.PC_TEXT_PTR, (
            f"PC script @{_sr:#x} shows message {_t:#x}, expected "
            f"{pc_hook.PC_TEXT_PTR:#x} -- the PC access script has moved")
    pc_blobs, pc_patches = pc_hook.build(PC_TAIL_ADDR, hook_sweep)
    for _addr, _blob in pc_blobs:
        splice(_addr, _blob, "PC-exit tail")
    for _poff, _porig, _prepl in pc_patches:
        _pseg = bytes(data[_poff:_poff + len(_porig)])
        assert _pseg == _porig, (
            f"PC splice site {_poff + 0x08000000:#x} holds {_pseg.hex()}, "
            f"expected {_porig.hex()} -- wrong ROM, or already patched")
        data[_poff:_poff + len(_prepl)] = _prepl
    print(f"PC-exit sweep: {len(pc_blobs)} tails @ {PC_TAIL_ADDR:#x}, "
          f"splices @ {', '.join(f'{s[0]:#x}' for s in pc_hook.SITES)} "
          f"-> callnative {hook_sweep:#x}")

    # --- Phase 3 character sprites (2026-07-25) ---
    # Additive: this never touches the engine's own trainer-pic table, so
    # nothing the game already draws changes, and locating that table is not a
    # prerequisite. Blobs first, then a table of absolute ROM pointers.
    _spr_b = CM / "cm_sprite_blobs.bin"
    _spr_o = CM / "cm_sprite_offsets.bin"
    if _spr_b.is_file() and _spr_o.is_file():
        _blobs = _spr_b.read_bytes()
        _offs = _spr_o.read_bytes()
        assert len(_offs) == NUM_CHARACTERS * 8, (len(_offs), NUM_CHARACTERS)
        # splice() refuses any byte already written, so an overlap stops the build; this names the two by hand
        assert (CM_SPRITE_BLOBS_ADDR + len(_blobs) <= CM_MUGSHOT_ADDR
                or CM_SPRITE_BLOBS_ADDR >= CM_MUGSHOT_ADDR + 0x8000), (
            f"sprite blobs {CM_SPRITE_BLOBS_ADDR:#x}-{CM_SPRITE_BLOBS_ADDR + len(_blobs):#x} reach "
            f"the mugshot renderer at {CM_MUGSHOT_ADDR:#x}")
        _ptrs = bytearray()
        _wired = 0
        for _i in range(NUM_CHARACTERS):
            _g, _p = struct.unpack_from("<II", _offs, _i * 8)
            if _g == 0xFFFFFFFF:
                _ptrs += struct.pack("<II", 0, 0)
            else:
                # an "offset" from 0x08000000 up is a picture the game draws itself (2026-12-26)
                _ptrs += struct.pack("<II", *(v if v >= 0x08000000 else CM_SPRITE_BLOBS_ADDR + v for v in (_g, _p)))
                _wired += 1
        splice(CM_SPRITE_BLOBS_ADDR, _blobs, "character sprite blobs")
        splice(CM_SPRITE_PTRS_ADDR, bytes(_ptrs), "character sprite pointers")
        print(f"character sprites: {_wired}/{NUM_CHARACTERS} wired, "
              f"{len(_blobs):,} B @ {CM_SPRITE_BLOBS_ADDR:#x}, table @ {CM_SPRITE_PTRS_ADDR:#x}")


    # The trampoline block: prove it is still the base ROM's dead function,
    # then clear it so splice()'s 0xFF precondition covers it like free space.
    _tb = TRAMPOLINE_BLOCK - 0x08000000
    assert bytes(data[_tb:_tb + len(TRAMPOLINE_BLOCK_ORIG)]) == TRAMPOLINE_BLOCK_ORIG, (
        "the dead IsRemovingLastPartyMon is not at %#x -- re-derive before "
        "overwriting it" % TRAMPOLINE_BLOCK)
    data[_tb:_tb + 32] = b"\xff" * 32
    _lt = LINK_TRADE_TRAMPOLINE_ADDR - 0x08000000
    assert bytes(data[_lt:_lt + 8]) == LINK_TRADE_DEAD_BYTES, (
        "bytes 32..39 of the dead IsRemovingLastPartyMon are not the base ROM's "
        "-- re-derive before overwriting them")
    data[_lt:_lt + 8] = b"\xff" * 8

    # trampoline: ldr r3,[pc,#0]; bx r3; .word gate|1
    tramp = struct.pack("<HH", 0x4B00, 0x4718) + struct.pack("<I", hook_gate)
    assert TRAMPOLINE_ADDR % 4 == 0
    splice(TRAMPOLINE_ADDR, tramp, "trampoline")

    # second trampoline for the wild-encounter gate, same 22B scavenged 0xFF
    # run as the one above (8B used there, this uses the next 8B — verified
    # both fall in the same run and within BL range of all 9 wild call sites).
    wild_tramp = struct.pack("<HH", 0x4B00, 0x4718) + struct.pack("<I", hook_wild)
    assert WILD_TRAMPOLINE_ADDR % 4 == 0
    splice(WILD_TRAMPOLINE_ADDR, wild_tramp, "wild trampoline")

    # --- encounter marker: per-character intro strings + its trampoline ---
    marker_blob = (CM / "marker_strings.bin").read_bytes()
    # + 1: the shared off-roster line (QoL B9, 2026-11-08) is record NUM_CHARACTERS.
    assert len(marker_blob) == (NUM_CHARACTERS + 1) * MARKER_STRIDE, (
        f"marker_strings.bin is {len(marker_blob)} B, expected "
        f"{(NUM_CHARACTERS + 1) * MARKER_STRIDE} -- re-run emit_marker_strings.py")
    assert MARKER_ADDR + len(marker_blob) <= BITMAPS_ADDR
    splice(MARKER_ADDR, marker_blob, "encounter marker strings")
    assert MARKER_TRAMPOLINE_ADDR % 4 == 0
    splice(MARKER_TRAMPOLINE_ADDR,
           struct.pack("<HH", 0x4B00, 0x4718) + struct.pack("<I", hook_marker),
           "marker trampoline")
    print(f"encounter marker: {len(marker_blob):,} B @ {MARKER_ADDR:#x}, "
          f"stride {MARKER_STRIDE}, trampoline @ {MARKER_TRAMPOLINE_ADDR:#x}")

    # --- PC second guard: one trampoline, six retargeted BLs, one tail ---
    splice(PSS_GUARD_TRAMPOLINE_ADDR,
           struct.pack("<HH", 0x4B00, 0x4718) + struct.pack("<I", hook_pss_guard),
           "PC second-guard trampoline")
    for _site in PSS_GUARD_BL_SITES + (PSS_CANSHIFT_BL,):
        _cur = bytes(data[_site:_site + 4])
        _exp = thumb_bl(0x08000000 + _site, PSS_COUNT_ALIVE_EXCEPT)
        assert _cur == _exp, f"PC guard site {_site:#x}: {_cur.hex()} != {_exp.hex()}"
        data[_site:_site + 4] = thumb_bl(0x08000000 + _site, PSS_GUARD_TRAMPOLINE_ADDR)
    _cur = bytes(data[PSS_CANSHIFT_TAIL:PSS_CANSHIFT_TAIL + 4])
    assert _cur == bytes.fromhex("0028f4d1"), f"CanShiftMon tail: {_cur.hex()}"
    data[PSS_CANSHIFT_TAIL:PSS_CANSHIFT_TAIL + 4] = struct.pack("<HH", 0xE7F8, 0x46C0)

    # --- 100% catch for on-roster species (src/character_mode.c CM_CatchOddsStub) ---
    _cv = CATCH_VENEER_ADDR - 0x08000000
    assert bytes(data[_cv:_cv + 8]) == CATCH_VENEER_ORIG, (
        "the dead function's tail is not at %#x" % CATCH_VENEER_ADDR)
    assert CATCH_VENEER_ADDR % 4 == 0
    data[_cv:_cv + 8] = struct.pack("<HHI", 0x4B00, 0x4718, syms["CM_CatchOddsStub"] | 1)
    assert bytes(data[CATCH_ODDS_SITE:CATCH_ODDS_SITE + 4]) == CATCH_ODDS_ORIG, (
        "Cmd_handleballthrow's odds compare is not at %#x" % CATCH_ODDS_SITE)
    data[CATCH_ODDS_SITE:CATCH_ODDS_SITE + 4] = thumb_bl(0x08000000 + CATCH_ODDS_SITE,
                                                         CATCH_VENEER_ADDR)
    print(f"100% roster catch: odds compare @ {0x08000000 + CATCH_ODDS_SITE:#x} -> veneer "
          f"{CATCH_VENEER_ADDR:#x} -> {syms['CM_CatchOddsStub']:#x}")

    # --- Link-trade sweep: one trampoline, two retargeted BLs ---
    assert LINK_TRADE_TRAMPOLINE_ADDR % 4 == 0
    splice(LINK_TRADE_TRAMPOLINE_ADDR,
           struct.pack("<HH", 0x4B00, 0x4718) + struct.pack("<I", hook_link_sweep),
           "link-trade sweep trampoline")
    for _site in LINK_TRADE_BL_SITES:
        _cur = bytes(data[_site:_site + 4])
        _exp = thumb_bl(0x08000000 + _site, STRING_EXPAND_PLACEHOLDERS)
        assert _cur == _exp, f"link-trade site {_site:#x}: {_cur.hex()} != {_exp.hex()}"
        data[_site:_site + 4] = thumb_bl(0x08000000 + _site, LINK_TRADE_TRAMPOLINE_ADDR)
    print(f"link-trade sweep: both trade enders' expand BLs -> {hook_link_sweep:#x} "
          f"via {LINK_TRADE_TRAMPOLINE_ADDR:#x}")
    print(f"PC second guard: {len(PSS_GUARD_BL_SITES)} deposit/move/release sites + "
          f"CanShiftMon -> {hook_pss_guard:#x} via {PSS_GUARD_TRAMPOLINE_ADDR:#x}")

    # --- 4. patches (verify-then-write) ---
    for site in (BL_SITE_CATCH, BL_SITE_GIFT):
        cur = bytes(data[site:site + 4])
        expect = thumb_bl(0x08000000 + site, GIVEMON_ADDR)
        assert cur == expect, (f"BL site {site:#x}: {cur.hex()} != {expect.hex()} "
                               "(wrong ROM or already patched)")
        data[site:site + 4] = thumb_bl(0x08000000 + site, TRAMPOLINE_ADDR)

    for site in BL_SITES_WILD:
        cur = bytes(data[site:site + 4])
        expect = thumb_bl(0x08000000 + site, CREATEWILDMON_ADDR)
        assert cur == expect, (f"wild BL site {site:#x}: {cur.hex()} != {expect.hex()} "
                               "(wrong ROM or already patched)")
        data[site:site + 4] = thumb_bl(0x08000000 + site, WILD_TRAMPOLINE_ADDR)

    # The shim compares src against these addresses; prove they still hold the
    # exact string before moving the BL, or the marker silently never fires.
    _want = bytes.fromhex("d1dde0d800fd0600d5e4e4d9d5e6d9d8abfbff")
    for _a in TEXT_WILD_APPEARED:
        _got = bytes(data[_a - 0x08000000:_a - 0x08000000 + len(_want)])
        assert _got == _want, (
            f"wild intro string at {_a:#x}: {_got.hex()} != {_want.hex()}")

    cur = bytes(data[MARKER_BL_SITE:MARKER_BL_SITE + 4])
    expect = thumb_bl(0x08000000 + MARKER_BL_SITE, EXPAND_STRING)
    assert cur == expect, (
        f"marker BL site {MARKER_BL_SITE:#x}: {cur.hex()} != {expect.hex()}")
    data[MARKER_BL_SITE:MARKER_BL_SITE + 4] = thumb_bl(
        0x08000000 + MARKER_BL_SITE, MARKER_TRAMPOLINE_ADDR)

    cur = struct.unpack_from("<I", data, SPECIALS_SLOT_222)[0]
    assert cur == ORIG_DISPATCH, f"specials slot: {cur:#x} != {ORIG_DISPATCH:#x}"
    struct.pack_into("<I", data, SPECIALS_SLOT_222, hook_dispatch)

    pat = struct.pack("<I", GIVE_NATIVE)
    n_native = 0
    i = data.find(pat)
    sites = []
    while i != -1:
        if data[i - 1] == 0x23:
            sites.append(i)
        i = data.find(pat, i + 1)
    assert len(sites) == 112, f"expected 112 callnative sites, found {len(sites)}"
    for s in sites:
        struct.pack_into("<I", data, s, hook_native)
        n_native += 1

    cur = struct.unpack_from("<I", data, BRANCH0_PTR_OFF)[0]
    assert cur == ORIG_INVALID, f"branch-0 ptr: {cur:#x} != {ORIG_INVALID:#x}"
    struct.pack_into("<I", data, BRANCH0_PTR_OFF, SCRIPT_ADDR)

    # --- 4b. trade gates: per-trade wrapper scripts + junction overlays ---
    txt_refuse = enc_text("Character Mode:\nthis trade is not in your roster.", cm)
    # build: refuse blob first (shared), then 4 wrappers
    refuse_addr = TRADE_SCRIPT_ADDR
    refuse = (op_delay(2) + op_loadword(0) + op_callstd(4) + bytes([0x6C]) + op_end())
    # fixup loadword inside refuse: txt after the 4 wrappers
    wrappers_addr = refuse_addr + len(refuse)
    trade_blob = bytearray(refuse)
    for j in TRADE_JUNCTIONS:
        w_addr = refuse_addr + len(trade_blob)
        resume = 0x08000000 + j + len(TRADE_JUNCTION_BYTES)
        w = bytearray()
        w += bytes([0x19, 0x04, 0x80, 0x08, 0x80])            # copyvar 0x8004, 0x8008
        w += bytes([0x19, 0x05, 0x80, 0x0A, 0x80])            # copyvar 0x8005, 0x800A
        w += bytes([0x23]) + struct.pack("<I", hook_trade)     # callnative CM_TradeCheck
        w += op_compare(0x800D, 0)
        w += op_goto_if(1, refuse_addr)
        w += bytes([0x25, 0x00, 0x01, 0x25, 0x01, 0x01, 0x27])  # special 0x100; 0x101; waitstate
        w += op_goto(resume)
        trade_blob += w
    txt_addr = refuse_addr + len(trade_blob)
    trade_blob += txt_refuse
    struct.pack_into("<I", trade_blob, len(op_delay(2)) + 2, txt_addr)  # loadword ptr
    splice(TRADE_SCRIPT_ADDR, bytes(trade_blob), "trade wrappers")

    w_addr = wrappers_addr
    per_w = (len(trade_blob) - len(refuse) - len(txt_refuse)) // len(TRADE_JUNCTIONS)
    for i, j in enumerate(TRADE_JUNCTIONS):
        cur = bytes(data[j:j + len(TRADE_JUNCTION_BYTES)])
        assert cur == TRADE_JUNCTION_BYTES, f"trade junction {j:#x}: {cur.hex()}"
        data[j:j + 5] = op_goto(wrappers_addr + i * per_w)

    print(f"patched: 2 BL sites, specials slot, {n_native} callnative ptrs, "
          f"branch-0 ptr, {len(TRADE_JUNCTIONS)} trade junctions "
          f"(wrappers @ {TRADE_SCRIPT_ADDR:#x}, {len(trade_blob)} B), "
          f"{len(BL_SITES_WILD)} wild-encounter BL sites "
          f"(wildmons @ {WILDMONS_ADDR:#x}, stride {wildmon_stride}, {len(wildmons)} B; "
          f"legendaries @ {LEGENDARY_ADDR:#x}, stride {legendary_stride}, {len(legendaries)} B)")

    # --- 4c. overworld sprite: code, data, palette-table literals, entry trampoline ---
    splice(owp.OW_CODE_ADDR, ow_code, "overworld sprite code")
    for _off, _blob in ow_writes:
        splice(0x08000000 + _off, _blob, f"overworld data @ {_off:#x}")
    for _off, _old, _new in ow_patches:
        _cur = struct.unpack_from("<I", data, _off)[0]
        assert _cur == _old, f"overworld patch @{_off:#x}: {_cur:#x} != {_old:#x}"
        struct.pack_into("<I", data, _off, _new)
    _gi = owp.GET_INFO - 0x08000000
    assert bytes(data[_gi:_gi + 8]) == owp.GET_INFO_ORIG and _gi % 4 == 0
    # ldr r3,[pc,#0]; bx r3; .word hook -- r3 is overwritten by the original's
    # own third instruction, so it carries nothing in.
    data[_gi:_gi + 8] = struct.pack("<HHI", 0x4B00, 0x4718, hook_ow_info)
    print(f"overworld sprite: GetObjectEventGraphicsInfo @ {owp.GET_INFO:#x} -> "
          f"{hook_ow_info:#x}; {len(ow_patches)} palette-table literals repointed")

    # --- 4c2. battle back sprite (2026-12-25): tables, art, hook ---
    import trainer_pics
    assert trainer_pics.cfg()["blobs"] == CM_SPRITE_BLOBS_ADDR
    print("battle back sprite:", trainer_pics.install(data, ROM_IN.read_bytes(), chars, BUILD))

    # --- 4d. Solo Mode (2026-12-05), after every hook it retargets is written ---
    solo_mode(data, syms, splice, cm, sites,
              dict(dispatch=hook_dispatch, gate=hook_gate, native=hook_native))

    # --- 5. outputs ---
    out_rom = BUILD / "lazarus_cm.gba"
    if os.environ.get("CM_NO_SOLO") == "1":            # Solo control = the previous release (the shipped BPS is left alone)
        out_rom = BUILD / "lazarus_cm_nosolo.gba"
    elif os.environ.get("CM_NO_BEH3") == "1":           # behaviour round 3 control = the previous release (55e6714)
        out_rom = BUILD / "lazarus_cm_nobeh3.gba"
    elif SOLO_CTL_SUFFIX:                               # live-layer controls (never shipped)
        out_rom = BUILD / ("lazarus_cm%s.gba" % SOLO_CTL_SUFFIX)
    free = free_tutors(data, cm, FREE_TUTOR_GATE, FREE_TUTOR_BP_CONFIRM, FREE_TUTOR_TEXT)
    print("free tutors:", free)
    _rel_on = egg_relearner(data, syms, EGG_COUNT_FN, EGG_LIST_SITE, EGG_GMRM)
    print("egg moves in the relearner:", _rel_on)
    print("starter kit (QoL C11/C16) at new game:", starter_kit(data, syms, _rel_on))
    print("battle animations off on new games:", anim_default(data))
    print("instant HP bar:", instant_hp(data))
    print("EXP rate:", exp_rate(data, syms, cm, splice))
    if os.environ.get("CM_NO_ANIMDEFAULT") == "1":
        out_rom = BUILD / "lazarus_cm_noanim.gba"
    if os.environ.get("CM_NO_INSTANTHP") == "1":
        out_rom = BUILD / "lazarus_cm_nohp.gba"
    if os.environ.get("CM_OLD_HPBAR") == "1":
        out_rom = BUILD / "lazarus_cm_oldhp.gba"
    if os.environ.get("CM_NO_EXPRATE") == "1":
        out_rom = BUILD / "lazarus_cm_noexprate.gba"
    if os.environ.get("CM_NO_OFFROSTER") == "1":           # QoL B9 control
        out_rom = BUILD / "lazarus_cm_nooffroster.gba"
    # Move "best version" (user 2026-11-23: raise every move to its best value), cheap tier: numbers + type + priority +
    # never-miss (expansion: accuracy 0 always hits) + secondary chance (a move whose chance changes is repointed at an
    # existing additionalEffects array with the new bytes, else at a new one after the free-tutor text; arrays are shared
    # between moves, so none is edited in place). Last step, so the 0xFF check sees every other splice. Each edit asserts
    # the value it replaces. CM_NO_MOVEBEST=1 builds the control (lazarus_cm_nomovebest.gba).
    if os.environ.get("CM_NO_MOVEBEST") == "1":
        out_rom = BUILD / "lazarus_cm_nomovebest.gba"
    else:
        sys.path.insert(0, str(HERE))
        import movepatch
        assert bytes(data).count(struct.pack("<I", MOVE_TABLE)) >= 250, "move table literal refs"
        _mb = movepatch.apply(data, json.load((ROOT / "tools/character_mode/move_changes.json").open()), MOVE_TABLE - 0x08000000,
                              "exp", **MOVE_GEOM)
        print(f"move best-version: {_mb['applied']} applied, {_mb['deferred']} deferred, new effect arrays {_mb['new_effect_arrays']}")
    # Move/ability behaviour cards (item 1, 2026-11-25): tools/character_mode/behaviour_cards.json, written by the workspace
    # generator game_plans/move_ability_best_2026-11-22/behaviour_all/gba/make_exp.py from the base ROM. Every edit asserts
    # the bytes it replaces (tools/bpatch.py). After move best-version, so the two never overlap unnoticed.
    # CM_NO_BEHAVIOUR=1 builds the control (lazarus_cm_nobeh.gba).
    if os.environ.get("CM_NO_BEHAVIOUR") == "1":
        out_rom = BUILD / "lazarus_cm_nobeh.gba"
    else:
        sys.path.insert(0, str(HERE))
        import bpatch
        _cards = bpatch.load(ROOT / "tools/character_mode/behaviour_cards.json")
        # Round 3 (2026-12-11: Disable 4-7, Encore 4-8, Taunt 3-5; edits tagged "round": 3).
        # Newest tier: CM_NO_BEH3=1 builds build/lazarus_cm_nobeh3.gba = the previous release (55e6714) byte for byte, and
        # every older tier's control (SOLO_TIER_CONTROLS) leaves round 3 out too, so each still equals its own pin.
        if beh3_off():
            _cards = dict(_cards, edits=[e for e in _cards["edits"] if e.get("round") != 3])
        _bc = bpatch.apply(data, _cards)
        print(f"behaviour cards: {sum(_bc.values())} edits, {len(_bc)} cards")
    # Pokemon Legacy balance pass (2026-11-28): tools/legacy.py (rows tools/character_mode/legacy_changes.json, tables via
    # tools/legacypatch.py). Last writer: its move rows stack on the best-version values, its stats / abilities / evolutions /
    # learnsets assert every value they replace, new lists are spliced into legacy.LEGACY_BLOCK (0xFF checked).
    # CM_NO_LEGACY=1 builds the control (lazarus_cm_nolegacy.gba = the previous release; the shipped BPS is left alone);
    # CM_NO_BEHAVIOUR=1 skips it too, so the _nobeh control stays the cards-off view of the previous release (as RR).
    if os.environ.get("CM_NO_LEGACY") == "1" or os.environ.get("CM_NO_MOVEBEST") == "1" or os.environ.get("CM_NO_BEHAVIOUR") == "1":
        if os.environ.get("CM_NO_LEGACY") == "1":
            out_rom = BUILD / "lazarus_cm_nolegacy.gba"
    else:
        sys.path.insert(0, str(HERE))
        import movepatch, legacy
        _lg = legacy.apply(data, movepatch, MOVE_TABLE, {k: v for k, v in MOVE_GEOM.items() if k != "alloc"}, splice)
        (BUILD / "legacy_report.json").write_text(json.dumps(_lg, indent=1))
        # Legacy TM / tutor compatibility + egg moves (2026-11-29): legacy.compat_apply (tools/exp_compat.py), after Legacy;
        # CM_NO_COMPAT=1 builds the control (lazarus_cm_nocompat.gba = the Legacy release; the shipped BPS is left alone).
        if os.environ.get("CM_NO_COMPAT") == "1":
            out_rom = BUILD / "lazarus_cm_nocompat.gba"
        else:
            _cp = legacy.compat_apply(data, splice)
            (BUILD / "compat_report.json").write_text(json.dumps(_cp, indent=1))
            print("Legacy compat: %(teach_set)d teachable adds (%(teach_untaught)d rows untaught), %(egg_add)d egg moves "
                  "(%(egg_capped)d capped), %(pointers)d pointers, %(block_used)d B" % _cp)
        # Legacy form / Mega stat rows (2026-11-29), after compat (also in the CM_NO_COMPAT control: each control drops only
        # its own tier). CM_NO_LEGACY_FORMS=1: control (lazarus_cm_noforms.gba = the compat release).
        if os.environ.get("CM_NO_LEGACY_FORMS") == "1":
            out_rom = BUILD / "lazarus_cm_noforms.gba"
        elif legacy.FORMS_PATH.exists():
            print("Legacy forms: %d rows" % legacy.forms_apply(data))
        # Legacy move-effect rows (user ruling 2026-11-30, recommended verdicts), after forms (each control drops only its own
        # tier): tools/effectspatch.py on the move records (every row checked first). CM_NO_LEGACY_EFFECTS=1: control
        # (lazarus_cm_noeffects.gba = the forms release).
        if os.environ.get("CM_NO_LEGACY_EFFECTS") == "1":
            out_rom = BUILD / "lazarus_cm_noeffects.gba"
        elif (ROOT / "tools/character_mode/legacy_effects.json").exists():
            import effectspatch
            _fx = json.loads((ROOT / "tools/character_mode/legacy_effects.json").read_text())["rows"]
            _look, _st = effectspatch.pool(data, MOVE_TABLE - 0x08000000, MOVE_GEOM)
            effectspatch.apply(data, MOVE_TABLE - 0x08000000, _fx, MOVE_GEOM, _look)
            print("Legacy move effects: %d rows (%d new effect arrays)" % (len(_fx), len(_st["made"])))
        print("Legacy: %(moves)d moves, %(stats)d stats, %(abilities)d abilities, %(evo_lower)d+%(evo_add)d evolutions, "
              "%(learn_species)d learnsets (+%(learn_shared)d forms), %(block_used)d B in the block, cap %(cap)d" % _lg
              + ", %d adds capped" % len(_lg["learn_capped"]))
    out_rom.write_bytes(data)
    print(f"wrote {out_rom} sha1={hashlib.sha1(data).hexdigest()}")

    if out_rom.name == "lazarus_cm.gba":         # a control build never replaces the shipped BPS
        flips = ROOT / "tools" / "bin" / "flips"
        bps = BUILD / "lazarus_cm.bps"
        r = subprocess.run([str(flips), "--create", "--bps", str(ROM_IN), str(out_rom), str(bps)],
                           capture_output=True, text=True)
        print(r.stdout.strip() or r.stderr.strip())
        if bps.exists():
            print(f"patch: {bps} ({bps.stat().st_size} bytes)")

    # Selectable characters only: a hidden character's code is refused at the
    # naming screen, so listing it would promise something the ROM declines.
    _sel = [(code, c, s) for code, c, s in zip(typed_codes, chars, starters)
            if not c.get("hidden")]
    (BUILD / "codes.txt").write_text(
        "\n".join(f"{code}\t{c['character']}\tstarter={s}"
                  for code, c, s in _sel) + "\n")
    print(f"code list: {BUILD/'codes.txt'} ({len(_sel)} selectable of "
          f"{len(typed_codes)} characters)")
    print("Debug codes: CMDBGOFF, CMDBGGIVE1, CMDBGGIVE2 (case-insensitive)")


if __name__ == "__main__":
    main()
