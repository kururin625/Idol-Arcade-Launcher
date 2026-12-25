"""Launcher configuration, data locations and small platform helpers."""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional

APP_NAME = "Idol Arcade Launcher"
APP_ID = "idol-arcade-launcher"
PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
FROZEN = bool(getattr(sys, "frozen", False))  # standalone build (PyInstaller)
# The folder the user unpacked the launcher into.
LAUNCHER_DIR = os.path.dirname(os.path.abspath(sys.executable)) if FROZEN else os.path.dirname(PACKAGE_DIR)
if os.environ.get("APPIMAGE"):  # Linux AppImage: the folder the .AppImage file is in
    LAUNCHER_DIR = os.path.dirname(os.path.abspath(os.environ["APPIMAGE"]))

IS_WINDOWS = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
IS_LINUX = not IS_WINDOWS and not IS_MAC


def os_label() -> str:
    if IS_WINDOWS:
        return "Windows %s" % platform.release()
    if IS_MAC:
        return "macOS %s (%s)" % (platform.mac_ver()[0], platform.machine())
    distro = ""
    try:
        with open("/etc/os-release", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("PRETTY_NAME="):
                    distro = line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return distro or "Linux"


def _user_data_dir() -> str:
    if IS_WINDOWS:
        base = os.environ.get("APPDATA") or os.path.expanduser("~\\AppData\\Roaming")
        return os.path.join(base, APP_NAME)
    if IS_MAC:
        return os.path.expanduser("~/Library/Application Support/" + APP_NAME)
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, APP_ID)


def default_data_dir() -> str:
    """Portable ``data`` folder next to the launcher when writable, else per-user."""
    override = os.environ.get("IDOL_ARCADE_DATA")
    if override:
        return os.path.abspath(override)
    portable = os.path.join(LAUNCHER_DIR, "data")
    if os.path.isdir(portable):
        return portable
    in_app_bundle = ".app" + os.sep + "Contents" in LAUNCHER_DIR
    if not in_app_bundle and _writable(LAUNCHER_DIR):
        return portable
    return _user_data_dir()


def _writable(path: str) -> bool:
    try:
        test = os.path.join(path, ".write-test")
        with open(test, "w") as fh:
            fh.write("x")
        os.remove(test)
        return True
    except OSError:
        return False


DEFAULTS: Dict[str, Any] = {
    "game_dir": "",
    "runner": "auto",            # auto | native | wine | umu | proton | custom
    "wine_path": "",
    "proton_path": "",
    "custom_command": "",        # tokens placed before the exe, e.g. "flatpak run org.winehq.Wine"
    "wine_prefix": "",           # default: <data>/wineprefix
    "wrapper": "",               # e.g. "gamemoderun mangohud"
    "env": "",                   # KEY=VALUE per line
    "dll_overrides": "",         # extra WINEDLLOVERRIDES entries
    "wine_debug_quiet": True,
    "extra_args": "",
    "map_d_drive": True,         # the client keeps data under D:\\LL3
    "windows_subst_d": False,    # Windows: create D: with subst when it is free
    "close_on_launch": False,
    "auto_update": True,
    "controller_slot": "auto",   # auto: read the slot Steam Input gave the controller; ini: always UserIndex
    "button_labels": "auto",     # label set for button-label mods: auto|keyboard|xbox|playstation|steamdeck         # check GitHub for a newer launcher at start
    "frame_rate": 60,            # frame-rate cap; 0 = unlimited (see framerate.py)
    "menu_controls": True,       # WASD / arrows / mouse in menus (see menucontrols.py)
    "hide_mouse": True,          # hide the idle mouse cursor over the game (mousehide.py)
    "hide_mouse_live_only": False,   # ... only during lives
    "quit_screen": True,         # closing the game during a play saves and says goodbye (quitscreen.py)
    "render_size": "native",     # render resolution: native | window | WxH (see renderscale.py)
    "raw_window_mode": True,     # used when SifacPatch is not installed
    "raw_single_monitor": True,
    "raw_high_quality": True,
    "raw_width": 1920,
    "raw_height": 1080,
    "theme": "dark",             # light | dark
    "app_menu_shortcut": True,   # put the launcher in the system's app menu / Start menu (shortcut.py)
    "desktop_shortcut": False,   # ... and on the desktop
    "mods": [],                  # [{"id": str, "enabled": bool}] in load order
    "mods_watch_folder": "",     # new mods placed here are added automatically
    "mods_watch_seen": {},       # {path: {"sig": str, "ids": [mod id]}} already handled
    "first_run_done": False,
}


class Config:
    def __init__(self, data_dir: Optional[str] = None):
        self.data_dir = data_dir or default_data_dir()
        os.makedirs(self.data_dir, exist_ok=True)
        self.path = os.path.join(self.data_dir, "config.json")
        self.values: Dict[str, Any] = dict(DEFAULTS)
        self.load()
        if not self.values.get("game_dir"):
            guess = guess_game_dir()
            if guess:
                self.values["game_dir"] = guess

    # -- persistence -----------------------------------------------------------
    def load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                self.values.update(stored)
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.values, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def __getitem__(self, key: str) -> Any:
        return self.values.get(key, DEFAULTS.get(key))

    def __setitem__(self, key: str, value: Any) -> None:
        self.values[key] = value

    # -- derived paths ---------------------------------------------------------
    @property
    def game_dir(self) -> str:
        return self.values.get("game_dir") or ""

    @property
    def game_exe(self) -> str:
        return os.path.join(self.game_dir, "ll3.exe")

    def sub(self, *parts: str) -> str:
        return os.path.join(self.data_dir, *parts)

    @property
    def mods_dir(self) -> str:
        return self.sub("mods")

    @property
    def loader_dir(self) -> str:
        return self.sub("loader", "SifacPatch")

    @property
    def instance_dir(self) -> str:
        return self.sub("instance")

    @property
    def cache_dir(self) -> str:
        return self.sub("cache")

    @property
    def drive_d(self) -> str:
        return self.sub("drive_d")

    @property
    def logs_dir(self) -> str:
        return self.sub("logs")

    @property
    def wine_prefix(self) -> str:
        return self.values.get("wine_prefix") or self.sub("wineprefix")


def is_game_dir(path: str) -> bool:
    return bool(path) and os.path.isfile(os.path.join(path, "ll3.exe"))


def guess_game_dir() -> str:
    """The launcher is normally unpacked inside the game folder."""
    cands = [os.path.dirname(LAUNCHER_DIR), LAUNCHER_DIR, os.getcwd(), os.path.dirname(os.getcwd())]
    if ".app" + os.sep + "Contents" in LAUNCHER_DIR:  # macOS app: look next to the .app
        app = LAUNCHER_DIR.split(".app" + os.sep + "Contents")[0] + ".app"
        cands += [os.path.dirname(app), os.path.dirname(os.path.dirname(app))]
    for cand in cands:
        if is_game_dir(cand):
            return cand
    return ""


def check_game_dir(path: str) -> List[str]:
    """Return a list of problems (empty if the folder looks complete)."""
    if not path:
        return ["No game folder selected."]
    if not os.path.isdir(path):
        return ["The game folder does not exist."]
    problems = []
    if not os.path.isfile(os.path.join(path, "ll3.exe")):
        problems.append("ll3.exe is missing.")
    for d in ("chr", "common", "live", "sound", "stage", "ui", "shader"):
        if not os.path.isdir(os.path.join(path, d)):
            problems.append("The '%s' folder is missing." % d)
    for f in ("iggy_w64.dll", "msvcr110.dll", "msvcp110.dll", "D3DCompiler_43.dll"):
        if not os.path.isfile(os.path.join(path, f)):
            problems.append("%s is missing." % f)
    return problems


def open_path(path: str) -> None:
    """Open a folder or file with the system's default handler."""
    if IS_WINDOWS:
        os.startfile(path)  # type: ignore[attr-defined]
    elif IS_MAC:
        subprocess.Popen(["open", path])
    else:
        opener = shutil.which("xdg-open") or shutil.which("gio")
        if opener:
            args = [opener, "open", path] if opener.endswith("gio") else [opener, path]
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_url(url: str) -> None:
    import webbrowser
    webbrowser.open(url)


def parse_env(text: str) -> Dict[str, str]:
    env = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


def split_command(text: str) -> List[str]:
    import shlex
    text = (text or "").strip()
    if not text:
        return []
    return shlex.split(text, posix=not IS_WINDOWS)
