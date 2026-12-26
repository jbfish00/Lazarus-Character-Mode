"""The player's own look in every state (bike / ride, surf, underwater, field move, fishing, watering...), 2026-12-25.

Used by verify_artifacts.py. Expected values are LITERALS (the stock player's graphics ids, read off the base ROM once by
../game_plans/art_gaps_2026-12-25/gbc_style/mapscan.py) and the vendored art, never the builder's own tables."""
import struct

DIVE_TAG, NO_TAG = 0x1115, 0x11FF
STATE_NAMES = ("foot", "ride", "surf", "under", "field", "fish", "water", "deco")
FRAMES = dict(ride=27, surf=12, under=9, field=5, fish=12, water=9, deco=1)
# (foot, ride, surf, underwater, field move, fishing, watering, decorating), outfit by outfit, male then female
OUTFITS = (
    (0, 63, 2, 111, 3, 137, 191, 193), (89, 91, 92, 112, 93, 138, 192, 194),
    (320, 323, 321, 324, 322, 325, 326, 327), (328, 331, 329, 332, 330, 333, 334, 335),
    (304, 307, 305, 308, 306, 309, 310, 311), (312, 315, 313, 316, 314, 317, 318, 319),
    (336, 339, 337, 340, 338, 341, 342, 343), (344, 347, 345, 348, 346, 349, 350, 351),
    (288, 291, 289, 292, 290, 293, 294, 295), (296, 299, 297, 300, 298, 301, 302, 303),
    (352, 355, 353, 356, 354, 357, 358, 359), (360, 363, 361, 364, 362, 365, 366, 367),
    (270, 274, 272, 275, 273, 276, 277, 278), (279, 283, 281, 284, 282, 285, 286, 287),
    (368, 371, 369, 372, 370, 373, 374, 375), (376, 379, 377, 380, 378, 381, 382, 383),
    (384, 387, 385, 388, 386, 389, 390, 391), (392, 395, 393, 396, 394, 397, 398, 399),
    (400, 403, 401, 404, 402, 405, 406, 407), (408, 411, 409, 412, 410, 413, 414, 415),
    (416, 419, 417, 420, 418, 421, 422, 423), (424, 427, 425, 428, 426, 429, 430, 431),
    (252, 256, 254, 257, 255, 258, 259, 260), (261, 265, 263, 266, 264, 267, 268, 269),
    (432, 435, 433, 436, 434, 437, 438, 439), (440, 443, 441, 444, 442, 445, 446, 447),
    (448, 451, 449, 452, 450, 453, 454, 455), (456, 459, 457, 460, 458, 461, 462, 463),
    (464, 467, 465, 468, 466, 469, 470, 471), (472, 475, 473, 476, 474, 477, 478, 479))
NPC_USED = (472,)          # Hylian Heroes (f), on foot: two map people wear it
IDS = [(o[k], k) for k in range(8) for o in OUTFITS if o[k] not in NPC_USED]
NATIVES = {"Ethan": OUTFITS[20], "Lyra": OUTFITS[21], "Calem": OUTFITS[22], "Serena": OUTFITS[23], "Elio": OUTFITS[24], "Selene": OUTFITS[25]}


def check(orig, patched, owp, chars, sheets, table, natives):
    """[(label, ok, detail)]: the id list, then every state's info / frames / palette for every character."""
    R = lambda a: a - 0x08000000
    u32 = lambda rom, a: struct.unpack_from("<I", rom, R(a))[0]
    n = len(chars)
    ids = IDS
    want = b"".join(struct.pack("<HH", i, k) for i, k in ids) + b"\xFF" * 4
    out = []
    lits = {struct.unpack_from("<I", patched, R(owp.OW_CODE_ADDR) + o)[0] for o in range(0, 0x140, 4)}
    hits = [v for v in lits if 0x08000000 <= v < 0x08000000 + len(patched) - len(want)
            and bytes(patched[R(v):R(v) + len(want)]) == want]
    out.append((f"player states: the hook's id list is the {len(ids)} stock player ids, each with its state", len(hits) == 1, f"{hits}"))
    bad, seen = [], 0
    for ci, c in enumerate(chars):
        name = c["character"]
        foot = u32(patched, table + 4 * ci)
        if foot == 0 and not c.get("hidden") and (name in natives or name in sheets):
            bad.append(f"{name}/foot")       # nothing to compare the other states with
            continue
        for k, st in enumerate(STATE_NAMES):
            p = u32(patched, table + 4 * (n * k + ci))
            if c.get("hidden") or (name not in natives and name not in sheets):
                ok = p == 0
            elif name in natives:
                ok = p == u32(orig, owp.INFO_TABLE + 4 * natives[name][k])
            elif st == "foot":
                ok = p != 0
            else:
                e = sheets[name]
                a, cnt = e.get("actions", {}).get(st, (0, 0))
                raw = (owp.SHEETS / f"{e['stem']}_act.4bpp").read_bytes()
                stock = u32(orig, owp.INFO_TABLE + 4 * next(i for i, s in ids if s == k))
                ok = p != 0 and cnt == FRAMES[st]
                if ok:
                    tag, refl, size, w, h = struct.unpack_from("<HHHhh", patched, R(p) + 2)
                    ok = ((size, w, h) == (512, 32, 32) and u32(patched, p + 0x18) == u32(orig, stock + 0x18)
                          and tag == (DIVE_TAG if st == "under" else struct.unpack_from("<H", patched, R(foot) + 2)[0])
                          and (refl == NO_TAG) == (struct.unpack_from("<H", orig, R(stock) + 4)[0] == NO_TAG))
                    im = u32(patched, p + 0x1C)
                    for f in range(cnt):
                        d, sz = struct.unpack_from("<II", patched, R(im) + 8 * f)
                        ok = ok and sz == 512 and bytes(patched[R(d):R(d) + 512]) == raw[(a + f) * 512:(a + f + 1) * 512]
                        seen += 1
            if not ok:
                bad.append(f"{name}/{st}")
    out.append((f"player states: every offered character's ride, surf, dive, field-move, fishing and watering frames are its own "
                f"sheet, in its own palette ({seen} frames)", not bad and seen > 0, ", ".join(bad[:5])))
    return out
