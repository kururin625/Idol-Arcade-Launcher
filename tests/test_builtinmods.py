import json
import os
import shutil
import tempfile
import unittest

from idolarcade import builtinmods, framerate, menucontrols, mods, mousehide, quitscreen, renderscale
from idolarcade.config import Config


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _mod(folder, mod_id, name, version="1.0", author="kururin625", content="x"):
    _write(os.path.join(folder, mod_id, "mod.json"),
           json.dumps({"name": name, "version": version, "author": author, "description": ""}))
    _write(os.path.join(folder, mod_id, "ui", "a.txt"), content)


def _spans(patches):
    out = []
    for p in patches:
        if "va" not in p:   # file-offset patches (PE header, code caves in .text padding)
            continue
        va = int(p["va"], 16)
        out.append((va, va + len(bytes.fromhex(p["original"]))))
    return out


class ShippedModsTest(unittest.TestCase):
    def test_every_builtin_is_shipped(self):
        for b in builtinmods.BUILTINS:
            folder = os.path.join(builtinmods.PACKAGE_MODS, b.folder)
            mod = mods.Mod(folder)
            self.assertEqual(mod.name, b.name)
            self.assertEqual(mod.author, "kururin625")
            self.assertTrue(mod.files() or os.path.isfile(os.path.join(folder, "arcade_settings.json")), b.name)
            self.assertEqual(builtinmods.match(mod), b.key)

    def test_no_launcher_version_notes_left(self):
        for b in builtinmods.BUILTINS:
            self.assertNotIn("Launcher 1.", builtinmods.describe(b)[1])

    def test_exe_patches_never_overlap(self):
        def load(b):
            with open(os.path.join(builtinmods.PACKAGE_MODS, b.folder, "ll3.exe.patch.json"), encoding="utf-8") as fh:
                return json.load(fh)
        specs = [(b.name, load(b)) for b in builtinmods.BUILTINS
                 if os.path.isfile(os.path.join(builtinmods.PACKAGE_MODS, b.folder, "ll3.exe.patch.json"))]
        specs += [("frame rate", framerate.spec(144)), ("render", renderscale.spec(2560, 1440)),
                  ("menu", menucontrols.spec(menucontrols.bindings(None))), ("quit", quitscreen.spec()),
                  ("mouse", mousehide.spec())]
        sections, spans = [], []
        for name, spec in specs:
            for sec in spec.get("sections", []):
                a = int(sec["va"], 16)
                sections.append((a, a + int(sec["size"], 16), name))
                spans += [(x0, x1, name) for x0, x1 in _spans(sec.get("patches", []))]
            spans += [(x0, x1, name) for x0, x1 in _spans(spec.get("patches", []))]
        for group in (sections, spans):
            group.sort()
            for (a0, a1, an), (b0, b1, bn) in zip(group, group[1:]):
                self.assertLessEqual(a1, b0, "%s and %s overlap at 0x%x" % (an, bn, b0))


class BuiltinTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.tmp.name, "data")
        self.cfg = Config(self.data)
        self.cfg["game_dir"] = ""

    def tearDown(self):
        self.tmp.cleanup()

    def test_off_by_default(self):
        self.assertEqual(builtinmods.enabled(self.cfg), [])
        self.assertEqual(builtinmods.active_mods(self.cfg), [])

    def test_sync_copies_once_and_again_after_a_change(self):
        src = os.path.join(self.tmp.name, "src")
        shutil.copytree(os.path.join(builtinmods.PACKAGE_MODS, "Keybind Labels"), os.path.join(src, "Keybind Labels"))
        b = builtinmods.BY_KEY["keybind_labels"]
        dest = builtinmods.sync(self.data, b, src)
        patch = os.path.join(dest, "ll3.exe.patch.json")
        self.assertTrue(os.path.isfile(patch))
        stamp = os.stat(patch).st_mtime_ns
        self.assertEqual(builtinmods.sync(self.data, b, src), dest)
        self.assertEqual(os.stat(patch).st_mtime_ns, stamp)   # unchanged: not copied again
        _write(os.path.join(src, "Keybind Labels", "extra.txt"), "new")
        builtinmods.sync(self.data, b, src)
        self.assertTrue(os.path.isfile(os.path.join(dest, "extra.txt")))
        self.assertNotIn(builtinmods.SIG_FILE, mods.Mod(dest).files())

    def test_active_mods_in_load_order(self):
        builtinmods.set_enabled(self.cfg, "keybind_labels", True)
        builtinmods.set_enabled(self.cfg, "free_play", True)
        active = builtinmods.active_mods(self.cfg)
        self.assertEqual([m.name for m in active], ["Free Play Mode", "Keybind Labels"])
        self.assertTrue(all(m.folder.startswith(self.data) for m in active))

    def test_only_these_mods_are_built_in(self):
        self.assertEqual([b.key for b in builtinmods.BUILTINS], ["free_play", "keybind_labels"])
        self.assertEqual(sorted(os.listdir(builtinmods.PACKAGE_MODS)), ["Free Play Mode", "Keybind Labels"])

    def test_migration_moves_imported_copies_to_check_boxes(self):
        folder = self.cfg.mods_dir
        _mod(folder, "Labels", "Keybind Labels", "0.9")
        _mod(folder, "Labels-2", "Keybind Labels", "1.0", content="y")
        _mod(folder, "Infinite-Coins", "Infinite Coins")
        _mod(folder, "Mine", "My Costume", author="someone", content="mine")
        _mod(folder, "Fake", "Keybind Labels", author="someone else", content="fake")
        order = [{"id": "Labels", "enabled": False}, {"id": "Labels-2", "enabled": True},
                 {"id": "Infinite-Coins", "enabled": False},
                 {"id": "Mine", "enabled": True}, {"id": "Fake", "enabled": True}]
        self.cfg["mods"] = order
        lib = mods.ModLibrary(folder, order, superseded=builtinmods.match)
        self.assertEqual([m.id for m, _ in lib.ordered()], ["Mine", "Fake"])   # copies never listed
        notes = []
        self.assertTrue(builtinmods.migrate(self.cfg, lib, notes.append))
        on = builtinmods.states(self.cfg)
        self.assertTrue(on["keybind_labels"])
        self.assertFalse(on["free_play"])
        self.assertEqual(sorted(os.listdir(folder)), ["Fake", "Mine"])
        self.assertEqual([m["id"] for m in self.cfg["mods"]], ["Mine", "Fake"])
        self.assertTrue(notes)
        self.assertFalse(builtinmods.migrate(self.cfg, lib, notes.append))   # only once

    def test_importing_a_builtin_copy_skips_it(self):
        lib = mods.ModLibrary(self.cfg.mods_dir, [], superseded=builtinmods.match)
        src = os.path.join(self.tmp.name, "bundle")
        _mod(src, "Keybind Labels", "Keybind Labels")
        _mod(src, "Other", "Other Mod", author="x")
        added = lib.import_all(src)
        self.assertEqual([m.name for m in added], ["Other Mod"])
        self.assertEqual(lib.skipped_builtin, ["Keybind Labels"])
        self.assertEqual([m.name for m, _ in lib.ordered()], ["Other Mod"])

    def test_find(self):
        self.assertEqual(builtinmods.find("free_play").key, "free_play")
        self.assertEqual(builtinmods.find("Keybind Labels").key, "keybind_labels")
        self.assertEqual(builtinmods.find("free-play-mode").key, "free_play")
        self.assertIsNone(builtinmods.find("nothing"))

    def test_launcher_uses_builtins_first(self):
        from idolarcade.core import Launcher
        _mod(self.cfg.mods_dir, "Mine", "My Costume", author="someone")
        launcher = Launcher(self.cfg)
        self.assertEqual(builtinmods.states(self.cfg)["keybind_labels"], False)   # migrated, nothing on
        builtinmods.set_enabled(self.cfg, "keybind_labels", True)
        self.assertEqual([m.name for m in launcher.active_mods()], ["Keybind Labels", "My Costume"])
        self.assertEqual(launcher.active_count(), 2)


if __name__ == "__main__":
    unittest.main()
