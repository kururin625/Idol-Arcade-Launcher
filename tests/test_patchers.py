"""Data tables, text edits (*.patch.json), exe patches and operator settings."""
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idolarcade import arcade_settings, blbn, instance, mods, pac, patchers  # noqa: E402
from tests.helpers import make_arc, make_blbn, make_messages, write  # noqa: E402


def table():
    return make_blbn({"s_title_0": "みほんのLIVE", "s_title_1": "Sample song 2", "s_artist": "Demo"},
                     ("s_music", 24, [[10, 2000, ("ptr", "s_title_0"), ("ptr", "s_artist")],
                                      [20, 9999, ("ptr", "s_title_1"), ("ptr", "s_artist")]]))


def rec_titles(t):
    c, rel, n = t.records("s_music", 24)
    return [t.string_at(struct.unpack_from("<Q", c.data, rel + i * 24 + 8)[0]) for i in range(n)]


class BlbnTest(unittest.TestCase):
    def test_round_trip_is_identical(self):
        data = table()
        self.assertEqual(blbn.load(data).to_bytes(), data)

    def test_string_edits_move_pointers(self):
        t = blbn.load(table())
        t.set_string("s_title_0", "Sample song one, renamed to a much longer title")
        t.set_string("s_artist", "")
        t2 = blbn.load(t.to_bytes())
        self.assertEqual(t2.get_string("s_title_0"), "Sample song one, renamed to a much longer title")
        self.assertEqual(t2.get_string("s_title_1"), "Sample song 2")
        self.assertEqual(t2.get_string("s_artist"), "")
        self.assertEqual(rec_titles(t2), ["Sample song one, renamed to a much longer title",
                                          "Sample song 2"])
        self.assertEqual(t2.symbol("s_title_0").size, len("Sample song one, renamed to a much longer title") + 1)
        # rebuilding the rebuilt table changes nothing
        out = t2.to_bytes()
        self.assertEqual(blbn.load(out).to_bytes(), out)

    def test_fields(self):
        t = blbn.load(table())
        self.assertEqual(t.get_field("s_music", 24, 1, 1), 9999)
        t.set_field("s_music", 24, 1, 1, 2000)
        with self.assertRaises(blbn.BlbnError):
            t.set_field("s_music", 24, 0, 2, 0)        # a pointer
        with self.assertRaises(blbn.BlbnError):
            t.get_field("s_music", 24, 2, 0)           # out of range
        self.assertEqual(blbn.load(t.to_bytes()).get_field("s_music", 24, 1, 1), 2000)

    def test_records_rule(self):
        out = patchers.apply_spec(table(), {"records": [
            {"symbol": "s_music", "stride": 24, "where": {"1": 9999}, "set": {"1": 2000}}],
            "strings": {"s_title_1": "SH"}}, "t")
        t = blbn.load(out)
        self.assertEqual([t.get_field("s_music", 24, i, 1) for i in range(2)], [2000, 2000])
        self.assertEqual(rec_titles(t), ["みほんのLIVE", "SH"])

    def test_unknown_symbol(self):
        with self.assertRaises(patchers.PatchError):
            patchers.apply_spec(table(), {"strings": {"s_nope": "x"}}, "t")


class MessageTest(unittest.TestCase):
    def test_patch_messages(self):
        arc = make_messages(["", "ひとつめのサンプルです", "%d番目"])
        out = patchers.apply_spec(arc, {"messages": {"1": "Sample line 01", "2": "Song %d"}}, "m")
        self.assertEqual(patchers.read_messages(out), ["", "Sample line 01", "Song %d"])
        a = pac.Archive(out)
        raw = a.content(a.entries[1])
        self.assertEqual(struct.unpack_from("<HH", raw, 8), (14, 14))
        self.assertEqual(raw[-1:], b"\0")
        with self.assertRaises(patchers.PatchError):
            patchers.apply_spec(arc, {"messages": {"9": "x"}}, "m")


def iggy(*fields):
    data = bytearray(patchers.IGGY_MAGIC + b"\0" * 60)
    for f in fields:
        data += f.encode("utf-16-le") + b"\0\0" + b"\x11" * 6
    return bytes(data)


FIELD = ('<p align="center"><font face="みほんフォント B" size="40" color="#666666" '
         'letterSpacing="0.00" kerning="1"><b>サンプルのもじれつを</b></font></p>'
         '<p align="center"><font face="みほんフォント B" size="40" color="#666666" '
         'letterSpacing="0.00" kerning="1"><b>表示していません</b></font></p>')


class IggyTest(unittest.TestCase):
    def test_text_keeps_size_and_style(self):
        data = iggy(FIELD, '<p align="left"><font face="A" size="20">戻る</font></p>')
        out = patchers.apply_spec(data, {"texts": {"サンプルのもじれつを\n表示していません":
                                                   "This sample\nis not visible & more"}}, "i")
        self.assertEqual(len(out), len(data))
        (o1, n1, h1), (o2, n2, h2) = patchers.iggy_texts(out)
        self.assertEqual(n1, len(FIELD) * 2)
        self.assertEqual(patchers._html_to_plain(h1), "This sample\nis not visible & more")
        self.assertIn('face="みほんフォント B"', h1)
        self.assertIn("<b>", h1)
        self.assertEqual(patchers._html_to_plain(h2), "戻る")     # untouched
        self.assertEqual(out[-6:], b"\x11" * 6)

    def test_too_long(self):
        data = iggy('<p align="left"><font face="A" size="20">戻る</font></p>')
        patchers.take_warnings()
        out = patchers.apply_spec(data, {"texts": {"戻る": "Back to the previous screen, please"}}, "i")
        self.assertEqual(out, data)                      # skipped, file otherwise patched
        self.assertIn("too long", patchers.take_warnings()[0])


def fake_pe(stamp=0x5F9B8F31):
    data = bytearray(0x400)
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<HHI", data, 0x84, 0x8664, 1, stamp)
    struct.pack_into("<H", data, 0x80 + 20, 0xF0)           # optional header size
    opt = 0x98
    struct.pack_into("<H", data, opt, 0x20B)
    struct.pack_into("<Q", data, opt + 24, 0x140000000)
    sec = opt + 0xF0
    data[sec:sec + 8] = b".text\0\0\0"
    struct.pack_into("<IIII", data, sec + 8, 0x200, 0x1000, 0x200, 0x200)
    data[0x210:0x214] = b"\x74\x05\x90\x90"
    return bytes(data)


class ExeTest(unittest.TestCase):
    SPEC = {"pe_timestamp": "0x5F9B8F31",
            "patches": [{"va": "0x140001010", "original": "74 05", "patched": "EB 05"}]}

    def test_patch_and_idempotent(self):
        out = patchers.apply_spec(fake_pe(), self.SPEC, "e")
        self.assertEqual(out[0x210:0x212], b"\xeb\x05")
        self.assertEqual(patchers.apply_spec(out, self.SPEC, "e"), out)

    def test_wrong_build_is_refused(self):
        with self.assertRaises(patchers.PatchError):
            patchers.apply_spec(fake_pe(0x5BC944D8), self.SPEC, "e")
        spec = dict(self.SPEC, patches=[{"va": "0x140001010", "original": "90 90", "patched": "EB 05"}])
        with self.assertRaises(patchers.PatchError):
            patchers.apply_spec(fake_pe(), spec, "e")


class SharedBlockArchiveTest(unittest.TestCase):
    def test_entries_sharing_a_block(self):
        data = make_arc([("efx", "fx", b"F" * 40, None), ("mdl", "wing", b"W" * 30, None),
                         ("mdl", "wing", b"", None)], share={2: 1})
        b = pac.Archive(data)
        self.assertEqual(len(b.entries), 3)
        self.assertEqual(len(b.block_offsets), 2)
        self.assertEqual(b.content(b.entries[2]), b"W" * 30)
        self.assertEqual(b.to_bytes(), data)
        c = pac.Archive(b.to_bytes({1: b"X" * 50}))
        self.assertEqual(c.content(c.entries[2]), b"X" * 50)
        with self.assertRaises(pac.PacError):
            b.to_bytes({1: b"X", 2: b"Y"})


class ModEditsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="idolarcade-test-")
        self.game = os.path.join(self.tmp, "game")
        write(os.path.join(self.game, "ll3.exe"), fake_pe())
        msgs = make_messages(["", "ひとつめのサンプルです", "ふたつめのサンプルです"])
        inner = make_arc([("pac", "", msgs, None)])
        common = make_arc([("bin", "message.pac", inner, "zlib"), ("bin", "live_datas.bin", table(), None)])
        write(os.path.join(self.game, "common", "common.pac"), common)
        self.data = os.path.join(self.tmp, "data")
        self.lib = mods.ModLibrary(os.path.join(self.data, "mods"), [])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def mod(self, name, files):
        src = os.path.join(self.tmp, "src", name)
        for rel, spec in files.items():
            write(os.path.join(src, *rel.split("/")), json.dumps(spec).encode())
        write(os.path.join(src, "mod.json"), json.dumps({"name": name}).encode())
        return self.lib.import_path(src, self.game)

    def build(self):
        return instance.build(self.game, os.path.join(self.data, "instance"), os.path.join(self.data, "cache"),
                              loader_files=[], mods=self.lib.enabled(), skip_paths=[], log=lambda m: None)

    def test_two_mods_edit_the_same_archive(self):
        self.mod("A", {"common/common.pac/message.pac/#0.patch.json": {"messages": {"1": "Sample line 01"}},
                       "ll3.exe.patch.json": ExeTest.SPEC})
        self.mod("B", {"common/common.pac/message.pac/#0.patch.json": {"messages": {"2": "Second sample"}},
                       "common/common.pac/live_datas.bin.patch.json": {"strings": {"s_title_0": "Mihon no LIVE"}}})
        res = self.build()
        self.assertEqual(res.warnings, [])
        inst = os.path.join(self.data, "instance")
        with pac.PacFile(os.path.join(inst, "common", "common.pac")) as pf:
            a = pf.archive
            m = a.child(a.get("message.pac"))
            self.assertEqual(patchers.read_messages(m.content(m.entries[0])),
                             ["", "Sample line 01", "Second sample"])
            self.assertEqual(blbn.load(a.content(a.get("live_datas.bin"))).get_string("s_title_0"),
                             "Mihon no LIVE")
        with open(os.path.join(inst, "ll3.exe"), "rb") as fh:
            self.assertEqual(fh.read()[0x210:0x212], b"\xeb\x05")
        with open(os.path.join(self.game, "ll3.exe"), "rb") as fh:          # original untouched
            self.assertEqual(fh.read()[0x210:0x212], b"\x74\x05")

    def test_bad_edit_is_reported_not_fatal(self):
        self.mod("A", {"common/common.pac/message.pac/#0.patch.json": {"messages": {"99": "x"}}})
        res = self.build()
        self.assertTrue(any("99" in w for w in res.warnings))


class ArcadeSettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="idolarcade-test-")

        class Cfg(dict):
            data_dir = self.tmp
            drive_d = os.path.join(self.tmp, "drive_d")
        self.cfg = Cfg(windows_subst_d=False)
        self.file = os.path.join(self.cfg.drive_d, "LL3", "setting.dat")
        write(self.file, json.dumps({"sys": [0, 0, 0], "event": [1]}).encode())

        class M:
            name = "Coins"
            folder = os.path.join(self.tmp, "mod")
        self.mod = M
        write(os.path.join(M.folder, "arcade_settings.json"),
              json.dumps({"setting.dat": {"sys.1": 1}}).encode())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def read(self):
        with open(self.file) as fh:
            return json.load(fh)

    def test_apply_and_restore(self):
        self.assertEqual(arcade_settings.apply(self.cfg, [self.mod], lambda m: None), [])
        self.assertEqual(self.read()["sys"], [0, 1, 0])
        self.assertEqual(self.read()["event"], [1])
        arcade_settings.apply(self.cfg, [], lambda m: None)            # mod turned off
        self.assertEqual(self.read()["sys"], [0, 0, 0])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, arcade_settings.STATE_FILE)))

    def test_defaults_when_missing(self):
        os.remove(self.file)
        write(os.path.join(self.mod.folder, "arcade_settings.json"),
              json.dumps({"setting.dat": {"sys.1": 1},
                          "_defaults": {"setting.dat": {"sys": [0, 0, 0]}}}).encode())
        arcade_settings.apply(self.cfg, [self.mod], lambda m: None)
        self.assertEqual(self.read()["sys"], [0, 1, 0])

    def test_unknown_key_warns(self):
        write(os.path.join(self.mod.folder, "arcade_settings.json"),
              json.dumps({"setting.dat": {"sys.9": 1}}).encode())
        self.assertTrue(arcade_settings.apply(self.cfg, [self.mod], lambda m: None))


if __name__ == "__main__":
    unittest.main()
