import os
import tempfile
import unittest
from unittest import mock

from idolarcade import uninstall
from idolarcade.config import Config


def _touch(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)


@unittest.skipIf(os.name == "nt", "uses symlinks")
class UninstallTest(unittest.TestCase):
    """A fake game folder with the launcher inside it, as most people unpack it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.game = os.path.join(t, "Game")
        _touch(os.path.join(self.game, "ll3.exe"), "GAME EXE")
        _touch(os.path.join(self.game, "chr", "c01.pac"), "GAME DATA")
        self.outside = os.path.join(t, "elsewhere")      # stands in for "/" behind Wine's z: drive
        _touch(os.path.join(self.outside, "precious.txt"), "KEEP")
        self.launcher = os.path.join(self.game, "Idol-Arcade-Launcher")
        _touch(os.path.join(self.launcher, "launcher.pyw"))
        _touch(os.path.join(self.launcher, "idolarcade", "__init__.py"))
        _touch(os.path.join(self.launcher, "Idol Arcade Launcher (Linux).sh"))
        self.data = os.path.join(self.launcher, "data")
        cfg = Config(self.data)
        cfg["game_dir"] = self.game
        cfg.save()
        self.cfg = cfg
        inst = os.path.join(self.data, "instance")
        os.makedirs(inst)
        os.symlink(os.path.join(self.game, "chr"), os.path.join(inst, "chr"), target_is_directory=True)
        _touch(os.path.join(inst, "ll3.exe"), "PATCHED COPY")
        dos = os.path.join(self.data, "proton", "pfx", "dosdevices")
        os.makedirs(dos)
        os.symlink(self.outside, os.path.join(dos, "z:"), target_is_directory=True)
        os.symlink(self.game, os.path.join(dos, "e:"), target_is_directory=True)
        _touch(os.path.join(self.data, "mods", "my-mod.json"), "{}")
        self.patches = [mock.patch.object(uninstall, "LAUNCHER_DIR", self.launcher),
                        mock.patch.object(uninstall.updater, "install_kind", return_value=None),
                        mock.patch.object(uninstall.updater, "install_target", return_value=None),
                        mock.patch.object(uninstall.shortcut, "sync", return_value=["Removed shortcut x"])]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def assertGameIntact(self):
        with open(os.path.join(self.game, "ll3.exe")) as fh:
            self.assertEqual(fh.read(), "GAME EXE")
        with open(os.path.join(self.game, "chr", "c01.pac")) as fh:
            self.assertEqual(fh.read(), "GAME DATA")
        with open(os.path.join(self.outside, "precious.txt")) as fh:
            self.assertEqual(fh.read(), "KEEP")

    def test_delete_everything_but_the_game(self):
        plan = uninstall.Plan(self.cfg)
        self.assertEqual(plan.problems(False), [])
        uninstall.run(plan, keep_data=False, log=lambda s: None)
        self.assertFalse(os.path.exists(self.launcher))
        self.assertGameIntact()
        uninstall.shortcut.sync.assert_called_with(False, False)

    def test_keep_data(self):
        plan = uninstall.Plan(self.cfg)
        uninstall.run(plan, keep_data=True, log=lambda s: None)
        self.assertEqual(os.listdir(self.launcher), ["data"])
        self.assertTrue(os.path.isfile(os.path.join(self.data, "mods", "my-mod.json")))
        self.assertTrue(os.path.islink(os.path.join(self.data, "instance", "chr")))
        self.assertGameIntact()

    def test_appimage_with_user_data(self):
        appimage = os.path.join(self.tmp.name, "Apps", "Idol-Arcade-Launcher-x86_64.AppImage")
        _touch(appimage)
        with mock.patch.object(uninstall.updater, "install_kind", return_value="appimage"), \
                mock.patch.object(uninstall.updater, "install_target", return_value=appimage):
            plan = uninstall.Plan(self.cfg)
            uninstall.run(plan, keep_data=False, log=lambda s: None)
        self.assertFalse(os.path.exists(appimage))
        self.assertTrue(os.path.isdir(os.path.dirname(appimage)))   # only the file, not its folder
        self.assertFalse(os.path.exists(self.data))
        self.assertGameIntact()

    def test_refuses_the_game_folder(self):
        cases = [
            self.game,                                    # launcher run from the game folder itself
            os.path.dirname(self.game),                   # a folder that holds the game
            os.path.expanduser("~"),
        ]
        for path in cases:
            with self.assertRaises(uninstall.UninstallError, msg=path):
                uninstall.check_target(path, self.game)
        stray = os.path.join(self.data, "old copy of the game")
        _touch(os.path.join(stray, "ll3.exe"))
        with self.assertRaises(uninstall.UninstallError):
            uninstall.check_target(self.data, self.game)

    def test_data_folder_holding_the_game_is_refused(self):
        cfg = Config(os.path.dirname(self.game))          # data folder = the game's parent
        cfg["game_dir"] = self.game
        plan = uninstall.Plan(cfg)
        self.assertTrue(plan.problems(False))
        with self.assertRaises(uninstall.UninstallError):
            uninstall.run(plan, keep_data=False, log=lambda s: None)
        self.assertGameIntact()

    def test_launcher_in_the_game_folder_from_source_is_refused(self):
        with mock.patch.object(uninstall, "LAUNCHER_DIR", self.game):
            plan = uninstall.Plan(self.cfg)
            self.assertTrue(plan.problems(True))
        self.assertGameIntact()


if __name__ == "__main__":
    unittest.main()
