import os
import tempfile
import unittest
from unittest import mock

from idolarcade import shortcut


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class ExecQuotingTest(unittest.TestCase):
    def test_plain_and_quoted(self):
        self.assertEqual(shortcut.exec_arg("/usr/bin/foo"), "/usr/bin/foo")
        self.assertEqual(shortcut.exec_arg("/a b/c"), '"/a b/c"')
        # quoting first (\" and \$), then the string escape doubles every backslash
        self.assertEqual(shortcut.exec_arg('/x"y$z'), '"/x\\\\"y\\\\$z"')
        self.assertEqual(shortcut.exec_arg("/50%"), "/50%%")

    def test_game_folder_path(self):
        p = "/home/u/Games/Love Live! School idol festival ~after school ACTIVITY~/Idol Arcade Launcher (Linux).sh"
        self.assertEqual(shortcut.exec_arg(p), '"%s"' % p)


@unittest.skipIf(os.name == "nt", "Linux shortcuts")
class LinuxShortcutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        home = self.tmp.name
        self.desktop = os.path.join(home, "Desktop")
        os.makedirs(self.desktop)
        os.makedirs(os.path.join(home, ".config"))
        with open(os.path.join(home, ".config", "user-dirs.dirs"), "w") as fh:
            fh.write('XDG_DESKTOP_DIR="$HOME/Desktop"\n')
        self.env = mock.patch.dict(os.environ, {"HOME": home, "XDG_DATA_HOME": os.path.join(home, "share"),
                                                "XDG_CONFIG_HOME": os.path.join(home, ".config")})
        self.env.start()
        self.cmd = mock.patch.object(shortcut, "launch_command",
                                     return_value=["/opt/My Apps/Idol-Arcade-Launcher-x86_64.AppImage"])
        self.cmd.start()
        self.which = mock.patch.object(shortcut.shutil, "which", return_value=None)
        self.which.start()

    def tearDown(self):
        self.which.stop()
        self.cmd.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_menu_entry_made_updated_and_removed(self):
        done = shortcut._linux_sync(True, False)
        entry = shortcut.menu_entry_path()
        self.assertTrue(entry.startswith(self.tmp.name))
        self.assertEqual(len(done), 1)
        text = _read(entry)
        self.assertIn('Exec="/opt/My Apps/Idol-Arcade-Launcher-x86_64.AppImage"\n', text)
        self.assertIn("Icon=idol-arcade-launcher\n", text)
        self.assertIn("StartupWMClass=idol-arcade-launcher\n", text)
        self.assertTrue(os.path.isfile(shortcut.icon_path()))
        self.assertFalse(os.path.exists(os.path.join(self.desktop, "idol-arcade-launcher.desktop")))
        self.assertEqual(shortcut._linux_sync(True, False), [])      # nothing changed
        with mock.patch.object(shortcut, "launch_command", return_value=["/new/place.AppImage"]):
            self.assertEqual(len(shortcut._linux_sync(True, False)), 1)  # AppImage moved: updated
        self.assertIn("Exec=/new/place.AppImage\n", _read(entry))
        shortcut._linux_sync(False, False)
        self.assertFalse(os.path.exists(entry))
        self.assertFalse(os.path.exists(shortcut.icon_path()))

    def test_desktop_shortcut_is_executable(self):
        shortcut._linux_sync(True, True)
        path = os.path.join(self.desktop, "idol-arcade-launcher.desktop")
        self.assertTrue(os.access(path, os.X_OK))
        shortcut._linux_sync(True, False)
        self.assertFalse(os.path.exists(path))
        self.assertTrue(os.path.exists(shortcut.menu_entry_path()))

    def test_someone_elses_file_is_left_alone(self):
        entry = shortcut.menu_entry_path()
        os.makedirs(os.path.dirname(entry))
        with open(entry, "w") as fh:
            fh.write("[Desktop Entry]\nName=Mine\n")
        shortcut._linux_sync(True, False)
        shortcut._linux_sync(False, False)
        self.assertEqual(_read(entry), "[Desktop Entry]\nName=Mine\n")


class WindowsScriptTest(unittest.TestCase):
    def test_script(self):
        s = shortcut.windows_script([r"C:\Games\It's here\Idol-Arcade-Launcher-Windows.exe"], True, False)
        self.assertIn("$want = @{ menu = $true; desktop = $false }", s)
        self.assertIn(r"$s.TargetPath = 'C:\Games\It''s here\Idol-Arcade-Launcher-Windows.exe'", s)
        self.assertIn("GetFolderPath('Programs')", s)


if __name__ == "__main__":
    unittest.main()
