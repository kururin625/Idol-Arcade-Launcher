"""File and folder pickers that use the system's own dialog.

A drop-in for the four ``tkinter.filedialog`` functions the launcher uses.
Windows and macOS already get their native dialogs from Tk. On Linux, Tk draws
its own, so this asks the desktop instead: first the XDG desktop portal (the
dialog your desktop is set up to show: KDE's, GNOME's...), then zenity or
kdialog if installed, and only then Tk's own dialog.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from tkinter import filedialog as _tk
from typing import Any, Callable, List, Optional, Sequence, Tuple

from .. import portal

_portal_ok: Optional[bool] = None             # cached: is there a portal file chooser?
_CLEAN = ("LD_PRELOAD", "LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH")


def _linux() -> bool:
    return sys.platform.startswith("linux")


def _clean_env() -> dict:
    """The environment for system tools: without Steam's or the AppImage's library overrides."""
    env = dict(os.environ)
    for k in _CLEAN:
        env.pop(k, None)
    return env


def _toplevel(parent: Any) -> Any:
    try:
        return parent.winfo_toplevel()
    except Exception:
        return None


def _window_id(top: Any) -> str:
    """The portal's name for our window, so the dialog opens over it."""
    try:
        if top.tk.call("tk", "windowingsystem") == "x11":
            return "x11:%x" % int(top.wm_frame(), 16)
    except Exception:
        pass
    return ""


def _run_modal(parent: Any, work: Callable[[], Any]) -> Any:
    """Run *work* (which shows a dialog) in a thread; keep our window drawn but not clickable."""
    top = _toplevel(parent)
    box: dict = {}

    def run() -> None:
        try:
            box["value"] = work()
        except BaseException as e:                  # handed back to the caller below
            box["error"] = e

    t = threading.Thread(target=run, daemon=True)
    busy = False
    if top is not None:
        try:
            top.tk.call("tk", "busy", "hold", top)
            busy = True
        except Exception:
            pass
    t.start()
    try:
        while t.is_alive():
            if top is not None:
                try:
                    top.update()
                except Exception:
                    pass
            time.sleep(0.02)
    finally:
        if busy:
            try:
                top.tk.call("tk", "busy", "forget", top)
            except Exception:
                pass
    if "error" in box:
        raise box["error"]
    return box.get("value")


def _patterns(filetypes: Any) -> List[Tuple[str, List[str]]]:
    out = []
    for item in filetypes or ():
        name, pats = item[0], item[1]
        if isinstance(pats, str):
            pats = pats.split()
        out.append((name, list(pats)))
    return out


# ---- the portal ------------------------------------------------------------------------------
def _portal(kind: str, parent: Any, title: str, initialdir: Optional[str], filetypes: Any,
            initialfile: str) -> Optional[List[str]]:
    """The chosen paths, [] when cancelled, None when there is no portal to ask."""
    global _portal_ok
    if _portal_ok is None:
        _portal_ok = portal.available()
    if not _portal_ok:
        return None
    win = _window_id(_toplevel(parent))
    filters = _patterns(filetypes)

    def work() -> List[str]:
        if kind == "save":
            return portal.save_file(title, win, name=initialfile, folder=initialdir, filters=filters)
        return portal.open_file(title, win, directory=(kind == "dir"), multiple=(kind == "files"),
                                filters=filters, folder=initialdir)
    try:
        return _run_modal(parent, work)
    except portal.PortalError:
        _portal_ok = False
        return None


# ---- zenity / kdialog ------------------------------------------------------------------------
def _tool(kind: str, parent: Any, title: str, initialdir: Optional[str], filetypes: Any,
          initialfile: str) -> Optional[List[str]]:
    start = initialdir or os.path.expanduser("~")
    pats = _patterns(filetypes)
    kde = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    order = ("kdialog", "zenity") if kde else ("zenity", "kdialog")
    for prog in order:
        exe = shutil.which(prog)
        if not exe:
            continue
        if prog == "zenity":
            cmd = [exe, "--file-selection", "--title=" + title]
            if kind == "dir":
                cmd.append("--directory")
            if kind == "files":
                cmd += ["--multiple", "--separator=\n"]
            if kind == "save":
                cmd += ["--save", "--confirm-overwrite"]
            cmd.append("--filename=" + os.path.join(start, initialfile if kind == "save" else ""))
            for name, globs in pats:
                cmd.append("--file-filter=%s | %s" % (name, " ".join(globs)))
        else:
            flt = "\n".join("%s (%s)" % (name, " ".join(globs)) for name, globs in pats)
            if kind == "dir":
                cmd = [exe, "--getexistingdirectory", start]
            elif kind == "save":
                cmd = [exe, "--getsavefilename", os.path.join(start, initialfile)] + ([flt] if flt else [])
            else:
                cmd = [exe, "--getopenfilename", start] + ([flt] if flt else [])
                if kind == "files":
                    cmd[1:1] = ["--multiple", "--separate-output"]
            cmd += ["--title", title]
        try:
            res = _run_modal(parent, lambda: subprocess.run(cmd, capture_output=True, text=True,
                                                             env=_clean_env()))
        except OSError:
            continue
        if res.returncode not in (0, 1):            # 1 = cancelled; anything else: the tool failed
            continue
        return [p for p in res.stdout.split("\n") if p] if res.returncode == 0 else []
    return None


def _ask(kind: str, tk_func: Callable[..., Any], **kw: Any) -> Any:
    if _linux():
        args = (kind, kw.get("parent"), kw.get("title") or "", kw.get("initialdir"), kw.get("filetypes"),
                kw.get("initialfile") or "")
        for how in (_portal, _tool):
            paths = how(*args)
            if paths is not None:
                if kind == "files":
                    return tuple(paths)
                path = paths[0] if paths else ""
                ext = kw.get("defaultextension")
                if path and kind == "save" and ext and not os.path.splitext(path)[1]:
                    path += ext
                return path
    return tk_func(**kw)


def askdirectory(**kw: Any) -> str:
    return _ask("dir", _tk.askdirectory, **kw)


def askopenfilename(**kw: Any) -> str:
    return _ask("file", _tk.askopenfilename, **kw)


def askopenfilenames(**kw: Any) -> Sequence[str]:
    return _ask("files", _tk.askopenfilenames, **kw)


def asksaveasfilename(**kw: Any) -> str:
    return _ask("save", _tk.asksaveasfilename, **kw)
