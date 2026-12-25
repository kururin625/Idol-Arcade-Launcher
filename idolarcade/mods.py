"""Mod library: importing, ordering and resolving mods against the game.

A mod is a folder laid out like the game folder::

    MyMod/
      mod.json                      (optional: name, version, author, description)
      ui/ui_title.pac               replaces the whole archive
      ui/ui_title.pac/texture.pac/event_title_img_1.png
                                    replaces one texture *inside* the archive
                                    (folders named after archives reach inside them;
                                    .png / .dds are converted to the game's format)
      dxgi.dll                      new files are simply added

Mods later in the load order win when they touch the same file.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import zipfile
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import pac, patchers, texture
from .fsutil import remove_tree

META_FILE = "mod.json"
_DOC_RE = re.compile(r"^(readme|license|licence|changelog|credits|notice)([._ -].*)?$", re.I)
_DOC_EXT = (".md", ".txt", ".url", ".html", ".htm", ".pdf", ".sh", ".command", ".bat", ".cmd", ".ps1")
_PREVIEW_RE = re.compile(r"^(preview|thumbnail|screenshot|cover)\.(png|jpe?g|gif|webp)$", re.I)
IMAGE_EXTS = (".png", ".dds")
_GAME_HINTS = {"chr", "common", "live", "movie", "printer", "screenshot", "shader", "sound",
               "stage", "ui", "ll3.exe"}


class ModError(Exception):
    pass


def _slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-._")
    return s[:60] or "mod"


class Mod:
    def __init__(self, folder: str):
        self.folder = folder
        self.id = os.path.basename(folder)
        self.meta: Dict[str, str] = {}
        self.raw_meta: Dict[str, Any] = {}
        path = os.path.join(folder, META_FILE)
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    self.raw_meta = data
                    self.meta = {k: str(v) for k, v in data.items()}
            except (OSError, ValueError):
                self.meta = {}

    @property
    def name(self) -> str:
        return self.meta.get("name") or self.id

    @property
    def version(self) -> str:
        return self.meta.get("version", "")

    @property
    def author(self) -> str:
        return self.meta.get("author", "")

    @property
    def description(self) -> str:
        return self.meta.get("description", "")

    def save_meta(self) -> None:
        with open(os.path.join(self.folder, META_FILE), "w", encoding="utf-8") as fh:
            json.dump(self.meta, fh, indent=2, ensure_ascii=False)

    def preview_image(self) -> Optional[str]:
        try:
            for n in os.listdir(self.folder):
                if _PREVIEW_RE.match(n):
                    return os.path.join(self.folder, n)
        except OSError:
            pass
        return None

    @property
    def key_labels(self) -> Optional[Dict[str, Any]]:
        """The mod's ``key_labels`` block (see :mod:`keylabels`), if it has a valid one."""
        spec = self.raw_meta.get("key_labels")
        if isinstance(spec, dict) and isinstance(spec.get("atlas"), str):
            return spec
        return None

    def files(self) -> List[str]:
        """Relative paths ('/'-separated) of every file the mod deploys."""
        out = []
        spec = self.key_labels
        icons = str(spec.get("icons", "icons")).strip("/") if spec else None
        for root, dirs, names in os.walk(self.folder):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
            rel_root = os.path.relpath(root, self.folder)
            if icons and (rel_root.replace(os.sep, "/") + "/").startswith(icons + "/"):
                continue  # label icons are drawn into a texture, not copied
            for n in sorted(names):
                rel = n if rel_root == "." else os.path.join(rel_root, n).replace(os.sep, "/")
                if rel_root == "." and is_doc_file(n):
                    continue
                if n.startswith(".") or n in ("Thumbs.db", "desktop.ini"):
                    continue
                out.append(rel)
        return out


def is_doc_file(name: str) -> bool:
    low = name.lower()
    return (name in (META_FILE, "arcade_settings.json") or bool(_DOC_RE.match(name)) or low.endswith(_DOC_EXT)
            or bool(_PREVIEW_RE.match(name)))


class ModLibrary:
    def __init__(self, folder: str, order: List[Dict[str, object]], superseded=None):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        self.order = order  # shared with Config["mods"]
        # mod -> key of the built-in mod it is a copy of (those are never listed or used)
        self.superseded = superseded or (lambda mod: None)
        self.skipped_builtin: List[str] = []   # names left out by the last import
        self.refresh()

    def refresh(self) -> None:
        present = sorted(d for d in os.listdir(self.folder)
                         if os.path.isdir(os.path.join(self.folder, d)) and not d.startswith("."))
        known = [m for m in self.order if m.get("id") in present]
        ids = {m["id"] for m in known}
        for d in present:
            if d not in ids:
                known.append({"id": d, "enabled": True})
        self.order[:] = known
        self.mods = {d: Mod(os.path.join(self.folder, d)) for d in present}
        self.builtin_copies = {d: k for d, k in ((d, self.superseded(m)) for d, m in self.mods.items()) if k}
        listed = [self.mods[m["id"]] for m in self.order if m["id"] not in self.builtin_copies]
        self.hidden = find_duplicates(listed)
        self.labels = display_names([m for m in listed if m.id not in self.hidden])

    def label(self, mod: Mod) -> str:
        """The name shown in the mod list (numbered when two different mods share a name)."""
        return self.labels.get(mod.id, mod.name)

    def ordered(self) -> List[Tuple[Mod, bool]]:
        """Mods in load order with their on/off state; duplicates and built-in copies are left out."""
        return [(self.mods[m["id"]], bool(m.get("enabled", True)))
                for m in self.order if m["id"] in self.mods and m["id"] not in self.hidden
                and m["id"] not in self.builtin_copies]

    def enabled(self) -> List[Mod]:
        return [m for m, on in self.ordered() if on]

    def set_enabled(self, mod_id: str, enabled: bool) -> None:
        for m in self.order:
            if m["id"] == mod_id:
                m["enabled"] = enabled

    def move(self, mod_id: str, delta: int) -> None:
        idx = next((i for i, m in enumerate(self.order) if m["id"] == mod_id), None)
        if idx is None:
            return
        new = max(0, min(len(self.order) - 1, idx + delta))
        item = self.order.pop(idx)
        self.order.insert(new, item)

    def remove(self, mod_id: str) -> None:
        path = os.path.join(self.folder, mod_id)
        if mod_id and os.path.lexists(path):
            remove_tree(path, self.folder)
        self.order[:] = [m for m in self.order if m["id"] != mod_id]
        self.refresh()

    def _unique_id(self, base: str) -> str:
        base = _slug(base)
        cand, n = base, 2
        while os.path.exists(os.path.join(self.folder, cand)):
            cand, n = "%s-%d" % (base, n), n + 1
        return cand

    def create(self, name: str, author: str = "", description: str = "") -> Mod:
        mod_id = self._unique_id(name)
        folder = os.path.join(self.folder, mod_id)
        os.makedirs(folder)
        mod = Mod(folder)
        mod.meta = {"name": name, "version": "1.0", "author": author, "description": description}
        mod.save_meta()
        self.order.append({"id": mod_id, "enabled": True})
        self.refresh()
        return self.mods[mod_id]

    def import_all(self, source: str, game_dir: str = "") -> List[Mod]:
        """Import a .zip file or folder that may bundle several mods.

        A bundle is recognised by a ``mod.json`` in each of two or more
        separate folders; every such folder becomes its own mod. Anything else
        is imported as one mod, as :meth:`import_path` does.
        """
        roots = bundle_roots(_list_members(source))
        if not roots:
            imported = [self.import_path(source, game_dir)]
        else:
            imported = [self._import_one(source, root.rstrip("/").rsplit("/", 1)[-1], game_dir, root)
                        for root in roots]
        return self._drop_builtin(imported)

    def _drop_builtin(self, imported: List[Mod]) -> List[Mod]:
        """Delete imported copies of built-in mods (they are check boxes now); keep the rest.
        Their names are left in :attr:`skipped_builtin`."""
        self.skipped_builtin = []
        keep = []
        for m in imported:
            if self.superseded(m):
                self.skipped_builtin.append(m.name)
                self.remove(m.id)
            else:
                keep.append(m)
        return keep

    def import_path(self, source: str, game_dir: str = "") -> Mod:
        """Import a mod from a .zip file or a folder."""
        name = os.path.splitext(os.path.basename(source.rstrip("/\\")))[0]
        return self._import_one(source, name, game_dir)

    def _import_one(self, source: str, name: str, game_dir: str = "",
                    prefix: Optional[str] = None) -> Mod:
        """Import one mod; ``prefix`` is its folder inside the source (found automatically if None)."""
        mod_id = self._unique_id(name)
        dest = os.path.join(self.folder, mod_id)
        staging = dest + ".importing"
        if os.path.lexists(staging):
            remove_tree(staging, self.folder)
        os.makedirs(staging)
        try:
            if os.path.isdir(source):
                members = []
                for root, _d, names in os.walk(source):
                    for n in names:
                        members.append(os.path.relpath(os.path.join(root, n), source).replace(os.sep, "/"))
                if prefix is None:
                    prefix = detect_root(members, game_dir)
                for rel in members:
                    if not rel.startswith(prefix):
                        continue
                    out = _safe_join(staging, rel[len(prefix):])
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                    shutil.copy2(os.path.join(source, rel), out)
            elif zipfile.is_zipfile(source):
                with zipfile.ZipFile(source) as zf:
                    infos = [i for i in zf.infolist() if not i.filename.endswith(("/", "\\"))]
                    members = [i.filename.replace("\\", "/") for i in infos]
                    if prefix is None:
                        prefix = detect_root(members, game_dir)
                    for info, rel in zip(infos, members):
                        if not rel.startswith(prefix) or "__MACOSX/" in rel:
                            continue
                        out = _safe_join(staging, rel[len(prefix):])
                        os.makedirs(os.path.dirname(out), exist_ok=True)
                        with zf.open(info) as src, open(out, "wb") as dst:
                            shutil.copyfileobj(src, dst)
            else:
                raise ModError("Only .zip files and folders can be imported.")
            meta_path = os.path.join(staging, META_FILE)
            if not os.path.exists(meta_path):
                with open(meta_path, "w", encoding="utf-8") as fh:
                    json.dump({"name": name, "version": "", "author": "",
                               "description": "Imported from %s on %s" % (
                                   os.path.basename(source), time.strftime("%Y-%m-%d"))},
                              fh, indent=2, ensure_ascii=False)
            os.replace(staging, dest)
        finally:
            if os.path.lexists(staging):
                remove_tree(staging, self.folder)
        self.order.append({"id": mod_id, "enabled": True})
        self.refresh()
        return self.mods[mod_id]


    # ------------------------------------------------------------------
    # Watched folder
    # ------------------------------------------------------------------
    def watch_changes(self, folder: str, seen: Dict[str, Dict[str, object]]) -> Dict[str, str]:
        """Mods in *folder* that are new or changed since *seen*: {path: signature}.

        Only cheap file-system checks; nothing is opened. Files still being
        written (changed in the last two seconds) are left for a later call.
        """
        out = {}
        now = time.time()
        for path, (sig, mtime) in scan_watch_folder(folder).items():
            entry = seen.get(path)
            if entry and entry.get("sig") == sig:
                continue
            if now - mtime < 2:
                continue
            out[path] = sig
        return out

    def sync_watch(self, folder: str, seen: Dict[str, Dict[str, object]],
                   game_dir: str = "") -> List[Mod]:
        """Import every new or changed mod in *folder*; returns the mods added.

        *seen* (stored in the config) maps each zip or folder already handled
        to its signature and the ids of the mods made from it. When a source
        changes, its new mods take the place (and on/off state) of the old
        ones, and the old copies are deleted. A mod the user removed comes
        back only if its source changes.
        """
        added: List[Mod] = []
        for path, sig in self.watch_changes(folder, seen).items():
            old_ids = [i for i in (seen.get(path) or {}).get("ids", []) if i in self.mods]
            seen[path] = {"sig": sig, "ids": []}
            if not looks_like_mod(path):
                continue
            new = self._drop_copies(self.import_all(path, game_dir), old_ids)
            seen[path]["ids"] = [m.id for m in new]
            self._take_place(new, old_ids)
            added += new
        present = scan_watch_folder(folder)
        for path in list(seen):
            if path not in present:
                del seen[path]
        self.refresh()
        return [self.mods[m.id] for m in added if m.id in self.mods]

    def _drop_copies(self, new: List[Mod], old_ids: List[str]) -> List[Mod]:
        """Delete newly imported mods that hash the same as a mod already installed
        at the same or a newer version, so the watched folder doesn't pile up copies."""
        new_ids = {m.id for m in new}
        keep = []
        for m in new:
            key = content_key(m)
            twin = key and any(o.id not in new_ids and o.id not in old_ids and content_key(o) == key
                               and _version_key(o.version) >= _version_key(m.version)
                               for o in self.mods.values())
            if twin:
                self.remove(m.id)
            else:
                keep.append(m)
        return keep

    def _take_place(self, new: List[Mod], old_ids: List[str]) -> None:
        """Put each new mod where the old mod of the same name was, then delete the old ones."""
        by_name = {self.mods[i].name.casefold(): i for i in old_ids if i in self.mods}
        for mod in new:
            old = by_name.get(mod.name.casefold())
            if old is None:
                continue
            idx = next(i for i, m in enumerate(self.order) if m["id"] == old)
            enabled = self.order[idx].get("enabled", True)
            self.order[:] = [m for m in self.order if m["id"] != mod.id]
            idx = next(i for i, m in enumerate(self.order) if m["id"] == old)
            self.order.insert(idx, {"id": mod.id, "enabled": enabled})
        for old in old_ids:
            self.remove(old)


def scan_watch_folder(folder: str) -> Dict[str, Tuple[str, float]]:
    """Zips and folders directly inside *folder*: {path: (signature, newest mtime)}."""
    out: Dict[str, Tuple[str, float]] = {}
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for n in names:
        if n.startswith(".") or n.endswith(".importing"):
            continue
        path = os.path.join(folder, n)
        try:
            if os.path.isfile(path):
                if not n.lower().endswith(".zip"):
                    continue
                st = os.stat(path)
                out[path] = ("%d:%d" % (st.st_size, st.st_mtime_ns), st.st_mtime)
            elif os.path.isdir(path):
                count, size, newest = 0, 0, 0.0
                for root, dirs, files in os.walk(path):
                    dirs[:] = [d for d in dirs if not d.startswith(".")]
                    for f in files:
                        st = os.stat(os.path.join(root, f))
                        count, size = count + 1, size + st.st_size
                        newest = max(newest, st.st_mtime)
                out[path] = ("%d:%d:%d" % (count, size, int(newest * 1000)), newest)
        except OSError:
            continue
    return out


def looks_like_mod(path: str) -> bool:
    """True for a zip or folder that holds a mod: it has a mod.json or game-style folders."""
    members = _list_members(path)
    if not members:
        return False
    if any(m == META_FILE or m.endswith("/" + META_FILE) for m in members):
        return True
    root = detect_root(members)
    tops = {m[len(root):].split("/", 1)[0].lower() for m in members if m.startswith(root)}
    return bool(tops & _GAME_HINTS)


# --------------------------------------------------------------------------
# Duplicates
# --------------------------------------------------------------------------

_KEY_CACHE: Dict[str, Tuple[tuple, Optional[str]]] = {}


def content_key(mod: Mod) -> Optional[str]:
    """A hash of the files a mod changes (not its mod.json or docs); None if it has none."""
    import hashlib
    entries = []
    for root, dirs, names in os.walk(mod.folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        rel_root = os.path.relpath(root, mod.folder)
        for n in sorted(names):
            if n.startswith(".") or n in ("Thumbs.db", "desktop.ini"):
                continue
            if rel_root == "." and is_doc_file(n) and n != "arcade_settings.json":
                continue
            full = os.path.join(root, n)
            try:
                st = os.stat(full)
            except OSError:
                continue
            rel = n if rel_root == "." else os.path.join(rel_root, n).replace(os.sep, "/")
            entries.append((rel, full, st.st_size, st.st_mtime_ns))
    if not entries:
        return None
    stamp = tuple((e[0], e[2], e[3]) for e in entries)
    cached = _KEY_CACHE.get(mod.folder)
    if cached and cached[0] == stamp:
        return cached[1]
    h = hashlib.sha1()
    for rel, full, _size, _mt in entries:
        h.update(rel.encode("utf-8") + b"\0")
        try:
            with open(full, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
        except OSError:
            pass
        h.update(b"\0")
    key = h.hexdigest()
    _KEY_CACHE[mod.folder] = (stamp, key)
    return key


def _version_key(version: str) -> Tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version or ""))


def find_duplicates(mods: List[Mod]) -> Dict[str, str]:
    """{hidden mod id: id of the mod shown instead} for mods that are copies of each other.

    Two mods are copies when their files hash the same (mod.json and docs are
    not counted). Of each set of copies the highest version is shown; on a
    tie, the one later in the list (the newer import).
    """
    parent = {m.id: m.id for m in mods}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first: Dict[str, str] = {}
    for m in mods:
        ck = content_key(m)
        if not ck:
            continue
        if ck in first:
            parent[find(m.id)] = find(first[ck])
        else:
            first[ck] = m.id
    groups: Dict[str, List[int]] = {}
    for pos, m in enumerate(mods):
        groups.setdefault(find(m.id), []).append(pos)
    hidden = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        best = max(members, key=lambda p: (_version_key(mods[p].version), p))
        for p in members:
            if p != best:
                hidden[mods[p].id] = mods[best].id
    return hidden


def display_names(mods: List[Mod]) -> Dict[str, str]:
    """{mod id: name to show}; different mods with the same name get " (2)", " (3)"…"""
    out, count = {}, {}
    for m in mods:
        key = m.name.strip().casefold()
        count[key] = count.get(key, 0) + 1
        out[m.id] = m.name if count[key] == 1 else "%s (%d)" % (m.name, count[key])
    return out


def _list_members(source: str) -> List[str]:
    """Paths of the files in a folder or .zip, with "/" separators."""
    if os.path.isdir(source):
        out = []
        for root, _d, names in os.walk(source):
            for n in names:
                out.append(os.path.relpath(os.path.join(root, n), source).replace(os.sep, "/"))
        return out
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as zf:
            return [i.filename.replace("\\", "/") for i in zf.infolist()
                    if not i.filename.endswith(("/", "\\"))]
    return []


def bundle_roots(members: Iterable[str]) -> List[str]:
    """Folders (ending in "/") that each hold a mod, when several mods are bundled.

    Returns [] unless there are two or more ``mod.json`` files in folders that
    don't contain one another.
    """
    roots = sorted({m[:-len(META_FILE)] for m in members
                    if "__MACOSX/" not in m and (m == META_FILE or m.endswith("/" + META_FILE))})
    if len(roots) < 2 or any(a != b and b.startswith(a) for a in roots for b in roots):
        return []
    return roots


def _safe_join(root: str, rel: str) -> str:
    rel = rel.replace("\\", "/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or (parts and re.match(r"^[A-Za-z]:", parts[0])):
        raise ModError("Unsafe path in archive: %s" % rel)
    return os.path.join(root, *parts)


def detect_root(members: Iterable[str], game_dir: str = "") -> str:
    """Find the folder inside an archive that corresponds to the game folder.

    Handles zips that wrap everything in one or more extra folders.
    """
    members = [m.replace("\\", "/") for m in members if "__MACOSX/" not in m]
    hints = set(_GAME_HINTS)
    if game_dir and os.path.isdir(game_dir):
        hints |= {n.lower() for n in os.listdir(game_dir)}
    prefixes = {""}
    for m in members:
        parts = m.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            prefixes.add("/".join(parts[:i]) + "/")
    best, best_score = "", -1
    for p in sorted(prefixes, key=len):
        score = 0
        for m in members:
            if m.startswith(p):
                first = m[len(p):].split("/", 1)[0].lower()
                if first in hints or first.endswith((".dll", ".ini")) and "/" not in m[len(p):]:
                    score += 1
        if score > best_score:
            best, best_score = p, score
    if best_score <= 0:
        # nothing recognisable: strip a single wrapping folder if there is one
        tops = {m.split("/", 1)[0] for m in members}
        if len(tops) == 1 and all("/" in m for m in members):
            return tops.pop() + "/"
        return ""
    return best


# --------------------------------------------------------------------------
# Resolution against the game folder
# --------------------------------------------------------------------------

class FileSource:
    """Content source for a mod file (callable, see :data:`pac.ContentSource`)."""

    def __init__(self, path: str, mod_name: str):
        self.path = path
        self.mod_name = mod_name
        ext = os.path.splitext(path)[1].lower()
        self.image = ext if ext in IMAGE_EXTS else ""
        self.needs_original = bool(self.image)

    def __call__(self, original: Optional[bytes]) -> bytes:
        with open(self.path, "rb") as fh:
            data = fh.read()
        if self.image and original is not None and texture.is_btx(original):
            try:
                if self.image == ".dds":
                    return texture.dds_to_btx(original, data)
                return texture.png_to_btx(original, data)
            except texture.TextureError as exc:
                raise ModError("%s (%s): %s" % (os.path.basename(self.path), self.mod_name, exc))
        return data

    def fingerprint(self) -> str:
        st = os.stat(self.path)
        return "%s|%d|%d" % (self.path, st.st_size, int(st.st_mtime))


class Plan:
    """What the instance needs, computed from the enabled mods."""

    def __init__(self) -> None:
        # rel path -> ("file", source path, mod name)  whole-file replacement/addition
        #          -> ("patch", base path, PatchNode, [mod names], base fingerprint)
        self.files: Dict[str, tuple] = {}
        self.touched: Dict[str, List[str]] = {}   # target -> mods that touch it
        self.warnings: List[str] = []

    def conflicts(self) -> Dict[str, List[str]]:
        return {k: v for k, v in self.touched.items() if len(set(v)) > 1}


def _fp(path: str) -> str:
    st = os.stat(path)
    return "%s|%d|%d" % (path, st.st_size, int(st.st_mtime))


def resolve(game_dir: str, mods: Iterable[Mod],
            key_labels: Optional[Any] = None) -> Plan:
    """What to build. *key_labels* is the :class:`keylabels.LabelPlan` for mods
    that draw button labels; without it they are skipped."""
    plan = Plan()
    for mod in mods:
        items: List[Tuple[str, Any]] = [(rel, None) for rel in mod.files()]
        spec = mod.key_labels
        if spec and key_labels:
            from . import keylabels
            if keylabels.switches(spec):
                items.append((spec["atlas"].strip("/"),
                              keylabels.AtlasSource(mod.folder, spec, key_labels, mod.name, 0)))
                items.append((spec["atlas_controller"].strip("/"),
                              keylabels.AtlasSource(mod.folder, spec, key_labels, mod.name, 1)))
            else:
                items.append((spec["atlas"].strip("/"),
                              keylabels.AtlasSource(mod.folder, spec, key_labels, mod.name)))
        for rel, generated in items:
            src = os.path.join(mod.folder, *rel.split("/"))
            is_edit = rel.lower().endswith(patchers.SUFFIX)
            if is_edit:
                rel = rel[:-len(patchers.SUFFIX)]
            parts = rel.split("/")
            cur = game_dir
            split_at = None
            for i, seg in enumerate(parts):
                nxt = os.path.join(cur, seg)
                if os.path.isdir(nxt):
                    cur = nxt
                    continue
                if os.path.isfile(nxt) and i < len(parts) - 1:
                    split_at = i + 1
                break
            if split_at is None:
                target = rel
                game_path = os.path.join(game_dir, *parts)
                if os.path.isdir(game_path):
                    plan.warnings.append("%s: '%s' is a folder in the game; skipped" % (mod.name, rel))
                    continue
                if is_edit:
                    entry = plan.files.get(target)
                    if entry is None:
                        if not os.path.isfile(game_path):
                            plan.warnings.append("%s: the game has no %s to edit; skipped" % (mod.name, rel))
                            continue
                        entry = ("patch", game_path, pac.PatchNode(), [], _fp(game_path))
                    elif entry[0] == "file":
                        entry = ("patch", entry[1], pac.PatchNode(), [entry[2]], _fp(entry[1]))
                    entry[2].add_transform([], patchers.JsonTransform(src, mod.name, rel), mod.name)
                    entry[3].append(mod.name)
                    plan.files[target] = entry
                    continue
                if generated is not None:
                    plan.warnings.append("%s: %s must be inside an archive; skipped" % (mod.name, rel))
                    continue
                plan.files[target] = ("file", src, mod.name)
                plan.touched.setdefault(target, []).append(mod.name)
                continue
            target = "/".join(parts[:split_at])
            inner = [pac.filename_to_key(p) for p in parts[split_at:]]
            game_file = os.path.join(game_dir, *parts[:split_at])
            entry = plan.files.get(target)
            if entry is None:
                if not pac.is_pac_file(game_file):
                    plan.warnings.append("%s: %s is not an archive; '%s' skipped" % (mod.name, target, rel))
                    continue
                entry = ("patch", game_file, pac.PatchNode(), [], _fp(game_file))
            elif entry[0] == "file":
                entry = ("patch", entry[1], pac.PatchNode(), [entry[2]], _fp(entry[1]))
            if is_edit:
                entry[2].add_transform(inner, patchers.JsonTransform(src, mod.name, rel), mod.name)
            else:
                # Image files may be named "<entry>.png" / "<entry>.dds"
                entry[2].add(inner, generated or FileSource(src, mod.name), mod.name)
            entry[3].append(mod.name)
            plan.files[target] = entry
            if not is_edit:  # edits combine; only whole replacements can conflict
                plan.touched.setdefault(target + "/" + "/".join(inner), []).append(mod.name)
        if spec and key_labels:
            from . import keylabels
            if keylabels.switches(spec):
                target = str(spec["inputs"].get("file", "ll3.exe")).strip("/")
                entry = plan.files.get(target)
                if entry is None or entry[0] != "patch":
                    plan.warnings.append("%s: %s is not patched; labels won't switch" % (mod.name, target))
                else:
                    entry[2].add_transform([], keylabels.InputsTransform(spec, key_labels, mod.name),
                                           mod.name)
    return plan


def patch_fingerprint(entry: tuple) -> str:
    """Stable key for caching a patched archive."""
    import hashlib
    h = hashlib.sha1()
    h.update(b"v3|")
    h.update(entry[4].encode("utf-8", "surrogateescape"))

    def walk(node: pac.PatchNode, path: str) -> None:
        if node.replace is not None:
            fp = node.replace.fingerprint() if hasattr(node.replace, "fingerprint") else repr(node.replace)
            h.update(("R%s=%s;" % (path, fp)).encode("utf-8", "surrogateescape"))
        for t in node.transforms:
            fp = t.fingerprint() if hasattr(t, "fingerprint") else repr(t)
            h.update(("T%s=%s;" % (path, fp)).encode("utf-8", "surrogateescape"))
        for k in sorted(node.children):
            walk(node.children[k], path + "/" + k)

    walk(entry[2], "")
    return h.hexdigest()
