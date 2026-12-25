"""Operator ("test menu") settings applied by mods.

The client keeps its operator settings as JSON in ``D:\\LL3`` (for Next Stage:
``setting_ls4_satellite.dat``). A mod can change values there by shipping an
``arcade_settings.json`` next to its ``mod.json``::

    {
      "setting_ls4_satellite.dat": { "sys.1": 1 },
      "_defaults": { "setting_ls4_satellite.dat": { ...a complete file... } }
    }

Keys are dotted paths into the JSON (list items by index). ``_defaults`` is
written only if the game has not created the file yet.

Before the first change the launcher records the original value of every key
it touches (``data/arcade_settings_state.json``) and puts it back once no
enabled mod sets that key any more, so turning a mod off undoes it.
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable, Dict, List, Optional

from .config import IS_WINDOWS, Config

MOD_FILE = "arcade_settings.json"
STATE_FILE = "arcade_settings_state.json"

Log = Callable[[str], None]


class SettingsError(Exception):
    pass


def settings_dir(cfg: Config) -> str:
    """Where the client keeps its settings (its D:\\LL3 folder)."""
    if IS_WINDOWS and not cfg["windows_subst_d"]:
        return "D:\\LL3"
    return os.path.join(cfg.drive_d, "LL3")


def load_mod_settings(folder: str) -> Optional[Dict[str, Any]]:
    path = os.path.join(folder, MOD_FILE)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise SettingsError("%s: %s" % (path, exc))
    if not isinstance(data, dict):
        raise SettingsError("%s: expected a JSON object" % path)
    return data


def _split(path: str) -> List[Any]:
    return [int(p) if p.lstrip("-").isdigit() else p for p in path.split(".")]


_MISSING = object()


def get_path(doc: Any, path: str) -> Any:
    cur = doc
    for part in _split(path):
        try:
            cur = cur[part]
        except (KeyError, IndexError, TypeError):
            return _MISSING
    return cur


def set_path(doc: Any, path: str, value: Any) -> None:
    parts = _split(path)
    cur = doc
    for part in parts[:-1]:
        try:
            cur = cur[part]
        except (KeyError, IndexError, TypeError):
            raise SettingsError("setting %r does not exist in this game version" % path)
    last = parts[-1]
    try:
        if isinstance(cur, list):
            cur[last] = value
        elif isinstance(cur, dict):
            cur[last] = value
        else:
            raise TypeError
    except (IndexError, TypeError):
        raise SettingsError("setting %r does not exist in this game version" % path)


def _read_json(path: str) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _write_json(path: str, doc: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, indent=3, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


def apply(cfg: Config, mods, log: Log = print) -> List[str]:
    """Bring the settings files in line with the enabled mods. Returns warnings."""
    warnings: List[str] = []
    wanted: Dict[str, Dict[str, Any]] = {}      # file -> key -> value
    owners: Dict[str, Dict[str, str]] = {}      # file -> key -> mod name
    defaults: Dict[str, Any] = {}
    for mod in mods:
        try:
            data = load_mod_settings(mod.folder)
        except SettingsError as exc:
            warnings.append(str(exc))
            continue
        if not data:
            continue
        for fname, values in data.items():
            if fname == "_defaults":
                if isinstance(values, dict):
                    for f, doc in values.items():
                        defaults.setdefault(f, doc)
                continue
            if not isinstance(values, dict):
                continue
            for key, value in values.items():
                wanted.setdefault(fname, {})[key] = value
                owners.setdefault(fname, {})[key] = mod.name

    state_path = os.path.join(cfg.data_dir, STATE_FILE)
    try:
        state: Dict[str, Dict[str, Any]] = _read_json(state_path)
    except (OSError, ValueError):
        state = {}

    folder = settings_dir(cfg)
    for fname in sorted(set(wanted) | set(state)):
        if os.path.basename(fname) != fname:
            warnings.append("%s: only file names inside D:\\LL3 are allowed" % fname)
            continue
        path = os.path.join(folder, fname)
        keys = wanted.get(fname, {})
        saved = state.setdefault(fname, {})
        if os.path.exists(path):
            try:
                doc = _read_json(path)
            except (OSError, ValueError) as exc:
                warnings.append("%s could not be read (%s); its settings were not changed" % (path, exc))
                continue
        elif keys and fname in defaults:
            doc = json.loads(json.dumps(defaults[fname]))
            log("Creating %s with default operator settings" % fname)
        elif keys:
            warnings.append("%s does not exist yet - start the game once, then play again" % fname)
            continue
        else:
            state.pop(fname, None)
            continue
        changed = False
        # Restore keys no mod sets any more.
        for key in list(saved):
            if key not in keys:
                original = saved.pop(key)
                if original is not None and get_path(doc, key) != original:
                    try:
                        set_path(doc, key, original)
                        changed = True
                    except SettingsError as exc:
                        warnings.append(str(exc))
        for key, value in keys.items():
            current = get_path(doc, key)
            if current is _MISSING:
                warnings.append("%s (%s): %s" % (owners[fname][key], fname,
                                                 "setting %r does not exist in this game version" % key))
                continue
            if key not in saved:
                saved[key] = current
            if current != value:
                set_path(doc, key, value)
                changed = True
        if changed:
            _write_json(path, doc)
        if not saved:
            state.pop(fname, None)
    if state:
        _write_json(state_path, state)
    elif os.path.exists(state_path):
        os.remove(state_path)
    return warnings
