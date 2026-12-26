# Pokémon Lazarus with Character Mode: player guide

This patch adds Character Mode and Solo Mode to Pokémon Lazarus v2.0 (by Nemo622), plus quality-of-life and balance changes
that work in every save. You can play it as normal Lazarus and ignore both modes.

## Quick reference

| I want to... | Do this |
|---|---|
| Turn on Character Mode | Cheat code desk in Acrisia University > type the character's code, for example `Cynthia` |
| Turn on Solo Mode | Same desk > type `SOLO` and a National Pokédex number, for example `SOLO25` for Pikachu |
| Type numbers on the code screen | Press SELECT to reach the symbols page |
| See my roster | With Character Mode on, use the desk again > View roster |
| Change character | Same desk > Enter a code > type another code |
| Turn Character Mode off | Same desk > Enter a code > `CMDbgOff` |
| Heal anywhere | START > Extras > Heal party |
| Open the PC anywhere | START > Extras > PC |
| Change the EXP rate | START > Extras > Exp. Rate (x0.5, x1, x1.5, x2 or x3) |
| Relearn a move | The artist who makes "move drawings" in Pythios Town, free |
| Get egg moves | The same artist: egg moves are listed after the level-up moves |
| Evolve a trade Pokémon alone | Linking Cord from the shop at the Ruins of Ahiyawa; Haunter and Gurdurr also evolve by level |
| Buy evolution items | The shop at the Ruins of Ahiyawa; apples in Sofos City |
| Use HMs | Have the HM and the right badge. No Pokémon needs to know the move |
| Turn battle animations back on | START > Options > Battle Scene |

## Install and update

You need your own clean Pokémon Emerald and the official Lazarus v2.0 patch. There are two steps:

1. Clean Pokémon Emerald (U), CRC32 `1F1C08FB`. Apply Nemo622's `Lazarus v2 Patch.bps`.
2. Check the result: SHA-1 `7dcdc7e280bc4631487e13dd37e6e0cea04adea6`, CRC32 `558AE42F`. Apply `lazarus_cm.bps` to it.

Use Floating IPS (Flips) or any other BPS patcher. Don't apply `lazarus_cm.bps` to plain Emerald.

**Updating a save you are already playing**

1. Save **inside the game** (START > Save). Savestates don't carry over to a new build.
2. Keep a copy of your old ROM and its `.sav` file.
3. Patch a clean base ROM again with the new patch. Never patch an already patched ROM.
4. Give the new ROM the **same file name** as the old one, in the same folder, so the emulator finds your `.sav`. On My Boy!
   you can instead copy the `.sav` and rename the copy to match the new ROM.
5. Open the ROM and choose Continue.

Here "clean base ROM" means Lazarus v2.0 from step 1. An existing save can start Character Mode or Solo Mode at any time. Only
the starter kit (shoes, bike, charms) and the "animations off" default need a new game.

## Three ways to play

### Character Mode
Play as a trainer from the games or the anime and use only the Pokémon that character really had.

1. Go to the cheat code desk in **Acrisia University**, the professor's building where you start.
2. Type the character's name without spaces or punctuation (`Red`, `LtSurge`). Capitals don't matter.
3. You get a message with the character's name and their signature Pokémon at Lv. 5.

There are 116 characters. The codes and starters are in the README, and `ROSTERS.md` shows who has what. When you switch it on,
party Pokémon that are not on the roster move to the PC.

### Solo Mode
Pick one Pokémon and go through the game with only its family.

1. At the same desk, type `SOLO` plus the National Pokédex number.
2. Choose the form from the list. B cancels.
3. The Pokémon you had go to the PC, and your pick joins at Lv. 5.

Lazarus has 451 of the numbers. `docs/SOLO_DEX.md` lists them all.

- **Only your Pokémon's family fights.** Every evolution, pre-evolution and form counts as family. Other Pokémon can
  ride along in your party, but they can't be sent out and gain no EXP. If the family is defeated, you black out.
- **Every wild catch succeeds**, whatever the species, ball or HP.
- **Gifts go to the PC**, including Daycare eggs and Pokémon from in-game trades. You can withdraw them.
- **Double battles:** a trainer who uses two Pokémon at once is fought one at a time if you have only one family member able
  to fight. If two trainers spot you together, your family member fights both alone.
- If nobody from the family can fight, your whole party is used, so you can't get stuck. Safari Zone, link, Battle
  Frontier and tutorial battles also use the whole party.

Solo Mode and Character Mode can't be on together. Solo Mode **can't be changed or turned off** later in that save.

### Neither
Don't enter a code. You still get everything in the next section.

## Changes in every save

- START > Extras: free full heal, PC, and EXP rate. Heal and PC appear once you have a Pokémon.
- New games start with the Running Shoes, Mach Bike, Shiny Charm and Oval Charm. Rydel will swap the bike.
- The relearner in Pythios Town shows **every** level-up move whatever the Pokémon's level, and adds its egg moves.
- The HP bar moves instantly. New games start with battle animations off.
- **Stronger moves.** Every official move has the best power, accuracy, PP, effect chance and priority any Pokémon game gave
  it, and its newest type. Nothing the hack had already made better was lowered.
- **Pokémon Legacy balance pass.** Weak Pokémon got better stats and abilities, many level-up moves come earlier, many
  Pokémon have new level-up moves, TMs and egg moves, and some evolve sooner. Nothing was taken away.
- **Critical hits.** 25 classic high-critical moves (Slash, Karate Chop, Razor Leaf, Stone Edge, Leaf Blade...) now crit much
  more often.
- **Surf hits only the foes** in double battles, not your partner.

Lazarus itself already has reusable TMs, a party-wide Exp. Share (you get it with the Rotom Phone, before the first Gym) and HMs
that no Pokémon has to learn.

## Changes only with Character Mode on

- Pokémon on your roster are always caught, with any ball. Pokémon off the roster can't be caught at all. DexNav Pokémon
  follow the same rule.
- A wild Pokémon off your roster says "It is not on your roster." when it appears, so you don't waste a ball.
- About 1 wild encounter in 10 is a Pokémon from your roster, at a stage that fits the level. It works in grass and caves,
  when surfing, with Rock Smash and with every rod. It says "destined for" your character.
- If your character has a legendary, it has a 1% chance to appear in wild encounters until you catch it.
- Gifts off your roster go to the PC. Traders refuse if their Pokémon is off your roster.
- Taking an off-roster Pokémon out of the PC sends it back when you close the PC. The PC won't let you put away your last
  roster Pokémon that can fight.
- You look like your character in everything you do: walking, running, on both bikes, surfing, diving, fishing, using a field
  move, decorating, and in battle, where your character throws the ball.
- Your trainer card, the Continue screen, the Hall of Fame and the start of an Elite Four or Champion battle show your character's picture.

## Getting the most out of it

**Moves**
- Visit the artist in Pythios Town (the third Gym's town) as soon as you get there. He teaches any level-up move at any level,
  so a young Pokémon can learn its best late move straight away. Egg moves are at the end of the list.
- 137 species can learn more TMs, HMs or other taught moves than before, so check your party again when you pick up a TM.
  Lazarus's TMs are reusable, so try them on everyone.

**Evolution**
- The shop at the Ruins of Ahiyawa sells every stone, the Linking Cord, Metal Coat, King's Rock, Reaper Cloth, Razor Claw,
  Razor Fang, Black Augurite, Deep Sea Tooth and Scale, both armors and the apples. Character Mode adds no items to other
  shops.
- Sofos City sells the Sweet, Tart and Syrupy Apple earlier.
- Some evolutions come sooner: Kirlia at Lv. 16, Poliwhirl at 18, Altaria and Swanna at 30, Flygon at 42. Haunter evolves at
  Lv. 42 and Gurdurr at Lv. 40, with no trade.

**Building a team**
- With Character Mode on, any wild area can give you roster Pokémon. If you are missing one, keep looking in an area whose
  levels suit you.
- Unsure what to save a ball for? The line at the start of the battle tells you.

## Good to know

- Many well-known characters are not offered, because Lazarus's Pokédex has too few of their Pokémon. Their codes are refused.
- Some Pokémon on a character's real roster don't exist in Lazarus. They simply never appear. Sycamore, for example, starts
  with Caterpie because Lazarus has no Gible.
- Lazarus's own cheat codes (`ILOVEALOLA`, the `MONO...` codes and so on) still work.
- Eggs always join your party. If the Pokémon that hatches is off your roster, it goes to the PC.
- Pokémon you already own keep their old stats until the game recalculates them: level them up, or put them in the PC and take
  them out again.
- A Solo number Lazarus doesn't have gives the game's normal "invalid code" message.

## Full change lists

| What changed | Contents |
|---|---|
| [Moves](changes/MOVES.md) | 510 moves with new power, accuracy, PP, effect chance, priority or type; 24 that work differently; high-critical moves |
| [Abilities](changes/ABILITIES.md) | 18 abilities that work differently; 75 Pokémon with new abilities |
| [Pokémon](changes/POKEMON.md) | everything new per Pokémon, in one entry each (326 Pokémon) |
| [Evolutions](changes/EVOLUTIONS.md) | 4 new ways to evolve, 8 earlier evolution levels |
| [TMs, tutors and egg moves](changes/TMS_AND_EGG_MOVES.md) | 222 new TM / tutor pairings, 813 new egg moves |
