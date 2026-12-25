import json
import os
import struct
import tempfile
import unittest

from idolarcade import framerate, menucontrols, mousehide, quitscreen, renderscale
from idolarcade import mousehide_code as hc


def _spans(patches):
    out = []
    for p in patches:
        va = int(p["va"], 16)
        out.append((va, va + len(bytes.fromhex(p["original"]))))
    return out


class MouseHideTest(unittest.TestCase):
    def test_hook_calls_the_code(self):
        sec = mousehide.spec()["sections"][0]
        self.assertEqual(int(sec["va"], 16), hc.BASE)
        self.assertEqual(bytes.fromhex(sec["data"]), hc.CODE)   # off: the config byte is 0
        self.assertLessEqual(len(hc.CODE), int(sec["size"], 16))
        targets = set()
        for p in sec["patches"]:
            new = bytes.fromhex(p["patched"])
            self.assertEqual(len(new), len(bytes.fromhex(p["original"])))
            self.assertIn(new[0], (0xE8, 0xE9))
            targets.add(int(p["va"], 16) + 5 + struct.unpack("<i", new[1:5])[0])
        self.assertEqual(targets, {hc.FRAME_HOOK, hc.CTOR_HOOK, hc.DTOR_HOOK})

    def test_live_only_flag(self):
        off = bytes.fromhex(mousehide.spec(False)["sections"][0]["data"])
        on = bytes.fromhex(mousehide.spec(True)["sections"][0]["data"])
        at = hc.CFG_LIVE_ONLY - hc.BASE
        self.assertEqual((off[at], on[at]), (0, 1))
        self.assertEqual(off[at + 1:], on[at + 1:])

    def test_no_overlap_with_other_builtin_patches(self):
        ours = mousehide.spec()["sections"][0]
        others = [framerate.spec(144), renderscale.spec(2560, 1440), quitscreen.spec(),
                  menucontrols.spec(menucontrols.bindings(None))]
        a0 = int(ours["va"], 16)
        a1 = a0 + int(ours["size"], 16)
        for other in others:
            for sec in other["sections"]:
                b0 = int(sec["va"], 16)
                b1 = b0 + int(sec["size"], 16)
                self.assertTrue(a1 <= b0 or b1 <= a0, sec["name"])
                for x0, x1 in _spans(ours["patches"]):
                    for y0, y1 in _spans(sec["patches"] + other.get("patches", [])):
                        self.assertTrue(x1 <= y0 or y1 <= x0, hex(x0))

    def test_write_mod(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = mousehide.write_mod(tmp, True)
            with open(os.path.join(folder, "mod.json"), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["author"], "kururin625")
            self.assertTrue(os.path.isfile(os.path.join(folder, "ll3.exe.patch.json")))
            self.assertIsNone(mousehide.write_mod(tmp, False))
            self.assertFalse(os.path.exists(os.path.join(folder, "ll3.exe.patch.json")))


if __name__ == "__main__":
    unittest.main()
