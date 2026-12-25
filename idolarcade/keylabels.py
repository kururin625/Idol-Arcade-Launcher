"""Button labels for the nine rhythm buttons, made from the player's own bindings.

A mod opts in with a ``key_labels`` block in its ``mod.json``::

    "key_labels": {
        "atlas": "ui/ui_ingame.pac/texture.pac/ui_zkeylabels.png",
        "icons": "icons",
        "cell": [192, 384],
        "centres": [[96, 192], ...nine entries, one per button from the left]
    }

``icons`` holds one folder per label set (``keyboard``, ``xbox``,
``playstation``, ``steamdeck``) with one PNG per key or button, named by
:func:`icon_name`. When the game is built, the launcher picks the set (a
connected controller's, else the keyboard), looks up what each button is
bound to in SifacPatch.ini and lays the nine icons side by side into the
``atlas`` texture: cell N is button N+1, and each icon is centred on the
cell's entry in ``centres``.

A mod whose block also has ``"atlas_controller"`` (a second texture path) and
``"inputs": {"file": "ll3.exe", "va": "0x..."}`` switches labels while
playing: ``atlas`` gets the keyboard labels, ``atlas_controller`` the
controller's, and the launcher writes 11 bytes at ``va`` in the patched
executable: the Windows key codes of the nine rhythm keys, the XInput slot the
game reads (255 for none) and the set to show first (0 keyboard, 1 controller).
With a fixed label set both textures get that set.
"""
from __future__ import annotations

import glob
import os
import re
import subprocess
import sys
from typing import Dict, List, Optional, Sequence, Tuple

from . import controllers, texture

FAMILIES = ("keyboard", "xbox", "playstation", "steamdeck")
FAMILY_LABELS = {
    "auto": "Automatic (controller if one is connected)",
    "keyboard": "Keyboard keys",
    "xbox": "Xbox controller",
    "playstation": "PlayStation controller",
    "steamdeck": "Steam Deck",
}
BUTTONS = ["Rhythm%d" % i for i in range(1, 10)]

# USB vendor ids of controller makers.
VENDOR_FAMILY = {0x045E: "xbox", 0x054C: "playstation", 0x28DE: "steamdeck"}

_PUNCT = {";": "Semicolon", ",": "Comma", ".": "Period", "/": "Slash", "-": "Minus",
          "=": "Equals", "[": "LeftBracket", "]": "RightBracket", "\\": "Backslash",
          "'": "Apostrophe", "`": "Grave"}
_VK = {0x6A: "NumpadMultiply", 0x6B: "NumpadAdd", 0x6D: "NumpadSubtract",
       0x6E: "NumpadDecimal", 0x6F: "NumpadDivide"}
_VK.update({0x60 + i: "Numpad%d" % i for i in range(10)})


def icon_name(family: str, value: str) -> Optional[str]:
    """File name (without .png) of the icon for a SifacPatch binding, or None if unset."""
    v = (value or "").strip()
    if not v or v.lower() in ("none", "0", "disabled"):
        return None
    if family != "keyboard":
        return v                              # controller button names are file-safe
    if len(v) == 1:
        if v.isalnum():
            return v.upper()
        return _PUNCT.get(v)
    if re.fullmatch(r"0[xX][0-9a-fA-F]+", v):
        return _VK.get(int(v, 16))
    return v


# -- which controller? ---------------------------------------------------------
def linux_controllers(text: str) -> List[int]:
    """Vendor ids of gamepads in the text of /proc/bus/input/devices.

    Only devices with gamepad buttons count, so a keyboard or flight stick
    that also offers a joystick interface is not taken for a controller.
    """
    return controllers.gamepad_vendors(controllers.input_devices(text))


def _linux_controllers() -> List[int]:
    return controllers.gamepad_vendors(controllers.read_input_devices())


def _windows_controllers() -> List[int]:
    """Vendor ids of HID gamepads, via SetupAPI."""
    vendors: List[int] = []
    try:
        import ctypes
        from ctypes import wintypes
        setupapi = ctypes.WinDLL("setupapi")

        class GUID(ctypes.Structure):
            _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD),
                        ("d", ctypes.c_ubyte * 8)]

        class DEVINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("ClassGuid", GUID), ("DevInst", wintypes.DWORD),
                        ("Reserved", ctypes.c_void_p)]

        setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
        setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR,
                                                  wintypes.HWND, wintypes.DWORD]
        setupapi.SetupDiEnumDeviceInfo.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
        setupapi.SetupDiGetDeviceRegistryPropertyW.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.DWORD, ctypes.c_void_p]
        setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
        DIGCF_PRESENT, DIGCF_ALLCLASSES = 0x2, 0x4
        SPDRP_HARDWAREID, SPDRP_COMPATIBLEIDS = 0x1, 0x2
        h = setupapi.SetupDiGetClassDevsW(None, "HID", None, DIGCF_PRESENT | DIGCF_ALLCLASSES)
        if not h or h == ctypes.c_void_p(-1).value:
            return vendors
        try:
            i = 0
            while True:
                info = DEVINFO()
                info.cbSize = ctypes.sizeof(DEVINFO)
                if not setupapi.SetupDiEnumDeviceInfo(h, i, ctypes.byref(info)):
                    break
                i += 1
                props = []
                for prop in (SPDRP_HARDWAREID, SPDRP_COMPATIBLEIDS):
                    buf = ctypes.create_unicode_buffer(2048)
                    if setupapi.SetupDiGetDeviceRegistryPropertyW(h, ctypes.byref(info), prop, None,
                                                                  buf, ctypes.sizeof(buf), None):
                        props.append(buf[:].replace("\0", "\n"))
                ids = "\n".join(props).upper()
                if "HID_DEVICE_UP:0001_U:0005" not in ids:      # generic desktop / gamepad
                    continue
                m = re.search(r"VID_([0-9A-F]{4})", ids)
                if m:
                    vendors.append(int(m.group(1), 16))
        finally:
            setupapi.SetupDiDestroyDeviceInfoList(h)
    except Exception:
        pass
    return vendors


def _mac_controllers() -> List[int]:
    vendors: List[int] = []
    try:
        out = subprocess.run(["ioreg", "-r", "-c", "IOHIDDevice", "-l"], capture_output=True,
                             text=True, timeout=10).stdout
    except Exception:
        return vendors
    for block in out.split("+-o "):
        usage = re.search(r'"PrimaryUsage" = (\d+)', block)
        page = re.search(r'"PrimaryUsagePage" = (\d+)', block)
        vid = re.search(r'"VendorID" = (\d+)', block)
        if usage and page and vid and page.group(1) == "1" and usage.group(1) == "5":
            vendors.append(int(vid.group(1)))
    return vendors


def is_steam_deck() -> bool:
    try:
        with open("/sys/devices/virtual/dmi/id/board_name", encoding="utf-8") as fh:
            return fh.read().strip() in ("Jupiter", "Galileo")
    except OSError:
        return False


def detect_controller() -> Optional[str]:
    """The label set of the first connected controller, or None if there is none.

    Microsoft pads use the Xbox set, Sony pads the PlayStation set and Valve
    hardware (the Steam Deck, a Steam controller) the Steam Deck set; other
    makes use the Xbox set, whose layout XInput follows.
    """
    if sys.platform.startswith("win"):
        vendors = _windows_controllers()
    elif sys.platform == "darwin":
        vendors = _mac_controllers()
    else:
        vendors = _linux_controllers()
    families = [VENDOR_FAMILY.get(v, "xbox") for v in vendors]
    # A pad plugged into a Steam Deck is the one being played with.
    for fam in ("playstation", "xbox", "steamdeck"):
        if fam in families:
            return fam
    if is_steam_deck():
        return "steamdeck"
    return None


def choose_family(setting: str, ini_get, detect=detect_controller) -> str:
    """The label set to use. *ini_get(section, key)* reads SifacPatch.ini."""
    if setting in FAMILIES:
        return setting
    pad_on = str(ini_get("Controller", "Enabled") or "true").strip().lower() not in ("false", "0", "no")
    if pad_on:
        found = detect()
        if found:
            return found
    return "keyboard"


class LabelPlan:
    """What to draw: *rows* of (label set, nine icon names), plus the data the
    game needs to switch between the rows (see the module docs)."""

    def __init__(self, rows: Sequence[Tuple[str, Sequence[Optional[str]]]],
                 keys: Sequence[int] = (), slot: int = 255, start: int = 0):
        self.rows = [(f, list(n)) for f, n in rows]
        self.keys = (list(keys) + [0] * 9)[:9]
        self.slot = slot
        self.start = start

    @property
    def first(self) -> Tuple[str, List[Optional[str]]]:
        return self.rows[min(self.start, len(self.rows) - 1)]

    def inputs(self) -> bytes:
        return bytes([k & 0xFF for k in self.keys] + [self.slot & 0xFF, self.start & 0xFF])

    def describe(self) -> str:
        parts = ["%s (%s)" % (FAMILY_LABELS[f], ", ".join(x or "-" for x in n)) for f, n in self.rows]
        if len(self.rows) > 1 and self.rows[0] != self.rows[1]:
            return "%s, switching to %s while you play" % (parts[self.start], parts[1 - self.start])
        return parts[0]


def make_plan(setting: str, ini_get, slot: Optional[int], steam: bool = False,
              detect=detect_controller) -> LabelPlan:
    """The labels for the label-set *setting*. *slot* is the XInput slot the
    game reads (None if the controller is off); *steam* says Steam Input runs
    the controller, so an unknown one gets Steam Deck labels."""
    from . import sifacpatch
    keys = [sifacpatch.vk_code(ini_get("Input", b) or "") for b in BUTTONS]
    if setting in FAMILIES:
        row = (setting, bindings(setting, ini_get))
        return LabelPlan([row, row], keys, 255, 0)
    keyboard = ("keyboard", bindings("keyboard", ini_get))
    pad_on = str(ini_get("Controller", "Enabled") or "true").strip().lower() not in ("false", "0", "no")
    if not pad_on or slot is None:
        return LabelPlan([keyboard, keyboard], keys, 255, 0)
    found = detect()
    family = found or ("steamdeck" if steam else "xbox")
    return LabelPlan([keyboard, (family, bindings(family, ini_get))], keys, slot, 1 if found else 0)


def bindings(family: str, ini_get) -> List[Optional[str]]:
    """Icon names for the nine buttons, left to right."""
    section = "Input" if family == "keyboard" else "Controller"
    return [icon_name(family, ini_get(section, b) or "") for b in BUTTONS]


# -- the atlas ---------------------------------------------------------------
def _blit(dst: bytearray, dw: int, dh: int, src: bytes, sw: int, sh: int, x: int, y: int) -> None:
    for row in range(sh):
        ty = y + row
        if not 0 <= ty < dh:
            continue
        x0, x1 = max(0, x), min(dw, x + sw)
        if x0 >= x1:
            continue
        s = (row * sw + (x0 - x)) * 4
        d = (ty * dw + x0) * 4
        dst[d:d + (x1 - x0) * 4] = src[s:s + (x1 - x0) * 4]


def build_atlas(icon_dir: str, rows: Sequence[Tuple[str, Sequence[Optional[str]]]],
                cell: Sequence[int], centres: Sequence[Sequence[int]]) -> Tuple[bytes, List[str]]:
    """PNG with one row of labels per entry of *rows* (label set, names), and
    the names of any missing icons."""
    cw, ch = int(cell[0]), int(cell[1])
    w, h = cw * max(len(n) for _f, n in rows), ch * len(rows)
    px = bytearray(w * h * 4)
    missing = []
    for r, (family, names) in enumerate(rows):
        for i, name in enumerate(names):
            if not name:
                continue
            path = os.path.join(icon_dir, family, name + ".png")
            if not os.path.isfile(path):
                if name not in missing:
                    missing.append(name)
                path = os.path.join(icon_dir, family, "_unknown.png")
                if not os.path.isfile(path):
                    continue
            with open(path, "rb") as fh:
                iw, ih, ipx = texture.read_png(fh.read())
            cx, cy = centres[i] if i < len(centres) else (cw // 2, ch // 2)
            _blit(px, w, h, bytes(ipx), iw, ih, i * cw + int(cx) - iw // 2, r * ch + int(cy) - ih // 2)
    return texture.write_png(w, h, bytes(px)), missing


def switches(spec: Dict) -> bool:
    """Whether a ``key_labels`` block switches labels while playing (see the module docs)."""
    return (isinstance(spec.get("inputs"), dict) and "va" in spec["inputs"]
            and isinstance(spec.get("atlas_controller"), str))


class AtlasSource:
    """Content source (see :data:`pac.ContentSource`) for the generated label texture."""

    needs_original = True

    def __init__(self, mod_folder: str, spec: Dict, plan: LabelPlan, mod_name: str, row: Optional[int] = None):
        """The texture for the label set ``plan.rows[row]``; by default the one to show first."""
        self.icon_dir = os.path.join(mod_folder, *str(spec.get("icons", "icons")).split("/"))
        self.spec = spec
        self.rows = [plan.rows[min(row, len(plan.rows) - 1)] if row is not None else plan.first]
        self.mod_name = mod_name
        self.missing: List[str] = []

    def __call__(self, original: Optional[bytes]) -> bytes:
        png, self.missing = build_atlas(self.icon_dir, self.rows, self.spec.get("cell", [192, 384]),
                                        self.spec.get("centres", []))
        if original is not None and texture.is_btx(original):
            return texture.png_to_btx(original, png)
        return png

    def fingerprint(self) -> str:
        parts = ["labels", repr(self.spec)]
        for family, names in self.rows:
            parts.append(family)
            for n in names:
                parts.append(n or "-")
                if n:
                    p = os.path.join(self.icon_dir, family, n + ".png")
                    try:
                        st = os.stat(p)
                        parts.append("%d|%d" % (st.st_size, int(st.st_mtime)))
                    except OSError:
                        parts.append("missing")
        return "|".join(parts)


class InputsTransform:
    """Writes a :class:`LabelPlan`'s switching data into the patched executable."""

    def __init__(self, spec: Dict, plan: LabelPlan, mod_name: str):
        self.va = int(str(spec["inputs"]["va"]), 0)
        self.payload = plan.inputs()
        self.mod_name = mod_name

    def __call__(self, content: bytes) -> bytes:
        from . import patchers
        return patchers.write_at_va(content, self.va, self.payload, "label inputs (%s)" % self.mod_name)

    def fingerprint(self) -> str:
        return "inputs|0x%x|%s" % (self.va, self.payload.hex())


def icon_files(icon_dir: str) -> List[str]:
    return sorted(glob.glob(os.path.join(icon_dir, "*", "*.png")))
