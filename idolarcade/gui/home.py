"""The Play page."""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk

from . import msgbox as messagebox

from .. import builtinmods, runner, sifacpatch
from ..config import APP_NAME, check_game_dir, open_path, open_url
from . import filedialogs as filedialog

RESOLUTIONS = ["1280x720", "1600x900", "1920x1080", "2560x1440", "3840x2160"]


class HomePage(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=24)
        self.app = app
        self.launcher = app.launcher
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Love Live! School idol festival", style="H1.TLabel").pack(anchor="w")
        ttk.Label(top, text="~after school ACTIVITY~   ·   arcade client launcher",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 14))

        # status cards
        cards = ttk.Frame(self)
        cards.pack(fill="x")
        self.cards = {}
        for i, (key, title) in enumerate([("game", "Game"), ("loader", "SifacPatch"),
                                          ("runner", "Runs with"), ("mods", "Mods")]):
            f = ttk.Frame(cards, style="Panel.TFrame", padding=12)
            f.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            cards.columnconfigure(i, weight=1, uniform="cards")
            ttk.Label(f, text=title, style="PanelMuted.TLabel").pack(anchor="w")
            v = ttk.Label(f, text="…", style="PanelH2.TLabel")
            v.pack(anchor="w")
            d = ttk.Label(f, text="", style="PanelMuted.TLabel", wraplength=220, justify="left")
            d.pack(anchor="w", fill="x")
            self.cards[key] = (v, d)

        # checklist of problems
        self.checklist = ttk.Frame(self)
        self.checklist.pack(fill="x", pady=(14, 0))

        # quick settings
        quick = ttk.LabelFrame(self, text="Quick settings", padding=12)
        quick.pack(fill="x", pady=(14, 0))
        self.mode_var = tk.StringVar()
        self.res_var = tk.StringVar()
        self.quality_var = tk.StringVar()
        ttk.Label(quick, text="Display").grid(row=0, column=0, sticky="w")
        for j, m in enumerate(("Windowed", "Fullscreen")):
            ttk.Radiobutton(quick, text=m, value=m, variable=self.mode_var,
                            command=self.save_quick).grid(row=0, column=1 + j, sticky="w", padx=(8, 8))
        ttk.Label(quick, text="Window size").grid(row=0, column=3, sticky="w", padx=(24, 8))
        res = ttk.Combobox(quick, textvariable=self.res_var, values=RESOLUTIONS, width=12)
        res.grid(row=0, column=4, sticky="w")
        res.bind("<<ComboboxSelected>>", lambda e: self.save_quick())
        res.bind("<Return>", lambda e: self.save_quick())
        res.bind("<FocusOut>", lambda e: self.save_quick())
        ttk.Label(quick, text="Quality").grid(row=0, column=5, sticky="w", padx=(24, 8))
        q = ttk.Combobox(quick, textvariable=self.quality_var, values=["High", "ArcadeDefault"],
                         state="readonly", width=14)
        q.grid(row=0, column=6, sticky="w")
        q.bind("<<ComboboxSelected>>", lambda e: self.save_quick())

        # play row
        play = ttk.Frame(self)
        play.pack(fill="x", pady=(18, 0))
        self.play_btn = ttk.Button(play, text="▶  PLAY", style="Play.TButton", command=self.play)
        self.play_btn.pack(side="left")
        self.stop_btn = ttk.Button(play, text="■ Stop game", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=(12, 0))
        side = ttk.Frame(play)
        side.pack(side="left", padx=20, fill="x", expand=True)
        self.state_lbl = ttk.Label(side, text="", style="H2.TLabel")
        self.state_lbl.pack(anchor="w")
        self.keys_lbl = ttk.Label(side, text="", style="Muted.TLabel", wraplength=560, justify="left")
        self.keys_lbl.pack(anchor="w")

        # recent output
        out = ttk.Frame(self)
        out.pack(fill="both", expand=True, pady=(16, 0))
        bar = ttk.Frame(out)
        bar.pack(fill="x")
        ttk.Label(bar, text="Output", style="Muted.TLabel").pack(side="left")
        ttk.Button(bar, text="Full log", style="Link.TButton", command=lambda: app.show("log")).pack(side="right")
        ttk.Button(bar, text="Help", style="Link.TButton",
                   command=lambda: open_url(sifacpatch.DOCS_URL)).pack(side="right")
        ttk.Button(bar, text="Open game folder", style="Link.TButton",
                   command=lambda: self._open(self.app.cfg.game_dir)).pack(side="right")
        self.out = tk.Text(out, height=7, wrap="word", state="disabled")
        app.theme.text_widget(self.out)
        self.out.pack(fill="both", expand=True, pady=(4, 0))
        app.log_listeners.append(self._on_log)
        self.refresh()

    # ------------------------------------------------------------------
    def _open(self, path: str) -> None:
        if path and os.path.exists(path):
            open_path(path)

    def _on_log(self, line: str) -> None:
        self.out.configure(state="normal")
        self.out.insert("end", line + "\n")
        lines = int(self.out.index("end-1c").split(".")[0])
        if lines > 300:
            self.out.delete("1.0", "%d.0" % (lines - 300))
        self.out.see("end")
        self.out.configure(state="disabled")

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        cfg = self.app.cfg
        lib = self.launcher.library
        lib.refresh()
        game_ok = not check_game_dir(cfg.game_dir)
        v, d = self.cards["game"]
        if game_ok:
            v.configure(text="Found", style="Ok.TLabel")
            d.configure(text=sifacpatch.identify_client(cfg.game_exe))
        else:
            v.configure(text="Not found", style="Error.TLabel")
            d.configure(text=cfg.game_dir or "No folder selected")
        loader = self.launcher.loader
        v, d = self.cards["loader"]
        if loader.installed:
            v.configure(text="Installed", style="Ok.TLabel")
            d.configure(text=loader.describe().replace("SifacPatch, ", ""))
        else:
            v.configure(text="Missing", style="Warn.TLabel")
            d.configure(text="Needed to play without arcade hardware")
        ok, msg = runner.runner_status(cfg)
        v, d = self.cards["runner"]
        kind = runner.resolve_runner(cfg)
        v.configure(text=runner.RUNNER_LABELS.get(kind, kind), style="Ok.TLabel" if ok else "Error.TLabel")
        if ok and kind in ("proton", "umu"):
            p = runner.default_proton(cfg)
            short = os.path.basename(os.path.dirname(p)) if p else ""
            d.configure(text=short or msg)
        elif ok:
            d.configure(text=msg.split(": ", 1)[-1])
        else:
            d.configure(text="Not ready - see below")
        v, d = self.cards["mods"]
        n_on = self.launcher.active_count()
        v.configure(text="%d active" % n_on, style="PanelH2.TLabel")
        d.configure(text="%d built in, %d added" % (len(builtinmods.BUILTINS), len(lib.ordered())))

        # checklist
        for w in self.checklist.winfo_children():
            w.destroy()
        items = []
        if not game_ok:
            items.append(("Choose the game folder (the one with ll3.exe).", "Choose…", self.choose_game))
        if not loader.installed:
            zips = self.launcher.find_loader_zips()
            if zips:
                items.append(("SifacPatch found at %s - install it to play." % os.path.basename(zips[0]),
                              "Install", lambda z=zips[0]: self.install_loader(z)))
            else:
                items.append(("Install SifacPatch from a zip you already have.", "Choose zip…",
                              self.install_loader))
        if not ok:
            items.append((msg, "Settings", lambda: self.app.show("launcher")))
        if runner.windows_vcruntime_missing():
            items.append(("Install the Microsoft Visual C++ runtime (x64), needed by SifacPatch.",
                          "Download", lambda: open_url(runner.VC_REDIST_URL)))
        for text, btn, cmd in items:
            row = ttk.Frame(self.checklist, style="Panel.TFrame", padding=(12, 8))
            row.pack(fill="x", pady=2)
            ttk.Label(row, text="⚠  " + text, style="Warn.TLabel", wraplength=700,
                      justify="left").pack(side="left", fill="x", expand=True)
            ttk.Button(row, text=btn, style="Accent.TButton", command=cmd).pack(side="right")

        # quick settings
        if loader.installed:
            doc = sifacpatch.IniDocument.load(loader.ini_path)
            self.mode_var.set(doc.get("Display", "Mode", "Windowed") or "Windowed")
            self.res_var.set("%sx%s" % (doc.get("Display", "Width", "1920"), doc.get("Display", "Height", "1080")))
            self.quality_var.set(doc.get("Display", "GraphicsQuality", "High") or "High")
            self.keys_lbl.configure(text=self._key_summary(doc))
        else:
            self.mode_var.set("Windowed" if cfg["raw_window_mode"] else "Fullscreen")
            self.res_var.set("%sx%s" % (cfg["raw_width"], cfg["raw_height"]))
            self.quality_var.set("High" if cfg["raw_high_quality"] else "ArcadeDefault")
            self.keys_lbl.configure(text="")
        self.update_running()

    def _key_summary(self, doc) -> str:
        def k(sec, key):
            return sifacpatch.describe_key(doc.get(sec, key, ""))
        notes = ["Notes: " + " ".join(k("Input", "Rhythm%d" % i) for i in range(1, 10)),
                 "Decide %s" % k("Input", "Decision"), "Back %s" % k("Input", "Cancel"),
                 "Coin %s" % k("Input", "Coin"), "Card %s" % k("Card", "Toggle"),
                 "Test menu %s" % k("Input", "Test")]
        if (doc.get("Touch", "Enabled", "true") or "").lower() == "true":
            notes.append("Mouse = touch screen")
        return "   ·   ".join(notes)

    def update_running(self) -> None:
        running = bool(self.launcher.game and self.launcher.game.running)
        self.play_btn.configure(state="disabled" if running else "normal")
        self.stop_btn.configure(state="normal" if running else "disabled")
        self.state_lbl.configure(text="Game running" if running else "Ready to play")

    # ------------------------------------------------------------------
    def save_quick(self) -> None:
        cfg = self.app.cfg
        try:
            w, h = [int(x) for x in self.res_var.get().lower().replace(" ", "").split("x")]
            if w < 320 or h < 240:
                raise ValueError
        except ValueError:
            messagebox.showerror(APP_NAME, "Window size must look like 1920x1080.", parent=self)
            return
        loader = self.launcher.loader
        if loader.installed:
            doc = sifacpatch.IniDocument.load(loader.ini_path)
            doc.set("Display", "Mode", self.mode_var.get())
            doc.set("Display", "Width", str(w))
            doc.set("Display", "Height", str(h))
            doc.set("Display", "GraphicsQuality", self.quality_var.get())
            doc.save(loader.ini_path)
        else:
            cfg["raw_window_mode"] = self.mode_var.get() == "Windowed"
            cfg["raw_width"], cfg["raw_height"] = w, h
            cfg["raw_high_quality"] = self.quality_var.get() == "High"
            self.app.save_config()
        self.app.status_var.set("Saved")
        if "game" in self.app.pages:
            self.app.pages["game"].load()

    def choose_game(self) -> None:
        path = filedialog.askdirectory(parent=self, title="Choose the game folder (with ll3.exe)")
        if path:
            self.app.cfg["game_dir"] = path
            self.app.save_config()
            self.app.refresh_all()

    def install_loader(self, path: str = "") -> None:
        if not path:
            path = filedialog.askopenfilename(parent=self, title="Choose the SifacPatch zip",
                                              filetypes=[("Zip files", "*.zip"), ("All files", "*")])
            if not path:
                return
        self.app.run_task("Installing SifacPatch", lambda: self.launcher.install_loader(path),
                          lambda info: (self.app.log("Installed " + info.describe()), self.app.refresh_all()))

    def play(self) -> None:
        problems = check_game_dir(self.app.cfg.game_dir)
        if problems:
            messagebox.showerror(APP_NAME, "\n".join(problems), parent=self)
            return
        if not self.launcher.loader.installed:
            if not messagebox.askyesno(APP_NAME, "SifacPatch is not installed, so the game will look for real "
                                       "arcade hardware and will most likely stop with an error.\n\n"
                                       "Start anyway?", parent=self):
                return
        ok, msg = runner.runner_status(self.app.cfg)
        if not ok:
            messagebox.showerror(APP_NAME, msg, parent=self)
            return
        self.play_btn.configure(state="disabled")
        self.state_lbl.configure(text="Preparing…")

        def on_exit(code: int) -> None:
            def ui():
                self.app.log("Game exited (code %s)." % code)
                self.update_running()
                if self.app.root.state() == "iconic":
                    self.app.root.deiconify()
            self.app.call_soon(ui)

        def work():
            return self.launcher.launch(self.app.log, on_exit)

        def started(_proc):
            self.update_running()
            if self.app.cfg["close_on_launch"]:
                self.app.root.iconify()

        def failed(exc):
            self.update_running()
            messagebox.showerror(APP_NAME, "Could not start the game:\n\n%s" % exc, parent=self)

        self.app.run_task("Starting the game", work, started, failed)

    def stop(self) -> None:
        if messagebox.askyesno(APP_NAME, "Force the game to close?", parent=self):
            self.app.run_task("Stopping the game", self.launcher.stop, lambda _r: self.update_running())
