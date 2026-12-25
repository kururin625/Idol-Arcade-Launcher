"""Support for SifacPatch, the community loader that lets the arcade client
run on a normal PC (hardware emulation, windowed mode, keyboard/controller/
touch input, card reader). SifacPatch itself is a separate project that is
not distributed or linked to here; this module installs it from a zip the
user already has and edits ``SifacPatch.ini``.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import struct
import time
import zipfile
from typing import Dict, List, Optional, Sequence, Tuple

from .fsutil import remove_tree

LOADER_FILES = ("winhttp.dll", "SifacPatch.ini")
# Help for the launcher (its README); SifacPatch's own site is not linked.
DOCS_URL = "https://github.com/kururin625/Idol-Arcade-Launcher#readme"

# --------------------------------------------------------------------------
# Comment-preserving INI editing
# --------------------------------------------------------------------------

_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_KEY_RE = re.compile(r"^(\s*)([^;#=\s][^=]*?)(\s*=\s*)(.*?)(\s*)$")


class IniDocument:
    """Minimal INI editor that keeps comments, ordering and formatting."""

    def __init__(self, text: str = ""):
        self.newline = "\r\n" if "\r\n" in text else "\n"
        self.lines: List[str] = text.splitlines()

    @classmethod
    def load(cls, path: str) -> "IniDocument":
        with open(path, "rb") as fh:
            raw = fh.read()
        if raw.startswith(b"\xef\xbb\xbf"):
            raw = raw[3:]
        return cls(raw.decode("utf-8", errors="replace"))

    def save(self, path: str) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(self.newline.join(self.lines) + self.newline)
        os.replace(tmp, path)

    def _find(self, section: str, key: str) -> Tuple[Optional[int], Optional[int], Optional[int]]:
        """Return (key line, section header line, last line of section)."""
        cur = None
        sec_line = sec_end = key_line = None
        for i, line in enumerate(self.lines):
            m = _SECTION_RE.match(line)
            if m:
                cur = m.group(1).strip()
                if cur.lower() == section.lower():
                    sec_line, sec_end = i, i
                continue
            if cur is not None and cur.lower() == section.lower():
                if line.strip():
                    sec_end = i
                km = _KEY_RE.match(line)
                if km and km.group(2).strip().lower() == key.lower() and key_line is None:
                    key_line = i
        return key_line, sec_line, sec_end

    def get(self, section: str, key: str, default: Optional[str] = None) -> Optional[str]:
        idx, _s, _e = self._find(section, key)
        if idx is None:
            return default
        value = _KEY_RE.match(self.lines[idx]).group(4)
        # strip trailing inline comment ("value ; note")
        value = re.split(r"\s+[;#]", value, maxsplit=1)[0]
        return value.strip()

    def set(self, section: str, key: str, value: str) -> None:
        idx, sec, end = self._find(section, key)
        if idx is not None:
            m = _KEY_RE.match(self.lines[idx])
            self.lines[idx] = "%s%s%s%s" % (m.group(1), m.group(2), m.group(3), value)
            return
        if sec is None:
            if self.lines and self.lines[-1].strip():
                self.lines.append("")
            self.lines.append("[%s]" % section)
            self.lines.append("%s = %s" % (key, value))
            return
        self.lines.insert(end + 1, "%s = %s" % (key, value))

    def sections(self) -> Dict[str, Dict[str, str]]:
        out: Dict[str, Dict[str, str]] = {}
        cur = None
        for line in self.lines:
            m = _SECTION_RE.match(line)
            if m:
                cur = m.group(1).strip()
                out.setdefault(cur, {})
                continue
            km = _KEY_RE.match(line)
            if km and cur is not None and not line.lstrip().startswith((";", "#")):
                out[cur][km.group(2).strip()] = re.split(r"\s+[;#]", km.group(4), 1)[0].strip()
        return out

    def text(self) -> str:
        return self.newline.join(self.lines) + self.newline


# --------------------------------------------------------------------------
# Settings schema used by the GUI
# --------------------------------------------------------------------------

KEYBOARD_ACTIONS = [
    ("Rhythm1", "Button 1 (far left)"), ("Rhythm2", "Button 2"), ("Rhythm3", "Button 3"),
    ("Rhythm4", "Button 4"), ("Rhythm5", "Button 5 (centre)"), ("Rhythm6", "Button 6"),
    ("Rhythm7", "Button 7"), ("Rhythm8", "Button 8"), ("Rhythm9", "Button 9 (far right)"),
    ("Decision", "Decide / confirm (menus)"), ("Cancel", "Cancel / back"),
    ("Select", "Select"), ("Enter", "Cabinet Enter switch (raw)"),
    ("Test", "Test (operator menu)"), ("Service", "Service"), ("Coin", "Insert coin"),
    ("DoorLeft", "Door switch (left)"), ("DoorRight", "Door switch (right)"),
]
# The launcher's controller layout for the nine rhythm buttons, left to right,
# laid out like the home console version: L2 L1 Left Down Square Cross Circle R1 R2
# (Square/Cross/Circle are X/A/B in XInput names). SifacPatch takes one button
# per action, so the centre button is Square only.
CONSOLE_CONTROLLER = {
    "Rhythm1": "LeftTrigger", "Rhythm2": "LeftShoulder", "Rhythm3": "DPadLeft",
    "Rhythm4": "DPadDown", "Rhythm5": "X", "Rhythm6": "A", "Rhythm7": "B",
    "Rhythm8": "RightShoulder", "Rhythm9": "RightTrigger",
}
# SifacPatch's own layout, replaced by the one above.
STOCK_CONTROLLER = {
    "Rhythm1": "LeftTrigger", "Rhythm2": "LeftShoulder", "Rhythm3": "DPadLeft",
    "Rhythm4": "X", "Rhythm5": "A", "Rhythm6": "B", "Rhythm7": "DPadRight",
    "Rhythm8": "RightShoulder", "Rhythm9": "RightTrigger",
}


def controller_layout(doc: "IniDocument") -> Dict[str, str]:
    return {k: (doc.get("Controller", k) or "").strip() for k in CONSOLE_CONTROLLER}


def use_launcher_layout(path: str, only_if_stock: bool = False) -> bool:
    """Set the rhythm buttons in the ini at *path* to :data:`CONSOLE_CONTROLLER`.

    With *only_if_stock*, only an ini still on SifacPatch's own layout is
    changed. Returns whether the file changed.
    """
    if not os.path.isfile(path):
        return False
    doc = IniDocument.load(path)
    current = controller_layout(doc)
    if current == CONSOLE_CONTROLLER:
        return False
    if only_if_stock and {k: v.lower() for k, v in current.items()} != \
            {k: v.lower() for k, v in STOCK_CONTROLLER.items()}:
        return False
    for k, v in CONSOLE_CONTROLLER.items():
        doc.set("Controller", k, v)
    doc.save(path)
    return True


CONTROLLER_ACTIONS = KEYBOARD_ACTIONS + [("CardToggle", "Insert / remove card")]
CONTROLLER_BUTTONS = [
    "None", "A", "B", "X", "Y", "Start", "Back", "LeftShoulder", "RightShoulder",
    "LeftTrigger", "RightTrigger", "LeftThumb", "RightThumb",
    "DPadUp", "DPadDown", "DPadLeft", "DPadRight",
    "LeftStickUp", "LeftStickDown", "LeftStickLeft", "LeftStickRight",
    "RightStickUp", "RightStickDown", "RightStickLeft", "RightStickRight",
]
MOUSE_BUTTONS = ["LeftMouse", "RightMouse", "MiddleMouse", "Mouse4", "Mouse5"]

# Each field: (section, key, kind, label, help, extra)
#   kind: bool | choice | int | text | file
FIELDS: List[Tuple[str, str, str, str, str, object]] = [
    # Display
    ("Display", "Enabled", "bool", "Let SifacPatch manage the window",
     "Turn off to use the raw ll3.exe command-line flags instead.", None),
    ("Display", "Mode", "choice", "Display mode", "Windowed is a normal resizable window.",
     ["Windowed", "Fullscreen"]),
    ("Display", "Width", "int", "Window width", "Client-area width in pixels.", (320, 16384)),
    ("Display", "Height", "int", "Window height", "Client-area height in pixels.", (240, 16384)),
    ("Display", "FitToWorkArea", "bool", "Shrink to fit the screen",
     "Shrink oversized windows to the primary monitor's work area.", None),
    ("Display", "PreserveAspectRatio", "bool", "Keep 16:9 when shrinking", "", None),
    ("Display", "AspectMode", "choice", "Aspect ratio",
     "Fit keeps 16:9 with bars; Stretch fills the window.", ["Fit", "Stretch"]),
    ("Display", "Position", "choice", "Window position", "Center ignores X/Y.",
     ["Center", "Coordinates"]),
    ("Display", "X", "int", "Window X", "Used when position is Coordinates.", (-16384, 16384)),
    ("Display", "Y", "int", "Window Y", "Used when position is Coordinates.", (-16384, 16384)),
    ("Display", "GraphicsQuality", "choice", "Graphics quality",
     "High enables larger shadow maps.", ["High", "ArcadeDefault"]),
    ("Display", "MonitorOutput", "choice", "Monitors",
     "Dual also opens the cabinet's second screen to the right.", ["Single", "Dual"]),
    ("Display", "CabinetMode", "choice", "Cabinet mode",
     "Satellite is the normal rhythm game. Central is the gacha cabinet.",
     ["Satellite", "Central"]),
    # Touch
    ("Touch", "Enabled", "bool", "Mouse acts as touch screen", "", None),
    ("Touch", "MouseButton", "choice", "Touch mouse button", "", MOUSE_BUTTONS),
    ("Touch", "GameWindowOnly", "bool", "Only inside the game window", "", None),
    ("Touch", "SuppressMouseClick", "bool", "Swallow the real click",
     "Avoids double input (mouse + touch).", None),
    # Card
    ("Card", "Enabled", "bool", "Emulated NESiCA card", "", None),
    ("Card", "Toggle", "key", "Insert / remove card key", "", None),
    ("Card", "Id", "text", "Card ID (16 digits)",
     "Your virtual card number, the one the card reader reports.", r"^\d{16}$"),
    # Input misc
    ("Input", "Enabled", "bool", "Keyboard input", "", None),
    ("Input", "GameWindowOnly", "bool", "Only when the game window is focused", "", None),
    ("Controller", "Enabled", "bool", "Controller (XInput) input", "", None),
    ("Controller", "UserIndex", "int", "Controller number", "0 to 3", (0, 3)),
    ("Controller", "TriggerThreshold", "int", "Trigger threshold", "0-255", (0, 255)),
    ("Controller", "StickThreshold", "int", "Stick threshold", "1-32767", (1, 32767)),
    # Hardware / general
    ("Hardware", "EmulateUsbIo", "bool", "Emulate cabinet I/O board",
     "Turn off only on a real cabinet.", None),
    ("Hardware", "EmulateCardReader", "bool", "Emulate card reader", "", None),
    ("Hardware", "EmulateAuxSerial", "bool", "Emulate auxiliary serial devices", "", None),
    ("Hardware", "BypassIoErrors", "bool", "Ignore I/O board errors", "", None),
    ("Locale", "Enabled", "bool", "Japanese text fix (Shift-JIS)",
     "Shows Japanese text correctly without changing the system locale.", None),
    ("Locale", "CodePage", "int", "Code page", "932 = Japanese", (1, 65535)),
    ("General", "Debug", "bool", "Write SifacPatch.log", "", None),
]

# Friendly names SifacPatch understands, keyed by Tk keysym.
_TK_KEYS = {
    "space": "Space", "Return": "Enter", "KP_Enter": "Enter", "Escape": "Escape",
    "Tab": "Tab", "BackSpace": "Backspace", "Pause": "Pause", "Caps_Lock": "CapsLock",
    "Prior": "PageUp", "Next": "PageDown", "End": "End", "Home": "Home",
    "Left": "Left", "Up": "Up", "Right": "Right", "Down": "Down", "Print": "PrintScreen",
    "Insert": "Insert", "Delete": "Delete", "Num_Lock": "NumLock", "Scroll_Lock": "ScrollLock",
    "Shift_L": "LeftShift", "Shift_R": "RightShift", "Control_L": "LeftCtrl",
    "Control_R": "RightCtrl", "Alt_L": "LeftAlt", "Alt_R": "RightAlt",
    "semicolon": ";", "comma": ",", "period": ".", "slash": "/", "minus": "-",
    "equal": "=", "bracketleft": "[", "bracketright": "]", "backslash": "\\",
    "apostrophe": "'", "grave": "`",
}
# Windows virtual-key codes for keys without a friendly name.
_VK = {
    "KP_0": 0x60, "KP_1": 0x61, "KP_2": 0x62, "KP_3": 0x63, "KP_4": 0x64, "KP_5": 0x65,
    "KP_6": 0x66, "KP_7": 0x67, "KP_8": 0x68, "KP_9": 0x69, "KP_Multiply": 0x6A,
    "KP_Add": 0x6B, "KP_Subtract": 0x6D, "KP_Decimal": 0x6E, "KP_Divide": 0x6F,
    "KP_Insert": 0x60, "KP_End": 0x61, "KP_Down": 0x62, "KP_Next": 0x63, "KP_Left": 0x64,
    "KP_Begin": 0x65, "KP_Right": 0x66, "KP_Home": 0x67, "KP_Up": 0x68, "KP_Prior": 0x69,
    "KP_Delete": 0x6E,
}


def key_from_tk(keysym: str, char: str = "") -> Optional[str]:
    """Translate a Tk key event to a SifacPatch key name (or None)."""
    if keysym in _TK_KEYS:
        return _TK_KEYS[keysym]
    if re.fullmatch(r"F([1-9]|1[0-9]|2[0-4])", keysym):
        return keysym
    if keysym in _VK:
        return "0x%02X" % _VK[keysym]
    if len(keysym) == 1 and keysym.isalnum():
        return keysym.lower()
    if char and len(char) == 1 and char.isprintable() and not char.isspace():
        return char
    return None


_VK_NAMES = {0x60 + i: "Numpad %d" % i for i in range(10)}
_VK_NAMES.update({0x6A: "Numpad *", 0x6B: "Numpad +", 0x6D: "Numpad -", 0x6E: "Numpad .",
                  0x6F: "Numpad /"})


_VK_FRIENDLY = {
    "space": 0x20, "enter": 0x0D, "return": 0x0D, "escape": 0x1B, "esc": 0x1B, "tab": 0x09,
    "backspace": 0x08, "pause": 0x13, "capslock": 0x14, "pageup": 0x21, "pagedown": 0x22,
    "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "printscreen": 0x2C, "insert": 0x2D, "delete": 0x2E, "numlock": 0x90, "scrolllock": 0x91,
    "leftshift": 0xA0, "rightshift": 0xA1, "leftctrl": 0xA2, "rightctrl": 0xA3,
    "leftalt": 0xA4, "rightalt": 0xA5, "shift": 0x10, "ctrl": 0x11, "alt": 0x12,
}
_VK_PUNCT = {";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
             "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE}


def vk_code(value: str) -> int:
    """Windows virtual-key code of a SifacPatch key binding (0 if none)."""
    v = (value or "").strip()
    if not v or v.lower() in ("0", "none", "disabled"):
        return 0
    if re.fullmatch(r"0[xX][0-9a-fA-F]+", v):
        return int(v, 16) & 0xFF
    if len(v) == 1:
        if v.isalnum() and v.isascii():
            return ord(v.upper())
        return _VK_PUNCT.get(v, 0)
    if v.isdigit():
        return int(v) & 0xFF
    m = re.fullmatch(r"[fF]([1-9]|1[0-9]|2[0-4])", v)
    if m:
        return 0x6F + int(m.group(1))
    return _VK_FRIENDLY.get(v.lower(), 0)


def describe_key(value: str) -> str:
    """Human-readable form of a SifacPatch key binding."""
    v = (value or "").strip()
    if not v or v in ("0", "None", "Disabled"):
        return "(not set)"
    if re.fullmatch(r"0[xX][0-9a-fA-F]+", v):
        return _VK_NAMES.get(int(v, 16), v)
    return v.upper() if len(v) == 1 and v.isalpha() else v


# --------------------------------------------------------------------------
# Installation
# --------------------------------------------------------------------------

class LoaderInfo:
    def __init__(self, folder: str):
        self.folder = folder
        meta_path = os.path.join(folder, "loader.json")
        self.meta: Dict[str, object] = {}
        if os.path.exists(meta_path):
            try:
                with open(meta_path, encoding="utf-8") as fh:
                    self.meta = json.load(fh)
            except (OSError, ValueError):
                self.meta = {}

    @property
    def installed(self) -> bool:
        return all(os.path.isfile(os.path.join(self.folder, f)) for f in LOADER_FILES)

    @property
    def ini_path(self) -> str:
        return os.path.join(self.folder, "SifacPatch.ini")

    def files(self) -> List[str]:
        """Files to deploy next to ll3.exe."""
        if not os.path.isdir(self.folder):
            return []
        skip = {"loader.json"}
        out = []
        for name in sorted(os.listdir(self.folder)):
            path = os.path.join(self.folder, name)
            low = name.lower()
            if name in skip or not os.path.isfile(path):
                continue
            if low.endswith((".sh", ".bat", ".cmd", ".command", ".md", ".log", ".default")) or low.startswith("readme"):
                continue
            out.append(path)
        return out

    def describe(self) -> str:
        if not self.installed:
            return "Not installed"
        src = self.meta.get("source", "")
        when = self.meta.get("installed", "")
        dll = os.path.join(self.folder, "winhttp.dll")
        stamp = ""
        try:
            stamp = time.strftime("%Y-%m-%d", time.gmtime(pe_timestamp(dll)))
        except (OSError, ValueError):
            pass
        bits = ["SifacPatch"]
        if stamp:
            bits.append("build %s" % stamp)
        if src:
            bits.append("from %s" % src)
        if when:
            bits.append("installed %s" % when)
        return ", ".join(bits)


def _zip_names(zf: zipfile.ZipFile) -> Dict[str, zipfile.ZipInfo]:
    """Map normalised ('/'-separated) member names to zip entries."""
    out = {}
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        if not name.endswith("/"):
            out[name] = info
    return out


def looks_like_sifacpatch(names: Sequence[str]) -> bool:
    base = {n.replace("\\", "/").rsplit("/", 1)[-1].lower() for n in names}
    return "winhttp.dll" in base and "sifacpatch.ini" in base


def zip_is_sifacpatch(path: str) -> bool:
    try:
        with zipfile.ZipFile(path) as zf:
            return looks_like_sifacpatch(list(_zip_names(zf)))
    except (OSError, zipfile.BadZipFile):
        return False


def install(source: str, folder: str) -> LoaderInfo:
    """Install SifacPatch from a release zip or a folder into *folder*.

    An existing SifacPatch.ini's values are carried over into the new one.
    """
    files: Dict[str, bytes] = {}
    if os.path.isdir(source):
        for root, _dirs, names in os.walk(source):
            for n in names:
                p = os.path.join(root, n)
                with open(p, "rb") as fh:
                    files[os.path.relpath(p, source).replace(os.sep, "/")] = fh.read()
    else:
        with zipfile.ZipFile(source) as zf:
            for name, info in _zip_names(zf).items():
                files[name] = zf.read(info)
    dll = [n for n in files if n.rsplit("/", 1)[-1].lower() == "winhttp.dll"]
    if not dll:
        raise ValueError("No winhttp.dll found - this does not look like SifacPatch.")
    root = dll[0].rsplit("/", 1)[0] + "/" if "/" in dll[0] else ""
    payload = {n[len(root):]: data for n, data in files.items()
               if n.startswith(root) and "/" not in n[len(root):]}
    if "SifacPatch.ini" not in payload:
        cand = [k for k in payload if k.lower() == "sifacpatch.ini"]
        if not cand:
            raise ValueError("No SifacPatch.ini found next to winhttp.dll.")
        payload["SifacPatch.ini"] = payload.pop(cand[0])

    old_values: Dict[str, Dict[str, str]] = {}
    old_ini = os.path.join(folder, "SifacPatch.ini")
    if os.path.exists(old_ini):
        try:
            old_values = IniDocument.load(old_ini).sections()
        except OSError:
            old_values = {}
    tmp = folder + ".new"
    parent = os.path.dirname(os.path.abspath(folder))
    os.makedirs(parent, exist_ok=True)
    if os.path.lexists(tmp):
        remove_tree(tmp, parent)
    os.makedirs(tmp)
    for name, data in payload.items():
        with open(os.path.join(tmp, name), "wb") as fh:
            fh.write(data)
    # copy for "Reset to defaults": SifacPatch's, with the launcher's controller layout
    with open(os.path.join(tmp, "SifacPatch.ini.default"), "wb") as fh:
        fh.write(payload["SifacPatch.ini"])
    use_launcher_layout(os.path.join(tmp, "SifacPatch.ini.default"))
    if not old_values:
        use_launcher_layout(os.path.join(tmp, "SifacPatch.ini"))
    if old_values:
        doc = IniDocument.load(os.path.join(tmp, "SifacPatch.ini"))
        new_values = doc.sections()
        for sec, kv in old_values.items():
            if sec == "Version":  # always take the release's version profile
                continue
            for k, v in kv.items():
                if sec in new_values and k in new_values[sec]:
                    doc.set(sec, k, v)
        doc.save(os.path.join(tmp, "SifacPatch.ini"))
    meta = {
        "source": os.path.basename(source.rstrip("/\\")),
        "installed": time.strftime("%Y-%m-%d %H:%M"),
        "sha256": hashlib.sha256(payload["winhttp.dll"]).hexdigest(),
    }
    with open(os.path.join(tmp, "loader.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    if os.path.lexists(folder):
        remove_tree(folder, parent)
    os.replace(tmp, folder)
    return LoaderInfo(folder)


def uninstall(folder: str) -> None:
    if os.path.lexists(folder):
        remove_tree(folder, os.path.dirname(os.path.abspath(folder)))


# --------------------------------------------------------------------------
# Game executable identification
# --------------------------------------------------------------------------

KNOWN_CLIENTS = {
    0x5BC944D8: "Ver. 1.4.3 (original, 2018-10-18)",
    0x5F9B8F31: "Next Stage Ver. 2.4.1 (2020-11-09)",
}


def pe_timestamp(path: str) -> int:
    with open(path, "rb") as fh:
        head = fh.read(4096)
    if head[:2] != b"MZ":
        raise ValueError("not a Windows executable")
    pe = struct.unpack_from("<I", head, 0x3C)[0]
    if head[pe:pe + 4] != b"PE\0\0":
        raise ValueError("not a PE file")
    return struct.unpack_from("<I", head, pe + 8)[0]


def identify_client(exe: str) -> str:
    try:
        stamp = pe_timestamp(exe)
    except (OSError, ValueError) as exc:
        return "unreadable (%s)" % exc
    name = KNOWN_CLIENTS.get(stamp)
    built = time.strftime("%Y-%m-%d", time.gmtime(stamp))
    if name:
        return name
    return "unknown build from %s (SifacPatch may not support it)" % built


def new_card_id() -> str:
    """A random 16-digit card number in the format of the default one."""
    import random
    return "7020392" + "".join(random.choice("0123456789") for _ in range(9))
