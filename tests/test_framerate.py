import json
import os
import struct
import tempfile
import unittest

from idolarcade import framerate, patchers


def _fake_exe() -> bytearray:
    """A minimal 64-bit PE whose bytes at every patched address match the game's."""
    image = 0x800000
    data = bytearray(image)
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<HH", data, 0x84, 0x8664, 1)                 # machine, 1 section
    struct.pack_into("<H", data, 0x94, 0xF0)                       # optional header size
    opt = 0x98
    struct.pack_into("<H", data, opt, 0x20B)                       # PE32+
    struct.pack_into("<Q", data, opt + 24, 0x140000000)            # image base
    struct.pack_into("<II", data, opt + 32, 0x1000, 0x200)         # alignments
    struct.pack_into("<I", data, opt + 56, 0xC50000)               # size of image
    struct.pack_into("<I", data, opt + 60, 0x400)                  # size of headers
    struct.pack_into("<I", data, opt + 108, 16)                    # data directories
    sec = opt + 0xF0
    data[sec:sec + 8] = b".text\0\0\0"
    struct.pack_into("<IIII", data, sec + 8, 0xC00000, 0x1000, image - 0x1000, 0x1000)
    struct.pack_into("<I", data, sec + 36, 0x60000020)
    return data


class FrameRateTest(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(framerate.normalize(144), 144)
        self.assertEqual(framerate.normalize("75"), 75)
        self.assertEqual(framerate.normalize(0), framerate.UNLIMITED)
        self.assertEqual(framerate.normalize(5), framerate.MIN_FPS)
        self.assertEqual(framerate.normalize(99999), framerate.MAX_FPS)
        self.assertEqual(framerate.normalize("fast"), framerate.DEFAULT)

    def test_cap_is_in_the_limiter(self):
        for fps, cap in ((30, 30), (144, 144), (framerate.UNLIMITED, framerate.UNLIMITED_FPS)):
            limiter = framerate.spec(fps)["patches"][0]
            self.assertEqual(limiter["va"], "0x140264c97")
            self.assertEqual(bytes.fromhex(limiter["patched"]), b"\xb9" + struct.pack("<I", cap) + b"\x90" * 4)

    def test_jumps_land_in_the_section(self):
        spec = framerate.spec(120)
        sec = spec["sections"][0]
        code = bytes.fromhex(sec["data"])
        self.assertLess(len(code), 0x800)                          # the wrapper state lives at +0x800
        for p in sec["patches"]:
            new = bytes.fromhex(p["patched"])
            self.assertEqual(len(new), len(bytes.fromhex(p["original"])))
            if new[0] in (0xE9, 0xE8):                             # jmp / call rel32 into the section
                dest = int(p["va"], 16) + 5 + struct.unpack("<i", new[1:5])[0]
                self.assertTrue(framerate.SECTION_VA <= dest < framerate.SECTION_VA + len(code))
            else:                                                  # a vtable slot pointing at a wrapper
                dest = struct.unpack("<Q", new)[0]
                self.assertTrue(framerate.SECTION_VA <= dest < framerate.SECTION_VA + len(code))

    def test_countdowns_count_steps(self):
        sec = framerate.spec(300)["sections"][0]
        code = bytes.fromhex(sec["data"])
        game = {p["va"]: p for p in sec["patches"]}
        for va, store, _what in framerate.COUNTDOWNS:
            p = game[hex(va)]
            self.assertEqual(bytes.fromhex(p["original"]), b"\xff\xc8" + bytes.fromhex(store))
            new = bytes.fromhex(p["patched"])
            self.assertEqual(new[0], 0xE8)
            self.assertEqual(set(new[5:]), set(b"\x90") if new[5:] else set())
            cave = va + 5 + struct.unpack("<i", new[1:5])[0] - framerate.SECTION_VA
            body = code[cave:cave + 5 + len(bytes.fromhex(store)) + 1]
            self.assertEqual(body[0], 0xE8)                               # call sub_steps
            self.assertEqual(body[5:], bytes.fromhex(store) + b"\xc3")   # the store, ret
            sub = cave + 5 + struct.unpack("<i", body[1:5])[0]
            self.assertEqual(code[sub:sub + 3], bytes.fromhex("51 52 50"))

    def test_notes_are_placed_by_time(self):
        sec = framerate.spec(240)["sections"][0]
        code = bytes.fromhex(sec["data"])
        patch = [p for p in sec["patches"] if int(p["va"], 16) == framerate.NOTE_UPDATE][0]
        new = bytes.fromhex(patch["patched"])
        cave = framerate.NOTE_UPDATE + 5 + struct.unpack("<i", new[1:5])[0]
        body = code[cave - framerate.SECTION_VA:]
        self.assertEqual(body[:5], bytes.fromhex("44 89 e0 29 d8"))      # hit - appear
        # both ways out (the new sum and the old step) go back to the same place
        backs = []
        for i in range(0, 0x50):
            if body[i] == 0xE9:
                backs.append(cave + i + 5 + struct.unpack("<i", body[i + 1:i + 5])[0])
            if len(backs) == 2:
                break
        self.assertEqual(backs, [framerate.NOTE_UPDATE_BACK] * 2)
        self.assertIn(bytes.fromhex(patch["original"]), body)            # the old step is kept

    def test_window_matches_the_game_at_60(self):
        lo = 16667 - (16667 * framerate.WINDOW >> 24)
        hi = 16667 + (16667 * framerate.WINDOW >> 24)
        self.assertLessEqual(abs(lo - 0x3D32), 2)
        self.assertLessEqual(abs(hi - 0x4502), 2)

    def test_spec_applies_to_the_exe(self):
        data = _fake_exe()
        spec = framerate.spec(144)
        for p in spec["patches"] + spec["sections"][0]["patches"]:
            va = int(p["va"], 16) - 0x140000000
            data[va:va + len(bytes.fromhex(p["original"]))] = bytes.fromhex(p["original"])
        out = patchers.apply_spec(bytes(data), spec, "ll3.exe")
        self.assertEqual(out[0x264C97:0x264C9C], b"\xb9" + struct.pack("<I", 144))
        self.assertIn(b".fps", out[:0x400])

    def test_write_mod(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(framerate.write_mod(d, 60))
            folder = framerate.write_mod(d, 144)
            with open(os.path.join(folder, "ll3.exe.patch.json")) as fh:
                self.assertEqual(json.load(fh), json.loads(json.dumps(framerate.spec(144))))
            with open(os.path.join(folder, "mod.json")) as fh:
                self.assertEqual(json.load(fh)["author"], "kururin625")
            self.assertIsNone(framerate.write_mod(d, 60))           # back to 60: the patch is removed
            self.assertFalse(os.path.exists(os.path.join(folder, "ll3.exe.patch.json")))


if __name__ == "__main__":
    unittest.main()
