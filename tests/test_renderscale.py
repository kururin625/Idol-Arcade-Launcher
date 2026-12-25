import json
import os
import struct
import tempfile
import unittest

from idolarcade import framerate, menucontrols, renderscale
from idolarcade import renderscale_code as rc


def _ini(w, h):
    return lambda section, key: {"Width": str(w), "Height": str(h)}.get(key) if section == "Display" else None


class RenderScaleTest(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(renderscale.normalize("2560x1440"), "2560x1440")
        self.assertEqual(renderscale.normalize("3840 × 2160"), "3840x2160")
        self.assertEqual(renderscale.normalize("1920x1080"), "native")
        self.assertEqual(renderscale.normalize("Same as window size"), "window")
        self.assertEqual(renderscale.normalize("nonsense"), "native")
        self.assertEqual(renderscale.normalize("100x100"), "640x360")      # the smallest
        self.assertEqual(renderscale.normalize("99999x1"), "native")

    def test_sizes_are_16_9_with_even_sides(self):
        for typed in ("1366x768", "2000x1000", "1601x900", "7000x1"):
            size = renderscale.parse(typed)
            if size is None:
                continue
            w, h = size
            self.assertEqual(w * 9, h * 16)
            self.assertEqual((w % 2, h % 2, (h // 2) % 1), (0, 0, 0))

    def test_window_follows_the_ini(self):
        self.assertEqual(renderscale.resolve("window", _ini(2560, 1440)), (2560, 1440))
        self.assertIsNone(renderscale.resolve("window", _ini(1920, 1080)))
        self.assertIsNone(renderscale.resolve("window", None))

    def test_config_block(self):
        block = renderscale.config_block(2560, 1440)
        whf, whh, fw, fh, hw, hh, kx, ky = struct.unpack("<IIIIIIff", block)
        self.assertEqual((whf, whh), ((1440 << 16) | 2560, (720 << 16) | 1280))
        self.assertEqual((fw, fh, hw, hh), (2560, 1440, 1280, 720))
        self.assertAlmostEqual(kx, 2560 / 1920)
        self.assertAlmostEqual(ky, 1440 / 1080)

    def test_hooks_jump_into_the_code(self):
        sec = renderscale.spec(3840, 2160)["sections"][0]
        code = bytes.fromhex(sec["data"].replace(" ", ""))
        self.assertLessEqual(len(code), int(sec["size"], 16))
        self.assertEqual(code[0x20:], rc.CODE[0x20:])
        for p in sec["patches"]:
            new = bytes.fromhex(p["patched"])
            self.assertEqual(len(new), len(bytes.fromhex(p["original"])))
            dest = int(p["va"], 16) + 5 + struct.unpack("<i", new[1:5])[0]
            self.assertTrue(rc.BASE + 0x40 <= dest < rc.END_OF_CODE, p["va"])

    def test_no_overlap_with_other_built_ins(self):
        ours = renderscale.spec(2560, 1440)["sections"][0]
        others = [framerate.spec(144)["sections"][0],
                  menucontrols.spec(menucontrols.bindings(None))["sections"][0]]

        def span(sec):
            va = int(sec["va"], 16)
            return va, va + int(sec["size"], 16)

        def patch_spans(sec):
            return [(int(p["va"], 16), int(p["va"], 16) + len(bytes.fromhex(p["original"]))) for p in sec["patches"]]

        a0, a1 = span(ours)
        for other in others:
            b0, b1 = span(other)
            self.assertTrue(a1 <= b0 or b1 <= a0)
            for x0, x1 in patch_spans(ours):
                for y0, y1 in patch_spans(other):
                    self.assertTrue(x1 <= y0 or y1 <= x0, hex(x0))

    def test_write_mod(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = renderscale.write_mod(tmp, "2560x1440")
            with open(os.path.join(folder, "mod.json"), encoding="utf-8") as fh:
                meta = json.load(fh)
            self.assertEqual(meta["author"], "kururin625")
            self.assertIn("2560x1440", meta["name"])
            self.assertIsNone(renderscale.write_mod(tmp, "native"))
            self.assertFalse(os.path.exists(os.path.join(folder, "ll3.exe.patch.json")))


if __name__ == "__main__":
    unittest.main()
