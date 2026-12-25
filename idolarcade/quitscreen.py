"""Goodbye screen on quit: closing the game during a play saves and says goodbye first.

Without this, closing the game's window (Alt+F4, the close button) quits on
the spot: the card session never ends, so a card profile loses the
play, and there is no goodbye. With it, closing the window during a play
(the menus after the card is read, a live, the travel screen) makes the game
end the play the way it does when the play is over: it saves the profile
and shows the equipped member's "See you next time!" screen, then closes.

* Closing again while that runs, or closing during the goodbye screen
  itself (also when the game got there by itself), closes at once.
* Outside a play (title, attract demo, test mode) the window closes at once,
  as before.
* If the goodbye screen has not started after 30 seconds, the game closes
  anyway.

How: the game's window procedure holds back WM_CLOSE during a play; each
frame, the current scene is told to end with the exit code it gives at the
end of a play, so the game goes on to its closing scene (scClosing), which
ends the card session and shows the goodbye; when that scene is over, the
window is destroyed. The code is ``source/quit-screen/quitscreen.s``, built
into :mod:`quitscreen_code`.
"""

from __future__ import annotations

import json
import os
import struct
from typing import Any, Dict, Optional

from . import quitscreen_code as qc

FOLDER = "Goodbye Screen"
SECTION_SIZE = 0x1000


def _jmp(at: int, dst: int) -> bytes:
    return b"\xe9" + struct.pack("<i", dst - (at + 5))


def _call(at: int, dst: int) -> bytes:
    return b"\xe8" + struct.pack("<i", dst - (at + 5))


def _hex(b: bytes) -> str:
    return " ".join("%02x" % x for x in b)


def spec() -> Dict[str, Any]:
    """The ``ll3.exe.patch.json`` for the goodbye screen on quit."""
    code = qc.CODE
    assert len(code) <= SECTION_SIZE
    wnd, frame = 0x140264A81, 0x140264CF7
    patches = [
        {"va": hex(wnd), "original": "83 fb 02 0f 84 16 01 00 00",
         "patched": _hex(_jmp(wnd, qc.WND_HOOK) + b"\x90" * 4),
         "note": "window procedure: hold back closing the window during a play"},
        {"va": hex(frame), "original": "e8 34 b1 0c 00",
         "patched": _hex(_call(frame, qc.FRAME_HOOK)),
         "note": "every frame: end the play, wait for the goodbye screen, then close"},
    ]
    return {"sections": [{
        "name": ".quitscr", "va": hex(qc.BASE), "size": hex(SECTION_SIZE),
        "characteristics": "0xe0000020",   # code, readable, writable (its state), executable
        "data": _hex(code),
        "patches": patches,
    }]}


def write_mod(data_dir: str, enabled: bool) -> Optional[str]:
    """Write the built-in goodbye-screen patch under *data_dir*; return its folder (None if off)."""
    folder = os.path.join(data_dir, "builtin", FOLDER)
    if not enabled:
        for name in ("ll3.exe.patch.json", "mod.json"):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
        return None
    os.makedirs(folder, exist_ok=True)
    meta = {"name": "Goodbye screen on quit", "author": "kururin625",
            "description": "Closing the game during a play saves and shows the goodbye screen first. "
                           "Set in the launcher's settings."}
    for name, data in (("mod.json", meta), ("ll3.exe.patch.json", spec())):
        path = os.path.join(folder, name)
        text = json.dumps(data, indent=1)
        try:
            with open(path, encoding="utf-8") as fh:
                if fh.read() == text:
                    continue
        except OSError:
            pass
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    return folder
