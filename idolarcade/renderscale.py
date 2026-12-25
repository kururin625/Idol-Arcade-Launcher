"""Render resolution: draw the game at any size instead of its fixed 1920x1080.

The game renders every frame at 1920x1080 and stretches that to the window,
so a 1440p or 4K window only gets a blurry upscale. This patch makes the game
render at the size you choose:

* bigger than 1920x1080 for a sharper picture on big screens;
* bigger than your window for smoother edges (like anti-aliasing:
  ``supersampling``), at the cost of GPU time;
* smaller for slow computers.

How: the engine's 1920x1080 (and 960x540 effect) render targets are created at
the new size; each view keeps the 1920x1080 layout for its 2D projection, so
buttons and notes stay in place; and while an enlarged target is bound, the
viewports and scissor rectangles the game gives in 1920x1080 units are scaled
to it. The code is ``source/render-scale/renderscale.s``, built into
:mod:`renderscale_code`.
"""

from __future__ import annotations

import json
import os
import re
import struct
from typing import Any, Callable, Dict, Optional, Tuple

from . import renderscale_code as rc

FOLDER = "Render Resolution"
SECTION_SIZE = 0x2000
NATIVE = (1920, 1080)
WINDOW = "window"            # config value: render at the window size from SifacPatch.ini
MIN_W, MAX_W = 640, 7680
CHOICES = ["native", WINDOW, "1280x720", "1600x900", "2560x1440", "3200x1800", "3840x2160", "5120x2880"]

IniGet = Callable[[str, str], Optional[str]]


def parse(value: Any) -> Optional[Tuple[int, int]]:
    """A ``WxH`` value as a 16:9 size with even sides (height follows the width); None if not a size."""
    m = re.fullmatch(r"\s*(\d{3,5})\s*[x×*,]\s*(\d{3,5})\s*", str(value or ""))
    if not m:
        m = re.fullmatch(r"\s*(\d{3,5})\s*", str(value or ""))
        if not m:
            return None
    w = max(MIN_W, min(MAX_W, int(m.group(1))))
    w -= w % 32                                  # keeps h = w * 9 / 16 a whole, even number
    return w, w * 9 // 16


def resolve(value: Any, ini_get: Optional[IniGet] = None) -> Optional[Tuple[int, int]]:
    """The size to render at for a config value; None for the game's own 1920x1080."""
    if value == WINDOW:
        w = (ini_get("Display", "Width") if ini_get else None) or ""
        h = (ini_get("Display", "Height") if ini_get else None) or ""
        size = parse("%sx%s" % (w, h))
    else:
        size = parse(value)
    return None if size in (None, NATIVE) else size


def normalize(value: Any) -> str:
    """The config value to store for what the user picked or typed."""
    text = str(value or "").strip().lower()
    if text.startswith("same") or text == WINDOW:
        return WINDOW
    size = parse(text)
    if size is None or size == NATIVE:
        return "native"
    return "%dx%d" % size


def label(value: Any) -> str:
    v = normalize(value)
    if v == "native":
        return "1920×1080 (original)"
    if v == WINDOW:
        return "Same as window size"
    return v.replace("x", "×")


def _jmp(at: int, dst: int) -> bytes:
    return b"\xe9" + struct.pack("<i", dst - (at + 5))


def _hex(b: bytes) -> str:
    return " ".join("%02x" % x for x in b)


def config_block(w: int, h: int) -> bytes:
    """The config at the start of the section (see renderscale.s)."""
    return struct.pack("<IIIIIIff", (h << 16) | w, ((h // 2) << 16) | (w // 2), w, h, w // 2, h // 2,
                       w / 1920.0, h / 1080.0)


def spec(w: int, h: int) -> Dict[str, Any]:
    """The ``ll3.exe.patch.json`` that renders at *w* x *h*."""
    cfg = config_block(w, h)
    code = cfg + rc.CODE[len(cfg):]
    assert len(code) <= SECTION_SIZE
    hooks = [
        (0x1402EBAD0, "4c 89 44 24 18", rc.RT_HOOK, "engine render targets: created at the new size"),
        (0x1402ECE6D, "8b 50 3c 8b 48 40", rc.VIEW_SIZE, "views: 2D projection keeps the 1920x1080 layout"),
        (0x140331A9B, "85 c0 0f 88 8a 00 00 00", rc.CREATE_HOOK,
         "after D3D11CreateDevice: scale viewports while an enlarged target is bound"),
    ]
    patches = []
    for va, original, target, note in hooks:
        n = len(original.split())
        patches.append({"va": hex(va), "original": original,
                        "patched": _hex(_jmp(va, target) + b"\x90" * (n - 5)), "note": note})
    return {"sections": [{
        "name": ".rscale", "va": hex(rc.BASE), "size": hex(SECTION_SIZE),
        "characteristics": "0xe0000020",   # code, readable, writable (its state), executable
        "data": _hex(code),
        "patches": patches,
    }]}


def write_mod(data_dir: str, value: Any, ini_get: Optional[IniGet] = None) -> Optional[str]:
    """Write the built-in render-resolution mod; return its folder (None at the game's own size)."""
    folder = os.path.join(data_dir, "builtin", FOLDER)
    size = resolve(normalize(value), ini_get)
    if size is None:
        for name in ("ll3.exe.patch.json", "mod.json"):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
        return None
    os.makedirs(folder, exist_ok=True)
    meta = {"name": "Render resolution: %dx%d" % size, "author": "kururin625",
            "description": "Set in the launcher's settings."}
    for name, data in (("mod.json", meta), ("ll3.exe.patch.json", spec(*size))):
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
