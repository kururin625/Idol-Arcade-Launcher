"""Asset explorer: browse .pac archives, preview textures, export and start mods."""
from __future__ import annotations

import base64
import os
import shutil
import tkinter as tk
from tkinter import ttk

from . import msgbox as messagebox
from typing import Dict, List, Optional, Tuple

from .. import pac, texture
from ..config import APP_NAME, LAUNCHER_DIR, open_path
from . import filedialogs as filedialog


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return str(n)


class ExplorerPage(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=24)
        self.app = app
        self.files: Dict[str, pac.PacFile] = {}
        # tree item id -> (kind, game-relative file path, inner key path)
        self.items: Dict[str, Tuple[str, str, Tuple[str, ...]]] = {}
        self._img = None
        head = ttk.Frame(self)
        head.pack(fill="x")
        ttk.Label(head, text="Asset explorer", style="H1.TLabel").pack(side="left")
        self.search_var = tk.StringVar()
        ttk.Button(head, text="Search", command=self.search).pack(side="right")
        ent = ttk.Entry(head, textvariable=self.search_var, width=26)
        ent.pack(side="right", padx=6)
        ent.bind("<Return>", lambda e: self.search())
        ttk.Label(head, text="Find in selected archive:", style="Muted.TLabel").pack(side="right")
        ttk.Label(self, style="Muted.TLabel", wraplength=900, justify="left", text=(
            "Expand .pac archives to see what is inside. Select a texture to preview it. "
            "'Add to mod' copies the selected file into one of your mods at the right place, ready to "
            "edit - export textures as PNG (easy) or DDS (best quality for BC7).")).pack(anchor="w", pady=(6, 10))

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=3, uniform="cols")
        body.columnconfigure(1, weight=2, uniform="cols")
        body.rowconfigure(0, weight=1)
        left = ttk.Frame(body)
        left.grid(row=0, column=0, sticky="nsew")
        self.tree = ttk.Treeview(left, columns=("size", "info"), selectmode="extended")
        self.tree.heading("#0", text="Name")
        self.tree.heading("size", text="Size")
        self.tree.heading("info", text="Type")
        self.tree.column("#0", width=300, minwidth=160)
        self.tree.column("size", width=80, minwidth=60, anchor="e", stretch=False)
        self.tree.column("info", width=120, minwidth=60, stretch=False)
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<<TreeviewOpen>>", self.on_open)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_select())

        right = ttk.Frame(body, padding=(12, 0, 0, 0))
        right.grid(row=0, column=1, sticky="nsew")
        self.info = ttk.Label(right, text="Select an item.", wraplength=360, justify="left")
        self.info.pack(anchor="w")
        self.canvas = tk.Label(right, background=app.theme.c["panel"], width=384, height=260)
        self.canvas.pack(fill="x", pady=8)
        btns = ttk.Frame(right)
        btns.pack(fill="x")
        self.b_png = ttk.Button(btns, text="Export PNG…", command=lambda: self.export("png"))
        self.b_dds = ttk.Button(btns, text="Export DDS…", command=lambda: self.export("dds"))
        self.b_raw = ttk.Button(btns, text="Export raw…", command=lambda: self.export("raw"))
        self.b_all = ttk.Button(btns, text="Extract all…", command=self.extract_all)
        for i, b in enumerate((self.b_png, self.b_dds, self.b_raw, self.b_all)):
            b.grid(row=i // 2, column=i % 2, sticky="ew", padx=2, pady=2)
        btns.columnconfigure(0, weight=1)
        btns.columnconfigure(1, weight=1)
        modrow = ttk.LabelFrame(right, text="Make a mod from this", padding=10)
        modrow.pack(fill="x", pady=(12, 0))
        self.mod_var = tk.StringVar()
        self.mod_box = ttk.Combobox(modrow, textvariable=self.mod_var, state="readonly")
        self.mod_box.pack(fill="x")
        self.fmt_var = tk.StringVar(value="png")
        fr = ttk.Frame(modrow)
        fr.pack(fill="x", pady=4)
        for v, t in (("png", "as PNG"), ("dds", "as DDS"), ("raw", "original file")):
            ttk.Radiobutton(fr, text=t, value=v, variable=self.fmt_var).pack(side="left", padx=(0, 8))
        r2 = ttk.Frame(modrow)
        r2.pack(fill="x")
        ttk.Button(r2, text="Add to mod", style="Accent.TButton", command=self.add_to_mod).pack(side="left")
        ttk.Button(r2, text="Replace with my file…", command=self.replace_from_file).pack(side="left", padx=6)
        self.populate_root()

    # -- tree ---------------------------------------------------------------
    def close_files(self) -> None:
        for f in self.files.values():
            try:
                f.close()
            except Exception:
                pass
        self.files.clear()

    def refresh(self) -> None:
        pass

    def on_show(self) -> None:
        names = [m.name for m, _on in self.app.launcher.library.ordered()]
        self.mod_box.configure(values=names + ["(new mod…)"])
        if self.mod_var.get() not in names:
            self.mod_var.set(names[-1] if names else "(new mod…)")
        if not self.tree.get_children():
            self.populate_root()

    def populate_root(self) -> None:
        self.close_files()
        self.tree.delete(*self.tree.get_children())
        self.items.clear()
        game = self.app.cfg.game_dir
        if not game or not os.path.isdir(game):
            return
        self._add_dir("", game, "")

    def _add_dir(self, parent: str, path: str, rel: str) -> None:
        try:
            names = sorted(os.listdir(path), key=lambda n: (not os.path.isdir(os.path.join(path, n)), n.lower()))
        except OSError:
            return
        skip = {os.path.realpath(self.app.cfg.data_dir), os.path.realpath(LAUNCHER_DIR)}
        for n in names:
            full = os.path.join(path, n)
            r = (rel + "/" + n) if rel else n
            if os.path.realpath(full) in skip:
                continue
            if os.path.isdir(full):
                iid = self.tree.insert(parent, "end", text="📁 " + n, values=("", "folder"))
                self.items[iid] = ("dir", r, ())
                self.tree.insert(iid, "end", text="…")
            elif n.lower().endswith(".pac"):
                iid = self.tree.insert(parent, "end", text="📦 " + n,
                                       values=(_human(os.path.getsize(full)), "archive"))
                self.items[iid] = ("pacfile", r, ())
                self.tree.insert(iid, "end", text="…")

    def _archive(self, rel: str, inner: Tuple[str, ...]) -> pac.Archive:
        if rel not in self.files:
            self.files[rel] = pac.PacFile(os.path.join(self.app.cfg.game_dir, *rel.split("/")))
        arc = self.files[rel].archive
        for key in inner:
            e = arc.get(key)
            if e is None:
                raise pac.PacError("missing entry %s" % key)
            arc = arc.child(e)
        return arc

    def on_open(self, _event=None) -> None:
        iid = self.tree.focus()
        if iid not in self.items:
            return
        kids = self.tree.get_children(iid)
        if not (len(kids) == 1 and self.tree.item(kids[0], "text") == "…"):
            return
        self.tree.delete(kids[0])
        kind, rel, inner = self.items[iid]
        if kind == "dir":
            self._add_dir(iid, os.path.join(self.app.cfg.game_dir, *rel.split("/")), rel)
            return
        try:
            arc = self._archive(rel, inner)
        except (pac.PacError, OSError) as exc:
            self.tree.insert(iid, "end", text="(cannot open: %s)" % exc)
            return
        self._fill_archive(iid, arc, rel, inner)

    def _fill_archive(self, iid: str, arc: pac.Archive, rel: str, inner: Tuple[str, ...]) -> None:
        for e in arc.entries:
            magic = arc.content_magic(e)
            if magic == pac.ARC_MAGIC:
                child = self.tree.insert(iid, "end", text="📦 " + e.key, values=(_human(e.size), "archive"))
                self.items[child] = ("entry-arc", rel, inner + (e.key,))
                self.tree.insert(child, "end", text="…")
            else:
                kind = "texture" if magic == texture.BTX_MAGIC else (e.type or "file")
                comp = " · %s" % e.compression_name if e.compression_name else ""
                child = self.tree.insert(iid, "end", text=("🖼 " if kind == "texture" else "📄 ") + e.key,
                                         values=(_human(e.size), kind + comp))
                self.items[child] = ("entry", rel, inner + (e.key,))

    # -- selection ------------------------------------------------------------
    def current(self) -> Optional[Tuple[str, str, Tuple[str, ...]]]:
        iid = self.tree.focus()
        return self.items.get(iid)

    def _entry_data(self, rel: str, inner: Tuple[str, ...]) -> bytes:
        arc = self._archive(rel, inner[:-1])
        return arc.content(arc.get(inner[-1]))

    def on_select(self) -> None:
        cur = self.current()
        self._img = None
        self.canvas.configure(image="", text="")
        if cur is None:
            self.info.configure(text="Select an item.")
            return
        kind, rel, inner = cur
        is_tex = False
        if kind in ("entry", "entry-arc"):
            path = rel + "/" + "/".join(inner)
            try:
                arc = self._archive(rel, inner[:-1])
                e = arc.get(inner[-1])
                lines = [path, "Type: %s   Stored: %s%s" % (e.type, _human(e.size),
                                                            ", %s" % e.compression_name if e.compression_name else "")]
                if kind == "entry" and arc.content_magic(e) == texture.BTX_MAGIC:
                    data = arc.content(e)
                    info = texture.BtxInfo(data)
                    lines.append("Texture: " + info.describe())
                    is_tex = info.known
                    self._preview(data)
            except Exception as exc:  # show, don't crash
                lines = [path, "Error: %s" % exc]
        else:
            lines = [rel, "Archive on disk" if kind == "pacfile" else "Folder"]
        self.info.configure(text="\n".join(lines))
        state = "normal" if is_tex else "disabled"
        self.b_png.configure(state=state)
        self.b_dds.configure(state=state)
        self.b_raw.configure(state="normal" if kind != "dir" else "disabled")
        self.b_all.configure(state="normal" if kind in ("pacfile", "entry-arc") else "disabled")

    def _preview(self, data: bytes) -> None:
        try:
            w, h, px = texture.preview_btx(data, 384)
            # fit into 384x260 by integer subsampling
            step = 1
            while w // step > 384 or h // step > 260:
                step += 1
            if step > 1:
                nw, nh = w // step, h // step
                out = bytearray(nw * nh * 4)
                for y in range(nh):
                    for x in range(nw):
                        o = ((y * step) * w + x * step) * 4
                        out[(y * nw + x) * 4:(y * nw + x) * 4 + 4] = px[o:o + 4]
                w, h, px = nw, nh, out
            # composite onto a checkerboard so transparency is visible
            for y in range(h):
                for x in range(w):
                    o = (y * w + x) * 4
                    a = px[o + 3]
                    bgc = 204 if ((x // 8) + (y // 8)) % 2 else 255
                    for k in range(3):
                        px[o + k] = (px[o + k] * a + bgc * (255 - a)) // 255
                    px[o + 3] = 255
            png = texture.write_png(w, h, px)
            self._img = tk.PhotoImage(data=base64.b64encode(png).decode("ascii"))
            self.canvas.configure(image=self._img)
        except Exception as exc:
            self.canvas.configure(text="(no preview: %s)" % exc, image="")

    # -- actions --------------------------------------------------------------
    def export(self, mode: str) -> None:
        cur = self.current()
        if not cur or cur[0] == "dir":
            return
        kind, rel, inner = cur
        name = pac.key_to_filename(inner[-1] if inner else os.path.basename(rel))
        ext = {"png": ".png", "dds": ".dds", "raw": ""}[mode]
        target = filedialog.asksaveasfilename(parent=self, initialfile=name + ext,
                                              title="Export %s" % (mode.upper() if ext else "file"))
        if not target:
            return

        def work():
            if kind == "pacfile":
                shutil.copy2(os.path.join(self.app.cfg.game_dir, *rel.split("/")), target)
                return target
            data = self._entry_data(rel, inner)
            if mode == "png":
                data = texture.btx_to_png(data)
            elif mode == "dds":
                data = texture.btx_to_dds(data)
            with open(target, "wb") as fh:
                fh.write(data)
            return target
        self.app.run_task("Exporting", work, lambda p: self.app.log("Exported %s" % p))

    def extract_all(self) -> None:
        cur = self.current()
        if not cur or cur[0] not in ("pacfile", "entry-arc"):
            return
        kind, rel, inner = cur
        dest = filedialog.askdirectory(parent=self, title="Extract into which folder?")
        if not dest:
            return
        as_png = messagebox.askyesno(APP_NAME, "Also save textures as PNG next to the extracted files?\n"
                                     "(Slower for big archives.)", parent=self)
        out_dir = os.path.join(dest, pac.key_to_filename(inner[-1] if inner else os.path.basename(rel)))

        def conv(path, data):
            yield path, data
            if as_png and data[:4] == texture.BTX_MAGIC:
                try:
                    yield path + ".png", texture.btx_to_png(data)
                except texture.TextureError:
                    pass

        def work():
            arc = self._archive(rel, inner)
            return pac.extract(arc, out_dir, convert=conv)
        self.app.run_task("Extracting", work, lambda n: (self.app.log("Extracted %d files to %s" % (n, out_dir)),
                                                          open_path(out_dir)))

    def _target_mod(self):
        lib = self.app.launcher.library
        name = self.mod_var.get()
        if name == "(new mod…)" or not lib.mods:
            from .widgets import ask_string
            new = ask_string(self, "New mod", "Name of the new mod:")
            if not new:
                return None
            mod = lib.create(new.strip())
            self.app.save_config()
            self.on_show()
            self.mod_var.set(mod.name)
            return mod
        for mod, _on in lib.ordered():
            if mod.name == name:
                return mod
        return None

    def _mod_path(self, mod, rel: str, inner: Tuple[str, ...], suffix: str = "") -> str:
        parts = rel.split("/") + [pac.key_to_filename(k) for k in inner]
        parts[-1] += suffix
        return os.path.join(mod.folder, *parts)

    def add_to_mod(self) -> None:
        cur = self.current()
        if not cur or cur[0] == "dir":
            return
        kind, rel, inner = cur
        mod = self._target_mod()
        if mod is None:
            return
        fmt = self.fmt_var.get()

        def work():
            if kind == "pacfile":
                dst = self._mod_path(mod, rel, ())
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(os.path.join(self.app.cfg.game_dir, *rel.split("/")), dst)
                return dst
            data = self._entry_data(rel, inner)
            suffix = ""
            if data[:4] == texture.BTX_MAGIC and fmt in ("png", "dds"):
                data = texture.btx_to_png(data) if fmt == "png" else texture.btx_to_dds(data)
                suffix = "." + fmt
            dst = self._mod_path(mod, rel, inner, suffix)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as fh:
                fh.write(data)
            return dst

        def done(dst):
            self.app.log("Added %s" % dst)
            if messagebox.askyesno(APP_NAME, "Saved to your mod '%s':\n\n%s\n\nEdit that file, then press Play. "
                                   "Open the folder now?" % (mod.name, dst), parent=self):
                open_path(os.path.dirname(dst))
        self.app.run_task("Adding to mod", work, done)

    def replace_from_file(self) -> None:
        cur = self.current()
        if not cur or cur[0] == "dir":
            return
        kind, rel, inner = cur
        src = filedialog.askopenfilename(parent=self, title="Choose the replacement file")
        if not src:
            return
        mod = self._target_mod()
        if mod is None:
            return
        ext = os.path.splitext(src)[1].lower()
        suffix = ext if ext in (".png", ".dds") and kind == "entry" else ""
        dst = self._mod_path(mod, rel, inner, suffix)
        if kind == "entry" and suffix:
            try:  # validate early so mistakes show up now, not at Play time
                orig = self._entry_data(rel, inner)
                with open(src, "rb") as fh:
                    blob = fh.read()
                if texture.is_btx(orig):
                    (texture.dds_to_btx if ext == ".dds" else texture.png_to_btx)(orig, blob)
            except Exception as exc:
                messagebox.showerror(APP_NAME, "That file cannot replace this texture:\n%s" % exc, parent=self)
                return
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        self.app.log("Added %s" % dst)
        messagebox.showinfo(APP_NAME, "Added to '%s'. It will be used the next time you press Play." % mod.name,
                            parent=self)

    def search(self) -> None:
        term = self.search_var.get().strip().lower()
        cur = self.current()
        if not term:
            return
        if not cur or cur[0] not in ("pacfile", "entry-arc"):
            messagebox.showinfo(APP_NAME, "Select an archive (📦) first; the search looks inside it.", parent=self)
            return
        kind, rel, inner = cur
        iid = self.tree.focus()

        def work():
            hits: List[Tuple[str, ...]] = []

            def walk(arc, path):
                for e in arc.entries:
                    if term in e.key.lower():
                        hits.append(path + (e.key,))
                    if arc.content_magic(e) == pac.ARC_MAGIC and len(hits) < 500:
                        walk(arc.child(e), path + (e.key,))
            walk(pac.Archive(self._archive(rel, inner).buf), inner)
            return hits

        def done(hits):
            if not hits:
                messagebox.showinfo(APP_NAME, "Nothing named like '%s' in this archive." % term, parent=self)
                return
            # expand the tree along the first hits
            for path in hits[:50]:
                node = iid
                for depth in range(len(inner), len(path)):
                    self.tree.item(node, open=True)
                    self.tree.focus(node)
                    self.on_open()
                    want = path[depth]
                    nxt = None
                    for child in self.tree.get_children(node):
                        info = self.items.get(child)
                        if info and info[2] and info[2][-1] == want:
                            nxt = child
                            break
                    if nxt is None:
                        break
                    node = nxt
                self.tree.see(node)
            first = hits[0]
            self.app.status_var.set("%d match%s for '%s'" % (len(hits), "" if len(hits) == 1 else "es", term))
            for child_iid, info in self.items.items():
                if info[1] == rel and info[2] == first:
                    self.tree.selection_set(child_iid)
                    self.tree.focus(child_iid)
                    self.tree.see(child_iid)
                    self.on_select()
                    break
        self.app.run_task("Searching", work, done)
