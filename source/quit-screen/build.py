#!/usr/bin/env python3
"""Assemble quitscreen.s into idolarcade/quitscreen_code.py.

Needs GNU binutils (as, ld, objcopy, nm) for x86-64. Only developers run this:
the launcher ships the generated module, so players need nothing.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "idolarcade", "quitscreen_code.py")
BASE = 0x140C90000
# Places in ll3.exe (Next Stage 2.4.1) the code uses.
GAME = {
    "IAT_timeGetTime": 0x1405319A8, "IAT_DestroyWindow": 0x140531730,
    "APP_SCENE_MGR": 0x14084FFE0,       # the app object (0x14084FFB0) + 0x30: the scene manager
    "VT_SC_SETUP": 0x14072C8F0, "VT_SC_GAME": 0x14072C868,
    "VT_SC_TRAVEL": 0x14072CD68, "VT_SC_CLOSING": 0x14072C738,
    "SOUND_MGR": 0x140BBBBF8,           # the sound manager (pointer)
    "CRI_PLAYER_STATUS": 0x140005CFC,   # criAtomExPlayer_GetStatus(player)
    "VT_SOUND_PLAYER": 0x14073F5E8,     # SoundPlayerAdx2, the players with slots
    "FRAME_FN": 0x14032FE30,            # what the main loop calls at 0x140264CF7
    # the window procedure (0x140264A40)
    "BACK_WND_NEXT": 0x140264A8A, "BACK_WND_DESTROY": 0x140264BA0,
    "BACK_WND_DEFAULT": 0x140264A9B, "BACK_WND_RETURN": 0x140264BB1,
}
SYMBOLS = ("wnd_hook", "frame_hook", "end_of_code")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        obj, elf, raw = (os.path.join(tmp, n) for n in ("q.o", "q.elf", "q.bin"))
        subprocess.run(["as", "--64", "-o", obj, os.path.join(HERE, "quitscreen.s")], check=True)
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
    lines = ['"""Machine code for quitscreen.py, made by source/quit-screen/build.py."""', "",
             "# Generated: do not edit. Change quitscreen.s and run build.py.", "",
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
