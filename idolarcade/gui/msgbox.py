"""Message boxes and questions shown by the system, not drawn by the launcher.

A drop-in for the ``tkinter.messagebox`` functions the launcher uses, plus
:func:`askstring`. Windows and macOS already get their native boxes from Tk
(MessageBox, NSAlert). On Linux Tk draws its own, so these ask the desktop's
dialog tool instead: kdialog on KDE (zenity elsewhere), the other one if the
first is missing, and Tk's own box only if neither works.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from tkinter import messagebox as _tk
from tkinter import simpledialog as _tk_simple
from typing import Any, List, Optional

from .filedialogs import _clean_env, _run_modal, _toplevel

APP_TITLE = "Idol Arcade Launcher"


def _linux() -> bool:
    return sys.platform.startswith("linux")


def _tools() -> List[str]:
    kde = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    order = ("kdialog", "zenity") if kde else ("zenity", "kdialog")
    return [p for p in order if shutil.which(p)]


def _winid(parent: Any) -> Optional[int]:
    top = _toplevel(parent)
    try:
        if top is not None and top.tk.call("tk", "windowingsystem") == "x11":
            return int(top.wm_frame(), 16)
    except Exception:
        pass
    return None


def _run(parent: Any, cmd: List[str]) -> Optional[subprocess.CompletedProcess]:
    try:
        return _run_modal(parent, lambda: subprocess.run(cmd, capture_output=True, text=True, env=_clean_env()))
    except OSError:
        return None


def _system(kind: str, title: str, message: str, parent: Any = None, yes_label: str = "",
            no_label: str = "", initial: str = "", warning: bool = False) -> Any:
    """Ask kdialog/zenity. Returns the answer, or the sentinel _NONE when no tool could show it."""
    title = title or APP_TITLE
    for prog in _tools():
        exe = shutil.which(prog)
        if prog == "kdialog":
            flag = {"info": "--msgbox", "warning": "--sorry", "error": "--error",
                    "yesno": "--warningyesno" if warning else "--yesno",
                    "yesnocancel": "--warningyesnocancel" if warning else "--yesnocancel",
                    "okcancel": "--warningcontinuecancel" if warning else "--yesno",
                    "string": "--inputbox"}[kind]
            cmd = [exe, "--title", title, flag, message]
            if kind == "string":
                cmd.append(initial)
            if kind in ("yesno", "yesnocancel", "okcancel"):
                if yes_label:
                    cmd += ["--yes-label", yes_label] if kind != "okcancel" or not warning else \
                        ["--continue-label", yes_label]
                if no_label and kind != "okcancel":
                    cmd += ["--no-label", no_label]
            wid = _winid(parent)
            if wid:
                cmd += ["--attach", str(wid)]
            res = _run(parent, cmd)
            if res is None or res.returncode not in (0, 1, 2):
                continue
            if kind in ("info", "warning", "error"):
                return None
            if kind == "string":
                return res.stdout.rstrip("\n") if res.returncode == 0 else None
            if kind == "yesnocancel":
                return {0: True, 1: False}.get(res.returncode)
            return res.returncode == 0
        # zenity
        flag = {"info": "--info", "warning": "--warning", "error": "--error", "yesno": "--question",
                "yesnocancel": "--question", "okcancel": "--question", "string": "--entry"}[kind]
        cmd = [exe, flag, "--title=" + title, "--text=" + message, "--no-markup"]
        if kind in ("yesno", "okcancel"):
            cmd += ["--ok-label=" + (yes_label or ("OK" if kind == "okcancel" else "Yes")),
                    "--cancel-label=" + (no_label or ("Cancel" if kind == "okcancel" else "No"))]
            if warning:
                cmd.append("--icon=dialog-warning")
        elif kind == "yesnocancel":
            cmd += ["--ok-label=" + (yes_label or "Yes"), "--cancel-label=Cancel",
                    "--extra-button=" + (no_label or "No")]
            if warning:
                cmd.append("--icon=dialog-warning")
        elif kind == "string":
            cmd.append("--entry-text=" + initial)
        res = _run(parent, cmd)
        if res is None or res.returncode not in (0, 1, 5):
            continue
        if kind in ("info", "warning", "error"):
            return None
        if kind == "string":
            return res.stdout.rstrip("\n") if res.returncode == 0 else None
        if kind == "yesnocancel":
            if res.returncode == 0:
                return True
            return False if res.stdout.strip() == (no_label or "No") else None
        return res.returncode == 0
    return _NONE


_NONE = object()


def _ask(kind: str, tk_func, title: str, message: str, parent: Any = None, **kw: Any) -> Any:
    if _linux():
        res = _system(kind, title, message, parent, yes_label=kw.get("yes_label", ""),
                      no_label=kw.get("no_label", ""), warning=kw.get("icon") == "warning")
        if res is not _NONE:
            return res
    yes, no = kw.pop("yes_label", ""), kw.pop("no_label", "")
    if yes or no:   # these boxes only have Yes / No (/ Cancel): say what they mean
        message += "\n\n" + "   ".join(t for t in ("Yes: %s." % yes if yes else "", "No: %s." % no if no else "") if t)
    return tk_func(title, message, parent=parent, **kw)


def showinfo(title: str = "", message: str = "", parent: Any = None, **kw: Any) -> None:
    _ask("info", _tk.showinfo, title, message, parent, **kw)


def showwarning(title: str = "", message: str = "", parent: Any = None, **kw: Any) -> None:
    _ask("warning", _tk.showwarning, title, message, parent, **kw)


def showerror(title: str = "", message: str = "", parent: Any = None, **kw: Any) -> None:
    _ask("error", _tk.showerror, title, message, parent, **kw)


def askyesno(title: str = "", message: str = "", parent: Any = None, **kw: Any) -> bool:
    return bool(_ask("yesno", _tk.askyesno, title, message, parent, **kw))


def askokcancel(title: str = "", message: str = "", parent: Any = None, **kw: Any) -> bool:
    return bool(_ask("okcancel", _tk.askokcancel, title, message, parent, **kw))


def askyesnocancel(title: str = "", message: str = "", parent: Any = None, **kw: Any) -> Optional[bool]:
    """True / False / None (cancelled). ``yes_label`` / ``no_label`` name the buttons where the system allows
    it (Linux); on Windows and macOS the buttons stay Yes / No / Cancel, so say in *message* what they do."""
    return _ask("yesnocancel", _tk.askyesnocancel, title, message, parent, **kw)


def askstring(title: str, prompt: str, parent: Any = None, initial: str = "") -> Optional[str]:
    """A line of text from the user, or None when cancelled."""
    if _linux():
        res = _system("string", title, prompt, parent, initial=initial)
        if res is not _NONE:
            return res
    return _tk_simple.askstring(title, prompt, initialvalue=initial, parent=parent)
