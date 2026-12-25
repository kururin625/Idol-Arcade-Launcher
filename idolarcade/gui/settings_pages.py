"""SifacPatch settings: the Game settings page and the Controls page."""
from __future__ import annotations

import os
import re
import tkinter as tk
from tkinter import ttk

from . import msgbox as messagebox

from .. import sifacpatch as sp
from ..config import APP_NAME, open_path, open_url
from .widgets import ScrollFrame, ToolTip
from . import filedialogs as filedialog

GROUPS = [
    ("Display", ["Display"]),
    ("Touch screen", ["Touch"]),
    ("Card (NESiCA)", ["Card"]),
    ("Arcade hardware emulation", ["Hardware"]),
    ("Text & advanced", ["Locale", "General"]),
]
CONTROL_FIELDS = {("Input", "Enabled"), ("Input", "GameWindowOnly"), ("Controller", "Enabled"),
                  ("Controller", "UserIndex"), ("Controller", "TriggerThreshold"),
                  ("Controller", "StickThreshold"), ("Card", "Toggle")}


class _IniPage(ttk.Frame):
    """Shared loading/saving of SifacPatch.ini."""

    title = ""

    def __init__(self, master, app):
        super().__init__(master, padding=(24, 24, 8, 24))
        self.app = app
        self.doc = None
        self.vars = {}
        head = ttk.Frame(self)
        head.pack(fill="x", padx=(0, 16))
        ttk.Label(head, text=self.title, style="H1.TLabel").pack(side="left")
        self.saved_lbl = ttk.Label(head, text="", style="Muted.TLabel")
        self.saved_lbl.pack(side="left", padx=16)
        ttk.Button(head, text="Open SifacPatch.ini", command=self.open_ini).pack(side="right")
        ttk.Button(head, text="Reset to defaults", command=self.reset).pack(side="right", padx=(0, 6))
        self.missing = ttk.Frame(self)
        self.scroll = ScrollFrame(self)
        self.body = self.scroll.body
        self.load()

    @property
    def loader(self):
        return self.app.launcher.loader

    def on_show(self) -> None:
        self.load()

    def refresh(self) -> None:
        self.load()

    def load(self) -> None:
        for w in self.missing.winfo_children():
            w.destroy()
        if not self.loader.installed:
            self.scroll.pack_forget()
            self.missing.pack_forget()
            self.missing.pack(fill="x", pady=20)
            ttk.Label(self.missing, text="SifacPatch is not installed.", style="H2.TLabel").pack(anchor="w")
            ttk.Label(self.missing, wraplength=700, justify="left", text=(
                "These settings belong to SifacPatch, the loader that makes the arcade game run on a PC "
                "(window mode, keyboard/controller, touch, card reader). Install it from a SifacPatch zip you "
                "already have, on the Play page.")).pack(anchor="w", pady=8)
            row = ttk.Frame(self.missing)
            row.pack(anchor="w")
            ttk.Button(row, text="Go to Play page", style="Accent.TButton",
                       command=lambda: self.app.show("home")).pack(side="left")
            ttk.Button(row, text="Help", command=lambda: open_url(sp.DOCS_URL)).pack(side="left", padx=6)
            for w in self.body.winfo_children():
                w.destroy()
            self.vars = {}
            if self.build_without_loader():
                self.scroll.pack(fill="both", expand=True)
            return
        self.missing.pack_forget()
        self.scroll.pack(fill="both", expand=True, pady=(12, 0))
        self.doc = sp.IniDocument.load(self.loader.ini_path)
        for w in self.body.winfo_children():
            w.destroy()
        self.vars = {}
        self.build()

    def build_without_loader(self) -> bool:
        """What the page shows while SifacPatch is missing, below the notice. True if it added anything."""
        return False

    def save_value(self, section: str, key: str, value: str) -> None:
        if not self.loader.installed:
            return
        doc = sp.IniDocument.load(self.loader.ini_path)
        if doc.get(section, key) == value:
            return
        doc.set(section, key, value)
        doc.save(self.loader.ini_path)
        self.doc = doc
        self.saved_lbl.configure(text="✔ Saved %s.%s = %s" % (section, key, value))
        if "home" in self.app.pages:
            self.app.pages["home"].refresh()

    def open_ini(self) -> None:
        if self.loader.installed:
            open_path(self.loader.ini_path)

    def reset(self) -> None:
        default = self.loader.ini_path + ".default"
        if not os.path.exists(default):
            messagebox.showinfo(APP_NAME, "No default copy is stored. Re-install SifacPatch from its zip to "
                                "restore its defaults.", parent=self)
            return
        if messagebox.askyesno(APP_NAME, "Restore all SifacPatch settings to the defaults? Your card ID "
                               "is kept.", parent=self):
            card = sp.IniDocument.load(self.loader.ini_path).get("Card", "Id")
            doc = sp.IniDocument.load(default)
            if card:
                doc.set("Card", "Id", card)
            doc.save(self.loader.ini_path)
            self.app.refresh_all()

    # -- field builders -------------------------------------------------------
    def field(self, parent, row: int, section: str, key: str, kind: str, label: str, help_text: str,
              extra) -> None:
        value = self.doc.get(section, key, "") if self.doc else ""
        lbl = ttk.Label(parent, text=label)
        lbl.grid(row=row, column=0, sticky="w", padx=(0, 16), pady=3)
        if help_text:
            ToolTip(lbl, help_text)
        if kind == "bool":
            var = tk.BooleanVar(value=(value or "").strip().lower() in ("true", "1", "yes", "on"))
            w = ttk.Checkbutton(parent, variable=var, text="On",
                                command=lambda: self.save_value(section, key, "true" if var.get() else "false"))
        elif kind == "choice":
            var = tk.StringVar(value=value)
            w = ttk.Combobox(parent, textvariable=var, values=list(extra), state="readonly", width=18)
            w.bind("<<ComboboxSelected>>", lambda e: self.save_value(section, key, var.get()))
        elif kind == "int":
            lo, hi = extra
            var = tk.StringVar(value=value)
            w = ttk.Spinbox(parent, from_=lo, to=hi, textvariable=var, width=10,
                            command=lambda: self._save_int(section, key, var, lo, hi))
            w.bind("<FocusOut>", lambda e: self._save_int(section, key, var, lo, hi))
            w.bind("<Return>", lambda e: self._save_int(section, key, var, lo, hi))
        elif kind == "key":
            var = tk.StringVar(value=value)
            w = ttk.Button(parent, text=sp.describe_key(value), width=14)
            w.configure(command=lambda b=w: self.capture(section, key, label, b))
            w.bind("<Button-3>", lambda e, b=w: self.clear_key(section, key, label, b))
        elif kind == "file":
            var = tk.StringVar(value=value)
            w = ttk.Frame(parent)
            e = ttk.Entry(w, textvariable=var, width=34)
            e.pack(side="left")
            e.bind("<FocusOut>", lambda ev: self.save_value(section, key, var.get().strip()))
            ttk.Button(w, text="Browse…", command=lambda: self._pick_file(section, key, var)).pack(
                side="left", padx=4)
        else:  # text
            var = tk.StringVar(value=value)
            w = ttk.Frame(parent)
            e = ttk.Entry(w, textvariable=var, width=24)
            e.pack(side="left")
            pattern = extra

            def commit(_e=None):
                v = var.get().strip()
                if pattern and not re.fullmatch(pattern, v):
                    messagebox.showerror(APP_NAME, "%s: invalid value '%s'." % (label, v), parent=self)
                    var.set(self.doc.get(section, key, "") if self.doc else "")
                    return
                self.save_value(section, key, v)
            e.bind("<FocusOut>", commit)
            e.bind("<Return>", commit)
            if (section, key) == ("Card", "Id"):
                def regen():
                    if messagebox.askyesno(APP_NAME, "Generate a new card ID? It starts a new profile; the "
                                           "old ID's profile stays and comes back if you switch back.", parent=self):
                        var.set(sp.new_card_id())
                        commit()
                ttk.Button(w, text="New random ID", command=regen).pack(side="left", padx=4)
        w.grid(row=row, column=1, sticky="w", pady=3)
        if help_text:
            ToolTip(w, help_text)
        self.vars[(section, key)] = var

    def _save_int(self, section, key, var, lo, hi) -> None:
        try:
            v = int(var.get())
        except ValueError:
            var.set(self.doc.get(section, key, "") if self.doc else "")
            return
        v = max(lo, min(hi, v))
        var.set(str(v))
        self.save_value(section, key, str(v))

    def _pick_file(self, section, key, var) -> None:
        p = filedialog.askopenfilename(parent=self, title="Choose a file")
        if p:
            # store files that live beside winhttp.dll as relative paths
            folder = self.loader.folder
            if os.path.dirname(os.path.abspath(p)) != os.path.abspath(folder):
                import shutil
                shutil.copy2(p, os.path.join(folder, os.path.basename(p)))
            var.set(os.path.basename(p))
            self.save_value(section, key, os.path.basename(p))

    def capture(self, section: str, key: str, label: str, button) -> None:
        """Wait for the next key on the button itself (no pop-up): press a key to bind it, click the
        button again (or click elsewhere) to cancel."""
        current = getattr(self, "_capturing", None)
        if current is not None:
            same = current[0] is button
            current[1](None)
            if same:
                return
        old = button.cget("text")
        button.configure(text="Press a key…")
        self.saved_lbl.configure(text="Press the key for %s (click the button again to cancel)." % label)

        def finish(value):
            for seq, bid in binds:
                try:
                    button.unbind(seq, bid)
                except Exception:
                    pass
            self._capturing = None
            if value is None:
                button.configure(text=old)
                self.saved_lbl.configure(text="")
                return
            self.save_value(section, key, value)
            button.configure(text=sp.describe_key(value))
            self.check_duplicates()

        def on_key(e):
            value = sp.key_from_tk(e.keysym, e.char)
            if value is None:
                self.saved_lbl.configure(text="That key (%s) can't be used, try another." % e.keysym)
            else:
                finish(value)
            return "break"      # the key is the answer: it must not press the button or move the focus

        binds = [("<KeyPress>", button.bind("<KeyPress>", on_key)),
                 ("<FocusOut>", button.bind("<FocusOut>", lambda e: finish(None)))]
        self._capturing = (button, finish)
        button.focus_set()

    def clear_key(self, section: str, key: str, label: str, button) -> None:
        """Right-click on a key button: no key for this action."""
        current = getattr(self, "_capturing", None)
        if current is not None:
            current[1](None)
        self.save_value(section, key, "None")
        button.configure(text=sp.describe_key("None"))
        self.check_duplicates()

    def check_duplicates(self) -> None:
        pass


class GameSettingsPage(_IniPage):
    title = "Game settings"

    def build_without_loader(self) -> bool:
        self._builtin_box()      # the built-in mods don't need SifacPatch's settings
        return True

    def build(self) -> None:
        self._builtin_box()
        for title, sections in GROUPS:
            box = ttk.LabelFrame(self.body, text=title, padding=12)
            box.pack(fill="x", pady=(0, 12), padx=(0, 16))
            row = 0
            for section, key, kind, label, help_text, extra in sp.FIELDS:
                if section in sections and (section, key) not in CONTROL_FIELDS:
                    self.field(box, row, section, key, kind, label, help_text, extra)
                    row += 1
        self._frame_rate_box()
        self._render_box()
        self._quit_box()
        self._mouse_box()
        ttk.Label(self.body, style="Muted.TLabel", wraplength=760, justify="left", text=(
            "Settings are saved immediately and used the next time the game starts. Hover over a "
            "setting for an explanation.")).pack(
            anchor="w", padx=(0, 16))

    def _builtin_box(self) -> None:
        """A check box for each mod that comes with the launcher (see :mod:`builtinmods`)."""
        from .. import builtinmods
        cfg = self.app.cfg
        box = ttk.LabelFrame(self.body, text="Built-in mods", padding=12)
        box.pack(fill="x", pady=(0, 12), padx=(0, 16))

        def changed(key, var):
            builtinmods.set_enabled(cfg, key, bool(var.get()))
            self.app.save_config()
            self.app.log("%s: %s" % (builtinmods.BY_KEY[key].name, "on" if var.get() else "off"))
            self.saved_lbl.configure(text="\u2714 Saved: %s %s" % (builtinmods.BY_KEY[key].name,
                                                                  "on" if var.get() else "off"))
            if "home" in self.app.pages:
                self.app.pages["home"].refresh()
        for row, b in enumerate(builtinmods.BUILTINS):
            var = tk.BooleanVar(value=builtinmods.is_enabled(cfg, b.key))
            cb = ttk.Checkbutton(box, text=b.name, variable=var,
                                 command=lambda k=b.key, v=var: changed(k, v))
            cb.grid(row=row, column=0, sticky="w", padx=(0, 16), pady=2)
            ttk.Label(box, text=b.summary, style="Muted.TLabel").grid(row=row, column=1, sticky="w", pady=2)
            try:
                version, desc = builtinmods.describe(b)
            except OSError:
                version, desc = "", ""
            ToolTip(cb, "%s%s\n\n%s" % (b.name, " %s" % version if version else "", desc))
        ttk.Label(box, text="Tick a mod to turn it on; "
                  "it is used the next time the game starts. Turning one off undoes it completely. Mods "
                  "you add on the Mods page win over these where both change the same file.",
                  style="Muted.TLabel", wraplength=760, justify="left").grid(
            row=len(builtinmods.BUILTINS), column=0, columnspan=2, sticky="w", pady=(8, 0))

    def _frame_rate_box(self) -> None:
        """The frame-rate cap (see :mod:`framerate`): a list of common rates, or type any number."""
        from .. import framerate
        cfg = self.app.cfg
        box = ttk.LabelFrame(self.body, text="Frame rate", padding=12)
        box.pack(fill="x", pady=(0, 12), padx=(0, 16))
        ttk.Label(box, text="Frame rate cap").grid(row=0, column=0, sticky="w", padx=(0, 10))
        values = [framerate.label(v) for v in framerate.CHOICES]
        cb = ttk.Combobox(box, width=16, values=values)
        cb.set(framerate.label(framerate.normalize(cfg["frame_rate"])))
        cb.grid(row=0, column=1, sticky="w")
        status = ttk.Label(box, text="", style="Muted.TLabel")
        status.grid(row=0, column=2, sticky="w", padx=10)
        warning = ttk.Label(box, text="", wraplength=760, justify="left")
        warning.grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))

        def show_warning(fps):
            warning.configure(text=("\u26a0 " + framerate.UNLIMITED_WARNING) if fps == framerate.UNLIMITED else "")

        def changed(_e=None):
            text = cb.get().strip().lower()
            if text.startswith("unl") or text in ("0", "off", "none"):
                fps = framerate.UNLIMITED
            else:
                digits = "".join(ch for ch in text if ch.isdigit())
                if not digits:
                    status.configure(text="Type a number, e.g. 144")
                    return
                fps = framerate.normalize(int(digits))
            cfg["frame_rate"] = fps
            self.app.save_config()
            cb.set(framerate.label(fps))
            status.configure(text="Saved: used the next time the game starts")
            show_warning(fps)
        cb.bind("<<ComboboxSelected>>", changed)
        cb.bind("<Return>", changed)
        cb.bind("<FocusOut>", changed)
        ttk.Label(box, text="The game normally runs at 60 fps. Pick a rate or type any number from %d to %d. "
                  "Lives keep their normal speed at any frame rate: notes, music, dances and camera stay "
                  "in time. Your display may still limit how many frames you see." % (
                      framerate.MIN_FPS, framerate.MAX_FPS),
                  style="Muted.TLabel", wraplength=760, justify="left").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))
        show_warning(framerate.normalize(cfg["frame_rate"]))


    def _render_box(self) -> None:
        """The render resolution (see :mod:`renderscale`): a list of sizes, or type any width x height."""
        from .. import renderscale
        cfg = self.app.cfg
        box = ttk.LabelFrame(self.body, text="Render resolution", padding=12)
        box.pack(fill="x", pady=(0, 12), padx=(0, 16))
        ttk.Label(box, text="Draw the game at").grid(row=0, column=0, sticky="w", padx=(0, 10))
        cb = ttk.Combobox(box, width=22, values=[renderscale.label(v) for v in renderscale.CHOICES])
        cb.set(renderscale.label(cfg["render_size"]))
        cb.grid(row=0, column=1, sticky="w")
        status = ttk.Label(box, text="", style="Muted.TLabel")
        status.grid(row=0, column=2, sticky="w", padx=10)

        def changed(_e=None):
            text = cb.get()
            if text.strip().startswith("1920") and "original" in text:
                text = "native"
            value = renderscale.normalize(text)
            cfg["render_size"] = value
            self.app.save_config()
            cb.set(renderscale.label(value))
            status.configure(text="Saved: used the next time the game starts")
        cb.bind("<<ComboboxSelected>>", changed)
        cb.bind("<Return>", changed)
        cb.bind("<FocusOut>", changed)
        ttk.Label(box, text="The game always draws at 1920×1080 and stretches that to your window. Pick "
                  "a bigger size for a sharper picture on big screens, bigger than your window for "
                  "smoother edges (like anti-aliasing, but it costs graphics power), or smaller for a "
                  "slow computer. \"Same as window size\" follows Window width and height above. Any width "
                  "works; the height always keeps the game's 16:9 shape.",
                  style="Muted.TLabel", wraplength=760, justify="left").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))


    def _quit_box(self) -> None:
        """Goodbye screen on quit (see :mod:`quitscreen`)."""
        cfg = self.app.cfg
        box = ttk.LabelFrame(self.body, text="Closing the game", padding=12)
        box.pack(fill="x", pady=(0, 12), padx=(0, 16))
        on = tk.BooleanVar(value=bool(cfg["quit_screen"]))

        def changed():
            cfg["quit_screen"] = bool(on.get())
            self.app.save_config()
        ttk.Checkbutton(box, text="Save and show the goodbye screen when the game is closed during a play",
                        variable=on, command=changed).grid(row=0, column=0, sticky="w")
        ttk.Label(box, text="Closing the game window (Alt+F4 or the close button) in the middle of a play "
                  "ends the play first: your profile is saved and your member says \"See you next time!\", "
                  "then the game closes. Close it again, or close it during the goodbye screen, to quit at "
                  "once. Outside a play the game closes right away.",
                  style="Muted.TLabel", wraplength=760, justify="left").grid(
            row=1, column=0, sticky="w", pady=(6, 0))


    def _mouse_box(self) -> None:
        """Hide the idle mouse cursor (see :mod:`mousehide`)."""
        cfg = self.app.cfg
        box = ttk.LabelFrame(self.body, text="Mouse cursor", padding=12)
        box.pack(fill="x", pady=(0, 12), padx=(0, 16))
        on = tk.BooleanVar(value=bool(cfg["hide_mouse"]))
        live = tk.BooleanVar(value=bool(cfg["hide_mouse_live_only"]))
        sub = None

        def changed():
            cfg["hide_mouse"] = bool(on.get())
            cfg["hide_mouse_live_only"] = bool(live.get())
            self.app.save_config()
            if sub is not None:
                sub.state(["!disabled"] if on.get() else ["disabled"])
        ttk.Checkbutton(box, text="Hide the mouse cursor when it is not in use",
                        variable=on, command=changed).grid(row=0, column=0, sticky="w")
        sub = ttk.Checkbutton(box, text="Only during lives", variable=live, command=changed)
        sub.grid(row=1, column=0, sticky="w", padx=(24, 0), pady=(4, 0))
        if not on.get():
            sub.state(["disabled"])
        ttk.Label(box, text="The cursor disappears from the game window after 3 seconds without moving "
                  "and comes back as soon as you move the mouse. Clicks still work. With \"Only during "
                  "lives\", it is hidden as soon as a live starts and shown again when the live ends.",
                  style="Muted.TLabel", wraplength=760, justify="left").grid(
            row=2, column=0, sticky="w", pady=(6, 0))


class ControlsPage(_IniPage):
    title = "Controls"

    def build(self) -> None:
        top = ttk.Frame(self.body)
        top.pack(fill="x", padx=(0, 16))
        general = ttk.LabelFrame(top, text="Input", padding=12)
        general.pack(fill="x", pady=(0, 12))
        r = 0
        for section, key, kind, label, help_text, extra in sp.FIELDS:
            if (section, key) in CONTROL_FIELDS:
                self.field(general, r, section, key, kind, label, help_text, extra)
                r += 1
        cfg = self.app.cfg
        auto = tk.BooleanVar(value=cfg["controller_slot"] == "auto")

        def slot_changed():
            cfg["controller_slot"] = "auto" if auto.get() else "ini"
            self.app.save_config()
        ttk.Checkbutton(general, text="Use the controller Steam Input gives the game (recommended)",
                        variable=auto, command=slot_changed).grid(row=r, column=0, columnspan=3,
                                                                  sticky="w", pady=(8, 0))
        ttk.Label(general, text="When the launcher is started from Steam, the game reads the controller "
                  "number Steam picked, whatever the number above says.", style="Muted.TLabel",
                  wraplength=700, justify="left").grid(row=r + 1, column=0, columnspan=3, sticky="w")
        r += 2
        cols = ttk.Frame(self.body)
        cols.pack(fill="x", padx=(0, 16))
        kb = ttk.LabelFrame(cols, text="Keyboard  (click a key to change it, right-click to clear it)", padding=12)
        kb.pack(side="left", fill="both", expand=True, padx=(0, 6))
        pad = ttk.LabelFrame(cols, text="Controller (XInput)", padding=12)
        pad.pack(side="left", fill="both", expand=True, padx=(6, 0))
        self.key_buttons = {}
        for i, (key, label) in enumerate(sp.KEYBOARD_ACTIONS):
            self.field(kb, i, "Input", key, "key", label, "", None)
        for i, (key, label) in enumerate(sp.CONTROLLER_ACTIONS):
            self.field(pad, i, "Controller", key, "choice", label, "", sp.CONTROLLER_BUTTONS)
        self.dup_lbl = ttk.Label(self.body, text="", style="Muted.TLabel", wraplength=760, justify="left")
        self.dup_lbl.pack(anchor="w", pady=(10, 0))
        self.check_duplicates()
        self._menu_box()
        self._labels_box()

    def _menu_box(self) -> None:
        """Menu controls (see :mod:`menucontrols`): WASD, arrow keys and the mouse in menus."""
        cfg = self.app.cfg
        box = ttk.LabelFrame(self.body, text="Menu controls", padding=12)
        box.pack(fill="x", padx=(0, 16), pady=(12, 0))
        on = tk.BooleanVar(value=bool(cfg["menu_controls"]))

        def changed():
            cfg["menu_controls"] = bool(on.get())
            self.app.save_config()
        ttk.Checkbutton(box, text="Move around menus with WASD, the arrow keys, the mouse and the controller",
                        variable=on, command=changed).grid(row=0, column=0, sticky="w")
        ttk.Label(box, text="A / D or Left / Right pick the next item, W / S or Up / Down turn the page, "
                  "Enter confirms and Escape goes back. Click an item to pick it and click it again to "
                  "confirm; right-click goes back. On a controller the D-pad and left stick move like the "
                  "arrow keys, A confirms and B goes back (X and Y do nothing in menus). Lives keep the "
                  "keys and buttons above. In menus, keys and buttons above that are also used for moving "
                  "or confirming (A, S, D, the D-pad, the left stick, A, B, X, Y) only do that.",
                  style="Muted.TLabel", wraplength=760, justify="left").grid(
            row=1, column=0, sticky="w", pady=(6, 0))

    def _labels_box(self) -> None:
        """Which button labels a button-label mod (e.g. Keybind Labels) shows."""
        from .. import keylabels
        cfg = self.app.cfg
        box = ttk.LabelFrame(self.body, text="Button labels on the rhythm buttons", padding=12)
        box.pack(fill="x", padx=(0, 16), pady=(12, 0))
        keys = list(keylabels.FAMILY_LABELS)
        current = cfg["button_labels"] if cfg["button_labels"] in keys else "auto"
        cb = ttk.Combobox(box, state="readonly", width=44, values=[keylabels.FAMILY_LABELS[k] for k in keys])
        cb.set(keylabels.FAMILY_LABELS[current])
        cb.grid(row=0, column=0, sticky="w")
        status = ttk.Label(box, text="", style="Muted.TLabel")
        status.grid(row=0, column=1, sticky="w", padx=10)

        def show_detected():
            found = keylabels.detect_controller() if cfg["button_labels"] == "auto" else None
            if cfg["button_labels"] == "auto":
                status.configure(text="Now: %s; switches to whichever you use" % (
                    keylabels.FAMILY_LABELS[found] if found else "keyboard keys"))
            else:
                status.configure(text="")

        def changed(_e=None):
            cfg["button_labels"] = keys[cb.current()]
            self.app.save_config()
            show_detected()
        cb.bind("<<ComboboxSelected>>", changed)
        ttk.Label(box, text="Used by Keybind Labels (a built-in mod, under Game settings) and other mods that show "
                  "your keys or controller buttons on the nine rhythm "
                  "buttons. The labels follow the bindings above. On Automatic they change while you play: "
                  "press a bound key and they show keys, press a controller button and they show buttons.",
                  style="Muted.TLabel", wraplength=760, justify="left").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        show_detected()

    def check_duplicates(self) -> None:
        if not self.doc:
            return
        doc = sp.IniDocument.load(self.loader.ini_path)
        seen = {}
        for key, label in sp.KEYBOARD_ACTIONS:
            v = (doc.get("Input", key, "") or "").strip()
            if v and v not in ("None", "0", "Disabled"):
                seen.setdefault(v.lower(), []).append(label)
        card = (doc.get("Card", "Toggle", "") or "").lower()
        if card:
            seen.setdefault(card, []).append("Card")
        dups = ["%s: %s" % (sp.describe_key(k), ", ".join(v)) for k, v in seen.items() if len(v) > 1]
        if hasattr(self, "dup_lbl"):
            self.dup_lbl.configure(text=("⚠ The same key is used for: " + "; ".join(dups)) if dups else
                                   "Tip: Decide (menu confirm) is the button you press most in menus. "
                                   "Test opens the operator menu; the card key inserts your virtual card.")
