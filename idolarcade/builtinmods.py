"""Game options that are made like mods: Free play and Button labels on the Game settings page.

They used to be separate downloads (the SIFAC-Mods repository); now their
files live in ``idolarcade/builtin_mods/<folder>/`` and are built like any
other mod. Only mods that contain none of the game's own text, art or other
content, unlock nothing and get around no protection come with the launcher. They are the
"Free play" and "Button labels" check boxes on the Game settings page, shown
like the frame-rate and resolution settings. On/off states are kept
in the config as ``builtin_mods`` ({key: bool}). They load before the mods in the Mods list, so a
mod in the list wins where both change the same file.

Each built-in mod is copied into ``<data>/builtin/mods/<folder>`` before use
(only when its files changed), so the paths the build cache sees stay the
same between runs, also in the one-file Windows build, which unpacks itself
somewhere new every time.

Copies of these mods imported earlier (from SIFAC-Mods zips or a watched
folder) are recognised by name and author: the first start with this version
carries their on/off state over to the check boxes and deletes them, and new
imports of them are left out.
"""
from __future__ import annotations

import hashlib
import os
import shutil
from typing import Dict, List, NamedTuple, Optional, Tuple

from .config import PACKAGE_DIR, Config
from .fsutil import remove_tree

PACKAGE_MODS = os.path.join(PACKAGE_DIR, "builtin_mods")
AUTHOR = "kururin625"
CONFIG_KEY = "builtin_mods"
SIG_FILE = ".builtin-signature"


class Builtin(NamedTuple):
    key: str
    folder: str            # under builtin_mods/
    name: str              # the name in its mod.json
    summary: str           # one line for the check box
    aliases: Tuple[str, ...] = ()   # older names of the same mod


# Load order (the order the user had them in, all tested together).
BUILTINS: List[Builtin] = [
    Builtin("free_play", "Free Play Mode", "Free Play Mode",
            "Start a game without inserting coins", ("Infinite Coins",)),
    Builtin("keybind_labels", "Keybind Labels", "Keybind Labels",
            "Your keys or controller buttons on the rhythm buttons and notes"),
]
BY_KEY: Dict[str, Builtin] = {b.key: b for b in BUILTINS}

# What the user sees: these are settings on the Game settings page, not mods.
LABELS: Dict[str, str] = {"free_play": "Free play", "keybind_labels": "Button labels"}


def label(key: str) -> str:
    return LABELS.get(key, BY_KEY[key].name if key in BY_KEY else key)


def _names(b: Builtin) -> List[str]:
    return [n.casefold() for n in (b.name, b.folder) + b.aliases]


def find(text: str) -> Optional[Builtin]:
    """The built-in mod with this key, folder or name (any case), if any."""
    t = (text or "").strip().casefold()
    for b in BUILTINS:
        if t == b.key or t in _names(b) or t.replace("-", " ") in _names(b):
            return b
    return None


def match(mod) -> Optional[str]:
    """The key of the built-in mod that *mod* (a :class:`mods.Mod`) is a copy of, or None."""
    if (mod.author or "").strip().casefold() != AUTHOR:
        return None
    name = mod.name.strip().casefold()
    for b in BUILTINS:
        if name in _names(b):
            return b.key
    return None


# -- on/off -------------------------------------------------------------------
def states(cfg: Config) -> Dict[str, bool]:
    stored = cfg.values.get(CONFIG_KEY)
    stored = stored if isinstance(stored, dict) else {}
    return {b.key: bool(stored.get(b.key, False)) for b in BUILTINS}


def is_enabled(cfg: Config, key: str) -> bool:
    return states(cfg).get(key, False)


def set_enabled(cfg: Config, key: str, on: bool) -> None:
    if key not in BY_KEY:
        raise KeyError(key)
    stored = cfg.values.get(CONFIG_KEY)
    if not isinstance(stored, dict):
        stored = cfg.values[CONFIG_KEY] = {}
    stored[key] = bool(on)


def enabled(cfg: Config) -> List[Builtin]:
    on = states(cfg)
    return [b for b in BUILTINS if on[b.key]]


# -- files ---------------------------------------------------------------------
def _listing(folder: str) -> List[str]:
    out = []
    for root, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
        rel_root = os.path.relpath(root, folder)
        for n in sorted(names):
            if n.startswith(".") or n.endswith(".pyc"):
                continue
            out.append(n if rel_root == "." else os.path.join(rel_root, n).replace(os.sep, "/"))
    return out


def signature(folder: str) -> str:
    """A hash of every file in *folder* (names and contents)."""
    h = hashlib.sha1()
    for rel in _listing(folder):
        h.update(rel.encode("utf-8") + b"\0")
        with open(os.path.join(folder, *rel.split("/")), "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        h.update(b"\0")
    return h.hexdigest()


def installed_dir(data_dir: str) -> str:
    return os.path.join(data_dir, "builtin", "mods")


def sync(data_dir: str, b: Builtin, source_root: str = PACKAGE_MODS) -> str:
    """Copy built-in mod *b* into the data folder if its files changed; return the copy's folder."""
    src = os.path.join(source_root, b.folder)
    if not os.path.isdir(src):
        raise FileNotFoundError("The mod %s is missing from the launcher (%s)." % (b.name, src))
    root = installed_dir(data_dir)
    dest = os.path.join(root, b.folder)
    sig = signature(src)
    try:
        with open(os.path.join(dest, SIG_FILE), encoding="utf-8") as fh:
            if fh.read().strip() == sig:
                return dest
    except OSError:
        pass
    os.makedirs(root, exist_ok=True)
    staging = dest + ".new"
    if os.path.lexists(staging):
        remove_tree(staging, root)
    for rel in _listing(src):
        out = os.path.join(staging, *rel.split("/"))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copyfile(os.path.join(src, *rel.split("/")), out)
    with open(os.path.join(staging, SIG_FILE), "w", encoding="utf-8") as fh:
        fh.write(sig + "\n")
    if os.path.lexists(dest):
        remove_tree(dest, root)
    os.replace(staging, dest)
    return dest


def active_mods(cfg: Config, source_root: str = PACKAGE_MODS) -> list:
    """:class:`mods.Mod` objects for the built-in mods that are on, in load order."""
    from .mods import Mod
    return [Mod(sync(cfg.data_dir, b, source_root)) for b in enabled(cfg)]


def describe(b: Builtin, source_root: str = PACKAGE_MODS) -> Tuple[str, str]:
    """(version, description) from the built-in mod's mod.json."""
    from .mods import Mod
    m = Mod(os.path.join(source_root, b.folder))
    return m.version, m.description


# -- moving over from imported copies ------------------------------------------------
def migrate(cfg: Config, library, log=print) -> bool:
    """Once: turn on the built-in mods the user had imported, and delete those copies.

    Returns True when the config changed (the caller saves it).
    """
    if isinstance(cfg.values.get(CONFIG_KEY), dict):
        return False
    on: Dict[str, bool] = {}
    copies = []
    for entry in list(library.order):
        mod = library.mods.get(entry.get("id"))
        key = match(mod) if mod is not None else None
        if key:
            on[key] = on.get(key, False) or bool(entry.get("enabled", True))
            copies.append(mod)
    cfg.values[CONFIG_KEY] = {b.key: on.get(b.key, False) for b in BUILTINS}
    for mod in copies:
        try:
            library.remove(mod.id)
        except OSError as exc:
            log("Could not delete the old copy of %s (%s): %s" % (mod.name, mod.folder, exc))
    if copies:
        log("%s %s a setting on the Game settings page now: the copies in your Mods list were removed "
            "and their on/off state moved to the settings."
            % (", ".join(sorted({label(match(m)) for m in copies})),
               "is" if len({match(m) for m in copies}) == 1 else "are"))
    return True
