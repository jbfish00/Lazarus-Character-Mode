# ROUTINE_MAP — Lazarus v2.0

Confirmed addresses only; candidates are marked. Every entry needs XREF or
live verification before Phase 4 may hook it (standing rule).

## Map tilesets (CONFIRMED 2026-09-16 — content scan + live screenshot)

Located while removing the pride-flag wall decorations (see
`../../game_plans/lazarus.md` §7). Every address here was derived by **content**,
not by offset arithmetic, and cross-checked against a real emulator screenshot.

**Tileset table: `0x08E3E21C`** (Seaglass's equivalent is `0x08A2E6AC` — same
engine, different build). `struct Tileset` is **24 bytes**:

| off | field | notes |
|---|---|---|
| +0x00 | flags | ⚠️ a **BITFIELD**, not a bool. Observed values `0,1,3,5,9,17`. **bit0 = isCompressed**; the upper bits are this expansion build's own additions. ⚠️⚠️ **NEVER use bit0 as a validity test** — see below |
| +0x01 | isSecondary | 0 or 1 |
| +0x02 | padding[2] | always 0 — a useful validator |
| +0x04 | tiles | LZ77 (`0x10`) when bit0 set |
| +0x08 | palettes | 16 palettes x 16 x u16 = 512 B |
| +0x0C | metatiles | **UNCOMPRESSED**, 16 B per metatile |
| +0x10 | metatileAttributes | 2 B per metatile |
| +0x14 | callback | NULL on most; a Thumb pointer on animated ones |

🔴 **THE TABLE IS TWO STRIDE-24 RUNS: `0xE3E21C`..`0xE3E774` (58) and
`0xE3E794`..`0xE3EADC` (36) — 94 structs**, separated by a single **32-byte**
step (one stride plus an **8-byte regrid**, so run 2 is off run 1's grid).
**Walk the region at stride 4 and validate each candidate; never walk stride-24
from the first entry** — that sees 58 of 94, and stops at the regrid.

⚠️⚠️ **CORRECTED 2026-09-16 (same day). An earlier revision of this section said
FOUR runs / 87 structs / gaps of 48 / 168 / 56 bytes. THOSE GAPS ARE NOT IN THE
ROM — they were an artifact of the validator that measured them**, which
required `flags & 1` (isCompressed) and so rejected this ROM's **8 UNCOMPRESSED
tilesets**. The rejected entries sit exactly where the three "gaps" appeared:
`0xE3E474` (gap 1), `0xE3E51C`–`0xE3E594` (the six of gap 2), `0xE3E774`
(gap 3). Drop the compression test and the runs merge. ⭐ The stated total was
not even self-consistent: 25+6+19+36 = **86**, not the 87 it claimed.

⭐ **The Seaglass cross-check survives, and is stronger than it was.** Both ROMs
agree under *each* validator — loose: 2 runs, first run **58** in both, one
32 B step; strict: 4 runs, **25 / 6 / 19** in both, gaps **48 / 168 / 56** in
both. The shared 58-entry prefix (and the 8 uncompressed tilesets inside it, at
the same relative positions) is **vanilla Emerald layout** both hacks inherit;
each ROM's own tilesets follow the regrid. Lazarus totals **94**, Seaglass
**75**.

⭐⭐ **THE LESSON, AND IT IS THIS WORKSPACE'S #1 IN A NEW COSTUME: A FILTER THAT
REJECTS VALID DATA MANUFACTURES STRUCTURE THAT ISN'T THERE.** The false "gaps"
were then read as a *finding about the ROM* and written up as engine/linker
layout. `remove_pride_flags.py` inherited the same filter, so `find_flag_tiles`
never looked inside those 8 tilesets at all — `decompress` raised and the
`except: continue` swallowed it. ✅ Re-scanned uncompressed: **no flag art in any
of the 8**, so the shipped patch was complete — but it was complete by luck, not
by coverage. The script now walks all 94 and asserts `EXPECT_TILESETS`, so a
short walk fails loudly instead of being silently blind.

⚠️ **`nMetatiles` is NOT reliably `(metatileAttributes - metatiles) / 16`.** The
two blocks are not always adjacent, and for **24 of this ROM's 94** tilesets the
difference is not even a positive multiple of 16. (The figure was 15 when
measured over the short 86-entry walk corrected above.) Derive it from the next tileset's
`metatiles` pointer, or clamp and treat as a bound.

**Metatile entry** (u16 x 8; slots 0-3 = bottom layer, 4-7 = top layer):
`tile = v & 0x3FF`, `xflip = v & 0x400`, `yflip = v & 0x800`,
`palette = (v >> 12) & 0xF`.

⭐⭐ **TILE SOURCE AND PALETTE SOURCE ARE INDEPENDENT.** Tiles `<512` come from
the **primary**, `>=512` from the secondary (minus 512); palettes `<6` come from
the **primary**, `>=6` from the secondary. Selecting the palette from whichever
tileset supplied the *tile* is wrong, renders the art in unrelated colours, and
makes any colour-based scan blind. This is the bug that produced a **false
"there are no pride flags in this ROM"** verdict — see `lazarus.md` §7.

⚠️ **A tile id is only meaningful WITHIN its tileset.** `tile 546` is a different
graphic in every tileset, so a ROM-wide count of "references to tile 546" is
meaningless (it read 109 here; the real figure scoped to the owning tilesets was
18).

**Pride-flag art (removed by `tools/remove_pride_flags.py`):**

| tileset | tiles ptr | tile | what | referenced by |
|---|---|---|---|---|
| `0x0E3E624` | `0x08D4FC20` | 34 | rainbow flag | m240 T, m243 T |
| `0x0E3E624` | `0x08D4FC20` | 35 | trans flag | m242 B, m243 T |
| `0x0E3E944` | `0x08D7A064` | 116 | rainbow flag | m27/m303/m342 T |
| `0x0E3E944` | `0x08D7A064` | 117 | trans flag | m29/m305 B, m354 T |

Both flags render with **palette slot 3 of the primary at `0x08D2D1C4`**:
index 13 `#ff2020` red, 14 `#ff8b00` orange, 10 `#ffde5a` yellow, 7 `#52a441`
green, 12 `#73d5ff` light blue, 15 `#9431de` purple, 11 `#ff8bbd` pink,
9 `#ffffff` white, 1 `#202008` outline. Row-index signatures: rainbow
`d,e,a,7,c,f`; trans `c,b,9,9,b,c` (symmetric). **Exactly 4 such tiles exist in
the whole ROM** (43,331 metatiles scanned).

### Egg-hatch sweep (2026-09-04)

The field-control step handler runs the script at `0x0834915D` when
`ShouldEggHatch` returns true; its pointer sits in that caller's literal pool at
`0x0812C664`. The script's tail (`0x08349169`: `special EggHatch(0xC5);
waitstate; releaseall; end`) is overlaid with `goto 0x09670000`, an 11-byte
replayed tail ending `callnative CM_SweepPartyToPCNative`. Checked before
hooking: the entry has **exactly one** referent and the six overlaid bytes have
**zero** — via an UNALIGNED u32 scan, because script pointers here are not
word-aligned. ⚠️ The donor's `day_care.inc` shows this script WITHOUT the
waitstate; the ROM has it. `docs/GIFT_EGGS.md`,
`tools/character_mode/egg_hook.py`.

## RAM anchors (CONFIRMED 2026-07-15, live + static)

| Symbol | Address | Evidence |
|---|---|---|
| gSaveBlock1Ptr | `0x03003664` | 905 literal-pool refs (top-3 consecutive IWRAM histogram); EWRAM ptr by title screen |
| gSaveBlock2Ptr | `0x03003668` | 719 refs; target begins playerName — decoded "Amali" live after new-game naming (verify_trio.lua) |
| gPokemonStoragePtr | `0x0300366C` | 91 refs; zero-filled target at new game |

Seaglass's trio `0x030051B8/BC/C0` does **not** transfer (reads zero). Method
that worked: static histogram of IWRAM addresses in ROM literal pools →
top three consecutive words → live shape verification. **Feedback loop note:
this static histogram method is exactly how Seaglass's trio was originally
found; the transferable part is the method + consecutive-trio expectation.**

Other frequently-referenced IWRAM words (candidates for later): `0x03003BC0`
(2026 refs — likely gMain or a callback slot), `0x030014B8` (654).

## Data tables (CONFIRMED)

| Table | Address | Evidence |
|---|---|---|
| gSpeciesInfo names | `0x08C7A364`, stride 212, NUM_SPECIES 1561 | docs/SPECIES_CAP.md; XREFs `0x0810243C`, `0x08104948` |
| gScriptCmdTable | `0x0828C7DC`, **0xEF (239) commands**, end `0x0828CB98` | `tools/find_script_cmd_table.py` (cmdTable/cmdTableEnd adjacent literal-pool-pair signature); 4 pool XREF pairs at ROM offsets `0x20B268/0x20B2F4/0x20B36C/0x20B4CC` (script.c engine, consistent with ScriptReadHalfword below); entries 0x29/2A/2B are 3 near-identical 16-byte handlers (setflag/clearflag/checkflag trio) |
| gSpecialVars ptr table | `0x0828CB9C` (4 bytes after cmd-table end) | referenced by GetVarPointer's ≥0x8000 path |

## Script engine + flags/vars (CONFIRMED 2026-07-16, Phase 1d — static disasm + live)

| Symbol | Address | Evidence |
|---|---|---|
| ScriptReadHalfword | `0x0820B1A4` | called by setflag/clearflag/checkflag/setvar handlers |
| GetVarPointer | `0x08114600` | from setvar handler (cmd 0x16 = `0x08208689`) |
| GetFlagPointer | `0x08114754` | flags.c layout, same math as FlagSet |
| FlagSet | `0x0811478C` | bl target of setflag handler (cmd 0x29 = `0x08208AD1`) |
| FlagToggle | `0x081147EA` | same shape as FlagSet but `eors` |
| FlagClear | `0x08114844` | bl target of clearflag handler (cmd 0x2A) |
| FlagGet | `0x081148A0` | bl target of checkflag handler (cmd 0x2B = `0x08208AF1`), result → ctx->comparisonResult |

**SaveBlock1 layout (the Phase 1d prize):**

| Field | Offset | Evidence |
|---|---|---|
| flags[0x12C] | **`+0x12E8`** | FlagSet & GetFlagPointer both compute `*0x03003664 + 0x12E8 + id/8` (pool literals); **live passive**: after new-game init (map 0.57, f≈6900) region +0x12E8..+0x1414 went 0 → 49 nonzero bytes while control region +0x1270 (vanilla offset) stayed all-zero (`bp_diag.lua`); **live active** (`verify_flags_offset.lua`): breakpoints on FlagSet/FlagClear captured 933 ops / 195 distinct flag ids during init — final bit state at +0x12E8 matches all 195 |
| vars | **`+0x1414`** | GetVarPointer computes `*0x03003664 + 2*(id-0x4000) + 0x1414`; live: 11 nonzero vars after init. Cross-check: 0x1414−0x12E8 = 0x12C = exactly 300 flag bytes (2400 flags, vanilla count; whole block shifted +0x78 vs vanilla 0x1270/0x139C) |

Special flags (id ≥ 0x4000): EWRAM `0x02005618` (block base for id 0x4000). Special vars (id ≥ 0x8000): ptr table `0x0828CB9C`. VARS_START = 0x4000, id < 0x4000 → GetVarPointer returns NULL — all vanilla-compatible.

Phase-4-relevant handlers already located: `setvar` `0x08208689` (0x16), `addvar` `0x082088A1` (0x17), `copyvar` `0x082086A9` (0x19), `setorcopyvar` `0x082086CD` (0x1A).

Note: SB1 pointer relocates on new game (0x0200E580 → 0x0200E55C observed) — always deref `0x03003664` fresh, never cache across a new-game boundary.

## Pokedex bitmaps (CONFIRMED 2026-07-26 — controlled before/after, 3 species)

Needed by the 1% legendary encounter rule (`game_plans/legendary_encounters.md`
§1.3), whose "offered until caught" filter reads the caught bitmap.

| Field | Offset | Size |
|---|---|---|
| `dexSeen` | **SB1 `+0x32A8`** | 129 bytes |
| `dexCaught` | **SB1 `+0x3329`** | 129 bytes |

129 = `ceil(1025/8)`, i.e. a Gen 1-9 national dex. Bit index is **`natdex - 1`**
— the standard `GetSetPokedexFlag` convention. Read it as
`dexCaught[(n-1)/8] & (1 << ((n-1)%8))`; it is a bare load/AND from EWRAM, no
writes and no reentrancy, so it is safe to call from the encounter hook.

**Evidence.** Catching sets exactly one bit in each array, 129 apart. Three
species were isolated by set-differencing savestates, each cross-checked against
a checksum-validated party decrypt:

| species | id | seen bit | derived natdex |
|---|---|---|---|
| Pikachu | 25 | `+0x32AB` b0 | 25 ✓ |
| Hoppip | 187 | `+0x32BF` b2 | 187 ✓ |
| Popplio | 728 | `+0x3303` b0 | **729** ⚠ |

The base is pinned by Pikachu and Hoppip *independently of each other*: their bit
indices differ by exactly 162, which is exactly 187-25. The cleanest single pair
is `wild_battle.ss -> after_catch.ss`, whose only game event is catching that
Hoppip.

⚠️ **SPECIES ID != NATIONAL DEX NUMBER in this ROM, but the divergence is
narrow.** Identity holds at species 25 and 187 and fails at 728:

| species | derived natdex | identity? |
|---|---|---|
| 25 (Pikachu) | 25 | ✓ |
| 187 (Hoppip) | 187 | ✓ (confirmed twice — caught-bit diff, and seen-bit vs `gEnemyParty`) |
| 728 | 729 | ✗ |

Checked directly: natdex 728 is **clear** in every save whose party holds species
728, while 729 is set. So there is **exactly one dex slot inserted somewhere in
(187, 728]**.

**That insertion is above 384** — established live (`tools/mgba_scripts/dex_natdex_probe.lua`),
which forces a chosen species into `CreateWildMon` and reads back which bit the
game itself sets:

| species forced | registers at | identity? |
|---|---|---|
| 243 Raikou | 243 | ✓ |
| 251 Celebi | 251 | ✓ |
| 384 Rayquaza | 384 | ✓ |

So **identity holds across 25..384 and fails by +1 at 728**, and every species
the 1% legendary encounter feature needs (243-251, 382-384) can use its species
id as its dex number directly. Anything above 384 must still be checked.

⚠️ **The dex bit is set part-way INTO the battle, not when the mon is created.**
`wild_battle.ss` (early in a Hoppip battle) does NOT have Hoppip's seen bit;
`battle_menu.ss` and `battle_bag.ss`, the same battle further along, do. A probe
that creates an encounter and then only presses movement keys registers nothing
and reads as "the dex was never touched" — the battle intro has to be advanced.

The conversion is NOT a lookup table in any obvious form. Zero candidates from:
a contiguous `u16` table satisfying T[25]=25, T[187]=187, T[728]=729 under both
`[species]` and `[species-1]` indexing; any run of >=120 consecutive ascending
`u16` anywhere in the ROM; and a strided `u16` field (stride 2..128 bytes,
i.e. a `gSpeciesInfo[].natDexNum`-style member) satisfying the same three points.

The three savestate species (25, 187, 728) are the only ones any state in
`tools/savestates/` contains, so the range 188..727 cannot be resolved from
existing data — it needs one new controlled observation in that range.

Anything that feeds a species id straight to a dex lookup will silently flag the
WRONG Pokemon, and the symptom is "the feature never fires", which is
indistinguishable from the feature being dead.

**Savestate parsing recipe** (this is how the above was obtained, reuse it): a
`.ss` is a PNG; its `gbAs` chunk zlib-decompresses to 0x61000 bytes of core
state, within which **IWRAM is at offset `0x019000`** (0x8000 B -> 0x03000000)
and **EWRAM at `0x021000`** (0x40000 B -> 0x02000000). Validated by dereferencing
`gSaveBlock1Ptr` (IWRAM `+0x3664`) and confirming the documented SB1 landmarks —
flags at `+0x12E8` came out 49-54 nonzero bytes, vars at `+0x1414` 4-11, matching
this file's own Phase 1d figures.

## Party globals (CONFIRMED 2026-07-16, Phase 1e — live + ref-count)

| Symbol | Address | Evidence |
|---|---|---|
| gPlayerParty | `0x0201B960`, stride **100** | starter found by typed-nickname pattern (BB D5 D5 D5 @ +8); 587 raw ROM refs (transient copies have ~0); slot0 lvl=5 hp=20/20 matches on-screen starter |
| gEnemyParty | `0x0201BBB8` | = party+600 → stride 100; 233 refs; zero-filled outside battle |
| gPlayerPartyCount | `0x0201B95D` (u8) | 51 refs; reads 1 with a 1-mon party (vanilla count-3-bytes-before-party layout) |

## Give-mon family (CONFIRMED 2026-07-16, Phase 1f — live watchpoint trace + static)

Found by catching a real wild Hoppip headlessly (`catch_trace.lua` from
`wild_battle.ss`) with WRITE watchpoints on gPlayerPartyCount + party slot 1:
count went 1→2, slot 1 received the wild mon's exact PID, and the faulting PC
pinned the give function. Static BL-scan then enumerated every caller.

| Symbol | Address | Evidence |
|---|---|---|
| **GiveMonToPlayer** | `0x081C40BC` | live: count-write watchpoint fired at its `strb` (0x081C411C) during the catch; disasm is the exact donor shape (SetMonData OT fields from SB2, scan 6×100 party slots, memcpy into free slot, count=i+1, full→PC fallback). Literal pools independently re-confirm gPlayerParty `0x0201B960` + count `0x0201B95D` + gSaveBlock2Ptr `0x03003668` |
| **CopyMonToPC** (SendMonToPC-equiv) | `0x081C4130` | GiveMonToPlayer's full-party fallback (bl @0x081C4102) |
| **ScriptGiveMon** | `0x0820D3F4` | script-engine caller: builds a mon on the stack via CreateMon then BLs GiveMonToPlayer @0x0820D416 (vanilla's givemon cmd slot 0x79 is re-tabled to a nop here — the script path enters via this special instead) |
| CreateMon | `0x080FC358` | called by ScriptGiveMon with (mon*, species, level, …) |
| GetMonData | `0x081C2FB8` | empty-slot probe inside GiveMonToPlayer |
| SetMonData | `0x081C37B0` | OT-name/gender stamping inside GiveMonToPlayer |
| memcpy | `0x083E7F2C` | slot copy; also used by AddBagItem |

**Complete caller set of GiveMonToPlayer (Thumb BL scan over whole ROM — the
Phase 4 hook/audit surface, only 3):**

| BL site | Subsystem | Classification |
|---|---|---|
| `0x080A7BDA` | battle engine | **the catch path** (only battle-engine caller; active during our live catch) |
| `0x0819FC8E` | daycare/hatch region | daycare-withdraw/hatch family (works over 100-byte records + daycare struct). The give stays exempt (an egg event must never block progress); ✅ **the HATCH is gated as of 2026-09-04** via `0x08349169` → `0x09670000` — see the section at the top of this file. The *"audit in Phase 4"* deferral is closed |
| `0x0820D416` | script engine | ScriptGiveMon (gift path) |

CopyMonToPC's other callers: `0x0820DB1E`, `0x0820DD94` (script gift-to-PC
variants — audit with the above).

## Bag / items (CONFIRMED 2026-07-16 — byproduct of getting Poké Balls)

| Symbol | Address | Evidence |
|---|---|---|
| AddBagItem | `0x0815CCD0` | bl target of additem handler (cmd 0x44 = `0x08208915`); VarGet = `0x08114644`; gSpecialVar_Result = `0x0200560C` |
| Bag pocket descriptor table | EWRAM `0x0200B0D8`, stride 8: {u32 slots*, u8 capacity} | from AddBagItem disasm; pocket 2 = Poké Balls (cap 20, slots→`0x0200EBB8` in our save) |
| Item quantity XOR key | u16 @ `SB2+0xB0` | AddBagItem's `eors`; live-verified (wrote 10 balls, bag UI shows "Poké Ball ×10") |
| gItemsInfo | `0x08868520`, stride 80; name inline +0x3C, pocket byte +0x69; max id 0x362 | "Poké Ball" found inline at item **id 1** (expansion re-ids: 1=Poké, 2=Great, 3=Ultra, 4=Master…) |

## Cheat-code system (CONFIRMED 2026-07-16, Phase 4.1 — static XREF chain)

Full detail + injection design: docs/SELECTION_MECHANISM.md.

| Symbol | Address | Evidence |
|---|---|---|
| Code string table (40 codes) | `0x087D9294`.. | charmap text, 0xFF-terminated, 4-aligned variable length |
| Special 0x221 (entry screen) | `0x0813F848` | `DoNamingScreen(5, 0x0203CCE0, 0,0,0, 0x08190B55)` |
| DoNamingScreen | `0x08186BC8` | arg shape matches donor |
| Code buffer | EWRAM `0x0203CCE0` | dest arg of DoNamingScreen; loaded as r4 by matcher |
| Special 0x222 (matcher) | `0x0813F86C` | 40× StringCompare chain; 1-based index (0 none) → gSpecialVar_Result |
| StringCompare | `0x08005D40` | r0==r1 content → returns 0 |
| **gSpecialsTable** | **`0x0828CBF4`** | base from cmd-0x25/0x26 handler literals; special ID = (slot−base)/4 |
| Calling script + switch | `0x083287CD` / `0x083287D0..0x08328993` | compare/goto_if chain k=0..0x28; no-match branch ptr at file `0x3287D7` → `0x08328994` |
| Cheat toggle state | SB1 `+0x1494..0x1499` | bitfield funcs `0x0813F404/0x0813F4BC/0x0813F704/0x0813F71C/0x0813F734`; do not collide with CM save fields |

## In-game trades (CONFIRMED 2026-07-16, Phase 4.3 — static, donor-index method)

Found via donor `data/specials.inc` ordering (trade specials at the same
indices 0xFF/0x100/0x101 in this ROM's specials table — the donor ORDER
transferred even though addresses never do):

| Symbol | Address | Evidence |
|---|---|---|
| GetInGameTradeSpeciesInfo (special 0xFF) | `0x08226FBC` | table slot |
| CreateInGameTradePokemon (special 0x100) | `0x082272A8` → inner `0x08227068` | reads gSpecialVar_0x8004/5 (EWRAM `0x020055FC/FE`), indexes stride-60 structs |
| DoInGameTradeScene (special 0x101) | `0x08227738` | table slot |
| **sIngameTrades** | **`0x08E4D578`**, stride 60, **4 entries** | literal pool of inner create fn (flanked by gPlayerParty/gEnemyParty pools) |

Struct: nickname[11] @+0 (charmap), **received species u16 @+14**, otName
@+41-ish, **requested species u32 @+56**. The 4 trades: DOTS (Seedot 273 ←
Ralts 280), PLUSES (Plusle 311 ← Volbeat 313), SEASOR (Horsea 116 ← Bagon
371), MEOWOW (Meowth 52 ← Skitty 300).

All 4 trade scripts share an identical 17-byte "deal confirmed" junction
(`copyvar 8004,8008; copyvar 8005,800A; special 0x100; special 0x101;
waitstate`) at file `0x2B61E5 / 0x2C8442 / 0x2C8E00 / 0x319684` — the Phase
4.3 gate overlays the first 5 bytes with a goto into per-trade wrapper
scripts that `callnative CM_TradeCheck` first (polite refusal on off-roster,
matching the scripts' own decline idiom).

DexNav note: the catch gate covers DexNav by construction — `0x080A7BDA` is
the ONLY battle-engine caller of GiveMonToPlayer and DexNav catches are
in-battle catches. Live confirmation queued in Phase 6 (unlocks post-gym-2).

## Maps, warps, special vars (CONFIRMED 2026-07-17, Phase 6 — static chain + live)

- **gMapGroups**: file `0xFAF098`, **34 groups** (group 0 base `0xFAE5F0`;
  validated by walking the desk BG events (7,8)/(8,8) → MapEvents `0xEA28B0`
  → header `0xFAA1B0` = entry 58 of group 0 = the known lab map 0.58).
  ⚠ **Decoy**: an 88-entry pointer run at `0xFAEFC0` looks like a groups
  table and is NOT (assigns bogus banks like 61/65/80).
- **Trade scripts hardcode their sIngameTrades index** via `setvar 0x8008, N`
  just before the shared junction — junction order (0x2B61E5, 0x2C8442,
  0x2C8E00, 0x319684) = indices **2, 0, 1, 3**. Requested species u16 at
  struct **+56** (SEASOR wants Bagon 371, DOTS Ralts 280, PLUSES 313,
  MEOWOW Skitty 300). Trade NPC home maps (event→header→group chain):
  SEASOR **7.4** (door on town 0.15 at (12,24)), DOTS 11.10, PLUSES 11.15,
  MEOWOW 26.48.
- **Special-vars pointer table** (vars 0x8000+, used by GetVarPointer):
  ROM `0x0828CB9C` → e.g. VAR_0x8004 storage `0x020055FC`, VAR_RESULT
  (0x800D) `0x0200560C` (matches gSpecialVar_Result).
- **SaveBlock1 head is vanilla-layout**: pos @+0, location @+4 (group,num,
  warpId,pad,x:s16,y:s16), continueGameWarp @+0xC, dynamicWarp @+0x14,
  lastHealLocation @+0x1C. ⚠ **Writing a nonzero continueGameWarp bricks
  boot** (crash at title). Location-only edit + in-game save + continue
  loads the save but comes up black-screen/input-locked — RAM-warping is
  currently NOT usable; use the desk-repoint test technique instead
  (docs/TESTING.md).
- **Received-mon script tail** `0x083289DB`: goto-only, every path ends
  `releaseall; end` (target `0x083289D9` IS `releaseall,end`) — `call`ing
  it never returns. VAR_RESULT semantics in give tails: 0 = went to party
  (nickname flow), 1 = boxed ("transferred to the PC").

## Phase 1 EXIT GATE: CLOSED (2026-07-16)

Catch handler caller ✓, gift handler (ScriptGiveMon) ✓, SendMonToPC ✓,
gPlayerParty+stride ✓, SaveBlock trio ✓, flags/vars offsets ✓, script command
table ✓, free space ✓. Remaining leads for Phase 4 (not gate items):
cheat-code string table + handler ("ILOVEALOLA" — selection mechanism
candidate), DexNav funnel verification (unlocks post-gym-2; regression-test in
Phase 6).

## Wild encounter generation (CONFIRMED 2026-07-17, Phase 7 — live watchpoint/breakpoint trace + exhaustive static BL scan)

Found by walking from `tools/savestates/del_end.ss` into grass headlessly
(`tools/mgba_scripts/wild_gen_trace*.lua`, `MGBA_HEADLESS_DEBUGGER=1`) with a
write-watchpoint on `gEnemyParty+0` (personality field, same offset trick as
the Phase 1f catch trace's `slot1.pid`), then chasing the LR chain one
breakpointed hop at a time (watchpoint LR is unreliable mid-function — the
compiler reuses `lr` as scratch once its true value is pushed to the stack —
so each hop re-anchored on a fresh **function-entry** breakpoint instead,
where `lr` is always the genuine, unclobbered return address):

| Symbol | Address | Evidence |
|---|---|---|
| ZeroMonData | `0x081C09EC` | memset + 2 SetBoxMonData calls + direct level/mail field zeroing; called from both party-zeroing loops |
| ZeroPlayerPartyMons | `0x081C0A38` | loops `gPlayerParty` (literal `0x0201B960`) 6x calling ZeroMonData |
| ZeroEnemyPartyMons | `0x081C0A58` | loops `gEnemyParty` (literal `0x0201BBB8`) 6x calling ZeroMonData; 36 BL callers (every battle start, not wild-specific — not itself a hook candidate) |
| CreateBoxMon | `0x081C0AE8` | box-level field dispatcher: personality field 0 write pinned by the watchpoint trace; species field 18 write independently re-confirms MON_DATA_SPECIES=18; 15 static BL callers (multiple per-call-site-inlined "CreateMon" instances across wild/trainer/hatch/etc — too many to be the hook) |
| SetMonData/SetBoxMonData shared dispatcher | `0x081C37B0` | huge switch-on-field-id (`mov pc,r3` jump table); called by CreateBoxMon and ZeroMonData alike |
| **CreateWildMon** | **`0x0824AA54`** | `void CreateWildMon(u16 species, u8 level)` — r0/r1 truncated via lsl16/lsr16 and lsl24/lsr24 exactly matching the donor prototype; body: ZeroEnemyPartyMons → PickWildMonNature-shaped retry loop (calls `VarGet 0x08114644` then a sync-nature helper) → GetMonPersonality-shaped rejection loop (calls Random32 `0x081F59FC` repeatedly) → CreateBoxMon → direct level write (`strb` at struct+0x54) → stats-calc call. **Exhaustive whole-ROM BL scan: exactly 9 callers** (land/cave, surf, rock smash, all fishing rod tiers, and 2 further contexts — Battle Frontier facility/Safari-style wild generation, harmless to include per spec: "every table that does a random roll"). Static/scripted gifts (ScriptGiveMon, the 112 callnative give sites) never call this function, so they are excluded by construction, no exemption logic needed. |
| Random32 | `0x081F59FC` | JKISS-shaped 4-word state update (x+=const; y^=shifts; z,w,c rotate) — no args, fresh u32 in r0 each call; used pervasively by personality/nature generation, reused for the wild-override's 10% roll and random-family pick |

**9 CreateWildMon BL callers** (the Phase 7 hook/audit surface): `0x081036FE`,
`0x08103876` (both outside the main cluster — Battle Frontier/Safari-style
paths), `0x0824AC24`, `0x0824ACF0`, `0x0824AD50`, `0x0824ADC8`, `0x0824ADF6`,
`0x0824B4E2`, `0x0824B504` (the dense cluster — each a distinct
per-call-site-inlined TryGenerateWildMon/GenerateFishingWildMon variant for
land/water/rock/fishing/repel-check/DexNav-style contexts). All 9 retargeted
to a second scavenged trampoline `0x08470A6C` (same 22-byte 0xFF run as the
existing catch-gate trampoline `0x08470A64`, immediately after it, still
within BL range of every site — span between farthest sites is only
~1.34 MB, well inside the ±4 MB Thumb window) → `CM_CreateWildMonGated`.

## Headless bring-up notes (Lazarus-specific)

- Seaglass's patched `mgba-headless` runs Lazarus fine (`--script`, screenshots OK).
- Mashing A from frame 300 (every 60f) reaches new-game naming and accepts a
  default name by ~f=3600 — the intro is shorter than Seaglass's truck intro so far.
- Emulator debug spew is huge (~15 MB/min): ALWAYS redirect to a file and grep
  for `HARNESS` (Seaglass gotcha, reconfirmed).
- `H.mash`/`H.press` take `H.KEY.*` numeric constants, not strings.
- **`emu:setBreakpoint` needs `MGBA_HEADLESS_DEBUGGER=1`** (2026-07-16). Stock
  headless never creates `core->debugger`, so script breakpoints returned `-1`
  and silently never fired (0 hits on FlagGet across 6900 frames — harness's
  "empirically verified" claim covered callability, not firing; this also
  explains why Seaglass's breakpoint trace scripts were dead ends headless).
  **Fixed** by a local patch to `mgba_src/src/platform/headless-main.c`
  (attach a module-less debugger when the env var is set) + rebuild. With the
  env var: `setBreakpoint` returns an id ≥ 1 and fires reliably (170 FlagGet
  hits; 933 FlagSet/FlagClear ops traced through new-game init). Costs nothing
  while no breakpoints are set (debugger loop uses `core->runLoop` until
  `hasBreakpoints`); with breakpoints armed the core single-steps — set the
  env var only for trace runs. Watchpoints (`emu:setWatchpoint`) go through
  the same path and should now work too (not yet exercised).

---

## CONFIRMED — OAM sprite API (Phase 3 mugshot renderer, 2026-07-25)

Derived by `tools/find_sprite_api.py` and confirmed **byte-exact by disassembly**,
one at a time. Radical Red and Unbound got this set for free (their low-ROM
vanilla region is untouched, so CFRU's `BPRE.ld` addresses hold); Lazarus is a
full pokeemerald-expansion rebuild, so every symbol had to be mined out of this
binary.

| symbol | address | how it was confirmed |
|---|---|---|
| `gSprites` | **`0x0203B5CC`** | pool word behind the 0x44-stride index in `CreateSprite`; 360 indexing sites across the ROM, all clustered in the sprite.c region |
| `CreateSprite` | **`0x08003A40`** | loop `cmp r0,#64` over `gSprites`, tests inUse, tail-calls `CreateSpriteAt` |
| `CreateSpriteAt` | **`0x08003B24`** | `movs r2,#68` memset of the struct, then fills it from the template |
| `SpriteCallbackDummy` | **`0x08004140`** | `bx lr`; named by 236 templates pointing at it |
| `gDummySpriteAnimTable` | **`0x08E68F18`** | → `0x08E68F9C` = `0x0000FFFF` (ANIMCMD_END); 693 templates |
| `gDummySpriteAffineAnimTable` | **`0x08E68F1C`** | → `0x08E68FA0` = `0x00007FFF`; 1047 templates |
| `LZ77UnCompWram` | **`0x083E5EC0`** | `svc 17; bx lr` |
| `LZ77UnCompVram` | **`0x083E5EC4`** | `svc 18; bx lr` |
| `LoadCompressedSpriteSheet` | **`0x080FCEE4`** | decompresses `src->data` to `0x02000B8C`, builds `{buf, <src+4 word>}`, calls `LoadSpriteSheet` |
| `LoadCompressedSpritePalette` | **`0x080FCF9C`** | same shape but copies only `ldrh [src,#4]` (the tag), calls `LoadSpritePalette` |
| `LoadSpriteSheet` | **`0x08005410`** | |
| `LoadSpritePalette` | **`0x080056C4`** | loops the 16-entry palette tag table at `0x03004B38` against `palette->tag` |
| `IndexOfSpritePaletteTag` | **`0x080057E8`** | 16-entry loop, returns index or `0xFF` |
| `GetSpriteTileStartByTag` | **`0x080055B8`** | 64-entry loop over the tile tag table, returns start or `0xFFFF` |
| `IndexOfSpriteTileTag` | **`0x080055E8`** | 64-entry loop, returns index or `0xFF` |
| `FreeSpritePaletteByTag` | **`0x08005828`** | finds the tag then stores `-1` (TAG_NONE) into the table — the store is what identifies it |
| `AllocSpriteTileRange` | **`0x0800564C`** | writes tag/start/count into the parallel tables |
| `gDecompressionBuffer` | **`0x02000B8C`** | destination both compressed loaders decompress into |
| tile tag table | `0x03004838` (64 × u16) | IWRAM |
| tile range table | `0x030048B8` | IWRAM |
| palette tag table | `0x03004B38` (16 × u16) | IWRAM |

**struct layouts are identical to the FireRed family** — verified in
`CreateSpriteAt`'s own code, not assumed: `struct Sprite` stride **`0x44`**,
`inUse` at **`+0x3E` bit 0**, `template` at **`+0x14`** (`str r3,[r4,#20]`),
`callback` at `+0x1C`, `pos` at `+0x20`/`+0x22`. `struct SpriteTemplate` =
`{u16 tileTag, u16 paletteTag, ptr oam, ptr anims, ptr images, ptr affineAnims,
ptr callback}`. `CompressedSpriteSheet` = `{ptr data, u16 size, u16 tag}` with
size **decompressed**; `CompressedSpritePalette` = `{ptr data, u16 tag}`.

**⚠️ Two codegen traps, each of which made a working fingerprint find nothing:**
1. FireRed's build reads the inUse byte as `adds rA,#62; ldrb rA,[rA,#0]`; this
   build emits `adds rA,#60; ldrb rA,[rA,#2]` (LDRB's imm5 only reaches 31, so
   where the offset is split is the compiler's choice). Matching only the
   FireRed form returns zero hits and reads as "this engine is different".
2. FireRed's `LoadCompressedSpriteSheet` merges `size | tag << 16` with
   ldrh/lsls/orrs — a beautiful fingerprint this build does not use, because it
   copies the struct's second word wholesale. Fingerprint the **callee**
   (`LZ77UnCompWram`, a two-instruction BIOS thunk) rather than the arithmetic.

**OPEN: `FreeSpriteTilesByTag` is not yet located.** `IndexOfSpriteTileTag` and
`GetSpriteTileStartByTag` are both confirmed, but the function that writes
TAG_NONE back into the tile tag table has not been pinned — it does not use the
`movs #1; negs` idiom its palette counterpart does, so the obvious scan misses
it. Two ways forward, both viable without it: reuse the allocation across shows
via `GetSpriteTileStartByTag` + `LZ77UnCompVram` into `0x06010000 + start*32`,
or accept a single permanent 64-tile allocation. Do not free tiles by poking the
table directly — the allocator's own bitmap would go out of sync with it.

`callnative` (script command **`0x23`**) is already proven in this ROM: the
injector retargets 112 inline `callnative` script pointers.

## Roster display (2026-09-27, ported from Seaglass): ✅ SHIPPED, LIVE

Same engine and author as Seaglass, so the design transfers unchanged. Every
address below was re-derived from THIS binary. Method, in order:
- the opcode handlers from the command table
- the callback table from its load pattern
- the window and sprite API from the ROM's own set 1
- the icon path, traced live

| what | addr | how it was read |
|---|---|---|
| `ScrCmd_dynmultichoice` (0xE3) / `dynmultipush` (0xE4) | `0x08209AE9` / `0x08209C49` | cmd table `0x0828C7DC`; same byte layout as Seaglass |
| opcode `0x00` | `0x08208251` | `movs r0,#0; bx lr` (a nop; the stack form's NULL word relies on it) |
| `Alloc(size,0)` / `StringExpandPlaceholders` | `0x080033EC` / `0x080061C0` | dynmultipush |
| `MultichoiceDynamic_PushElement(name, id)` | `0x0820B93C` | dynmultipush (r0/r1) |
| `sDynamicListMenuEventCollections` | `0x08CEBB04` → **relocated `0x09674000`** | four `cmp r1,#255`-gated loads `0x0820BA6C` / `0x0820BBCA` / `0x0820BC80` / `0x0820BF8E` through literals `0x0820BAA8` / `0x0820BD64` (shared) / `0x0820C078`; `0x08CEBB34` at `0x0820CC0C` is another object |
| set 1 (item icon) | `0x0820B6B9` / `0x0820B735` / `0x0820B7DD` | the decoding key for everything below |
| `sDynamicMenuEventScratchPad` (ptr) | `0x0201EFA0` | set 1 |
| `gWindows` / `gSprites` | `0x0203D79C` / `0x0203B5CC` | set 1; `gSprites` matches `src/character_sprite.c` (live-verified) |
| `AddWindow` / `RemoveWindow` | `0x08008EA4` / `0x08009080` | set 1 |
| `SetStandardWindowBorderStyle` / `ClearStdWindowAndFrame` | `0x08176678` / `0x08176034` | set 1 |
| `FillWindowPixelBuffer` / `CopyWindowToVram` | `0x08009668` / `0x08009178` | set 1 |
| `FreeSpriteTilesByTag` / `FreeSpritePaletteByTag` / `DestroySprite` | `0x08005518` / `0x08005828` / `0x08003E04` | set 1 (the first closes the long-open "never located" note) |
| **`gSpeciesInfo`** | **`0x08C7A338`, stride 212** | `CreateMonIcon`'s literal; the "species name table" `0x08C7A364` is +44 |
| icon / female icon / palette index | +120 / +124 / low 3 bits of +134 | ✅ live |
| `gMonIconPaletteTable` | `0x08CCC360` | tags `0xDAC0+i` |
| `CreateMonIcon(species, cb, x, y, subpri, personality)` | `0x081CFE08` | ✅ live: the party menu passes species 25 |
| `SpriteCB_MonIcon` / `FreeAndDestroyMonIconSprite` | `0x081D0321` / `0x081D0110` | the latter's entry is the `movs r2,#0` BEFORE its push |
| `LoadMonIconPalette` / `FreeMonIconPalette` | `0x081D0164` (twin `0x081D01A0`) / `0x081D02C0` (twin `0x081D02F0`) | each entry is one `lsls` before its `push` |
| desk script / after its yes/no | `0x083287A7` / `0x083287BE` | `delay 2; loadword "Please enter the code."` |
| desk naming special `0x221` | `0x0813F848` | `gSpecials` `0x0828CBF4` |

- **Four BG events run the desk script:** (7,8) and (8,8) at the University
  desk, and (3,1) in two other maps (file `0xEA28A0`, `0xEA28AC`, `0xEAAD54`,
  `0xEAB010`). **All four are repointed** to the pre-entry at `0x09677000`.
  Only (8,8) was repointed at first, and the live test caught it: the player in
  `cm_red_active.ss` faces (7,8).
- **Pre-entry:** `checkflag 0x2B0; goto_if unset → 0x083287A7` (stock). With
  CM on: *View roster / Enter a code*. "Enter a code" lands at `0x083287BE`,
  skipping the redundant yes/no.
- **Evidence:** `verify_artifacts` section 15 (23 checks),
  `roster_display_negative_test.py` 16/16, `mon_icon_path_probe.lua` 7/7 (plus
  the offset-116 and stride-208 tampers, which fail), and `cm_roster_menu_test.lua`
  (roster 10/10 as Misty, char 10; code 3/3; off 3/3, which reaches the stock
  desk's naming special).

## Exp. Share (2026-10-21): native, party-wide, CM on or off ✅ LIVE

| what | addr | notes |
|---|---|---|
| Rotom Phone give | script `0x08382D5F` | `delay 5; additem 461, 1; setflag 0x495; additem 0x33C, 1` then "The EXP Share and Outfit Box were added to the Bag!". Pre-gym-1, after the delivery errand (NOT the intro). No CM check. |
| `IsExpShareEnabled` | `0x080D1270` | `FlagGet(0x495)`; BL callers `0x080951B6`, `0x080953A4`, `0x08095610`, `0x08095700` (getexp) + `0x0816280E` |
| item 461 | Exp. Share | the Gen 6+ toggle item |
| `gBattleMons` | `0x02000360`, stride 0x60 | speed +0x06, moves +0x0C, hp +0x2A |

Evidence: verify §21 (2 checks), `exp_share_negative_test.py` 5/5; live `cm_exp_share_give_test.lua`
(real give run from the desk with CM off; control enters after the setflag and FAILS) and
`cm_exp_share_test.lua` (CM off, a real won battle: a bench mon gains EXP only with 0x495 set).
Species 443-445 (Gible line) are all-zero `gSpeciesInfo` entries: not in this game.

## Overworld sprite (2026-10-22)

The player's walk/run sprite follows the chosen character (`src/ow_sprite.c`, planner
`tools/character_mode/lazarus_ow_player.py`). Same design as Seaglass, addresses re-derived:
- `GetObjectEventGraphicsInfo 0x081183B8` (orig `404a94460304180c`, literal `0xFE1C0000` at
  `0x081184BC`; the only reader of `gObjectEventGraphicsInfoPointers 0x087AC934`) -> 8-byte entry
  trampoline -> `CM_GetObjectEventGraphicsInfo`. With CM on and the id one of the 29 on-foot outfit ids
  (`gOutfits 0x085E4C38`, 15 x 0x4C, `avatarGfxIds[2][4]` at +0x1C; 0x1D8 excluded, two map NPCs use
  it), it returns the character's info from a u32[NUM_CHARACTERS] table; otherwise it replays the
  original and resumes.
- `ObjectEventSetGraphicsId 0x08117C70`, `gObjectEvents 0x0200566C` (stride 0x24): the activation
  callnative is now `CM_SweepThenRefresh` (the party sweep, then a sprite refresh). The egg and PC
  tails still call the sweep directly.
- Palette table `0x087B6704` (104 entries + `0x11FF` terminator) is copied with the characters'
  palettes appended (tags `0x1400+`) and its 17 literals repointed. Player anims `0x087B1338`.
- Native costumes: Johto / Kalos / Alolan Fashion = Ethan + Lyra, Calem + Serena, Elio + Selene.
- Code `0x09800000` (<= 0x400 B), data `0x09800400`-`0x09C00000`.

Evidence: verify §22 (5 checks; tampering a sheet or restoring the entry bytes fails it); live
`tools/tests/run_ow_sprite_test.sh` (in `run_live_suite.sh`): MISTY 16x32, LUCAS 32x32, PAUL generated,
ETHAN native (images table), ZZZ refused, and a no-hook control that fails.

**Every other player state (2026-12-25): ✅ LIVE.** The hook no longer compares ids: it walks `OW_IDS` ({u16 graphics id, u16 state},
0xFFFF end) and returns `OW_INFO_TABLE[state * NUM_CHARACTERS + character - 1]`. States: walk/run, mach + acro bike, surf, dive, fishing, field move, watering, decorating. Art `sprites/ow_player/<stem>.4bpp`
(walk + run) and `<stem>_act.4bpp` (the rest). ⚠️ The info's `size` must be **512** even for 16-wide on-foot infos: the engine reserves
video memory once, at spawn, and with 256 a later 32x32 frame overwrote the next sprite.

**Battle back sprite (2026-12-25): ✅ LIVE.** `tools/character_mode/trainer_pics.py` (asserts every address below on the
base ROM), `src/back_pic.c`, art `sprites/back/`.

| what | address | notes |
|---|---|---|
| `gTrainerBacksprites` | `0x08482E7C` | 36 rows of 24 B {u8 size 8, u8 frames, sheet {gfx, bytes, tag}, LZ palette {ptr, tag}, anims}; 17 literal readers, all repointed to a copy with one more row per character |
| `sTrainerBackSpriteTemplates` | `0x08CCB168` | 36 SpriteTemplates, parallel; `images` at +12; 1 reader (`0x081C2D68`) |
| throw animations | `0x084829D4` / `0x084829E0` | 4-frame / 5-frame form. Characters use the 5-frame one: rest 0; the short throw this game plays shows 0, 1, 3 |
| `GetPlayerTrainerPicIdByOutfitGenderType(outfit, gender, type)` | `0x0818E7F8` | type 1 = back: draw `0x08060536`, throw `0x08060ECC`, Safari `0x08063388`; type 0 = front: trainer card, Hall of Fame. Entry hook -> `CM_GetPlayerTrainerPicId` (re-implements it; `gOutfits` `0x085E4BEC` + 0x4C x outfit + 0x14) |
| controller table entries | `0x08569408` draw, `0x085694A8` throw, `0x085697C4` Safari draw | |
| natives | rows 28, 29, 8, 9, 30, 31 | Ethan, Lyra, Calem, Serena, Elio, Selene (outfit busts, one still picture, 4-frame form) |

Data `0x09A80000`-`0x09D00000` (code first, <= 0x400 B). Link battles, CM off and a character without art: stock.
One word at `0x08E78B7C` looks like a pointer into row 21 but is compressed picture data.
Evidence: verify (4 checks, `back_checks.py`), `back_pic_negative_test.py` 11/11, live `run_back_pic_test.sh` 8/8.

**Front picture (2026-12-26): ✅ LIVE.** Same tool and C file, art `sprites/front/` (first choice of `emit_sprite_table.py`, so the picker,
the card and the rest show one picture; a character the game draws itself is a pointer to the game's own picture: an "offset" >= 0x08000000).

| what | address | notes |
|---|---|---|
| `gTrainerSprites` | `0x084818B4` | 134 rows of 32 B {u32 y offset; LZ picture ptr, u16 0x800, u16 tag; LZ palette ptr, u16 tag, u16 0; anims 0; mugshot x, y, rotation}; 14 readers + one of +4 + one of +12, all repointed to a copy with one more row per character. The total must stay <= 256: `CreateTrainerSprite` (`0x0812D9BC`) takes a u8 |
| `GetPlayerTrainerPicIdByOutfitGenderType`, type 0 | `0x0818E7F8` | own picture only for return addresses `0x08155820` (Hall of Fame), `0x0806DEE8`, `0x0806EC70` (Battle Dome cards), `0x0823A42A`, `0x0823A4D8` (Continue screen, boy / girl), `0x0822A9F8` (trainer card, unless `gReceivedRemoteLinkPlayers` `0x0300261D`) |
| `PlayerGenderToFrontTrainerPicId(gender)` | `0x081C8044` | -> `CM_FrontPicByGender`; own picture only for the two Pokédex size pages (`0x081B1008`, `0x081BC35C`); link and recorded opponents stay stock |
| the Elite Four / Champion transition | `0x080B4CD0`, 32 bytes | reads `gOutfits` in place, no call; rewritten to call `CM_MugshotPic`, then r1 = 272 as before. Transition id 12 |
| natives | rows 121, 122, 101, 102, 123, 124 | Ethan, Lyra, Calem, Serena, Elio, Selene |

Stays stock on purpose: new-game intro `0x081720B0` / `0x081720EC`, link draw `0x080605A0`. Evidence: verify (5 checks, `front_checks.py`), `front_pic_negative_test.py` 15/15, live
`run_front_pic_test.sh` 17/17 (real screens + every call site on the emulated CPU, no-hook controls).

## EXP rate (QoL, user 2026-10-29; built 2026-10-30): ✅ SHIPPED, LIVE

START > "Exp. Rate" sets VAR 0x40E1 (0 = x1, 1 = x1.5, 2 = x2, 3 = x3, 4 = x0.5); Cmd_getexp scales each mon's award
by N / 2. Every save, CM on or off. Code: `src/character_mode.c` "EXP rate", injector `exp_rate()`.

| what | addr | notes |
|---|---|---|
| `ApplyExperienceMultipliers(s32 *exp, u8 monId, u8 fainted)` | `0x080A90F8` | Lucky Egg / traded / 1.5x boosts on `gBattleMoveDamage` (`0x020004EC`) |
| its only caller | BL `0x0809562E` in Cmd_getexp | after `str r6,[&gBattleMoveDamage]`; the "gained N EXP" buffer (`0x080956D8`) and case 3's exp update read the value after it |
| veneer | `0x081DD64C` | the dead IsRemovingLastPartyMon's last 8 bytes (its pool; base `b6be0102b5be0102`) |
| `sStartMenuItems` | `0x08CF0CBC`, 16 x {text, callback} | 0 Pokédex, 1 Pokémon, 2 Bag, 3 Phone, 4 name, 5 Save, 6 Option, 7 Exit, 8 Retire, 9 link player, 10 Rest, 11 Retire, 12 Bag (pyramid), 13 Debug, 14 DexNav, 15 Quests. Readers: literals `0x0821BC08`, `0x0821BEFC`. Copied to `0x0967C000` with row 16 |
| `sCurrentStartMenuActions` / count / cursor | `0x0201F098` / `0x0201F097` / `0x0201F096` | |
| AddStartMenuAction | `0x0821B57C` | inlined everywhere |
| BuildNormalStartMenu | `0x0821B594` (caller `0x0821B56E`) | Phone if 0x862, Pokémon if 0x860, Bag, DexNav if 0x88F, name, Save, Option (no Exit row). Tail `0x0821B5D8` (28 B) rewritten to append 4, 5, 6, 16 |
| HandleStartMenuInput | `0x0821BE14` | A: PlaySE, Pokédex special case, `gMenuCallback` (`0x03003BB8`) = callback; FadeScreen(1, 0) (`0x081450C0`) unless Exit `0x0821C0C5` / Save `0x0821C065` / Debug `0x0821C0ED` / Retire `0x0821C10D` / Pyramid retire `0x0821C189`. The compare block `0x0821BE54` (56 B) is rewritten in place with "action 16" added |
| StartMenuExitCallback | `0x0821C0C4` | the row's callback runs it, then ScriptContext_SetupScript |
| ScriptContext_SetupScript | `0x0820B2B0` | ctx `0x03003A50`, sLockFieldControls `0x03003B38` |
| VarGet | `0x08114644` | dynmultichoice reads left/top/initial through it, so initial can be VAR_0x8000 |
| chooser script | `0x0967C100` | lockall; callnative CM_ExpRatePrep; message; waitmessage; dynmultichoice; callnative CM_ExpRateSet; closemessage; releaseall; end |

Evidence: verify §24 (6), `exprate_negative_test.py` 7/7, live `cm_exp_rate_test.lua` (x1 35/18, x1.5 52/27, x2 70/36,
x3 105/54, x0.5 17/9; CM_NO_EXPRATE asked x2 FAILS) and `cm_exp_rate_ui_test.lua` (3 chooser cases + the fade control),
all in `run_live_suite.sh`.

## Extras: heal + PC anywhere (QoL round 2 item 3, 2026-11-11): ✅ LIVE

User ruling: a START row, not a key item; every save, CM on or off; no heal limit. Row 16 ("Exp. Rate" until now) is
"Extras" and its script at `0x0967C100` (injector `exp_rate()`) is script-only:
`lockall; checkflag 0x860; goto_if unset -> rate; dynmultichoice (Exp. Rate / Heal party / PC); VAR_RESULT 0 -> rate,
1 -> heal, 2 -> pc; releaseall; end`. rate = the old chooser (unchanged bytes, minus its lockall). heal =
`special 0` (HealPlayerParty), message, waitmessage, waitbuttonpress, closemessage. pc = `special 0x3F; waitstate;
callnative CM_SweepPartyToPCNative` (the same sweep the two vanilla PC scripts got). `CM_NO_EXTRAS=1` builds the
control (`lockall; goto rate`). The block now ends before `EXPRATE_ADDR + 0x200`.
Evidence: verify §24 (+2 checks, 224 total), `exprate_negative_test.py` 7/7, live `cm_extras_test.lua` x5 in
`run_live_suite.sh` (heal, PC, cancel, no-Pokemon, control asked for the heal fails).

## Wild-intro roster hint (QoL B9, 2026-11-08): ✅ LIVE

`CM_BattleStringGated` (BufferStringBattle's BL `0x080880B6` -> marker trampoline `0x081DD62C`): with CM on and a valid
wild species (0 < sp < NUM_SPECIES, the rule `CM_CatchOdds` refuses the ball by) NOT on the roster, both intro copies
(`0x08575304`/`0x08575318`) become the shared record `MARKER_ADDR + NUM_CHARACTERS*64` = `0x09653B80`: "Wild X
appeared! / It is not on your roster." `CM_NO_OFFROSTER=1` -> `build/lazarus_cm_nooffroster.gba` (control). Also the
FIRST live proof that the 2026-08 "destined for" marker reaches a real battle here (Erika + Hoppip: "Wild Hoppip
appeared, destined for ERIKA!"). Live: `tools/mgba_scripts/cm_intro_hint_test.lua` from `del_end.ss` (wild_hunt.lua's
route into grass; species forced at the wild trampoline with CM off, CM set at the marker trampoline), 5 cases in
`run_live_suite.sh`. verify **222**, live suite ALL PASS, checker guard 20/20.
