import json
import os
import struct
import tempfile
import unittest

from idolarcade import framerate, menucontrols
from idolarcade import menucontrols_code as mc


def _ini(values):
    return lambda section, key: values.get(key) if section == "Input" else None


class MenuControlsTest(unittest.TestCase):
    def test_default_bindings(self):
        keys = menucontrols.bindings(None)
        self.assertEqual([keys["Rhythm%d" % i] for i in range(1, 10)],
                         [0x41, 0x53, 0x44, 0x46, 0x20, 0x4A, 0x4B, 0x4C, 0xBA])
        self.assertEqual((keys["Decision"], keys["Cancel"]), (0x0D, 0x1B))

    def test_bindings_follow_the_ini(self):
        keys = menucontrols.bindings(_ini({"Rhythm1": "q", "Decision": "Space"}))
        self.assertEqual(keys["Rhythm1"], 0x51)
        self.assertEqual(keys["Decision"], 0x20)
        self.assertEqual(keys["Rhythm2"], 0x53)            # not in the ini: the default

    def test_config_block(self):
        block = menucontrols.config_block(menucontrols.bindings(None))
        self.assertEqual(block[0:9], bytes([0x41, 0x53, 0x44, 0x46, 0x20, 0x4A, 0x4B, 0x4C, 0xBA]))
        self.assertEqual(block[9:11], bytes([0x0D, 0x1B]))
        # A, D, S move around menus, so they must not also press buttons 1-3 there
        self.assertEqual(set(block[0x10:0x18]) - {0}, {0x41, 0x44, 0x53})

    def test_unbound_navigation_keys_are_not_hidden(self):
        keys = menucontrols.bindings(_ini({"Rhythm1": "z", "Rhythm2": "x", "Rhythm3": "c"}))
        block = menucontrols.config_block(keys)
        self.assertEqual(set(block[0x10:0x18]) - {0}, set())

    def test_hooks_jump_into_the_code(self):
        sec = menucontrols.spec(menucontrols.bindings(None))["sections"][0]
        code = bytes.fromhex(sec["data"])
        self.assertEqual(int(sec["va"], 16), mc.BASE)
        self.assertLessEqual(len(code), int(sec["size"], 16))
        self.assertEqual(code[0x18:], mc.CODE[0x18:])
        for p in sec["patches"]:
            new = bytes.fromhex(p["patched"])
            self.assertEqual(len(new), len(bytes.fromhex(p["original"])))
            self.assertEqual(new[0], 0xE9)
            dest = int(p["va"], 16) + 5 + struct.unpack("<i", new[1:5])[0]
            self.assertTrue(mc.BASE + 0x100 <= dest < mc.END_OF_CODE)

    def test_no_overlap_with_frame_rate(self):
        ours = menucontrols.spec(menucontrols.bindings(None))["sections"][0]
        fps = framerate.spec(144)["sections"][0]
        a0, a1 = int(ours["va"], 16), int(ours["va"], 16) + int(ours["size"], 16)
        b0, b1 = int(fps["va"], 16), int(fps["va"], 16) + int(fps["size"], 16)
        self.assertTrue(a1 <= b0 or b1 <= a0)

        def spans(patches):
            out = []
            for p in patches:
                va = int(p["va"], 16)
                out.append((va, va + len(bytes.fromhex(p["original"]))))
            return out

        fps_patches = fps["patches"] + framerate.spec(144).get("patches", [])
        for x0, x1 in spans(ours["patches"]):
            for y0, y1 in spans(fps_patches):
                self.assertTrue(x1 <= y0 or y1 <= x0, hex(x0))

    def test_write_mod(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = menucontrols.write_mod(tmp, True, None)
            with open(os.path.join(folder, "mod.json"), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["author"], "kururin625")
            self.assertTrue(os.path.isfile(os.path.join(folder, "ll3.exe.patch.json")))
            self.assertIsNone(menucontrols.write_mod(tmp, False, None))
            self.assertFalse(os.path.exists(os.path.join(folder, "ll3.exe.patch.json")))


if __name__ == "__main__":
    unittest.main()
