#!/usr/bin/env python3
"""Assemble renderscale.s into idolarcade/renderscale_code.py.

Needs GNU binutils (as, ld, objcopy, nm) for x86-64. Only developers run this:
the launcher ships the generated module, so players need nothing.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "idolarcade", "renderscale_code.py")
BASE = 0x140C80000
# Places in ll3.exe (Next Stage 2.4.1) the code uses.
GAME = {
    "IAT_GetModuleHandleW": 0x140531438, "IAT_GetProcAddress": 0x140531440,
    "DEVICE_PTR": 0x140B4D5F0, "CONTEXT_PTR": 0x140B4D640,      # ID3D11Device*, ID3D11DeviceContext*
    "BACK_RT": 0x1402EBAD5,
    "BACK_VIEW": 0x1402ECE73,
    "OFFSCREEN_RET": 0x14011A814,       # after the offscreen-texture pool's call of the creation
    "BACK_CREATE": 0x140331AA3, "BACK_CREATE_FAIL": 0x140331B2D,
}
SYMBOLS = ("rt_hook", "view_size", "create_hook", "installed", "end_of_code")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        obj, elf, raw = (os.path.join(tmp, n) for n in ("r.o", "r.elf", "r.bin"))
        subprocess.run(["as", "--64", "-o", obj, os.path.join(HERE, "renderscale.s")], check=True)
        subprocess.run(["ld", "-o", elf, "-Ttext=0x%x" % BASE, "-e", "0", obj]
                       + ["--defsym=%s=0x%x" % kv for kv in GAME.items()], check=True)
        subprocess.run(["objcopy", "-O", "binary", "-j", ".text", elf, raw], check=True)
        code = open(raw, "rb").read()
        nm = subprocess.run(["nm", elf], check=True, capture_output=True, text=True).stdout
    syms = {}
    for line in nm.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[2] in SYMBOLS:
            syms[parts[2]] = int(parts[0], 16)
    missing = [s for s in SYMBOLS if s not in syms]
    if missing:
        print("missing symbols: " + ", ".join(missing), file=sys.stderr)
        return 1
    lines = ['"""Machine code for renderscale.py, made by source/render-scale/build.py."""', "",
             "# Generated: do not edit. Change renderscale.s and run build.py.", "",
             "BASE = 0x%X" % BASE, ""]
    for s in SYMBOLS:
        lines.append("%s = 0x%X" % (s.upper(), syms[s]))
    lines += ["", "CODE = bytes.fromhex("]
    h = code.hex()
    for i in range(0, len(h), 96):
        lines.append('    "%s"' % h[i:i + 96])
    lines += [")", ""]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("%d bytes -> %s" % (len(code), os.path.normpath(OUT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
