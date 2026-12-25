import io
import os
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idolarcade import mods, pac, texture  # noqa: E402
from tests.helpers import make_arc, make_btx  # noqa: E402


def gradient(w, h, alpha=True):
    px = bytearray()
    for y in range(h):
        for x in range(w):
            px += bytes((x * 255 // max(1, w - 1), y * 255 // max(1, h - 1), (x + y) * 127 // max(1, w + h - 2),
                         (255 - x * 200 // max(1, w - 1)) if alpha else 255))
    return px


def psnr(a, b):
    import math
    mse = sum((x - y) ** 2 for x, y in zip(a, b)) / len(a)
    return 99.0 if mse == 0 else 10 * math.log10(255 * 255 / mse)


class PacTest(unittest.TestCase):
    def test_roundtrip_identical(self):
        data = make_arc([("bin", "a.pac", b"hello", None), ("tex", "b", b"x" * 1000, "zlib"),
                         ("mot", "c", b"y" * 5000, "lzma")])
        arc = pac.Archive(data)
        self.assertEqual(arc.to_bytes(), data)
        self.assertEqual(arc.content(arc.get("c")), b"y" * 5000)
        self.assertEqual(arc.get("b").compression_name, "zlib")

    def test_patch_nested_compressed(self):
        inner = make_arc([("tex", "img", b"old", "zlib"), ("tex", "keep", b"k", None)])
        outer = make_arc([("bin", "texture.pac", inner, "lzma"), ("bin", "other", b"o", None)])
        node = pac.PatchNode()
        node.add(["texture.pac", "img"], lambda orig: b"new content")
        out = pac.apply_patches(outer, node)
        arc = pac.Archive(out)
        self.assertEqual(arc.get("texture.pac").compression_name, "lzma")
        child = arc.child(arc.get("texture.pac"))
        self.assertEqual(child.content(child.get("img")), b"new content")
        self.assertEqual(child.get("img").compression_name, "zlib")
        self.assertEqual(child.content(child.get("keep")), b"k")
        self.assertEqual(arc.content(arc.get("other")), b"o")

    def test_whole_file_cmp(self):
        raw = pac.compress(make_arc([("bin", "x", b"1", None)]), "lzma")
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, "a.pac"), os.path.join(d, "b.pac")
            with open(src, "wb") as fh:
                fh.write(raw)
            self.assertTrue(pac.is_pac_file(src))
            node = pac.PatchNode()
            node.add(["x"], lambda o: b"2")
            pac.patch_file(src, node, dst)
            with pac.PacFile(dst) as pf:
                self.assertEqual(pf.compression, "lzma")
                self.assertEqual(pf.archive.content(pf.archive.get("x")), b"2")

    def test_duplicate_names_get_unique_keys(self):
        arc = pac.Archive(make_arc([("mot", "walk", b"1", None), ("mtd", "walk", b"2", None),
                                    ("mot", "run", b"3", None)]))
        self.assertEqual([e.key for e in arc], ["walk@mot", "walk@mtd", "run"])

    def test_missing_entry_is_an_error(self):
        node = pac.PatchNode()
        node.add(["nope"], lambda o: b"")
        with self.assertRaises(pac.PacError):
            pac.apply_patches(make_arc([("bin", "x", b"1", None)]), node)

    def test_filename_escaping(self):
        for key in ["a:b", "x?.pac", "trail.", "50%", "plain_name.pac", "step!zero"]:
            fn = pac.key_to_filename(key)
            self.assertFalse(any(c in fn for c in '<>:"/\\|?*'))
            self.assertEqual(pac.filename_to_key(fn), key)


class TextureTest(unittest.TestCase):
    def roundtrip(self, fmt, min_psnr, w=64, h=48, alpha=True):
        px = gradient(w, h, alpha)
        tmpl = make_btx(fmt, w, h, texture.encode_level(fmt, w, h, px))
        out = texture.rgba_to_btx(tmpl, w, h, px)
        w2, h2, back = texture.decode_btx(out)
        self.assertEqual((w2, h2), (w, h))
        if fmt == 0x10:
            px = bytearray(b for i in range(0, len(px), 4) for b in (px[i], px[i], px[i], 255))
        if fmt in (0x01, 0x07):
            px = bytearray(b if i % 4 != 3 else 255 for i, b in enumerate(px))
        self.assertGreater(psnr(px, back), min_psnr)
        # DDS round trip is lossless
        self.assertEqual(texture.dds_to_btx(out, texture.btx_to_dds(out)), out)

    def test_bgra8(self):
        self.roundtrip(0x00, 98)

    def test_bgr8(self):
        self.roundtrip(0x01, 98, alpha=False)

    def test_r8(self):
        self.roundtrip(0x10, 98)

    def test_bc1(self):
        self.roundtrip(0x07, 32, alpha=False)

    def test_bc3(self):
        self.roundtrip(0x09, 32)

    def test_bc7(self):
        self.roundtrip(0x0D, 38)

    def test_mipmaps_kept(self):
        w, h = 32, 32
        px = gradient(w, h)
        levels = b"".join(texture.encode_level(0x0D, mw, mh, texture.downsample(w, h, px)[2] if i else px)
                          for i, (mw, mh) in enumerate(texture.mip_dims(w, h, 2)))
        tmpl = make_btx(0x0D, w, h, levels, mips=2)
        out = texture.rgba_to_btx(tmpl, w, h, px)
        info = texture.BtxInfo(out)
        self.assertEqual(info.mips, 2)
        self.assertEqual(len(info.pixels), 16 * 64 + 16 * 16)

    def test_png_pure_python(self):
        saved = texture._PILImage
        texture._PILImage = None
        try:
            px = gradient(9, 7)
            w, h, back = texture.read_png(texture.write_png(9, 7, px))
            self.assertEqual((w, h, bytes(back)), (9, 7, bytes(px)))
            # a hand-made RGB PNG using Sub/Up/Average/Paeth filters
            rows, prev, raw = [], bytearray(9), bytearray()
            src = [bytearray(gradient(3, 4, False)[y * 12:(y + 1) * 12]) for y in range(4)]
            for y, row in enumerate(src):
                rgb = bytearray(b for i, b in enumerate(row) if i % 4 != 3)
                ftype = y + 1
                enc = bytearray()
                for i, v in enumerate(rgb):
                    a = rgb[i - 3] if i >= 3 else 0
                    b = prev[i]
                    c = prev[i - 3] if i >= 3 else 0
                    if ftype == 1:
                        p = a
                    elif ftype == 2:
                        p = b
                    elif ftype == 3:
                        p = (a + b) >> 1
                    else:
                        pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                        p = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                    enc.append((v - p) & 255)
                raw += bytes((ftype,)) + enc
                prev = rgb

            def chunk(t, body):
                return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body))
            png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 3, 4, 8, 2, 0, 0, 0))
                   + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b""))
            w, h, back = texture.read_png(png)
            self.assertEqual(bytes(back), bytes(b"".join(src)))
        finally:
            texture._PILImage = saved

    def test_mod_png_replaces_texture_entry(self):
        w, h = 8, 8
        tmpl = make_btx(0x00, w, h, bytes(w * h * 4))
        arc = make_arc([("tex", "img_1", tmpl, None)])
        with tempfile.TemporaryDirectory() as d:
            png_path = os.path.join(d, "img_1.png")
            with open(png_path, "wb") as fh:
                fh.write(texture.write_png(w, h, bytes([10, 20, 30, 255]) * (w * h)))
            node = pac.PatchNode()
            node.add(["img_1.png"], mods.FileSource(png_path, "test"))
            out = pac.Archive(pac.apply_patches(arc, node))
            _w, _h, px = texture.decode_btx(out.content(out.get("img_1")))
            self.assertEqual(bytes(px[:4]), bytes([10, 20, 30, 255]))


class ModImportTest(unittest.TestCase):
    def test_detect_root_strips_wrappers(self):
        members = ["MyMod v2/readme.txt", "MyMod v2/files/ui/ui_title.pac/texture.pac/a.png",
                   "MyMod v2/files/ui/other.pac"]
        self.assertEqual(mods.detect_root(members), "MyMod v2/files/")
        self.assertEqual(mods.detect_root(["SifacPatch\\winhttp.dll", "SifacPatch\\SifacPatch.ini"]),
                         "SifacPatch/")

    def test_zip_import_rejects_traversal(self):
        import zipfile
        with tempfile.TemporaryDirectory() as d:
            z = os.path.join(d, "evil.zip")
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("ui/../../escape.txt", b"x")
            lib = mods.ModLibrary(os.path.join(d, "mods"), [])
            with self.assertRaises(mods.ModError):
                lib.import_path(z)
            self.assertFalse(os.path.exists(os.path.join(d, "escape.txt")))


if __name__ == "__main__":
    unittest.main()
