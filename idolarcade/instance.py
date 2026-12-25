"""Builds the *instance*: a mirror of the game folder that the game runs from.

The original game folder is never modified. The instance holds:

* copies of the small files next to ``ll3.exe`` (exe, DLLs),
* links to the big asset folders/files (symlinks on Linux/macOS; directory
  junctions and hard links on Windows, which need no admin rights),
* the SifacPatch loader files,
* mod files and archives rebuilt with mod changes (cached under ``cache/``).

Only paths the launcher created itself (recorded in a manifest) are ever
removed, and removal never follows links, so the original files are safe.
Files the game writes into the instance root (logs, settings) are kept.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import sys
from typing import Callable, Dict, List, Optional, Set

from . import mods as modlib
from . import pac, patchers
from .fsutil import InstanceError, is_link, location_inside, safe_remove

MANIFEST = ".idol-arcade-launcher.json"
IS_WINDOWS = sys.platform.startswith("win")
Log = Callable[[str], None]

# Folders the client writes to (logs, screenshots)
WRITABLE_DIRS = ("_log", "screenshot")

# Node kinds in the desired tree
DIR, LINK, COPY = "dir", "link", "copy"


# --------------------------------------------------------------------------
# Low-level filesystem helpers
# --------------------------------------------------------------------------

def _link_target(path: str) -> Optional[str]:
    try:
        target = os.readlink(path)
    except (OSError, ValueError, NotImplementedError):
        return None
    if target.startswith("\\\\?\\"):
        target = target[4:]
    return target


def _same_file(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def make_dir_link(target: str, link: str) -> None:
    if IS_WINDOWS:
        try:
            import _winapi  # type: ignore
            _winapi.CreateJunction(target, link)
            return
        except Exception:
            import subprocess
            res = subprocess.run(["cmd", "/c", "mklink", "/J", link, target],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if res.returncode == 0:
                return
            raise InstanceError("Could not create a folder link %s -> %s: %s"
                                % (link, target, res.stdout.decode(errors="replace")))
    os.symlink(target, link, target_is_directory=True)


def make_file_link(target: str, link: str) -> str:
    """Link a file; returns how ('symlink', 'hardlink' or 'copy')."""
    if not IS_WINDOWS:
        os.symlink(target, link)
        return "symlink"
    try:
        os.link(target, link)
        return "hardlink"
    except OSError:
        pass
    try:
        os.symlink(target, link)
        return "symlink"
    except OSError:
        shutil.copy2(target, link)
        return "copy"


# --------------------------------------------------------------------------
# Desired tree
# --------------------------------------------------------------------------

class Node:
    __slots__ = ("kind", "source", "children", "is_dir")

    def __init__(self, kind: str, source: str = "", is_dir: bool = False):
        self.kind = kind
        self.source = source
        self.is_dir = is_dir
        self.children: Dict[str, "Node"] = {}


def _game_children(path: str, skip: Set[str]) -> Dict[str, Node]:
    out = {}
    for name in sorted(os.listdir(path)):
        full = os.path.join(path, name)
        real = os.path.realpath(full)
        if real in skip or any(s.startswith(real + os.sep) for s in skip):
            continue
        out[name] = Node(LINK, full, is_dir=os.path.isdir(full))
    return out


def _materialize(root: Node, rel_parts: List[str], game_dir: str, skip: Set[str]) -> Node:
    """Turn the folders along *rel_parts* into real dirs; return the parent node."""
    node = root
    cur_game = game_dir
    for part in rel_parts[:-1]:
        cur_game = os.path.join(cur_game, part)
        child = node.children.get(part)
        if child is None or child.kind != DIR:
            child_new = Node(DIR, is_dir=True)
            if os.path.isdir(cur_game):
                child_new.children = _game_children(cur_game, skip)
            node.children[part] = child_new
            child = child_new
        node = child
    return node


# --------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------

class BuildResult:
    def __init__(self) -> None:
        self.rebuilt: List[str] = []
        self.reused: List[str] = []
        self.warnings: List[str] = []
        self.copied_instead_of_linked = 0


def build(game_dir: str, instance_dir: str, cache_dir: str, *,
          loader_files: List[str], mods: List[modlib.Mod], skip_paths: List[str],
          log: Log = print, key_labels=None) -> BuildResult:
    if not os.path.isfile(os.path.join(game_dir, "ll3.exe")):
        raise InstanceError("ll3.exe was not found in the game folder.")
    result = BuildResult()
    game_dir = os.path.abspath(game_dir)
    real_game, real_inst = os.path.realpath(game_dir), os.path.realpath(instance_dir)
    if real_game == real_inst or real_game.startswith(real_inst + os.sep):
        raise InstanceError("The instance folder must not be (or contain) the game folder.")
    skip = {os.path.realpath(p) for p in skip_paths}
    skip.add(os.path.realpath(instance_dir))

    # 1. Base tree: root files copied, everything else linked.
    root = Node(DIR, is_dir=True)
    for name, node in _game_children(game_dir, skip).items():
        if node.is_dir:
            root.children[name] = node
        elif name.lower().endswith((".zip", ".7z", ".rar")):
            continue  # downloads lying around the game folder
        else:
            root.children[name] = Node(COPY, node.source)

    # Folders the game writes into become real folders, so the original stays untouched.
    for name in WRITABLE_DIRS:
        node = root.children.get(name)
        if node is not None and node.kind == LINK and node.is_dir:
            real = Node(DIR, is_dir=True)
            real.children = _game_children(node.source, skip)
            root.children[name] = real

    # 2. Loader (SifacPatch) next to ll3.exe.
    for path in loader_files:
        root.children[os.path.basename(path)] = Node(COPY, path)

    # 3. Mods.
    plan = modlib.resolve(game_dir, mods, key_labels)
    result.warnings.extend(plan.warnings)
    os.makedirs(cache_dir, exist_ok=True)
    used_cache: Set[str] = set()
    for rel, entry in sorted(plan.files.items()):
        parts = rel.split("/")
        parent = _materialize(root, parts, game_dir, skip)
        top_level = len(parts) == 1
        if entry[0] == "file":
            parent.children[parts[-1]] = Node(COPY if top_level else LINK, entry[1])
            continue
        key = modlib.patch_fingerprint(entry)
        cached = os.path.join(cache_dir, key + "_" + parts[-1])
        used_cache.add(os.path.basename(cached))
        if os.path.exists(cached):
            result.reused.append(rel)
        else:
            log("Building %s (%s)..." % (rel, ", ".join(sorted(set(entry[3])))))
            try:
                pac.patch_file(entry[1], entry[2], cached)
            except (pac.PacError, modlib.ModError, patchers.PatchError, OSError) as exc:
                result.warnings.append("%s: %s - this change was skipped" % (rel, exc))
                if os.path.exists(cached):
                    os.remove(cached)
                continue
            result.rebuilt.append(rel)
            result.warnings.extend(patchers.take_warnings())
        parent.children[parts[-1]] = Node(COPY if top_level else LINK, cached)

    # Clean up cache entries no longer used.
    for name in os.listdir(cache_dir):
        if name not in used_cache and not name.endswith(".tmp"):
            try:
                os.remove(os.path.join(cache_dir, name))
            except OSError:
                pass

    # 4. Sync to disk.
    os.makedirs(instance_dir, exist_ok=True)
    manifest_path = os.path.join(instance_dir, MANIFEST)
    old: Set[str] = set()
    try:
        with open(manifest_path, encoding="utf-8") as fh:
            old = set(json.load(fh).get("managed", []))
    except (OSError, ValueError):
        pass
    managed: Set[str] = set()
    _sync(instance_dir, "", root, old, managed, result)
    for rel in sorted(old - managed, key=lambda r: -r.count("/")):
        path = os.path.join(instance_dir, *rel.split("/"))
        # Paths under a folder that is now a link belong to the game: skip them.
        if os.path.lexists(path) and location_inside(instance_dir, path):
            safe_remove(path, instance_dir)
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump({"game_dir": game_dir, "managed": sorted(managed)}, fh, indent=1)
    if result.copied_instead_of_linked:
        result.warnings.append(
            "%d file(s) had to be copied instead of linked (the data folder is on a different "
            "drive than the game). Move the launcher onto the game's drive to save space."
            % result.copied_instead_of_linked)
    return result


def _sync(dst_root: str, rel: str, node: Node, old: Set[str], managed: Set[str],
          result: BuildResult) -> None:
    def remove(p: str) -> None:
        safe_remove(p, dst_root)

    path = os.path.join(dst_root, *rel.split("/")) if rel else dst_root
    if rel:
        managed.add(rel)
    if node.kind == DIR:
        if os.path.lexists(path) and (is_link(path) or not os.path.isdir(path)):
            remove(path)
        os.makedirs(path, exist_ok=True)
        for name, child in node.children.items():
            _sync(dst_root, (rel + "/" + name) if rel else name, child, old, managed, result)
        # remove things we created earlier in this folder that are no longer wanted
        for name in os.listdir(path):
            child_rel = (rel + "/" + name) if rel else name
            if name not in node.children and child_rel in old:
                remove(os.path.join(path, name))
        return
    if node.kind == COPY:
        src = node.source
        if os.path.lexists(path) and not is_link(path) and os.path.isfile(path):
            s1, s2 = os.stat(src), os.stat(path)
            if s1.st_size == s2.st_size and int(s1.st_mtime) == int(s2.st_mtime):
                return
        if os.path.lexists(path):
            remove(path)
        shutil.copy2(src, path)
        return
    # LINK
    src = node.source
    if os.path.lexists(path):
        if is_link(path):
            tgt = _link_target(path)
            if tgt and os.path.normcase(os.path.abspath(tgt)) == os.path.normcase(os.path.abspath(src)):
                return
        elif not node.is_dir and IS_WINDOWS and _same_file(path, src):
            return
        remove(path)
    if node.is_dir:
        make_dir_link(src, path)
    else:
        how = make_file_link(src, path)
        if how == "copy":
            result.copied_instead_of_linked += 1


def clear(instance_dir: str) -> None:
    """Delete the instance folder (links are removed, never followed)."""
    if os.path.lexists(instance_dir):
        if is_link(instance_dir):
            raise InstanceError("The instance folder is a link; refusing to clear it.")
        for name in os.listdir(instance_dir):
            safe_remove(os.path.join(instance_dir, name), instance_dir)
        os.rmdir(instance_dir)
