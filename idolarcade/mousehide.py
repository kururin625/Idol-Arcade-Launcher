"""Hide the mouse cursor when it is not in use.

The game shows the normal arrow cursor over its window (in windowed mode),
where it sits on top of the picture. With this patch the cursor disappears
after 3 seconds without the mouse moving and comes back as soon as it moves.
Clicks still work while it is hidden. With the "only during lives" option the
cursor goes as soon as a live starts and comes back when it ends.

How: once per frame, after the game's update, the cursor position is compared
with the last one; the cursor is hidden with ``ShowCursor(FALSE)`` and shown
again with ``ShowCursor(TRUE)``, always as a pair, so the game's own choice
(it hides the cursor in full screen) is kept. A live is on while its UI
controller exists (hooks on its construction and destruction). The code is
``source/mouse-hide/mousehide.s``, built into :mod:`mousehide_code`.
"""

from __future__ import annotations

import json
import os
import struct
from typing import Any, Dict, Optional

from . import mousehide_code as hc

FOLDER = "Hide Mouse"
SECTION_SIZE = 0x1000
FRAME_CALL = 0x140264D0B
UI_CTOR_CALL = 0x1401251B4      # the live's UI controller is made here
UI_DTOR = 0x140144F10           # and destroyed here


def _jmp(at: int, dst: int) -> bytes:
    return b"\xe9" + struct.pack("<i", dst - (at + 5))


def _call(at: int, dst: int) -> bytes:
    return b"\xe8" + struct.pack("<i", dst - (at + 5))


def _hex(b: bytes) -> str:
    return " ".join("%02x" % x for x in b)


def spec(live_only: bool = False) -> Dict[str, Any]:
    """The ``ll3.exe.patch.json`` that hides the idle mouse cursor (only in lives if *live_only*)."""
    code = bytes([1 if live_only else 0]) + hc.CODE[1:]
    assert len(code) <= SECTION_SIZE
    return {"sections": [{
        "name": ".hidemse", "va": hex(hc.BASE), "size": hex(SECTION_SIZE),
        "characteristics": "0xe0000020",   # code, readable, writable (its state), executable
        "data": _hex(code),
        "patches": [{"va": hex(FRAME_CALL), "original": "e8 a0 97 0c 00",
                     "patched": _hex(_call(FRAME_CALL, hc.FRAME_HOOK)),
                     "note": "every frame: hide the cursor after 3 s without moving, show it on movement"},
                    {"va": hex(UI_CTOR_CALL), "original": "e8 f7 fb 01 00",
                     "patched": _hex(_call(UI_CTOR_CALL, hc.CTOR_HOOK)),
                     "note": "a live starts (its UI controller is made)"},
                    {"va": hex(UI_DTOR), "original": "40 53 48 83 ec 20",
                     "patched": _hex(_jmp(UI_DTOR, hc.DTOR_HOOK) + b"\x90"),
                     "note": "a live ends (its UI controller is destroyed)"}],
    }]}


def write_mod(data_dir: str, enabled: bool, live_only: bool = False) -> Optional[str]:
    """Write the built-in hide-mouse patch under *data_dir*; return its folder (None if off)."""
    folder = os.path.join(data_dir, "builtin", FOLDER)
    if not enabled:
        for name in ("ll3.exe.patch.json", "mod.json"):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
        return None
    os.makedirs(folder, exist_ok=True)
    meta = {"name": "Hide the mouse when not in use" + (" (lives only)" if live_only else ""),
            "author": "kururin625",
            "description": ("The cursor is hidden during lives. " if live_only else
                            "The cursor disappears after 3 seconds without moving. ")
                           + "Set in the launcher's settings."}
    for name, data in (("mod.json", meta), ("ll3.exe.patch.json", spec(live_only))):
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
