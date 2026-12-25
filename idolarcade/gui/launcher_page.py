"""Launcher settings and Log pages."""
from __future__ import annotations

import glob
import os
import subprocess
import tkinter as tk
from tkinter import ttk

from . import msgbox as messagebox

from .. import __version__, instance, runner, updater
from ..config import APP_NAME, IS_WINDOWS, open_path, os_label, split_command
from ..fsutil import location_inside, safe_remove
from .widgets import ScrollFrame, ToolTip
from . import filedialogs as filedialog


class LauncherSettingsPage(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=(24, 24, 8, 24))
        self.app = app
        self.cfg = app.cfg
        ttk.Label(self, text="Launcher settings", style="H1.TLabel").pack(anchor="w")
        ttk.Label(self, text="Running on %s" % os_label(), style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        sf = ScrollFrame(self)
        sf.pack(fill="both", expand=True)
        body = sf.body
        self.vars = {}

        # game -------------------------------------------------------------
        box = self._box(body, "Game")
        self._path_row(box, 0, "Game folder", "game_dir", directory=True,
                       help_text="The folder that contains ll3.exe.")
        ttk.Label(box, text="Launcher data", style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=3)
        r = ttk.Frame(box)
        r.grid(row=1, column=1, sticky="w")
        ttk.Label(r, text=self.cfg.data_dir, style="Muted.TLabel").pack(side="left")
        ttk.Button(r, text="Open", style="Link.TButton", command=lambda: open_path(self.cfg.data_dir)).pack(side="left")
        self._entry_row(box, 2, "Extra game arguments", "extra_args",
                        "Added to ll3.exe's command line, e.g. -centralmode.")
        self._check_row(box, 3, "Minimise the launcher while playing", "close_on_launch")

        # shortcuts ----------------------------------------------------------
        from .. import shortcut
        if shortcut.supported():
            box = self._box(body, "Shortcuts")
            where = shortcut.describe()
            for row, (key, label, place) in enumerate((
                    ("app_menu_shortcut", "Show Idol Arcade Launcher in the app menu", where["menu"]),
                    ("desktop_shortcut", "Put a shortcut on the desktop", where["desktop"]))):
                var = tk.BooleanVar(value=bool(self.cfg[key]))
                c = ttk.Checkbutton(box, text=label, variable=var,
                                    command=lambda k=key, v=var: self._shortcut_changed(k, v.get()))
                c.grid(row=row, column=0, columnspan=2, sticky="w", pady=3)
                ToolTip(c, "Goes into %s." % place)
                self.vars[key] = var
            ttk.Label(box, text=("Start the launcher from your app menu (or Start menu) like any other app. "
                                 "The shortcut starts this copy of the launcher and follows it if you move it; "
                                 "untick to remove it."),
                      style="Muted.TLabel", wraplength=640, justify="left").grid(
                row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))

        # updates ----------------------------------------------------------
        box = self._box(body, "Updates")
        self._check_row(box, 0, "Check for updates when the launcher starts", "auto_update",
                        "Looks for a newer release on GitHub and asks before installing it.")
        r = ttk.Frame(box)
        r.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Button(r, text="Check now", command=lambda: self.app.check_updates(manual=True)).pack(side="left")
        how = ("Updates are downloaded, checked and installed for you."
               if updater.install_kind() else
               "Running from source: updates are announced; download them from the Releases page or git pull.")
        ttk.Label(r, text="Version %s. %s" % (__version__, how), style="Muted.TLabel").pack(side="left", padx=10)

        # runner -----------------------------------------------------------
        box = self._box(body, "How the game is started")
        kinds = ["auto", "native"] if IS_WINDOWS else ["auto", "wine", "umu", "proton", "custom"]
        self.runner_var = tk.StringVar(value=self.cfg["runner"] if self.cfg["runner"] in kinds else "auto")
        ttk.Label(box, text="Runner").grid(row=0, column=0, sticky="w", pady=3)
        cb = ttk.Combobox(box, state="readonly", width=30,
                          values=[runner.RUNNER_LABELS[k] for k in kinds])
        cb.set(runner.RUNNER_LABELS[self.runner_var.get()])
        cb.grid(row=0, column=1, sticky="w", pady=3)

        def runner_changed(_e=None):
            label = cb.get()
            kind = next(k for k in kinds if runner.RUNNER_LABELS[k] == label)
            self.cfg["runner"] = kind
            self._saved()
        cb.bind("<<ComboboxSelected>>", runner_changed)
        self.runner_status = ttk.Label(box, text="", style="Muted.TLabel", wraplength=640, justify="left")
        self.runner_status.grid(row=1, column=1, sticky="w")
        if not IS_WINDOWS:
            wines = runner.find_wine()
            self._path_row(box, 2, "Wine program", "wine_path", choices=wines,
                           help_text="Leave empty to use the first Wine found: %s" % (", ".join(wines) or "none"))
            self._path_row(box, 3, "Proton (for Proton/umu)", "proton_path", choices=runner.find_proton(),
                           help_text="Path to a 'proton' script. For umu-launcher, leave empty to let umu "
                           "download GE-Proton.")
            self._entry_row(box, 4, "Custom command", "custom_command",
                            "Program (and arguments) put before the game, e.g. "
                            "'flatpak run org.winehq.Wine' or a CrossOver 'wine --bottle X'.")
            self._path_row(box, 5, "Wine prefix", "wine_prefix", directory=True,
                           help_text="Empty = %s" % os.path.join(self.cfg.data_dir, "wineprefix"))
            self._entry_row(box, 6, "Wrapper command", "wrapper",
                            "Runs the game through another program, e.g. 'gamemoderun' or 'mangohud'.")
            self._entry_row(box, 7, "Extra DLL overrides", "dll_overrides",
                            "Added to WINEDLLOVERRIDES, e.g. 'd3d11,dxgi=n' for a manual DXVK.")
            self._check_row(box, 8, "Hide Wine debug messages (faster)", "wine_debug_quiet")
            self._check_row(box, 9, "Give Wine a D: drive for the game's data (D:\\LL3)", "map_d_drive")
        else:
            self._check_row(box, 2, "Create a temporary D: drive for the game's data if D: is free", "windows_subst_d",
                            "The client keeps some data in D:\\LL3. Only needed if the game complains.")
            self._entry_row(box, 3, "Wrapper command", "wrapper", "Runs the game through another program.")
        ttk.Label(box, text="Environment variables").grid(row=10, column=0, sticky="nw", pady=3)
        self.env_text = tk.Text(box, height=3, width=50)
        app.theme.text_widget(self.env_text)
        self.env_text.insert("1.0", self.cfg["env"] or "")
        self.env_text.grid(row=10, column=1, sticky="w", pady=3)
        self.env_text.bind("<FocusOut>", lambda e: self._set("env", self.env_text.get("1.0", "end").strip()))
        ToolTip(self.env_text, "One KEY=VALUE per line, e.g. DXVK_HUD=fps")

        # no-loader fallback ---------------------------------------------------
        box = self._box(body, "Without SifacPatch (plain ll3.exe flags)")
        self._check_row(box, 0, "Window mode (-windowmode)", "raw_window_mode")
        self._check_row(box, 1, "Single monitor (-singlemonitor)", "raw_single_monitor")
        self._check_row(box, 2, "High quality (-highquality)", "raw_high_quality")

        # appearance -------------------------------------------------------------
        box = self._box(body, "Appearance")
        ttk.Label(box, text="Theme").grid(row=0, column=0, sticky="w")
        tv = tk.StringVar(value=self.cfg["theme"])
        radios = ttk.Frame(box)
        radios.grid(row=0, column=1, sticky="w")
        for t in ("light", "dark"):
            ttk.Radiobutton(radios, text=t.title(), value=t, variable=tv,
                            command=lambda: self._theme(tv.get())).pack(side="left", padx=(8, 8))

        # tools -----------------------------------------------------------------
        box = self._box(body, "Tools")
        tools = [
            ("Rebuild game files now", self.rebuild, "Apply mods without starting the game."),
            ("Open prepared game folder", lambda: open_path(self.cfg.instance_dir) if os.path.isdir(
                self.cfg.instance_dir) else None, "The folder the game actually runs from."),
            ("Clear mod cache", self.clear_cache, "Rebuilt archives are re-created on the next Play."),
            ("Delete prepared game folder", self.clear_instance,
             "Removes the launcher's copy (your game folder is never touched)."),
        ]
        if not IS_WINDOWS:
            tools += [
                ("Wine configuration (winecfg)", lambda: self.wine_tool(["winecfg"]), ""),
                ("Install DXVK (winetricks)", self.install_dxvk,
                 "Vulkan-based Direct3D 11: usually much faster than Wine's default. Needs winetricks."),
                ("Open Wine prefix", lambda: open_path(self.cfg.wine_prefix) if os.path.isdir(
                    self.cfg.wine_prefix) else None, ""),
                ("Delete Wine prefix", self.reset_prefix, "Re-created on the next Play."),
            ]
        for i, (label, cmd, tip) in enumerate(tools):
            b = ttk.Button(box, text=label, command=cmd)
            b.grid(row=i // 2, column=i % 2, sticky="ew", padx=3, pady=3)
            if tip:
                ToolTip(b, tip)
        box.columnconfigure(0, weight=1)
        box.columnconfigure(1, weight=1)

        # delete the launcher ---------------------------------------------------
        box = self._box(body, "Delete Idol Arcade Launcher")
        ttk.Label(box, text="Removes the launcher and its shortcuts from this computer. You choose whether to "
                  "keep the launcher's own data (settings, NESiCA profiles, added mods). Your game folder "
                  "and the game's files are never touched.", style="Muted.TLabel", wraplength=640,
                  justify="left").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Button(box, text="Delete Idol Arcade Launcher…", command=self.uninstall).grid(
            row=1, column=0, sticky="w", pady=(8, 0))
        self.refresh()

    def uninstall(self) -> None:
        from .. import uninstall
        if self.app.launcher.game and self.app.launcher.game.running:
            messagebox.showinfo(APP_NAME, "Close the game first.", parent=self)
            return
        plan = uninstall.Plan(self.cfg)
        problems = plan.problems(True)
        if problems:
            messagebox.showerror(APP_NAME, "Idol Arcade Launcher can't delete itself here:\n\n" + "\n".join(problems),
                                 parent=self)
            return
        if not messagebox.askyesno(
                APP_NAME, "Delete Idol Arcade Launcher?\n\nThis deletes %s:\n%s\nand its shortcuts (app menu, Start "
                "menu, desktop).\n\nYour game folder and the game's files are never touched:\n%s"
                % (plan.launcher_label(), plan.launcher_path, plan.game_dir or "(no game folder set)"),
                icon="warning", parent=self):
            return
        extra = ("\n\nYour Wine prefix is outside the launcher's data and stays either way:\n%s"
                 % plan.outside_prefix) if plan.outside_prefix else ""
        keep = messagebox.askyesnocancel(
            APP_NAME, "Keep your launcher data?\n\n%s\n\nIt holds your settings, NESiCA profiles and added mods. "
            "Keep it to pick up where you left off if you reinstall.%s"
            % (plan.data_dir, extra), parent=self, yes_label="Keep my data", no_label="Delete my data")
        if keep is None:
            return
        if not keep:
            problems = plan.problems(False)
            if problems:
                messagebox.showerror(APP_NAME, "Your launcher data can't be deleted safely, so nothing was "
                                     "deleted:\n\n" + "\n".join(problems), parent=self)
                return
            if not messagebox.askyesno(
                    APP_NAME, "Delete your launcher data for good?\n\n%s\n\nYour NESiCA profiles, settings and "
                    "added mods will be gone. (Your game folder is not touched.)" % plan.data_dir,
                    icon="warning", parent=self):
                return
        lines = []
        explorer = self.app.pages.get("explorer")
        if explorer is not None:
            explorer.close_files()      # no archive files left open in the folders being deleted
        try:
            uninstall.run(plan, keep, lines.append)
        except Exception as exc:
            messagebox.showerror(APP_NAME, "Idol Arcade Launcher was not deleted:\n\n%s" % exc, parent=self)
            return
        self.app.uninstalled = True
        messagebox.showinfo(APP_NAME, "Idol Arcade Launcher has been deleted%s.\n\n%s" % (
            "; your launcher data is still in " + plan.data_dir if keep else "", "\n".join(lines)), parent=self)
        self.app.quit_now()

    # -- builders -----------------------------------------------------------
    def _box(self, parent, title):
        box = ttk.LabelFrame(parent, text=title, padding=12)
        box.pack(fill="x", pady=(0, 12), padx=(0, 16))
        box.columnconfigure(1, weight=1)
        return box

    def _set(self, key, value):
        if self.cfg[key] != value:
            self.cfg[key] = value
            self._saved()

    def _saved(self):
        self.app.save_config()
        self.app.status_var.set("Settings saved")
        self.refresh()
        if "home" in self.app.pages:
            self.app.pages["home"].refresh()

    def _shortcut_changed(self, key, value):
        self.cfg[key] = bool(value)
        self.app.save_config()
        self.app.status_var.set("Settings saved")
        self.app.sync_shortcuts()

    def _entry_row(self, box, row, label, key, help_text=""):
        ttk.Label(box, text=label).grid(row=row, column=0, sticky="w", pady=3)
        var = tk.StringVar(value=str(self.cfg[key] or ""))
        e = ttk.Entry(box, textvariable=var, width=50)
        e.grid(row=row, column=1, sticky="w", pady=3)
        e.bind("<FocusOut>", lambda ev: self._set(key, var.get().strip()))
        e.bind("<Return>", lambda ev: self._set(key, var.get().strip()))
        if help_text:
            ToolTip(e, help_text)
        self.vars[key] = var

    def _check_row(self, box, row, label, key, help_text=""):
        var = tk.BooleanVar(value=bool(self.cfg[key]))
        c = ttk.Checkbutton(box, text=label, variable=var, command=lambda: self._set(key, var.get()))
        c.grid(row=row, column=0, columnspan=2, sticky="w", pady=3)
        if help_text:
            ToolTip(c, help_text)
        self.vars[key] = var

    def _path_row(self, box, row, label, key, directory=False, choices=None, help_text=""):
        ttk.Label(box, text=label).grid(row=row, column=0, sticky="w", pady=3)
        fr = ttk.Frame(box)
        fr.grid(row=row, column=1, sticky="w", pady=3)
        var = tk.StringVar(value=self.cfg[key] or "")
        if choices:
            w = ttk.Combobox(fr, textvariable=var, values=choices, width=48)
            w.bind("<<ComboboxSelected>>", lambda e: self._set(key, var.get().strip()))
        else:
            w = ttk.Entry(fr, textvariable=var, width=50)
        w.pack(side="left")
        w.bind("<FocusOut>", lambda e: self._set(key, var.get().strip()))
        w.bind("<Return>", lambda e: self._set(key, var.get().strip()))

        def browse():
            p = (filedialog.askdirectory(parent=self) if directory
                 else filedialog.askopenfilename(parent=self))
            if p:
                var.set(p)
                self._set(key, p)
                if key == "game_dir":
                    self.app.refresh_all()
        ttk.Button(fr, text="Browse…", command=browse).pack(side="left", padx=4)
        if help_text:
            ToolTip(w, help_text)
        self.vars[key] = var

    def refresh(self) -> None:
        ok, msg = runner.runner_status(self.cfg)
        self.runner_status.configure(text=("✔ " if ok else "⚠ ") + msg,
                                     style="Muted.TLabel" if ok else "Error.TLabel")

    def on_show(self) -> None:
        self.refresh()

    def _theme(self, name: str) -> None:
        self.cfg["theme"] = name
        self.app.save_config()
        messagebox.showinfo(APP_NAME, "The new theme is used the next time the launcher starts.", parent=self)

    # -- tools -----------------------------------------------------------------
    def rebuild(self) -> None:
        self.app.run_task("Preparing game files", lambda: self.app.launcher.build(self.app.log),
                          lambda _r: self.app.show("log"))

    def clear_cache(self) -> None:
        def work():
            n = 0
            for p in glob.glob(os.path.join(glob.escape(self.cfg.cache_dir), "*")):
                if os.path.isfile(p) and not os.path.islink(p):
                    os.remove(p)
                    n += 1
            return n
        self.app.run_task("Clearing cache", work, lambda n: self.app.log("Removed %d cached file(s)." % n))

    def clear_instance(self) -> None:
        if self.app.launcher.game and self.app.launcher.game.running:
            messagebox.showerror(APP_NAME, "Close the game first.", parent=self)
            return
        if messagebox.askyesno(APP_NAME, "Delete the prepared game folder?\n\n%s\n\nIt only contains links and "
                               "copies (your real game folder is not touched), but files the game saved "
                               "there (settings, logs) are deleted too." % self.cfg.instance_dir, parent=self):
            self.app.run_task("Deleting prepared game folder", lambda: instance.clear(self.cfg.instance_dir),
                              lambda _r: self.app.log("Prepared game folder deleted."))

    def wine_tool(self, args) -> None:
        try:
            kind = runner.resolve_runner(self.cfg)
            env = dict(os.environ, WINEPREFIX=self.cfg.wine_prefix)
            base = ([runner.wine_binary(self.cfg)] if kind in ("wine", "auto")
                    else split_command(self.cfg["custom_command"]) or [runner.wine_binary(self.cfg)])
            subprocess.Popen(base + args, env=env)
        except (OSError, runner.RunnerError) as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self)

    def install_dxvk(self) -> None:
        wt = runner.find_winetricks()
        if not wt:
            messagebox.showinfo(APP_NAME, "winetricks was not found. Install it with your package manager, or "
                                "choose the umu-launcher / Proton runner, which include DXVK.", parent=self)
            return

        def work():
            env = dict(os.environ, WINEPREFIX=self.cfg.wine_prefix)
            try:
                env["WINE"] = runner.wine_binary(self.cfg)
            except runner.RunnerError:
                pass
            runner.prepare_prefix(self.cfg, self.app.log)
            proc = subprocess.run([wt, "-q", "dxvk"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            for line in proc.stdout.decode(errors="replace").splitlines()[-15:]:
                self.app.log(line)
            if proc.returncode:
                raise RuntimeError("winetricks failed (code %d); see the Log page." % proc.returncode)
        self.app.run_task("Installing DXVK", work, lambda _r: self.app.log("DXVK installed."))

    def reset_prefix(self) -> None:
        prefix = self.cfg.wine_prefix
        if not os.path.isdir(prefix):
            return
        if not location_inside(self.cfg.data_dir, prefix):
            messagebox.showinfo(APP_NAME, "This Wine prefix is outside the launcher's data folder, so the "
                                "launcher will not delete it. Remove it yourself if you want:\n%s" % prefix,
                                parent=self)
            return
        if messagebox.askyesno(APP_NAME, "Delete the Wine prefix?\n%s\n\nIt is re-created on the next Play."
                               % prefix, parent=self):
            self.app.run_task("Deleting Wine prefix", lambda: safe_remove(prefix, self.cfg.data_dir),
                              lambda _r: self.app.log("Wine prefix deleted."))


class LogPage(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=24)
        self.app = app
        head = ttk.Frame(self)
        head.pack(fill="x")
        ttk.Label(head, text="Log", style="H1.TLabel").pack(side="left")
        ttk.Button(head, text="Clear", command=self.clear).pack(side="right")
        ttk.Button(head, text="Copy all", command=self.copy).pack(side="right", padx=6)
        ttk.Button(head, text="SifacPatch.log", command=self.open_patch_log).pack(side="right")
        ttk.Button(head, text="Log files", command=lambda: open_path(self._logs())).pack(side="right", padx=6)
        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True, pady=(10, 0))
        self.text = tk.Text(frame, wrap="none", state="disabled")
        app.theme.text_widget(self.text)
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        self.text.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        for line in app.log_lines:
            self._append(line)
        app.log_listeners.append(self._append)

    def _logs(self) -> str:
        os.makedirs(self.app.cfg.logs_dir, exist_ok=True)
        return self.app.cfg.logs_dir

    def _append(self, line: str) -> None:
        self.text.configure(state="normal")
        self.text.insert("end", line + "\n")
        self.text.see("end")
        self.text.configure(state="disabled")

    def clear(self) -> None:
        self.app.log_lines.clear()
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def copy(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.text.get("1.0", "end"))
        self.app.status_var.set("Log copied")

    def open_patch_log(self) -> None:
        p = self.app.launcher.sifacpatch_log()
        if os.path.exists(p):
            open_path(p)
        else:
            messagebox.showinfo(APP_NAME, "No SifacPatch.log yet. It is written while the game runs when "
                                "'Write SifacPatch.log' is on (Game settings → Text & advanced).", parent=self)
