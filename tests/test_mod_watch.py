import json
import os
import tempfile
import time
import unittest
import zipfile

from idolarcade import mods


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _meta(name, version="1.0"):
    return json.dumps({"name": name, "version": version, "author": "", "description": ""})


def _old(path):
    """Make a file look finished (the watcher skips files changed in the last 2 s)."""
    t = time.time() - 60
    os.utime(path, (t, t))


class DuplicateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = os.path.join(self.tmp.name, "mods")
        os.makedirs(self.folder)

    def tearDown(self):
        self.tmp.cleanup()

    def _mod(self, mod_id, name, version, content):
        _write(os.path.join(self.folder, mod_id, "mod.json"), _meta(name, version))
        _write(os.path.join(self.folder, mod_id, "ui", "a.txt"), content)

    def test_same_hash_shows_newest_version_only(self):
        self._mod("Coins", "Infinite Coins", "1.0", "same")
        self._mod("Free", "Free Play Mode", "1.1", "same")
        lib = mods.ModLibrary(self.folder, [])
        self.assertEqual(lib.hidden, {"Coins": "Free"})
        self.assertEqual([m.id for m, _on in lib.ordered()], ["Free"])

    def test_same_name_different_hash_is_renamed(self):
        self._mod("A", "My Theme", "0.9", "old")
        self._mod("B", "My Theme", "1.0", "new")
        lib = mods.ModLibrary(self.folder, [])
        self.assertEqual(lib.hidden, {})
        self.assertEqual([lib.label(m) for m, _on in lib.ordered()], ["My Theme", "My Theme (2)"])

    def test_mod_json_and_docs_do_not_count(self):
        self._mod("A", "One", "1.0", "x")
        self._mod("B", "Two", "1.0", "x")
        _write(os.path.join(self.folder, "B", "README.md"), "different readme")
        lib = mods.ModLibrary(self.folder, [])
        self.assertEqual(len(lib.ordered()), 1)

    def test_empty_mods_are_not_duplicates(self):
        lib = mods.ModLibrary(self.folder, [])
        lib.create("First")
        lib.create("Second")
        self.assertEqual(len(lib.ordered()), 2)


class WatchFolderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.watch = os.path.join(self.tmp.name, "watch")
        os.makedirs(self.watch)
        self.lib = mods.ModLibrary(os.path.join(self.tmp.name, "data", "mods"), [])
        self.seen = {}

    def tearDown(self):
        self.tmp.cleanup()

    def _zip(self, name, mod_name, content, version="1.0"):
        path = os.path.join(self.watch, name)
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr(mod_name + "/mod.json", _meta(mod_name, version))
            zf.writestr(mod_name + "/ui/a.txt", content)
        _old(path)
        return path

    def test_new_zip_is_added_once(self):
        self._zip("Text.zip", "Text", "x")
        added = self.lib.sync_watch(self.watch, self.seen)
        self.assertEqual([m.name for m in added], ["Text"])
        self.assertEqual(self.lib.sync_watch(self.watch, self.seen), [])
        self.assertEqual(len(self.lib.mods), 1)

    def test_files_still_being_written_wait(self):
        path = self._zip("Text.zip", "Text", "x")
        os.utime(path, None)
        self.assertEqual(self.lib.sync_watch(self.watch, self.seen), [])
        _old(path)
        self.assertEqual(len(self.lib.sync_watch(self.watch, self.seen)), 1)

    def test_other_zips_and_files_are_ignored(self):
        path = os.path.join(self.watch, "photos.zip")
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("holiday/img.jpg", "jpg")
        _old(path)
        _write(os.path.join(self.watch, "notes.txt"), "hi")
        self.assertEqual(self.lib.sync_watch(self.watch, self.seen), [])
        self.assertEqual(self.lib.mods, {})

    def test_mod_folder_is_added(self):
        _write(os.path.join(self.watch, "My Mod", "mod.json"), _meta("My Mod"))
        _write(os.path.join(self.watch, "My Mod", "ui", "b.txt"), "y")
        for root, _d, names in os.walk(self.watch):
            for n in names:
                _old(os.path.join(root, n))
        self.assertEqual([m.name for m in self.lib.sync_watch(self.watch, self.seen)], ["My Mod"])

    def test_identical_copy_is_not_added(self):
        src = self._zip("Text.zip", "Text", "x")
        self.lib.import_all(src)
        self.assertEqual(self.lib.sync_watch(self.watch, self.seen), [])
        self.assertEqual(len(self.lib.mods), 1)

    def test_changed_zip_replaces_old_copy_in_place(self):
        self._zip("A.zip", "A", "a")
        self._zip("Text.zip", "Text", "old")
        self._zip("Z.zip", "Z", "z")
        self.lib.sync_watch(self.watch, self.seen)
        text_id = next(m.id for m in self.lib.mods.values() if m.name == "Text")
        self.lib.set_enabled(text_id, False)
        order_before = [m.name for m, _on in self.lib.ordered()]
        self._zip("Text.zip", "Text", "new content", version="1.1")
        added = self.lib.sync_watch(self.watch, self.seen)
        self.assertEqual([(m.name, m.version) for m in added], [("Text", "1.1")])
        self.assertEqual([m.name for m, _on in self.lib.ordered()], order_before)
        self.assertEqual(len(self.lib.mods), 3)
        on = {m.name: e for m, e in self.lib.ordered()}
        self.assertFalse(on["Text"])

    def test_removed_mod_stays_removed(self):
        self._zip("Text.zip", "Text", "x")
        added = self.lib.sync_watch(self.watch, self.seen)
        self.lib.remove(added[0].id)
        self.assertEqual(self.lib.sync_watch(self.watch, self.seen), [])
        self.assertEqual(self.lib.mods, {})

    def test_bundle_zip_adds_each_mod(self):
        path = os.path.join(self.watch, "Pack.zip")
        with zipfile.ZipFile(path, "w") as zf:
            for n in ("One", "Two"):
                zf.writestr("Pack/%s/mod.json" % n, _meta(n))
                zf.writestr("Pack/%s/ui/%s.txt" % (n, n), n)
        _old(path)
        self.assertEqual(sorted(m.name for m in self.lib.sync_watch(self.watch, self.seen)), ["One", "Two"])


if __name__ == "__main__":
    unittest.main()
