import json
import os
import tempfile
import unittest
import zipfile

from idolarcade import mods


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _meta(name):
    return json.dumps({"name": name, "version": "1.0", "author": "", "description": ""})


class BundleImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.lib = mods.ModLibrary(os.path.join(self.root, "data", "mods"), [])
        src = os.path.join(self.root, "src", "Pack")
        _write(os.path.join(src, "README.md"), "readme")
        _write(os.path.join(src, "Coins", "mod.json"), _meta("Coins"))
        _write(os.path.join(src, "Coins", "arcade_settings.json"), "{}")
        _write(os.path.join(src, "Text", "mod.json"), _meta("Text"))
        _write(os.path.join(src, "Text", "ui", "a.pac", "b.txt"), "x")
        self.src = src

    def tearDown(self):
        self.tmp.cleanup()

    def _zip(self, folder, name):
        path = os.path.join(self.root, name)
        with zipfile.ZipFile(path, "w") as zf:
            for root, _d, names in os.walk(folder):
                for n in names:
                    full = os.path.join(root, n)
                    zf.write(full, os.path.relpath(full, os.path.dirname(folder)))
        return path

    def _check_both(self, imported):
        self.assertEqual(sorted(m.name for m in imported), ["Coins", "Text"])
        by_name = {m.name: m for m in imported}
        self.assertTrue(os.path.isfile(os.path.join(by_name["Coins"].folder, "arcade_settings.json")))
        self.assertEqual(by_name["Text"].files(), ["ui/a.pac/b.txt"])
        self.assertEqual(len(self.lib.order), 2)

    def test_bundle_zip_adds_each_mod(self):
        self._check_both(self.lib.import_all(self._zip(self.src, "Pack.zip")))

    def test_bundle_folder_adds_each_mod(self):
        self._check_both(self.lib.import_all(self.src))

    def test_single_mod_zip_is_one_mod(self):
        imported = self.lib.import_all(self._zip(os.path.join(self.src, "Text"), "Text.zip"))
        self.assertEqual([m.name for m in imported], ["Text"])
        self.assertEqual(imported[0].files(), ["ui/a.pac/b.txt"])

    def test_nested_mod_json_is_not_a_bundle(self):
        self.assertEqual(mods.bundle_roots(["mod.json", "Extra/mod.json", "ui/x"]), [])
        self.assertEqual(mods.bundle_roots(["A/mod.json", "B/mod.json"]), ["A/", "B/"])
        self.assertEqual(mods.bundle_roots(["__MACOSX/A/mod.json", "A/mod.json"]), [])


if __name__ == "__main__":
    unittest.main()
