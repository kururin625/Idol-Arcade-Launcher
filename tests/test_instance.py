"""The instance builder must never modify the original game folder."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idolarcade import instance, mods, pac  # noqa: E402
from idolarcade.fsutil import InstanceError, location_inside, safe_remove  # noqa: E402
from tests.helpers import make_arc, snapshot, write  # noqa: E402


class InstanceSafetyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="idolarcade-test-")
        self.game = os.path.join(self.tmp, "game")
        g = self.game
        write(os.path.join(g, "ll3.exe"), b"MZ" + b"\0" * 100)
        write(os.path.join(g, "iggy_w64.dll"), b"dll")
        self.arc = make_arc([("bin", "layout.pac", b"L" * 300, None),
                             ("bin", "texture.pac", make_arc([("tex", "img_1", b"A" * 64, None),
                                                              ("tex", "img_2", b"B" * 64, "zlib")]), None)])
        write(os.path.join(g, "ui", "ui_title.pac"), self.arc)
        write(os.path.join(g, "ui", "ui_other.pac"), make_arc([("bin", "x", b"x", None)]))
        write(os.path.join(g, "ui", "member_card", "000", "mbc.pac"), b"card")
        write(os.path.join(g, "chr", "c01", "c01.pac"), b"chr")
        write(os.path.join(g, "SifacPatch-windows-x64.zip"), b"PK")
        write(os.path.join(g, "screenshot", "old.bmp"), b"BM")
        self.data = os.path.join(self.tmp, "data")
        self.mods_dir = os.path.join(self.data, "mods")
        self.inst = os.path.join(self.data, "instance")
        self.cache = os.path.join(self.data, "cache")
        self.lib = mods.ModLibrary(self.mods_dir, [])
        self.before = snapshot(g)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build(self):
        return instance.build(self.game, self.inst, self.cache, loader_files=[],
                              mods=self.lib.enabled(), skip_paths=[self.data], log=lambda m: None)

    def assertGameUntouched(self):
        self.assertEqual(snapshot(self.game), self.before)

    def test_enable_disable_cycle_keeps_game(self):
        mod = self.lib.create("Title mod")
        write(os.path.join(mod.folder, "ui", "ui_title.pac", "texture.pac", "img_1"), b"Z" * 64)
        write(os.path.join(mod.folder, "ui", "brand_new.txt"), b"new")
        for _ in range(3):
            self.lib.set_enabled(mod.id, True)
            res = self.build()
            self.assertEqual(res.warnings, [])
            self.assertFalse(instance.is_link(os.path.join(self.inst, "ui")))
            with pac.PacFile(os.path.join(self.inst, "ui", "ui_title.pac")) as pf:
                tex = pf.archive.child(pf.archive.get("texture.pac"))
                self.assertEqual(tex.content(tex.get("img_1")), b"Z" * 64)
                self.assertEqual(tex.content(tex.get("img_2")), b"B" * 64)
            self.assertGameUntouched()
            # This is the sequence that once deleted the real ui folder.
            self.lib.set_enabled(mod.id, False)
            self.build()
            self.assertTrue(instance.is_link(os.path.join(self.inst, "ui")))
            self.assertGameUntouched()

    def test_root_files_copied_dirs_linked(self):
        self.build()
        self.assertTrue(os.path.isfile(os.path.join(self.inst, "ll3.exe")))
        self.assertFalse(instance.is_link(os.path.join(self.inst, "ll3.exe")))
        self.assertTrue(instance.is_link(os.path.join(self.inst, "chr")))
        self.assertFalse(os.path.lexists(os.path.join(self.inst, "SifacPatch-windows-x64.zip")))
        self.assertGameUntouched()

    def test_game_written_files_are_kept(self):
        self.build()
        write(os.path.join(self.inst, "setting.dat"), b"save")
        self.build()
        self.assertTrue(os.path.exists(os.path.join(self.inst, "setting.dat")))

    def test_game_writes_stay_in_instance(self):
        self.build()
        shots = os.path.join(self.inst, "screenshot")
        self.assertFalse(instance.is_link(shots))
        self.assertTrue(os.path.exists(os.path.join(shots, "old.bmp")))
        write(os.path.join(shots, "new.bmp"), b"BM2")
        self.build()
        self.assertTrue(os.path.exists(os.path.join(shots, "new.bmp")))
        self.assertGameUntouched()

    def test_clear_does_not_follow_links(self):
        self.build()
        instance.clear(self.inst)
        self.assertFalse(os.path.exists(self.inst))
        self.assertGameUntouched()

    def test_safe_remove_refuses_paths_behind_links(self):
        self.build()
        behind = os.path.join(self.inst, "ui", "ui_title.pac")  # inst/ui is a link to the game
        self.assertFalse(location_inside(self.inst, behind))
        with self.assertRaises(InstanceError):
            safe_remove(behind, self.inst)
        self.assertGameUntouched()

    def test_whole_file_replacement_then_patch(self):
        a = self.lib.create("A")
        b = self.lib.create("B")
        new_arc = make_arc([("bin", "layout.pac", b"Q" * 10, None),
                            ("bin", "texture.pac", make_arc([("tex", "img_1", b"1", None),
                                                             ("tex", "img_2", b"2", None)]), None)])
        write(os.path.join(a.folder, "ui", "ui_title.pac"), new_arc)
        write(os.path.join(b.folder, "ui", "ui_title.pac", "layout.pac"), b"from B")
        self.build()
        with pac.PacFile(os.path.join(self.inst, "ui", "ui_title.pac")) as pf:
            self.assertEqual(pf.archive.content(pf.archive.get("layout.pac")), b"from B")
            tex = pf.archive.child(pf.archive.get("texture.pac"))
            self.assertEqual(tex.content(tex.get("img_1")), b"1")
        self.assertGameUntouched()

    def test_instance_cannot_be_game_folder(self):
        with self.assertRaises(InstanceError):
            instance.build(self.game, self.game, self.cache, loader_files=[], mods=[],
                           skip_paths=[], log=lambda m: None)
        self.assertGameUntouched()

    def test_remove_mod_with_link_inside_keeps_target(self):
        mod = self.lib.create("Linky")
        if hasattr(os, "symlink"):
            try:
                os.symlink(os.path.join(self.game, "ui"), os.path.join(mod.folder, "ui"))
            except OSError:
                self.skipTest("symlinks not available")
        self.lib.remove(mod.id)
        self.assertGameUntouched()


if __name__ == "__main__":
    unittest.main()
