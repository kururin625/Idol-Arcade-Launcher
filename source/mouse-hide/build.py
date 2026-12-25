#!/usr/bin/env python3
"""Assemble mousehide.s into idolarcade/mousehide_code.py.

Needs GNU binutils (as, ld, objcopy, nm) for x86-64. Only developers run this:
the launcher ships the generated module, so players need nothing.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "idolarcade", "mousehide_code.py")
BASE = 0x140C92000
# Places in ll3.exe (Next Stage 2.4.1) the code uses.
GAME = {
    "IAT_timeGetTime": 0x1405319A8, "IAT_GetCursorPos": 0x140531740, "IAT_ShowCursor": 0x140531800,
    "FRAME_FN": 0x14032E4B0,            # what the main loop calls at 0x140264D0B, after the update
    "UI_CTOR": 0x140144DB0,             # live::UIController's constructor (called at 0x1401251B4)
    "UI_DTOR_BACK": 0x140144F16,        # its destructor (0x140144F10) after the first two instructions
}
SYMBOLS = ("frame_hook", "ctor_hook", "dtor_hook", "cfg_live_only", "end_of_code")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        obj, elf, raw = (os.path.join(tmp, n) for n in ("h.o", "h.elf", "h.bin"))
        subprocess.run(["as", "--64", "-o", obj, os.path.join(HERE, "mousehide.s")], check=True)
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
    lines = ['"""Machine code for mousehide.py, made by source/mouse-hide/build.py."""', "",
             "# Generated: do not edit. Change mousehide.s and run build.py.", "",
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
