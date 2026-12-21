# Solo Mode (2026-12-05)

A third way to play beside Character Mode and the plain game. Pick **one Pokémon by its national Pokédex number**,
get it at **Lv. 5**, and only that Pokémon's family may battle. Rulings: `Character Hacks/game_plans/SOLO_MODE_PLAN.md`
section 0. Every number and form: [`SOLO_DEX.md`](SOLO_DEX.md) (generated).

## How to play

At the **Acrisia University desk**, enter a code: **`SOLO`** followed by the number, e.g. **`SOLO25`** for Pikachu
(`solo25` works too; the number is typed on the symbols page, SELECT). A list of that number's entries opens (forms:
Raichu / Raichu-Alola, Minior's colours, ...); A picks one, B cancels. Then:

- "Solo Mode is on!", and **the Pokémon you have go to the PC** (the starter the game gave you: the chosen Pokémon
  replaces it, ruling 5). You can withdraw them later.
- The chosen Pokémon joins the empty party at Lv. 5 (the usual "received" message and nickname prompt).

The code is refused while Character Mode is on, and once Solo Mode is chosen (one mode per save). A number Lazarus does
not have (its dex is curated: 451 numbers) gets the game's own "invalid code" answer.

## Rules in play

- **Only the family battles.** The family is every evolution and pre-evolution and every form (a Mega Evolution counts
  as its base Pokémon). Each battle is given a party of just the family's non-egg members, in party order. Other
  Pokémon you carry can't be sent out or switched in, and they gain no EXP. If the family is defeated, you black out.
  After the battle every Pokémon is back in its own slot, and a Pokémon that levelled up evolves in its own slot.
- **Every wild catch is guaranteed**, any species, any ball, any HP. A catch joins the party (the PC when it is full).
- **Gifts go straight to the PC** (you can withdraw them). The first Pokémon, into an empty party, still goes to
  the party. This includes **Daycare eggs** and the Pokémon you receive in an **in-game trade** (2026-12-10, ruling
  2026-12-08); a party left with only one Pokémon keeps it.
- **Double battles:** a one-trainer double with fewer than two family members able to fight is fought as a single
  against the same team. When **two trainers spot you at once**, the family still fights alone, **one against two**
  (2026-12-10, ruling 2026-12-08: the Unbound / Radical Red rule for every GBA hack).
- Link and recorded battles, the Safari Zone, the Battle Frontier facilities, Trainer Hill, the secret bases and the
  tutorial battle keep the whole party. If no family member in the party can fight, a battle uses the whole party (as
  normal) rather than starting with nothing to send out.
- Battle-only forms (Megas incl. the Legends Z-A ones Lazarus adds, Gigantamax, Primal, Zygarde-Complete, Minior's
  cores, Aegislash-Blade, ...) can't be picked: the game turns them back outside battle. They still count as family.
- Character Mode is off in a Solo save: no roster, roster screen, wild-intro roster line or roster encounters.
  Everything that applies to every save still does (EXP rate, Extras, free tutors, HMs).

- **Blacking out** in a Solo battle (seen live 2026-12-20, `run_live_suite.sh` white / white_off / white_ctl): when the
  family faints the battle ends as a loss. The other party members are never sent out, everyone is back in their own
  slot and the party is healed. With Solo off the same party sends out the next Pokémon instead.

- **Evolving after a Solo battle** (seen live 2026-12-20, `run_live_suite.sh` evo / evo_off / evo_ctl): a Caterpie in party
  slot 1, one EXP point short of Lv7, wins a wild battle as the only family member (it is slot 0 of the battle's party).
  After the battle the real slot 1 evolves into Metapod and Popplio (slot 0) is untouched: `CM_SoloFinishBattle` moves the
  level-up bits from battle slots to real slots. The `CM_SOLO_OLD_EVO` build leaves the bits on battle slots, so the
  game checks slot 0 instead and Caterpie stays Caterpie (the control fails). With Solo off, slot 1 is Metapod exactly
  when it reached Lv7. The test re-encodes the party mon with `mon_decrypt.lua`'s `M.edit` (decrypt, edit, checksum,
  re-encrypt).

Not seen live: a real two-trainer encounter on the map (the 1-vs-2 layer forces the flag on a wild battle).

## Code

| piece | where |
|---|---|
| state | var 0x40E2 = the chosen species (0 = off); 0x40E3 / 0x40E5 hold the battle copy's pointer for one battle (0x40E3 also carries the picked number's index from the code to the list). Free in the base ROM's map walk (0x40DD-0x40E5; CM owns 0x40E0 / 1 / 4) |
| tables | `tools/character_mode/emit_solo_tables.py` (a donor tool) -> `tools/character_mode/data/solo_tables.json`: national numbers by species NAME (this ROM's own natDexNum field runs one high from Pyroar on), families from the evolution data, battle-only forms from the species flags + form-change tables |
| code | `src/solo_mode.c`, its own unit at 0x09740000; tables from 0x09742000; the pre-script at 0x0974A000 |
| CM shim | untouched: Solo retargets the hook WORDS that point at it and calls the shim's function from its own |
| desk | `gSpecials[0x222]` -> `CM_SoloDispatch` (CM's matcher first, then `SOLO<n>`); the desk switch's branch-0 pointer -> the Solo pre-script (the 0xFFFE / 0xFFFD markers, else CM's confirm script) |
| battle start | the 10 `CB2_InitBattle` pool words -> `CM_CB2_InitBattle`: the original, then the family copy |
| battle end | both `FreeResetData_ReturnToOvOrDoEvolutions` pool words (HandleEndTurn_FinishBattle 0x08087764, the hack's 0x08087850) -> `CM_SoloFinishBattle` |
| catch | the catch-odds veneer's word -> `CM_SoloCatchOddsStub` (odds 255 in Solo, else CM's stub) |
| gifts | the catch / gift trampoline's word -> `CM_SoloGiveGate`; the 112 native-give `callnative` operands -> `CM_SoloGiveNative` |
| Daycare egg | `gSpecials[0xBB]` (EggHatch 0xC5 - 10) GiveEggFromDaycare 0x080FC489 (a thunk to `_GiveEggFromDaycare(sb1 + 0x30AC)`) -> `CM_SoloGiveEgg`: the original, then the new last slot to the PC |
| in-game trades | each of CM's 4 trade wrappers ends `special 0x100; special 0x101; waitstate; goto <resume>`: that goto's word -> a Solo stub `callnative CM_SoloTradeToPC; goto <resume>`, which boxes party slot `gSpecialVar_0x8005` (0x020055FE, the traded slot) |
| 1-vs-2 | `CM_CB2_InitBattle` no longer keeps the whole party for a two-trainer battle with one family member; the engine's SetBattlePartyIds gives player battler 2 the copy's empty slot 1 (absent) |

Controls: `CM_NO_SOLO=1` builds `build/lazarus_cm_nosolo.gba`, the previous release byte for byte (`04c82a4d`). Solo is
the newest tier: every older tier's control (`CM_NO_LEGACY_EFFECTS`, `CM_NO_LEGACY_FORMS`, `CM_NO_COMPAT`,
`CM_NO_LEGACY`, `CM_NO_BEHAVIOUR`, `CM_NO_MOVEBEST`) drops it too, so each still equals its own previous release.
`CM_SOLO_OLD_EVO=1` drops the level-up remap. Live-layer controls (never shipped, own ROM / report names):
`CM_SOLO_OLD_GIFTS=1` -> `lazarus_cm_oldgifts.gba`, `CM_SOLO_OLD_TWO=1` -> `lazarus_cm_oldtwo.gba`.

## Verified

- Static: `tools/tests/check_solo.py`, 14 checks and 11 tampers, plus `solo_off_view(shipping ROM)` equal to the
  `CM_NO_SOLO` build byte for byte. `verify_artifacts.py` (224) and the Legacy / behaviour checkers read the shipping
  ROM through that view.
- Live (`tools/tests/run_live_suite.sh`, Solo block; every layer also runs on the `CM_NO_SOLO` build, where it fails):
  - code at the real naming screen: `solo25` -> the list -> Pikachu Lv. 5 alone in the party, the starter in the PC,
    the pre-script seen stopping on its message; `solo25` with Character Mode on is refused (seen stopping on the
    refusal); `solo1` (not in Lazarus) gets the game's answer and never stops in the pre-script
  - battle: party [Popplio, Pikachu] with Pikachu chosen: the wild battle's party is Pikachu alone and Pikachu is sent
    out; after running, the party is [Popplio, Pikachu] again (control, Solo off: Popplio is sent out)
  - catch: Character Mode off, a full-HP Hoppip on a seed that breaks out: odds 255, caught on the first throw
  - gifts: a native give through a real give site's word sends the Hoppip to the PC (Solo off: it joins the party)
  - Daycare egg (2026-12-10): both Daycare slots filled, the desk runs `special 0xBB`: the egg goes to the PC (Solo off:
    it joins the party; the `CM_SOLO_OLD_GIFTS` build fails)
  - in-game trade (2026-12-10): party [Pikachu, Pikachu], `setvar 0x8005, 1` + the function the wrappers' stub calls:
    slot 1 goes to the PC; a lone Pokémon is never moved; the `CM_SOLO_OLD_GIFTS` build fails
  - 1-vs-2 (2026-12-10): the battle layer with BATTLE_TYPE_TWO_OPPONENTS set while Solo decides: Pikachu alone is still
    fielded; the `CM_SOLO_OLD_TWO` build keeps the whole party and fails
