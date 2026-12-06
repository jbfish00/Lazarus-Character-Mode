#!/usr/bin/env python3
"""Solo Mode tables for Lazarus (2026-12-05), a DONOR tool: run it when the species db changes, commit its output.

Reads tools/character_mode/data/species_db.json (emit_species_db.py, off the ROM) and the reference expansion 1.9.4's
species.h (form labels), through the workspace's shared adapters: ../../expansion-kit/tools/solo_dex.py (db -> donor dict)
and ../../cfru-kit/tools/cfru_solo.py (donor -> family / number / form tables, the SOLO_DEX.md writer). The build
(tools/inject_character_mode.py "Solo Mode") reads only the JSON this writes, so it never needs the other trees.

National numbers come from species NAMES (the real list: Radical Red's donor dex, 1..1025), not from the ROM's natDexNum:
this ROM's field runs one high from Pyroar (668) on (Pyroar is split into Pyroar♂ / Pyroar♀ species, and Zygarde's
Complete-style slot reads 1028, Pecharunt 1026), so the field would give Zygarde 719 and Terapagos 1025. Checked
2026-12-05: every named species with a number matches a real name except Pyroar♂ / Pyroar♀ (-> 668) and Zygarde-Cell
(-> 718); the ROM field then differs from the real number by 0 below 668 and by +1 from 668 on, nothing else.

usage: python3 -I tools/character_mode/emit_solo_tables.py
writes tools/character_mode/data/solo_tables.json and docs/SOLO_DEX.md
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WS = ROOT.parent
REF = Path.home() / "src-ports" / "exp-1.9.4"
sys.path[:0] = [str(WS / "expansion-kit" / "tools"), str(WS / "cfru-kit" / "tools"), str(ROOT / "tools")]
import solo_dex   # noqa: E402
import cfru_solo  # noqa: E402

NAME_FIX = {"Pyroar♂": "Pyroar", "Pyroar♀": "Pyroar", "Zygarde-Cell": "Zygarde"}

# Battle-only forms (not pickable, still family), read off the ROM, because Lazarus's own slots 1524-1560 (Legends Z-A
# Megas and others) have no reference constant: gSpeciesInfo +136 = the flags word (bit 5 isMegaEvolution, 6 primal, 7
# ultra burst, 8 gigantamax: located 2026-12-05 as the only word whose bit 5 is set on Beedrill/Gengar/Gyarados/Aerodactyl-
# Mega and clear on their bases, Lugia's bit 0 set), +164 = formChangeTable ({u16 method, u16 target, u16 x3}, 10 B,
# method 0 ends; Gengar's holds {11, 914}). The engine puts every battle form change back after the battle, so the tables
# cannot say which side of a pair is the lasting form (Minior's HP switch runs both ways). Battle-only is the union of:
#   - the flags (Mega / Primal / Ultra Burst / Gigantamax): every Legends Z-A slot but Froslass / Dragalge, every Gmax;
#   - targets of the Mega / Primal / Ultra Burst / Gigantamax methods (11, 12, 13, 16, 17): Froslass / Dragalge-Mega;
#   - a form whose own table turns it back on withdraw / faint / battle end (4, 5, 7, 8): Greninja-Ash, Zygarde-Complete,
#     Mimikyu-Busted;
#   - the in-battle forms by reference constant, as Radical Red's list (cfru_solo.BATTLE_ONLY), except Minior: this
#     engine makes a Minior in its Meteor form, so the CORE forms are the battle-only ones here.
SPECIES_INFO, STRIDE, FLAGS, FORMTAB = 0x08C7A338, 212, 136, 164
BATTLE = " (battle form)"
TARGET_METHODS = {11, 12, 13, 16, 17}
REVERT_METHODS = {4, 5, 7, 8}
CONST_BATTLE = ("_MEGA", "_PRIMAL", "_GMAX", "NECROZMA_ULTRA", "_ETERNAMAX", "MINIOR_CORE", "AEGISLASH_BLADE",
                "CHERRIM_SUNSHINE", "PALAFIN_HERO", "_ZEN", "WISHIWASHI_SCHOOL", "MIMIKYU_BUSTED", "CRAMORANT_GULPING",
                "CRAMORANT_GORGING", "EISCUE_NOICE", "MORPEKO_HANGRY", "_CROWNED", "ZYGARDE_COMPLETE", "TERAPAGOS_TERASTAL",
                "TERAPAGOS_STELLAR", "MELOETTA_PIROUETTE", "CASTFORM_SUNNY", "CASTFORM_RAINY", "CASTFORM_SNOWY",
                "GRENINJA_ASH", "OGERPON_TERA")


def battle_only_ids(rom, sp, consts):
    import struct
    o = lambda a: a - 0x08000000
    n = len(sp)
    out = set()
    for i in range(1, n):
        f = struct.unpack_from("<I", rom, o(SPECIES_INFO) + i * STRIDE + FLAGS)[0]
        if (f >> 5) & 7 or (f >> 8) & 1:
            out.add(i)
        if any(k in consts.get(i, "") for k in CONST_BATTLE):
            out.add(i)
        p = struct.unpack_from("<I", rom, o(SPECIES_INFO) + i * STRIDE + FORMTAB)[0]
        if 0x08000000 <= p < 0x0A000000:
            for k in range(64):
                m, t = struct.unpack_from("<HH", rom, o(p) + 10 * k)
                if m == 0:
                    break
                if m in TARGET_METHODS and t != i and 0 < t < n:
                    out.add(t)
                if m in REVERT_METHODS and t != i:
                    out.add(i)
    return {i for i in out if sp[i]["natdex"]}


def real_numbers():
    rr = cfru_solo.load(WS / "RadicalRed-Character-Mode/tools/character_mode/rr_pokedex_donor/data.js")
    real = {}
    for v in rr.values():
        if 0 < v.get("dexID", 0) <= 1025:
            real.setdefault(v["name"].lower(), v["dexID"])
    assert len(real) == 1025 and len(set(real.values())) == 1025, len(real)
    return real


def main():
    db = HERE / "data" / "species_db.json"
    sp = json.loads(db.read_text())["species"]
    dx, nsp = solo_dex.donor(db, REF)
    real = real_numbers()
    shift = {}
    for sid, v in dx.items():
        nm = NAME_FIX.get(v["name"], v["name"])
        no = real.get(nm.lower())
        assert no, "no real national number for %r (species %d)" % (v["name"], sid)
        shift[v["dexID"] - no] = shift.get(v["dexID"] - no, 0) + 1
        if v["name"] in NAME_FIX and v["key"] == v["name"]:
            v["key"] = v["name"].replace("♂", " M").replace("♀", " F")
        v["dexID"] = no
    # the ROM field vs the real number: 0 / +1 everywhere but the three named slots (pinned, so a new db is looked at)
    assert set(shift) <= {0, 1, 310, 309, 2, 3}, shift
    bo = battle_only_ids((ROOT / "rom" / "lazarus-v2.gba").read_bytes(), sp, solo_dex.ref_constants(REF))
    for sid in bo & set(dx):
        dx[sid]["key"] = dx[sid]["key"] + BATTLE
    # forms whose reference constant has no plain base constant (SPECIES_BASCULIN_BLUE_STRIPED, ...) keep the bare name in
    # solo_dex; label them from the constant so the form list does not read "Basculin 2"
    groups = {}
    for sid, v in dx.items():
        if sid not in bo:
            groups.setdefault((v["dexID"], v["key"]), []).append(sid)
    for (no, key), ids in groups.items():
        if len(ids) < 2:
            continue
        for sid in ids[1:]:
            c = dx[sid].get("const", "")[len("SPECIES_"):]
            import unicodedata
            stem = "".join(ch for ch in unicodedata.normalize("NFKD", dx[sid]["name"].upper()) if "A" <= ch <= "Z")
            parts = c.split("_")
            k = 1
            while k < len(parts) and "".join(parts[:k]).replace("_", "") != stem:
                k += 1
            if c and k < len(parts):
                dx[sid]["key"] = "%s-%s" % (dx[sid]["name"], " ".join(p.title() for p in parts[k:]))
    # Lazarus's own Zygarde slot (no reference constant; 10%-like stats, ability 312 like Zygarde-Cell; the ROM groups it
    # with 1165 under its own number 1028)
    assert dx[1525]["name"] == "Zygarde" and 1525 not in bo
    dx[1525]["key"] = "Zygarde-Lazarus"
    sys.path.insert(0, str(ROOT / "tools"))
    import inject_character_mode as inj
    cm = inj.load_charmap()
    enc = lambda t: inj.enc_text("".join(ch if ch in cm else {"é": "e", "♂": "M", "♀": "F"}.get(ch, "?") for ch in t), cm)
    st = cfru_solo.tables(dx, nsp, enc, exclude=lambda k: k.endswith(BATTLE))
    assert not st["hack_only"], st["hack_only"]
    out = dict(source="emit_solo_tables.py from data/species_db.json (%d species) + exp-1.9.4 species.h" % len(sp),
               nsp=nsp, count=st["count"], entries=st["entries"], label_stride=cfru_solo.LABEL_STRIDE,
               family=st["family"].hex(), nums=st["nums"].hex(), first=st["first"].hex(), species=st["species"].hex(),
               labels=st["labels"].hex(), excluded=st["excluded"],
               numbers=[r for r in sorted(st["by_no"])])
    (HERE / "data" / "solo_tables.json").write_text(json.dumps(out, indent=0) + "\n")
    cfru_solo.write_doc(ROOT / "docs" / "SOLO_DEX.md", "Pokemon Lazarus", st)
    d = (ROOT / "docs" / "SOLO_DEX.md").read_text()
    old = "Hack-only species have letter ids (X001 ...), entered after 1025 in the picker."
    assert old in d
    d = d.replace(old, "Lazarus has no hack-only species. Type the number at the Acrisia University desk as a code: "
                       "`SOLO25` is Pikachu.")
    (ROOT / "docs" / "SOLO_DEX.md").write_text(d)
    print("species %d, numbers %d, entries %d, battle-only left out %d; ROM field shift %s"
          % (nsp, st["count"], st["entries"], len(st["excluded"]), shift))


if __name__ == "__main__":
    main()
