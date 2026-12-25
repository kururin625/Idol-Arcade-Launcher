"""Main window."""
from __future__ import annotations

import os
import queue
import sys
import threading
import traceback
import tkinter as tk
from tkinter import ttk

from . import msgbox as messagebox
from typing import Any, Callable, Dict, Optional

from .. import __version__
from ..config import APP_NAME, IS_WINDOWS, Config
from ..core import Launcher
from .. import updater
from .theme import Theme


class App:
    PAGES = [
        ("home", "▶  Play"),
        ("mods", "✦  Mods"),
        ("game", "⚙  Game settings"),
        ("controls", "⌨  Controls"),
        ("explorer", "🗂  Asset explorer"),
        ("launcher", "🛠  Launcher settings"),
        ("log", "≡  Log"),
    ]

    def __init__(self, root: tk.Tk, launcher: Launcher):
        self.root = root
        self.launcher = launcher
        self.cfg = launcher.cfg
        self.theme = Theme(root, self.cfg["theme"])
        self._queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._busy = 0
        self.log_lines: list = []
        self.log_listeners: list = []
        root.title(APP_NAME)
        root.minsize(980, 640)
        root.geometry("1180x760")
        self._build()
        for line in launcher.notices:
            self.log(line)
        root.after(60, self._drain)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.show("home")
        root.after(300, self.first_run)
        root.after(1000, self.sync_shortcuts)
        updater.cleanup()
        if self.cfg["auto_update"]:
            root.after(3000, lambda: self.check_updates(manual=False))

    # -- layout ------------------------------------------------------------------
    def _build(self) -> None:
        c = self.theme.c
        side = ttk.Frame(self.root, style="Side.TFrame", width=230)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        ttk.Label(side, text="Idol Arcade", style="SideTitle.TLabel").pack(anchor="w", padx=18, pady=(20, 0))
        ttk.Label(side, text="Launcher & mod manager", style="SideMuted.TLabel").pack(anchor="w", padx=18,
                                                                                     pady=(0, 18))
        self.nav: Dict[str, ttk.Button] = {}
        for key, label in self.PAGES:
            b = ttk.Button(side, text=label, style="Nav.TButton", command=lambda k=key: self.show(k),
                           takefocus=False)
            b.pack(fill="x")
            self.nav[key] = b
        ttk.Label(side, text="v%s · unofficial fan tool" % __version__,
                  style="SideMuted.TLabel").pack(side="bottom", anchor="w", padx=18, pady=12)

        main = ttk.Frame(self.root)
        main.pack(side="left", fill="both", expand=True)
        self.content = ttk.Frame(main)
        self.content.pack(fill="both", expand=True)
        status = ttk.Frame(main, style="Status.TFrame", padding=(12, 4))
        status.pack(fill="x", side="bottom")
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(status, textvariable=self.status_var, style="Status.TLabel").pack(side="left")
        self.progress = ttk.Progressbar(status, mode="indeterminate", length=160)
        self.pages: Dict[str, Any] = {}

    def page(self, key: str):
        if key not in self.pages:
            from . import pages
            cls = {
                "home": pages.HomePage, "mods": pages.ModsPage, "game": pages.GameSettingsPage,
                "controls": pages.ControlsPage, "explorer": pages.ExplorerPage,
                "launcher": pages.LauncherSettingsPage, "log": pages.LogPage,
            }[key]
            self.pages[key] = cls(self.content, self)
        return self.pages[key]

    def show(self, key: str) -> None:
        for k, b in self.nav.items():
            b.configure(style="NavActive.TButton" if k == key else "Nav.TButton")
        for p in self.pages.values():
            p.pack_forget()
        page = self.page(key)
        page.pack(fill="both", expand=True)
        if hasattr(page, "on_show"):
            page.on_show()
        self.current = key

    def refresh_all(self) -> None:
        for p in self.pages.values():
            if hasattr(p, "refresh"):
                p.refresh()

    # -- thread plumbing -------------------------------------------------------
    def call_soon(self, fn: Callable[[], None]) -> None:
        """Run *fn* on the Tk thread (safe from worker threads)."""
        self._queue.put(fn)

    def _drain(self) -> None:
        try:
            while True:
                fn = self._queue.get_nowait()
                try:
                    fn()
                except Exception:  # pragma: no cover - UI errors are shown, not fatal
                    traceback.print_exc()
        except queue.Empty:
            pass
        self.root.after(60, self._drain)

    def log(self, line: str) -> None:
        """Thread-safe log line (shown on the Log page and the Play page)."""
        def add():
            self.log_lines.append(line)
            if len(self.log_lines) > 5000:
                del self.log_lines[:1000]
            for cb in list(self.log_listeners):
                cb(line)
        self.call_soon(add)

    def set_status(self, text: str) -> None:
        self.call_soon(lambda: self.status_var.set(text))

    def run_task(self, label: str, work: Callable[[], Any],
                 done: Optional[Callable[[Any], None]] = None,
                 failed: Optional[Callable[[BaseException], None]] = None) -> None:
        """Run *work* in a background thread with a busy indicator."""
        self._busy += 1
        self.status_var.set(label + "…")
        if self._busy == 1:
            self.progress.pack(side="right")
            self.progress.start(12)

        def finish(result=None, error=None):
            self._busy -= 1
            if self._busy == 0:
                self.progress.stop()
                self.progress.pack_forget()
            if error is not None:
                self.status_var.set("Failed: %s" % label)
                if failed:
                    failed(error)
                else:
                    messagebox.showerror(APP_NAME, "%s failed:\n\n%s" % (label, error), parent=self.root)
            else:
                self.status_var.set("Done: %s" % label)
                if done:
                    done(result)

        def runner():
            try:
                result = work()
            except Exception as exc:
                self.log("ERROR: %s" % exc)
                traceback.print_exc()
                self.call_soon(lambda e=exc: finish(error=e))
            else:
                self.call_soon(lambda r=result: finish(result=r))

        threading.Thread(target=runner, daemon=True).start()

    # -- lifecycle -------------------------------------------------------------
    def sync_shortcuts(self) -> None:
        """Make, update or remove the app-menu and desktop shortcuts (see :mod:`shortcut`), quietly."""
        from .. import shortcut
        menu, desktop = bool(self.cfg["app_menu_shortcut"]), bool(self.cfg["desktop_shortcut"])

        def work():
            try:
                for line in shortcut.sync(menu, desktop):
                    self.log(line)
            except Exception as exc:  # a shortcut is a nicety: never get in the way
                self.log("Could not update the launcher's shortcuts: %s" % exc)
        threading.Thread(target=work, daemon=True).start()

    def save_config(self) -> None:
        if getattr(self, "uninstalled", False):
            return      # the launcher was deleted: don't bring its data folder back
        try:
            self.cfg.save()
        except OSError as exc:
            messagebox.showerror(APP_NAME, "Could not save settings: %s" % exc, parent=self.root)

    def first_run(self) -> None:
        from . import filedialogs as filedialog
        if not self.cfg.game_dir or not os.path.isfile(self.cfg.game_exe):
            if messagebox.askyesno(APP_NAME, "Welcome! The game folder (the one containing ll3.exe) "
                                   "was not found automatically.\n\nChoose it now?", parent=self.root):
                path = filedialog.askdirectory(parent=self.root, title="Choose the game folder (with ll3.exe)")
                if path:
                    self.cfg["game_dir"] = path
                    self.save_config()
        if not self.launcher.loader.installed:
            zips = self.launcher.find_loader_zips()
            if zips and messagebox.askyesno(
                    APP_NAME, "Found SifacPatch:\n%s\n\nSifacPatch is needed to run the game without arcade "
                    "hardware. Install it now?" % zips[0], parent=self.root):
                self.run_task("Installing SifacPatch", lambda: self.launcher.install_loader(zips[0]),
                              lambda _r: self.refresh_all())
        self.cfg["first_run_done"] = True
        self.save_config()
        self.refresh_all()

    # -- updates -----------------------------------------------------------------
    def check_updates(self, manual: bool = True) -> None:
        kind = updater.install_kind()

        def failed(exc):
            self.log("Update check failed: %s" % exc)
            if manual:
                messagebox.showerror(APP_NAME, "Couldn't check for updates:\n\n%s" % exc, parent=self.root)

        self.run_task("Checking for updates", lambda: updater.check(kind=kind),
                      lambda upd: self._update_found(upd, manual), failed)

    def _update_found(self, upd, manual: bool) -> None:
        if upd is None:
            if manual:
                messagebox.showinfo(APP_NAME, "You have the newest version (%s)." % __version__, parent=self.root)
            return
        self.log("Idol Arcade Launcher %s is available (you have %s)." % (upd.version, __version__))
        if not manual and self.launcher.game and self.launcher.game.running:
            return  # don't interrupt a game; asked again next start
        notes = upd.notes.strip()
        if len(notes) > 700:
            notes = notes[:700].rsplit("\n", 1)[0] + "\n…"
        text = "Idol Arcade Launcher %s is available. You have %s." % (upd.version, __version__)
        if notes:
            text += "\n\n" + notes
        if not upd.installable:
            if messagebox.askyesno(APP_NAME, text + "\n\nOpen the download page?", parent=self.root):
                import webbrowser
                webbrowser.open(upd.page_url)
            return
        if not messagebox.askyesno(APP_NAME, text + "\n\nUpdate now? The launcher restarts when it's done.",
                                   parent=self.root):
            return

        def progress(done, total):
            if total:
                self.set_status("Downloading update… %d%%" % (done * 100 // total))

        def installed(cmd):
            self.log("Updated to %s, restarting." % upd.version)
            self.save_config()
            try:
                updater.start(cmd)
            except OSError as exc:
                messagebox.showinfo(APP_NAME, "Updated to %s. Start the launcher again to use it.\n\n(%s)"
                                    % (upd.version, exc), parent=self.root)
            self.root.destroy()

        def install_failed(exc):
            if messagebox.askyesno(APP_NAME, "The update couldn't be installed:\n\n%s\n\n"
                                   "Open the download page instead?" % exc, parent=self.root):
                import webbrowser
                webbrowser.open(upd.page_url)

        self.run_task("Downloading update", lambda: updater.install(upd, progress=progress),
                      installed, install_failed)

    def quit_now(self) -> None:
        """Close at once without saving anything (after the launcher deleted itself)."""
        explorer = self.pages.get("explorer")
        if explorer is not None:
            explorer.close_files()
        self.root.destroy()

    def on_close(self) -> None:
        if self.launcher.game and self.launcher.game.running:
            if not messagebox.askyesno(APP_NAME, "The game is still running. Close the launcher anyway?\n"
                                       "(The game keeps running.)", parent=self.root):
                return
        self.save_config()
        explorer = self.pages.get("explorer")
        if explorer is not None:
            explorer.close_files()
        self.root.destroy()


def _enable_hidpi() -> None:
    if IS_WINDOWS:
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
        except Exception:
            pass


def _window_icon(root: tk.Tk) -> None:
    """The launcher's icon for the window and taskbar."""
    from ..shortcut import ICON_PNG
    try:
        img = tk.PhotoImage(file=ICON_PNG)
        factor = max(1, img.width() // 128)
        small = img.subsample(factor, factor) if factor > 1 else img
        root.iconphoto(True, small)
        root._sifac_icon = small  # keep a reference
    except (tk.TclError, OSError):
        pass


def main(data_dir: Optional[str] = None) -> int:
    _enable_hidpi()
    from ..shortcut import WM_CLASS
    try:
        root = tk.Tk(className=WM_CLASS)   # matches StartupWMClass of the app-menu shortcut
    except tk.TclError as exc:
        print("Could not open a window: %s\n(Is a desktop session running? Use "
              "'python -m idolarcade --help' for the command line.)" % exc, file=sys.stderr)
        return 1
    _window_icon(root)
    try:
        root.tk.call("tk", "scaling", max(1.0, root.winfo_fpixels("1i") / 72.0))
    except tk.TclError:
        pass
    cfg = Config(data_dir) if data_dir else Config()
    App(root, Launcher(cfg))
    root.mainloop()
    return 0
