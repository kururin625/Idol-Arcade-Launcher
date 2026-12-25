"""Menu controls: move around the game's menus with WASD, the arrow keys and the mouse.

The menus have no cursor. Each of the nine cabinet buttons picks the item drawn
above it, Decision confirms and Cancel goes back, so on a keyboard you aim with
the note keys. This adds, in menus only (lives are left alone):

* A / D or Left / Right: highlight the next item along the bottom row (key
  repeat when held). Past the last item it turns the page where the screen
  has pages (song, stage select...), else it wraps around.
* W / S or Up / Down: previous / next page.
* Enter / Escape: confirm / back, as before.
* Mouse: click an item to highlight it, click the highlighted item to
  confirm; right-click goes back; in Yes / No dialogs click No or Yes.
* Controller: the D-pad and the left stick work like the arrow keys, A
  confirms and B goes back; X and Y do nothing in menus. In menus these only
  do that, even where they are bound to a cabinet button.

How: SifacPatch turns keys into cabinet buttons by polling GetAsyncKeyState.
The code (``source/menu-controls/menucontrols.s``, built into
:mod:`menucontrols_code`) swaps that import inside SifacPatch at start-up. To
press a cabinet button it reports the key bound to that button as held for a
moment; while a menu is up it hides keys that are bound to buttons but used
for moving (A, S, D with the default keys), so they don't also press one. It
knows where the highlight is from the button lamps the game lights (the lit
buttons have items, the highlighted one is lit brightest), and the game tells
it when a live starts and ends. SifacPatch loads XInput itself and keeps its
XInputGetState in a variable; the code finds that variable and points it at
its own function, which reads the D-pad and left stick and, in menus, hides
them from SifacPatch.
"""

from __future__ import annotations

import json
import os
import struct
from typing import Any, Callable, Dict, List, Optional

from . import menucontrols_code as mc
from .sifacpatch import vk_code

FOLDER = "Menu Controls"
SECTION_SIZE = 0x1000
NAV_VKS = (0x41, 0x44, 0x57, 0x53, 0x25, 0x26, 0x27, 0x28)  # A D W S, arrows
DEFAULT_KEYS = {"Rhythm1": "a", "Rhythm2": "s", "Rhythm3": "d", "Rhythm4": "f",
                "Rhythm5": "Space", "Rhythm6": "j", "Rhythm7": "k", "Rhythm8": "l",
                "Rhythm9": ";", "Decision": "Enter", "Cancel": "Escape"}

IniGet = Callable[[str, str], Optional[str]]


def _jmp(at: int, dst: int) -> bytes:
    return b"\xe9" + struct.pack("<i", dst - (at + 5))


def _hex(b: bytes) -> str:
    return " ".join("%02x" % x for x in b)


def bindings(ini_get: Optional[IniGet]) -> Dict[str, int]:
    """Virtual-key codes of the keyboard bindings the menus use, from SifacPatch.ini."""
    out = {}
    for action, default in DEFAULT_KEYS.items():
        value = ini_get("Input", action) if ini_get else None
        out[action] = vk_code(default if value is None else value)
    return out


def config_block(keys: Dict[str, int]) -> bytes:
    """The config at the start of the section: lane keys, Decision, Cancel, keys to hide."""
    lanes = [keys.get("Rhythm%d" % i, 0) for i in range(1, 10)]
    bound = set(lanes) | {keys.get("Decision", 0), keys.get("Cancel", 0)}
    swallow: List[int] = [vk for vk in NAV_VKS if vk in bound][:8]
    block = bytearray(0x18)
    block[0:9] = bytes(lanes)
    block[9] = keys.get("Decision", 0)
    block[10] = keys.get("Cancel", 0)
    block[0x10:0x10 + len(swallow)] = bytes(swallow)
    return bytes(block)


def spec(keys: Dict[str, int]) -> Dict[str, Any]:
    """The ``ll3.exe.patch.json`` for menu controls with these key bindings."""
    cfg = config_block(keys)
    code = cfg + mc.CODE[len(cfg):]
    assert len(code) <= SECTION_SIZE
    hooks = [
        (0x140356570, "48 89 4c 24 08 57 48 83 ec 30", mc.HK_INSTALL,
         "start-up: put menu controls into SifacPatch's key reading"),
        (0x140146193, "48 8d 05 6e 8b 5e 00 4c 89 41 08 48 89 01", mc.HK_LIVE_CTOR,
         "live started (menu controls off)"),
        (0x1401463C0, "48 89 5c 24 08 57 48 83 ec 20", mc.HK_LIVE_DTOR,
         "live ended (menu controls on)"),
    ]
    patches = []
    for va, original, target, note in hooks:
        n = len(original.split())
        patches.append({"va": hex(va), "original": original,
                        "patched": _hex(_jmp(va, target) + b"\x90" * (n - 5)), "note": note})
    return {"sections": [{
        "name": ".menunav", "va": hex(mc.BASE), "size": hex(SECTION_SIZE),
        "characteristics": "0xe0000020",   # code, readable, writable (its state), executable
        "data": _hex(code),
        "patches": patches,
    }]}


def write_mod(data_dir: str, enabled: bool, ini_get: Optional[IniGet]) -> Optional[str]:
    """Write the built-in menu-controls mod under *data_dir*; return its folder (None if off)."""
    folder = os.path.join(data_dir, "builtin", FOLDER)
    if not enabled:
        for name in ("ll3.exe.patch.json", "mod.json"):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
        return None
    os.makedirs(folder, exist_ok=True)
    meta = {"name": "Menu controls", "author": "kururin625",
            "description": "WASD, arrow keys and mouse in menus. Set in the launcher's settings."}
    for name, data in (("mod.json", meta), ("ll3.exe.patch.json", spec(bindings(ini_get)))):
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
