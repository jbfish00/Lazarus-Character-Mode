#!/usr/bin/env python3
"""Build a TEST-ONLY ROM for the live Solo gift layer (2026-12-05; ruling 9: gifts go straight to the PC).

The University desk (8,8) is repointed (as build_expshare_testrom.py does) at a test entry that runs the hack's own native
give idiom, `callnative <give>; .byte 0, 6; .hword 187 (Hoppip), 5; .word 0`, then `releaseall; end`. <give> is read off a
REAL native-give site of the built ROM (the first of the 112, solo_report.json), so the layer drives exactly the word
the game's own gift scripts call; in the shipping ROM that is CM_SoloGiveNative.

usage: python3 -I tools/tests/build_solo_gift_testrom.py [--control]
--control builds from build/lazarus_cm_nosolo.gba instead (the site holds CM's gate there): the "to the PC" layer must FAIL
on it. Never distributed.
"""
import json, struct, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DESK_BG_PTR_OFF = 0xEA28AC
TEST_SCRIPT_ADDR = 0x09700300        # beside build_expshare_testrom.py's 0x09700200
HOPPIP = 187


def main():
    control = "--control" in sys.argv
    rep = json.loads((ROOT / "build" / "solo_report.json").read_text())
    src = ROOT / "build" / ("lazarus_cm_nosolo.gba" if control else "lazarus_cm.gba")
    d = bytearray(src.read_bytes())
    site = int(rep["native_sites"][0], 16) - 0x08000000
    assert d[site - 1] == 0x23, "the first native-give site is not a callnative"
    give = struct.unpack_from("<I", d, site)[0]
    want = int(rep["shim"]["native"], 16) if control else int(rep["syms"]["CM_SoloGiveNative"], 16)
    assert give == want, "native-give site holds %#x, want %#x" % (give, want)
    script = (bytes([0x23]) + struct.pack("<I", give) + bytes([0x00, 0x06]) + struct.pack("<HHI", HOPPIP, 5, 0)
              + bytes([0x6B, 0x02]))                      # releaseall; end
    off = TEST_SCRIPT_ADDR - 0x08000000
    assert all(b == 0xFF for b in d[off:off + len(script) + 8]), "test-script space not clear"
    d[off:off + len(script)] = script
    struct.pack_into("<I", d, DESK_BG_PTR_OFF, TEST_SCRIPT_ADDR)
    out = ROOT / "build" / ("lazarus_cm_sologift_ctl.gba" if control else "lazarus_cm_sologift.gba")
    out.write_bytes(bytes(d))
    print("test ROM:", out.name, "give %#x" % give, "(control: CM's gate, no Solo)" if control else "")


if __name__ == "__main__":
    main()
