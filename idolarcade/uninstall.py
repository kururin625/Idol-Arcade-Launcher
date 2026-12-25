"""Deleting Idol Arcade Launcher itself (Launcher settings → Delete Idol Arcade Launcher).

What goes:
* the launcher: the AppImage / .exe / macOS .app, or, run from source, the
  launcher's folder;
* its shortcuts: the app-menu / Start-menu entry, the desktop shortcut and
  the icon (see :mod:`shortcut`);
* only if asked: the launcher's own data folder (settings, NESiCA profiles,
  added mods, the prepared game copy, the Wine prefix inside it, logs).

What never goes: the game folder and anything in it. Every path is checked
before deletion: nothing that is, contains, or lies inside the game folder is
removed (the launcher's own folder may sit inside the game folder; then only
that folder goes), and links (the prepared game copy links to the game's
files, Wine's z: drive links to /) are removed as links, never followed.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from typing import Callable, List, Optional

from . import shortcut, updater
from .config import IS_WINDOWS, LAUNCHER_DIR, Config
from .fsutil import is_link, remove_tree

Log = Callable[[str], None]
SOURCE_MARKERS = ("idolarcade", "launcher.pyw")


class UninstallError(Exception):
    pass


def _real(p: str) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(p)))


def _inside(child: str, parent: str) -> bool:
    """True if *child* is *parent* or lies inside it (by real path)."""
    c, p = _real(child), _real(parent)
    return c == p or c.startswith(p.rstrip(os.sep) + os.sep)


def _is_game_folder(path: str) -> bool:
    return os.path.isfile(os.path.join(path, "ll3.exe"))


def check_target(path: str, game_dir: str) -> None:
    """Raise :class:`UninstallError` unless *path* is safe to delete."""
    if not path:
        raise UninstallError("Nothing to delete.")
    real = _real(path)
    home = _real(os.path.expanduser("~"))
    if real in (_real(os.sep), home) or os.path.dirname(real) == real:
        raise UninstallError("Refusing to delete %s." % path)
    if _is_game_folder(path) and not os.path.isfile(path):
        raise UninstallError("Refusing to delete %s: it is a game folder." % path)
    if game_dir:
        if _real(path) == _real(game_dir):
            raise UninstallError("Refusing to delete the game folder.")
        if _inside(game_dir, path):
            raise UninstallError("Refusing to delete %s: the game folder is inside it." % path)
    if os.path.isdir(path) and not is_link(path):
        for root, dirs, files in os.walk(path):
            # Links are not followed (os.walk doesn't), so this only sees real folders of the launcher.
            # The prepared game copy (data/instance) holds a patched ll3.exe: that one is the launcher's.
            if "ll3.exe" in files and os.path.basename(root) != "instance":
                raise UninstallError("Refusing to delete %s: it holds a game folder (%s)." % (path, root))


class Plan:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.game_dir = cfg.game_dir
        self.kind = updater.install_kind()          # appimage | exe | macapp | None (source)
        self.launcher_path = updater.install_target(self.kind) or LAUNCHER_DIR
        self.data_dir = cfg.data_dir
        self.data_in_launcher = _inside(self.data_dir, self.launcher_path) and os.path.isdir(self.launcher_path)
        prefix = cfg.wine_prefix
        self.outside_prefix = prefix if prefix and not _inside(prefix, self.data_dir) else ""

    def launcher_label(self) -> str:
        return {"appimage": "the AppImage", "exe": "the program", "macapp": "the app"}.get(self.kind or "",
                                                                                       "the launcher's folder")

    def problems(self, keep_data: bool) -> List[str]:
        out = []
        for path in self._targets(keep_data):
            try:
                check_target(path, self.game_dir)
            except UninstallError as exc:
                out.append(str(exc))
        if self.kind is None and not all(os.path.exists(os.path.join(self.launcher_path, m))
                                         for m in SOURCE_MARKERS):
            out.append("%s doesn't look like the launcher's folder." % self.launcher_path)
        return out

    def _targets(self, keep_data: bool) -> List[str]:
        out = []
        if not keep_data:
            out.append(self.data_dir)
        if self.kind is None and keep_data and self.data_in_launcher:
            out += self._source_items_except_data()
        else:
            out.append(self.launcher_path)
        return out

    def _source_items_except_data(self) -> List[str]:
        keep = _real(self.data_dir)
        out = []
        for n in sorted(os.listdir(self.launcher_path)):
            p = os.path.join(self.launcher_path, n)
            if _real(p) == keep or _inside(self.data_dir, p):
                continue
            out.append(p)
        return out


def _remove(path: str, log: Log) -> None:
    """Delete one file, link or folder without following links."""
    if not os.path.lexists(path):
        return
    parent = os.path.dirname(os.path.abspath(path))
    if os.path.isdir(path) and not is_link(path):
        remove_tree(path, parent)
    else:
        os.remove(path)
    log("Deleted %s" % path)


def _remove_later(paths: List[str], log: Log) -> None:
    """Delete files the running launcher still holds (the Windows .exe, its own folder) after it exits."""
    if not paths:
        return
    if IS_WINDOWS:
        lines = ["@echo off", "for /l %%i in (1,1,60) do ("]
        for p in paths:
            lines.append('  if exist "%s\\*" (rmdir /s /q "%s" >nul 2>&1) else (del /f /q "%s" >nul 2>&1)' % (p, p, p))
        lines.append("  " + " ".join('if exist "%s" ' % p for p in paths) + "goto wait")
        lines += ["  goto done", "  :wait", "  timeout /t 1 /nobreak >nul", ")", ":done", 'del "%~f0"']
        fd, bat = tempfile.mkstemp(suffix=".bat", prefix="sifac-uninstall-")
        with os.fdopen(fd, "w") as fh:
            fh.write("\r\n".join(lines) + "\r\n")
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(["cmd", "/c", bat], creationflags=flags, close_fds=True)
    else:
        script = 'sleep 2; for p in "$@"; do rm -rf -- "$p"; done'
        subprocess.Popen(["/bin/sh", "-c", script, "sh"] + paths, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for p in paths:
        log("%s will be deleted when the launcher closes" % p)


def run(plan: Plan, keep_data: bool, log: Log = print) -> None:
    """Remove shortcuts, then the data (if asked), then the launcher. Checks everything first."""
    problems = plan.problems(keep_data)
    if problems:
        raise UninstallError("\n".join(problems))
    try:
        for line in shortcut.sync(False, False):
            log(line)
    except Exception as exc:     # carry on: the launcher still goes
        log("Could not remove the shortcuts: %s" % exc)
    if not keep_data:
        _remove(plan.data_dir, log)
    later = []
    targets = plan._source_items_except_data() if (plan.kind is None and keep_data and plan.data_in_launcher) \
        else [plan.launcher_path]
    for path in targets:
        if not os.path.lexists(path):
            continue
        if plan.kind in ("exe", "macapp") or (IS_WINDOWS and plan.kind is None):
            later.append(path)   # in use until the launcher exits
            continue
        try:
            _remove(path, log)
        except OSError:
            later.append(path)
    _remove_later(later, log)
