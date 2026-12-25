"""Shortcuts to start the launcher: an entry in the system's app menu and, if wanted, one on the desktop.

* Linux: a desktop entry (``idol-arcade-launcher.desktop``) in
  ``~/.local/share/applications`` (the app menu / app grid / launcher search)
  and, for the desktop shortcut, in the desktop folder; the icon goes into
  ``~/.local/share/icons/hicolor``. It starts the AppImage, or the
  ``Idol Arcade Launcher (Linux).sh`` script when running from source.
* Windows: ``Idol Arcade Launcher.lnk`` in the Start menu and on the desktop.
* macOS: nothing to do; the app in Applications is already in Launchpad.

They are made (or brought up to date, e.g. after the AppImage was moved) each
time the launcher starts, and removed when the setting is turned off. Only
files the launcher made itself are ever removed.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from typing import Dict, List, Optional

from .config import APP_ID, APP_NAME, FROZEN, IS_LINUX, IS_MAC, IS_WINDOWS, LAUNCHER_DIR, PACKAGE_DIR

ICON_PNG = os.path.join(PACKAGE_DIR, "assets", "icon.png")
ICON_ICO = os.path.join(PACKAGE_DIR, "assets", "icon.ico")
MARK = "X-Idol-Arcade-Launcher-Shortcut=true"
WM_CLASS = APP_ID          # the GUI's Tk class name, so the window groups under the shortcut
COMMENT = "Launcher and mod manager for Love Live! School idol festival ~after school ACTIVITY~"


def supported() -> bool:
    return (IS_LINUX or IS_WINDOWS) and launch_command() is not None


def launch_command() -> Optional[List[str]]:
    """The command that starts this copy of the launcher, or None if it can't be told."""
    appimage = os.environ.get("APPIMAGE")
    if appimage and os.path.isfile(appimage):
        return [os.path.abspath(appimage)]
    if FROZEN:
        return [os.path.abspath(sys.executable)]
    if IS_LINUX:
        script = os.path.join(LAUNCHER_DIR, "Idol Arcade Launcher (Linux).sh")
        return ["/bin/sh", script] if os.path.isfile(script) else None
    if IS_WINDOWS:
        exe = sys.executable or ""
        pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        pyw = os.path.join(LAUNCHER_DIR, "launcher.pyw")
        if os.path.isfile(pyw):
            return [pythonw if os.path.isfile(pythonw) else exe, pyw]
    return None


# -- Linux ---------------------------------------------------------------------------
_RESERVED = set(" \t\n\"'\\><~|&;$*?#()`")


def exec_arg(arg: str) -> str:
    """One argument of a desktop entry's Exec key (quoting, then string escaping, then %%)."""
    if any(ch in _RESERVED for ch in arg) or not arg:
        arg = '"%s"' % "".join("\\" + ch if ch in '"`$\\' else ch for ch in arg)
    return arg.replace("\\", "\\\\").replace("%", "%%")


def desktop_entry(cmd: List[str], directory: str = "") -> str:
    lines = ["[Desktop Entry]", "Type=Application", "Version=1.0", "Name=" + APP_NAME,
             "GenericName=Game launcher", "Comment=" + COMMENT,
             "Exec=" + " ".join(exec_arg(a) for a in cmd), "Icon=" + APP_ID, "Terminal=false",
             "Categories=Game;", "Keywords=SIFAC;Love Live;School idol festival;arcade;",
             "StartupWMClass=" + WM_CLASS]
    if directory:
        lines.append("Path=" + directory)
    lines.append(MARK)
    return "\n".join(lines) + "\n"


def _data_home() -> str:
    return os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")


def menu_entry_path() -> str:
    return os.path.join(_data_home(), "applications", APP_ID + ".desktop")


def icon_path() -> str:
    return os.path.join(_data_home(), "icons", "hicolor", "512x512", "apps", APP_ID + ".png")


def desktop_dir() -> Optional[str]:
    """The user's desktop folder (XDG user dirs), or None if there is none."""
    if IS_WINDOWS:
        return None
    path = None
    cfg = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "user-dirs.dirs")
    try:
        with open(cfg, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("XDG_DESKTOP_DIR="):
                    path = line.split("=", 1)[1].strip().strip('"').replace("$HOME", os.path.expanduser("~"))
    except OSError:
        pass
    path = path or os.path.expanduser("~/Desktop")
    return path if os.path.isdir(path) and os.path.abspath(path) != os.path.expanduser("~") else None


def _ours(path: str) -> bool:
    try:
        with open(path, encoding="utf-8") as fh:
            return MARK in fh.read()
    except OSError:
        return False


def _write_if_changed(path: str, text: str, mode: int = 0o644) -> bool:
    try:
        with open(path, encoding="utf-8") as fh:
            if fh.read() == text:
                return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    return True


def _linux_sync(menu: bool, desktop: bool) -> List[str]:
    done = []
    cmd = launch_command()
    if cmd is None:
        return done
    text = desktop_entry(cmd)
    if menu or desktop:
        icon = icon_path()
        if os.path.isfile(ICON_PNG) and not (os.path.isfile(icon) and os.path.getsize(icon) == os.path.getsize(ICON_PNG)):
            os.makedirs(os.path.dirname(icon), exist_ok=True)
            shutil.copyfile(ICON_PNG, icon)
    targets = [(menu_entry_path(), menu, 0o644)]
    ddir = desktop_dir()
    if ddir:
        targets.append((os.path.join(ddir, APP_ID + ".desktop"), desktop, 0o755))
    for path, wanted, mode in targets:
        if wanted:
            if os.path.exists(path) and not _ours(path):
                continue    # someone else's file of that name: leave it alone
            if _write_if_changed(path, text, mode):
                done.append("Made shortcut %s" % path)
                if mode == 0o755 and shutil.which("gio"):  # desktops that ask before running .desktop files
                    subprocess.run(["gio", "set", path, "metadata::trusted", "true"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        elif os.path.exists(path) and _ours(path):
            os.remove(path)
            done.append("Removed shortcut %s" % path)
    if not menu and not desktop:
        icon = icon_path()
        if os.path.isfile(icon) and not _ours(menu_entry_path()):
            try:
                os.remove(icon)
            except OSError:
                pass
    if done and shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", os.path.dirname(menu_entry_path())],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return done


# -- Windows -------------------------------------------------------------------------
def _ps_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def windows_script(cmd: List[str], menu: bool, desktop: bool) -> str:
    """PowerShell that makes or removes the Start menu and desktop shortcuts."""
    target, args = cmd[0], cmd[1:]
    arguments = " ".join('"%s"' % a for a in args)
    icon = target + ",0" if target.lower().endswith(".exe") and FROZEN else (
        ICON_ICO + ",0" if os.path.isfile(ICON_ICO) else target + ",0")
    lines = [
        "$ErrorActionPreference = 'Stop'",
        "$name = %s" % _ps_quote(APP_NAME + ".lnk"),
        "$places = @{ menu = [Environment]::GetFolderPath('Programs'); desktop = [Environment]::GetFolderPath('Desktop') }",
        "$want = @{ menu = $%s; desktop = $%s }" % (str(menu).lower(), str(desktop).lower()),
        "$sh = New-Object -ComObject WScript.Shell",
        "foreach ($k in $places.Keys) {",
        "  $p = Join-Path $places[$k] $name",
        "  if ($want[$k]) {",
        "    $s = $sh.CreateShortcut($p)",
        "    $s.TargetPath = %s" % _ps_quote(target),
        "    $s.Arguments = %s" % _ps_quote(arguments),
        "    $s.WorkingDirectory = %s" % _ps_quote(os.path.dirname(cmd[-1])),
        "    $s.IconLocation = %s" % _ps_quote(icon),
        "    $s.Description = %s" % _ps_quote(COMMENT),
        "    $s.Save()",
        "  } elseif (Test-Path -LiteralPath $p) {",
        "    $old = $sh.CreateShortcut($p)",
        "    if ($old.Description -eq %s) { Remove-Item -LiteralPath $p }" % _ps_quote(COMMENT),
        "  }",
        "}",
    ]
    return "\n".join(lines)


def _windows_sync(menu: bool, desktop: bool) -> List[str]:
    cmd = launch_command()
    if cmd is None:
        return []
    state = (tuple(cmd), menu, desktop)
    global _LAST_WINDOWS
    if _LAST_WINDOWS == state:
        return []
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                    windows_script(cmd, menu, desktop)], check=True, creationflags=flags,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
    _LAST_WINDOWS = state
    return []


_LAST_WINDOWS = None
_LOCK = threading.Lock()


def sync(menu: bool, desktop: bool) -> List[str]:
    """Make, update or remove the shortcuts to match the settings. Returns what changed (for the log)."""
    if IS_MAC:
        return []
    with _LOCK:
        if IS_WINDOWS:
            return _windows_sync(menu, desktop)
        return _linux_sync(menu, desktop)


def describe() -> Dict[str, str]:
    """Where the shortcuts go, for the settings page."""
    if IS_WINDOWS:
        return {"menu": "the Start menu", "desktop": "the desktop"}
    return {"menu": "the app menu (%s)" % menu_entry_path(),
            "desktop": "the desktop (%s)" % (desktop_dir() or "no desktop folder found")}
