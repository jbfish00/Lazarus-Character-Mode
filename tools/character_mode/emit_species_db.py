#!/usr/bin/env python3
"""Lazarus species db (Solo Mode, 2026-12-05) in expansion-kit's species_db.json format.

gSpeciesInfo 0x08C7A338, 212-byte records (pokeemerald-expansion 1.9.4, this ROM's RHHEXP header): speciesName +44,
natDexNum u16 +60, evolutions pointer +156 -> {u16 method, u16 param, u16 targetSpecies}, 6 B each, ended by method
0xFFFF or 0. Offsets are the 1.9.4 reference build's (~/src-ports/exp-1.9.4: Pikachu's 25 at +60, Bulbasaur's
evolutions pointer at +156), checked on this ROM: Pikachu's record holds 25 at +60 and "Pikachu" at +44.
usage: python3 -I emit_species_db.py [ROM] [OUT]
"""
import json
import struct
import sys

ROM = sys.argv[1] if len(sys.argv) > 1 else "rom/lazarus-v2.gba"
OUT = sys.argv[2] if len(sys.argv) > 2 else "tools/character_mode/data/species_db.json"
BASE, STRIDE, N = 0x08C7A338, 212, 1561
NAME, NAT, EVOS = 44, 60, 156
CH = {0x00: " ", 0xAB: "!", 0xAC: "?", 0xAD: ".", 0xAE: "-", 0xB0: "…", 0xB4: "'", 0xB5: "♂", 0xB6: "♀", 0xB8: ",",
      0xBA: "/", 0x1B: "é", 0xF0: ":"}


def dec(b):
    out = []
    for c in b:
        if c == 0xFF:
            break
        if 0xBB <= c <= 0xD4:
            out.append(chr(65 + c - 0xBB))
        elif 0xD5 <= c <= 0xEE:
            out.append(chr(97 + c - 0xD5))
        elif 0xA1 <= c <= 0xAA:
            out.append(chr(48 + c - 0xA1))
        else:
            out.append(CH.get(c, "?"))
    return "".join(out)


def main():
    r = open(ROM, "rb").read()
    o = lambda a: a - 0x08000000
    pk = r[o(BASE) + 25 * STRIDE:o(BASE) + 26 * STRIDE]
    assert struct.unpack_from("<H", pk, NAT)[0] == 25 and dec(pk[NAME:NAME + 12]) == "Pikachu", "layout check"
    sp = []
    for i in range(N):
        e = r[o(BASE) + i * STRIDE:o(BASE) + (i + 1) * STRIDE]
        nat = struct.unpack_from("<H", e, NAT)[0]
        ptr = struct.unpack_from("<I", e, EVOS)[0]
        evos = []
        if 0x08000000 <= ptr < 0x0A000000:
            for k in range(10):
                m, p, t = struct.unpack_from("<HHH", r, o(ptr) + 6 * k)
                if m in (0, 0xFFFF):
                    break
                if 0 < t < N:
                    evos.append(dict(method=m, param=p, target=t))
        sp.append(dict(id=i, name=dec(e[NAME:NAME + 13]), natdex=nat, evos=evos))
    json.dump(dict(rom=ROM, layout=dict(table=hex(BASE), stride=STRIDE, name_off=NAME, natdex_off=NAT,
                                        evolutions_off=EVOS, evo_entry_stride=6), species=sp), open(OUT, "w"), indent=0)
    print("species", len(sp), "with a national number", sum(1 for s in sp if s["natdex"]))


if __name__ == "__main__":
    main()
