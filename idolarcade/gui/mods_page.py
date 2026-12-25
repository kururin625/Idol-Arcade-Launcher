"""The Mods page."""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk

from . import msgbox as messagebox

from .. import builtinmods
from .. import mods as modlib
from .. import sifacpatch
from ..config import APP_NAME, open_path
from .widgets import ask_string
from . import filedialogs as filedialog

HELP = (
    "A mod is a folder laid out like the game folder. Files replace the game's files.\n"
    "To change something inside a .pac archive, make a folder with the archive's name and put the "
    "replacement inside it, e.g.  ui/ui_title.pac/texture.pac/event_title_img_1.png\n"
    "Textures can be .png or .dds - they are converted automatically. Use the Asset explorer "
    "to find files and to start a mod from them. Mods lower in the list win conflicts, and every "
    "mod in the list wins over the built-in mods (Game settings → Built-in mods). Your game folder "
    "is never modified."
)


class ModsPage(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=24)
        self.app = app
        self.lib = app.launcher.library
        head = ttk.Frame(self)
        head.pack(fill="x")
        ttk.Label(head, text="Mods", style="H1.TLabel").pack(side="left")
        bar = ttk.Frame(head)
        bar.pack(side="right")
        ttk.Button(bar, text="＋ Add mod (.zip)…", style="Accent.TButton", command=self.add_zip).pack(side="left")
        ttk.Button(bar, text="Add folder…", command=self.add_folder).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Watch folder…", command=self.choose_watch).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Create new mod…", command=self.create).pack(side="left", padx=(6, 0))
        ttk.Label(self, text=HELP, style="Muted.TLabel", wraplength=900, justify="left").pack(anchor="w",
                                                                                            pady=(6, 10))
        watch = ttk.Frame(self)
        watch.pack(fill="x", pady=(0, 6))
        self.watch_label = ttk.Label(watch, text="", style="Muted.TLabel")
        self.watch_label.pack(side="left")
        self.watch_stop = ttk.Button(watch, text="Stop watching", command=self.stop_watch)
        self._syncing = False
        tools = ttk.Frame(self)
        tools.pack(fill="x", pady=(0, 6))
        ttk.Button(tools, text="Turn on/off", command=self.toggle).pack(side="left")
        ttk.Button(tools, text="▲ Up", command=lambda: self.move(-1)).pack(side="left", padx=(6, 0))
        ttk.Button(tools, text="▼ Down", command=lambda: self.move(1)).pack(side="left", padx=(2, 0))
        ttk.Button(tools, text="Open folder", command=self.open_folder).pack(side="left", padx=(6, 0))
        ttk.Button(tools, text="Edit info…", command=self.edit_info).pack(side="left", padx=(6, 0))
        ttk.Button(tools, text="Remove", command=self.remove).pack(side="left", padx=(6, 0))
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=3, uniform="cols")
        body.columnconfigure(1, weight=2, uniform="cols")
        body.rowconfigure(0, weight=1)

        left = ttk.Frame(body)
        left.grid(row=0, column=0, sticky="nsew")
        cols = ("on", "name", "version", "author", "files")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="browse")
        for col, text, width, anchor in (("on", "Active", 60, "center"), ("name", "Name", 200, "w"),
                                         ("version", "Version", 70, "w"), ("author", "Author", 110, "w"),
                                         ("files", "Files", 50, "e")):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, minwidth=40, anchor=anchor, stretch=(col == "name"))
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.show_details())
        self.tree.bind("<Double-1>", lambda e: self.toggle())
        self.tree.bind("<space>", lambda e: self.toggle())
        self.tree.bind("<Delete>", lambda e: self.remove())

        btns = ttk.Frame(body, padding=(10, 0, 0, 0))
        btns.grid(row=0, column=1, sticky="nsew")
        self.side = btns
        self.details = tk.Text(btns, wrap="word", height=10, state="disabled")
        app.theme.text_widget(self.details)
        self.details.pack(fill="both", expand=True)
        self.editor = None      # the "Edit info" form, shown in place of the details (no pop-up)
        foot = ttk.Frame(self)
        foot.pack(fill="x", pady=(8, 0))
        self.summary = ttk.Label(foot, text="", style="Muted.TLabel")
        self.summary.pack(side="left")
        ttk.Button(foot, text="Check for conflicts", command=self.check).pack(side="right")
        ttk.Button(foot, text="Open mods folder", command=lambda: open_path(self.lib.folder)).pack(
            side="right", padx=(0, 6))
        self.refresh()
        self._show_watch()
        self.after(1500, self._poll_watch)

    # ------------------------------------------------------------------
    # Watched folder
    # ------------------------------------------------------------------
    def _watch_folder(self) -> str:
        return self.app.cfg["mods_watch_folder"] or ""

    def _seen(self) -> dict:
        seen = self.app.cfg["mods_watch_seen"]
        if not isinstance(seen, dict):
            seen = {}
        self.app.cfg["mods_watch_seen"] = seen
        return seen

    def _show_watch(self) -> None:
        folder = self._watch_folder()
        if folder:
            self.watch_label.configure(text="Watching %s: new mods put there are added automatically." % folder)
            self.watch_stop.pack(side="left", padx=(8, 0))
        else:
            self.watch_label.configure(text="Tip: use “Watch folder…” to add every mod you put in a folder "
                                            "automatically.")
            self.watch_stop.pack_forget()

    def choose_watch(self) -> None:
        p = filedialog.askdirectory(parent=self, title="Choose a folder to watch for mods",
                                    initialdir=self._watch_folder() or None)
        if not p:
            return
        p = os.path.abspath(p)
        if os.path.abspath(self.lib.folder) in (p, os.path.dirname(os.path.abspath(self.lib.folder))) \
                or p.startswith(os.path.abspath(self.lib.folder) + os.sep):
            messagebox.showerror(APP_NAME, "That is the launcher's own mods folder. Choose the folder "
                                 "where you keep your mod zips instead.", parent=self)
            return
        if p != self._watch_folder():
            self.app.cfg["mods_watch_seen"] = {}
        self.app.cfg["mods_watch_folder"] = p
        self.app.save_config()
        self._show_watch()
        self._sync_watch()

    def stop_watch(self) -> None:
        self.app.cfg["mods_watch_folder"] = ""
        self.app.cfg["mods_watch_seen"] = {}
        self.app.save_config()
        self._show_watch()

    def _poll_watch(self) -> None:
        try:
            folder = self._watch_folder()
            if folder and not self._syncing and self.lib.watch_changes(folder, self._seen()):
                self._sync_watch()
        finally:
            self.after(3000, self._poll_watch)

    def _sync_watch(self) -> None:
        folder = self._watch_folder()
        if not folder or self._syncing:
            return
        self._syncing = True
        seen = dict(self._seen())

        def work():
            return self.lib.sync_watch(folder, seen, self.app.cfg.game_dir), seen

        def done(result):
            self._syncing = False
            added, new_seen = result
            if folder == self._watch_folder():
                self.app.cfg["mods_watch_seen"] = new_seen
            for mod in added:
                self.app.log("Added mod '%s' from the watched folder" % mod.name)
            for name in self.lib.skipped_builtin:
                self.app.log("Left out '%s' from the watched folder: it is a built-in mod now "
                             "(Game settings → Built-in mods)" % name)
            self._changed()

        def failed(exc):
            self._syncing = False
            self.app.log("Watched folder: %s" % exc)
            self.refresh()

        self.app.run_task("Adding mods from the watched folder", work, done, failed)

    # ------------------------------------------------------------------
    def selected(self):
        sel = self.tree.selection()
        return self.lib.mods.get(sel[0]) if sel else None

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        sel = self.tree.selection()
        self.lib.refresh()
        self.tree.delete(*self.tree.get_children())
        for mod, on in self.lib.ordered():
            try:
                nfiles = len(mod.files())
            except OSError:
                nfiles = 0
            self.tree.insert("", "end", iid=mod.id, values=("✔" if on else "—", self.lib.label(mod), mod.version,
                                                             mod.author, nfiles))
        if sel and self.tree.exists(sel[0]):
            self.tree.selection_set(sel[0])
        n = len(self.lib.ordered())
        dup = len(self.lib.hidden)
        n_builtin = len(builtinmods.enabled(self.app.cfg))
        self.summary.configure(text="%d built-in mod%s on; %d mod%s in the list, %d active%s. Changes apply "
                               "the next time you press Play."
                               % (n_builtin, "" if n_builtin == 1 else "s", n, "" if n == 1 else "s",
                                  len(self.lib.enabled()),
                                  ", %d duplicate%s hidden" % (dup, "" if dup == 1 else "s") if dup else ""))
        self.show_details()

    def show_details(self) -> None:
        self.close_editor()
        mod = self.selected()
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        if mod is None:
            self.details.insert("end", "Select a mod to see its details.")
        else:
            lines = [self.lib.label(mod)]
            if mod.version or mod.author:
                lines.append("Version %s  ·  by %s" % (mod.version or "?", mod.author or "unknown"))
            if mod.description:
                lines += ["", mod.description]
            files = mod.files()
            lines += ["", "Files (%d):" % len(files)]
            lines += ["  " + f for f in files[:200]]
            if len(files) > 200:
                lines.append("  … and %d more" % (len(files) - 200))
            self.details.insert("end", "\n".join(lines))
        self.details.configure(state="disabled")

    def _changed(self) -> None:
        self.app.save_config()
        self.refresh()

    def toggle(self) -> None:
        mod = self.selected()
        if mod:
            on = dict((m.id, e) for m, e in self.lib.ordered()).get(mod.id, True)
            self.lib.set_enabled(mod.id, not on)
            self._changed()

    def move(self, delta: int) -> None:
        mod = self.selected()
        if mod:
            self.lib.move(mod.id, delta)
            self._changed()
            self.tree.selection_set(mod.id)
            self.tree.see(mod.id)

    def open_folder(self) -> None:
        mod = self.selected()
        if mod:
            open_path(mod.folder)

    def remove(self) -> None:
        mod = self.selected()
        if mod and messagebox.askyesno(APP_NAME, "Delete the mod '%s' and its files from the launcher?\n"
                                       "(Your game folder is not affected.)" % mod.name, parent=self):
            self.lib.remove(mod.id)
            self._changed()

    def edit_info(self) -> None:
        """Edit the selected mod's name, version, author and description in the side panel."""
        mod = self.selected()
        if not mod:
            return
        self.close_editor()
        self.details.pack_forget()
        frm = ttk.Frame(self.side)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)
        self.editor = frm
        ttk.Label(frm, text="Edit mod info", style="H2.TLabel").grid(row=0, column=0, columnspan=2, sticky="w",
                                                                     pady=(0, 8))
        vars_ = {}
        for i, (key, label) in enumerate((("name", "Name"), ("version", "Version"), ("author", "Author")), 1):
            ttk.Label(frm, text=label).grid(row=i, column=0, sticky="w", pady=3, padx=(0, 8))
            v = tk.StringVar(value=mod.meta.get(key, mod.name if key == "name" else ""))
            ttk.Entry(frm, textvariable=v).grid(row=i, column=1, sticky="ew", pady=3)
            vars_[key] = v
        ttk.Label(frm, text="Description").grid(row=4, column=0, sticky="nw", pady=3, padx=(0, 8))
        desc = tk.Text(frm, height=6, wrap="word")
        self.app.theme.text_widget(desc)
        desc.insert("1.0", mod.description)
        desc.grid(row=4, column=1, sticky="nsew", pady=3)
        frm.rowconfigure(4, weight=1)

        def save():
            for k, v in vars_.items():
                mod.meta[k] = v.get().strip()
            mod.meta["description"] = desc.get("1.0", "end").strip()
            mod.save_meta()
            self.close_editor()
            self.refresh()
        row = ttk.Frame(frm)
        row.grid(row=5, column=1, sticky="e", pady=(10, 0))
        ttk.Button(row, text="Cancel", command=self.close_editor).pack(side="left", padx=(0, 6))
        ttk.Button(row, text="Save", style="Accent.TButton", command=save).pack(side="left")

    def close_editor(self) -> None:
        if self.editor is not None:
            self.editor.destroy()
            self.editor = None
            self.details.pack(fill="both", expand=True)

    # ------------------------------------------------------------------
    def _import(self, path: str) -> None:
        if os.path.isfile(path) and sifacpatch.zip_is_sifacpatch(path):
            if messagebox.askyesno(APP_NAME, "This zip is SifacPatch (the game loader), not a regular mod.\n\n"
                                   "Install it as the loader instead?", parent=self):
                self.app.run_task("Installing SifacPatch", lambda: self.app.launcher.install_loader(path),
                                  lambda _r: self.app.refresh_all())
            return

        def done(mods):
            for mod in mods:
                self.app.log("Imported mod '%s' (%d files)" % (mod.name, len(mod.files())))
            skipped = list(self.lib.skipped_builtin)
            self._changed()
            if skipped:
                messagebox.showinfo(APP_NAME, "These mods come with the launcher now, so they were not "
                                    "added to the list:\n\n%s\n\nTurn them on with their check boxes under "
                                    "Built-in mods on the Game settings page." % "\n".join(skipped), parent=self)
            if not mods:
                return
            self.tree.selection_set([m.id for m in mods])
            empty = [m.name for m in mods if not m.files()
                     and not os.path.isfile(os.path.join(m.folder, "arcade_settings.json"))]
            if empty:
                messagebox.showwarning(APP_NAME, "Imported, but these mods contain no game files:\n\n"
                                       + "\n".join(empty), parent=self)

        self.app.run_task("Importing mod", lambda: self.lib.import_all(path, self.app.cfg.game_dir), done)

    def add_zip(self) -> None:
        paths = filedialog.askopenfilenames(parent=self, title="Choose mod zip file(s)",
                                            filetypes=[("Zip files", "*.zip"), ("All files", "*")])
        for p in paths:
            self._import(p)

    def add_folder(self) -> None:
        p = filedialog.askdirectory(parent=self, title="Choose a mod folder")
        if p:
            self._import(p)

    def create(self) -> None:
        name = ask_string(self, "New mod", "Name of the new mod:")
        if not name:
            return
        mod = self.lib.create(name.strip())
        self._changed()
        self.tree.selection_set(mod.id)
        if messagebox.askyesno(APP_NAME, "Created '%s'.\n\nOpen its folder now? Put files in it laid out like "
                               "the game folder, or use the Asset explorer's 'Add to mod' button."
                               % mod.name, parent=self):
            open_path(mod.folder)

    def check(self) -> None:
        def work():
            return modlib.resolve(self.app.cfg.game_dir, self.app.launcher.active_mods())

        def done(plan):
            lines = []
            conflicts = plan.conflicts()
            if conflicts:
                lines.append("These files are changed by more than one mod (the lower mod in the list wins):\n")
                for target, who in sorted(conflicts.items()):
                    lines.append("• %s\n    %s" % (target, " → ".join(who)))
            if plan.warnings:
                lines.append("\nProblems:")
                lines += ["• " + w for w in plan.warnings]
            if not lines:
                lines = ["No conflicts. %d file(s) will be changed." % len(plan.touched)]
            self.details.configure(state="normal")
            self.details.delete("1.0", "end")
            self.details.insert("end", "\n".join(lines))
            self.details.configure(state="disabled")
        self.app.run_task("Checking mods", work, done)
