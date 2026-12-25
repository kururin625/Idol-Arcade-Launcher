"""Controller slot handling under Wine/Proton."""
import os
import shutil
import tempfile
import unittest

from idolarcade import controllers

DEVICES = """I: Bus=0003 Vendor=3434 Product=0e20 Version=0111
N: Name="Keychron Keychron K2 HE"
H: Handlers=event9 js0
B: KEY=ffff00000000 0 0 0 0

I: Bus=0003 Vendor=3434 Product=0e20 Version=0111
N: Name="Keychron Keychron K2 HE Keyboard"
H: Handlers=sysrq kbd leds event10
B: KEY=1000000000007 ff9f207ac14057ff febeffdfffefffff fffffffffffffffe

I: Bus=0003 Vendor=0079 Product=0006 Version=0111
N: Name="DragonRise Inc.   Generic   USB  Joystick  "
H: Handlers=event11 js1
B: KEY=fff00000000 0 0 0 0

I: Bus=0003 Vendor=28de Product=11ff Version=0001
N: Name="Microsoft X-Box 360 pad 1"
H: Handlers=event28 js2
B: KEY=7cdb000000000000 0 0 0 0
"""


class DeviceTests(unittest.TestCase):
    def setUp(self):
        self.devices = controllers.input_devices(DEVICES)

    def test_keyboard_joystick_found(self):
        # the arcade stick (no keyboard part) and the real pad are left alone
        self.assertEqual(controllers.keyboard_joysticks(self.devices),
                         [(0x3434, 0x0E20, "Keychron Keychron K2 HE")])

    def test_gamepads(self):
        self.assertEqual(controllers.gamepad_vendors(self.devices), [0x28DE])

    def test_ignore_list(self):
        hide = controllers.keyboard_joysticks(self.devices)
        self.assertEqual(controllers.ignore_list("", hide), "0x3434/0x0e20")
        self.assertEqual(controllers.ignore_list("0x28de/0x1002", hide), "0x28de/0x1002,0x3434/0x0e20")
        self.assertEqual(controllers.ignore_list("0x3434/0x0E20", hide), "0x3434/0x0E20")


class SteamSlotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, "virtualgamepadinfo.txt")

    def write(self, text):
        with open(self.path, "w") as fh:
            fh.write(text)

    def test_slot(self):
        self.write("[slot 1]\nname=Steam Controller\nVID=0x28de\nPID=0x1302\ntype=steam\n")
        self.assertEqual(controllers.steam_input_slot({"SteamVirtualGamepadInfo": self.path}), 1)

    def test_lowest_slot(self):
        self.write("[slot 2]\nname=a\n\n[slot 1]\nname=b\n")
        self.assertEqual(controllers.steam_input_slot({"SteamVirtualGamepadInfo": self.path}), 1)

    def test_not_from_steam(self):
        self.assertIsNone(controllers.steam_input_slot({}))
        self.write("")
        self.assertIsNone(controllers.steam_input_slot({"SteamVirtualGamepadInfo": self.path}))


class LayoutTests(unittest.TestCase):
    def setUp(self):
        from idolarcade import sifacpatch
        self.sp = sifacpatch
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, "SifacPatch.ini")

    def write(self, layout):
        with open(self.path, "w") as fh:
            fh.write("[Controller]\nEnabled = true\n" + "".join("%s = %s\n" % kv for kv in layout.items()))

    def layout(self):
        return self.sp.controller_layout(self.sp.IniDocument.load(self.path))

    def test_stock_layout_is_replaced(self):
        self.write(self.sp.STOCK_CONTROLLER)
        self.assertTrue(self.sp.use_launcher_layout(self.path, only_if_stock=True))
        self.assertEqual(self.layout(), self.sp.CONSOLE_CONTROLLER)
        self.assertEqual(self.layout()["Rhythm5"], "X")

    def test_custom_layout_is_kept(self):
        custom = dict(self.sp.STOCK_CONTROLLER, Rhythm5="Y")
        self.write(custom)
        self.assertFalse(self.sp.use_launcher_layout(self.path, only_if_stock=True))
        self.assertEqual(self.layout(), custom)

    def test_forced(self):
        self.write(dict(self.sp.STOCK_CONTROLLER, Rhythm5="Y"))
        self.assertTrue(self.sp.use_launcher_layout(self.path))
        self.assertEqual(self.layout(), self.sp.CONSOLE_CONTROLLER)



class VersionProfileTests(unittest.TestCase):
    """The game's copy of SifacPatch.ini follows a patched ll3.exe's image size."""

    def setUp(self):
        import struct
        from idolarcade.config import Config
        from idolarcade.core import Launcher
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.launcher = Launcher(Config(self.tmp))
        os.makedirs(self.launcher.cfg.loader_dir, exist_ok=True)
        os.makedirs(self.launcher.cfg.instance_dir, exist_ok=True)
        open(os.path.join(self.launcher.cfg.loader_dir, "winhttp.dll"), "wb").close()
        with open(self.launcher.loader.ini_path, "w") as fh:
            fh.write("[Controller]\nUserIndex = 0\n\n[Version]\nTimeDateStamp = 0x5F9B8F31\n"
                     "SizeOfImage = 0x00C3A000\nAddressOfEntryPoint = 0x00523664\n")
        exe = bytearray(0x200)
        exe[:2] = b"MZ"
        struct.pack_into("<I", exe, 0x3C, 0x80)
        exe[0x80:0x84] = b"PE\0\0"
        struct.pack_into("<I", exe, 0x88, 0x5F9B8F31)
        self.exe = exe
        self.size_at = 0x80 + 24 + 56

    def run_setup(self, size):
        import struct
        struct.pack_into("<I", self.exe, self.size_at, size)
        with open(os.path.join(self.launcher.cfg.instance_dir, "ll3.exe"), "wb") as fh:
            fh.write(self.exe)
        target = os.path.join(self.launcher.cfg.instance_dir, "SifacPatch.ini")
        if os.path.exists(target):
            os.remove(target)
        self.launcher._controller_setup({}, lambda *_a: None)
        return target

    def test_bigger_image(self):
        from idolarcade import sifacpatch
        target = self.run_setup(0xC3B000)
        doc = sifacpatch.IniDocument.load(target)
        self.assertEqual(doc.get("Version", "SizeOfImage"), "0x00C3B000")
        self.assertEqual(doc.get("Version", "AddressOfEntryPoint"), "0x00523664")
        own = sifacpatch.IniDocument.load(self.launcher.loader.ini_path)
        self.assertEqual(own.get("Version", "SizeOfImage"), "0x00C3A000")

    def test_unchanged_image(self):
        self.assertFalse(os.path.exists(self.run_setup(0xC3A000)))


if __name__ == "__main__":
    unittest.main()
