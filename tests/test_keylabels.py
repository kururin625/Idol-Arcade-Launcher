"""Button labels: bindings, controller detection, the label texture and new pac entries."""
import json
import os
import shutil
import tempfile
import unittest

from idolarcade import keylabels, mods, pac, texture

from .helpers import make_arc, make_btx, write

KEYCHRON = """I: Bus=0003 Vendor=3434 Product=0e20 Version=0111
N: Name="Keychron Keychron K2 HE"
H: Handlers=event9 js0
B: PROP=0
B: EV=1b
B: KEY=ffff00000000 0 0 0 0
B: ABS=3f
"""
XBOX = """I: Bus=0003 Vendor=045e Product=0b12 Version=0517
N: Name="Microsoft Xbox Series S|X Controller"
H: Handlers=event20 js1
B: EV=20000b
B: KEY=7cdb000000000000 0 0 0 0
"""
DUALSENSE = XBOX.replace("Vendor=045e", "Vendor=054c").replace("Microsoft Xbox Series S|X", "Sony DualSense")
STEAM_VIRTUAL = XBOX.replace("Vendor=045e", "Vendor=28de").replace("Microsoft Xbox Series S|X", "Steam Virtual Gamepad")
MOUSE = """I: Bus=0003 Vendor=046d Product=c547 Version=0111
N: Name="Logitech mouse"
H: Handlers=mouse2 event5
B: KEY=ffff0000 0 0 0 0
"""


def ini(values):
    return lambda section, key: values.get((section, key))


class BindingTests(unittest.TestCase):
    def test_keyboard_names(self):
        cases = {"a": "A", "Z": "Z", "5": "5", ";": "Semicolon", "'": "Apostrophe",
                 "Space": "Space", "F12": "F12", "0x60": "Numpad0", "0x6B": "NumpadAdd",
                 "None": None, "": None, "0": None}
        for value, name in cases.items():
            self.assertEqual(keylabels.icon_name("keyboard", value), name, value)

    def test_controller_names_kept(self):
        self.assertEqual(keylabels.icon_name("xbox", "LeftTrigger"), "LeftTrigger")
        self.assertIsNone(keylabels.icon_name("playstation", "None"))

    def test_bindings_use_the_right_section(self):
        values = {("Input", "Rhythm%d" % i): k for i, k in enumerate("asdf jkl;", 1)}
        values[("Input", "Rhythm5")] = "Space"
        values[("Controller", "Rhythm1")] = "LeftTrigger"
        get = ini(values)
        self.assertEqual(keylabels.bindings("keyboard", get),
                         ["A", "S", "D", "F", "Space", "J", "K", "L", "Semicolon"])
        self.assertEqual(keylabels.bindings("xbox", get)[0], "LeftTrigger")
        self.assertEqual(keylabels.bindings("xbox", get)[1], None)


class DetectTests(unittest.TestCase):
    def test_keyboard_joystick_is_not_a_controller(self):
        self.assertEqual(keylabels.linux_controllers(KEYCHRON + "\n" + MOUSE), [])

    def test_gamepads_found(self):
        text = "\n".join([KEYCHRON, XBOX, DUALSENSE])
        self.assertEqual(keylabels.linux_controllers(text), [0x045E, 0x054C])

    def test_family_priority(self):
        pick = keylabels.VENDOR_FAMILY
        # a pad plugged into a Steam Deck (or behind Steam's virtual pad) wins
        for vendors, want in (([0x28DE, 0x054C], "playstation"), ([0x28DE, 0x045E], "xbox"),
                              ([0x28DE], "steamdeck"), ([0x1234], "xbox")):
            fams = [pick.get(v, "xbox") for v in vendors]
            got = next(f for f in ("playstation", "xbox", "steamdeck") if f in fams)
            self.assertEqual(got, want, vendors)

    def test_choose_family(self):
        on = ini({("Controller", "Enabled"): "true"})
        off = ini({("Controller", "Enabled"): "false"})
        self.assertEqual(keylabels.choose_family("auto", on, detect=lambda: "playstation"), "playstation")
        self.assertEqual(keylabels.choose_family("auto", on, detect=lambda: None), "keyboard")
        self.assertEqual(keylabels.choose_family("auto", off, detect=lambda: "xbox"), "keyboard")
        self.assertEqual(keylabels.choose_family("steamdeck", off, detect=lambda: None), "steamdeck")


def solid_png(w, h, rgba):
    return texture.write_png(w, h, bytes(rgba) * (w * h))


class AtlasTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        write(os.path.join(self.tmp, "keyboard", "A.png"), solid_png(4, 2, (255, 0, 0, 255)))
        write(os.path.join(self.tmp, "keyboard", "_unknown.png"), solid_png(2, 2, (0, 0, 255, 255)))

    def test_layout(self):
        png, missing = keylabels.build_atlas(self.tmp, [("keyboard", ["A", None, "Zed"])],
                                             (10, 8), [(5, 4), (5, 4), (2, 1)])
        self.assertEqual(missing, ["Zed"])
        w, h, px = texture.read_png(png)
        self.assertEqual((w, h), (30, 8))

        def at(x, y):
            return tuple(px[(y * w + x) * 4:(y * w + x) * 4 + 4])
        self.assertEqual(at(3, 3), (255, 0, 0, 255))      # A: 4x2 centred on (5,4) -> x 3..6, y 3..4
        self.assertEqual(at(6, 4), (255, 0, 0, 255))
        self.assertEqual(at(2, 3), (0, 0, 0, 0))
        self.assertEqual(at(15, 4), (0, 0, 0, 0))          # cell 1 is empty
        self.assertEqual(at(21, 0), (0, 0, 255, 255))      # unknown icon, centred on (2,1) of cell 2
        self.assertEqual(at(22, 1), (0, 0, 255, 255))

    def test_icons_clipped_to_the_texture(self):
        png, _ = keylabels.build_atlas(self.tmp, [("keyboard", ["A"])], (4, 2), [(0, 0)])
        w, h, px = texture.read_png(png)
        self.assertEqual((w, h), (4, 2))


class ModTests(unittest.TestCase):
    """A label mod adds a texture to a game archive; its icons are not deployed."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.game = os.path.join(self.tmp, "game")
        tex = make_btx(0x00, 8, 8, b"\x10" * 256, name="old")
        inner = make_arc([("tex", "old", tex, None)], "texture.pac")
        write(os.path.join(self.game, "ui", "ui.pac"), make_arc([("arc", "texture.pac", inner, None)], "ui.pac"))
        self.mod = os.path.join(self.tmp, "mods", "Labels")
        write(os.path.join(self.mod, "mod.json"), json.dumps({
            "name": "Labels",
            "key_labels": {"atlas": "ui/ui.pac/texture.pac/new_labels.png", "icons": "icons",
                           "cell": [4, 4], "centres": [[2, 2]] * 2}}).encode())
        write(os.path.join(self.mod, "icons", "keyboard", "A.png"), solid_png(2, 2, (255, 255, 255, 255)))
        write(os.path.join(self.mod, "icons", "keyboard", "B.png"), solid_png(2, 2, (0, 255, 0, 255)))

    def test_icons_not_deployed(self):
        self.assertEqual(mods.Mod(self.mod).files(), [])

    def test_texture_added(self):
        mod = mods.Mod(self.mod)
        plan = mods.resolve(self.game, [mod], keylabels.LabelPlan([("keyboard", ["A", "B"])]))
        self.assertEqual(plan.warnings, [])
        entry = plan.files["ui/ui.pac"]
        with open(entry[1], "rb") as fh:
            out = pac.apply_patches(fh.read(), entry[2])
        inner = pac.Archive(pac.Archive(out).content(pac.Archive(out).get("texture.pac")))
        self.assertEqual(sorted(e.name for e in inner.entries), ["new_labels", "old"])
        new = inner.get("new_labels")
        self.assertEqual(new.type_index, 1)
        self.assertEqual(texture.BtxInfo(inner.content(new)).width, 8)
        w, h, px = texture.decode_btx(inner.content(new))
        self.assertEqual(tuple(px[(1 * w + 5) * 4:(1 * w + 5) * 4 + 4]), (0, 255, 0, 255))
        self.assertEqual(inner.content(inner.get("old")), make_btx(0x00, 8, 8, b"\x10" * 256, name="old"))

    def test_without_labels_nothing_is_added(self):
        plan = mods.resolve(self.game, [mods.Mod(self.mod)])
        self.assertNotIn("ui/ui.pac", plan.files)

    def test_fingerprint_follows_bindings(self):
        spec = mods.Mod(self.mod).key_labels
        def fp(family, names):
            return keylabels.AtlasSource(self.mod, spec, keylabels.LabelPlan([(family, names)]),
                                         "Labels").fingerprint()
        a, b, c = fp("keyboard", ["A", "B"]), fp("keyboard", ["B", "A"]), fp("xbox", ["A", "B"])
        self.assertEqual(len({a, b, c}), 3)


class SwitchingTests(unittest.TestCase):
    """Labels that switch between keyboard and controller while playing."""

    INI = {("Input", "Rhythm%d" % i): k for i, k in enumerate("asdf", 1)}
    INI.update({("Input", "Rhythm5"): "Space", ("Input", "Rhythm9"): ";",
                ("Controller", "Rhythm1"): "LeftTrigger", ("Controller", "Rhythm5"): "X"})

    def get(self, section, key):
        return self.INI.get((section, key))

    def test_plan_with_controller(self):
        plan = keylabels.make_plan("auto", self.get, 1, detect=lambda: "playstation")
        self.assertEqual([f for f, _n in plan.rows], ["keyboard", "playstation"])
        self.assertEqual(plan.start, 1)
        self.assertEqual(plan.inputs(), bytes([0x41, 0x53, 0x44, 0x46, 0x20, 0, 0, 0, 0xBA, 1, 1]))

    def test_plan_without_controller_starts_on_keys(self):
        plan = keylabels.make_plan("auto", self.get, 0, steam=True, detect=lambda: None)
        self.assertEqual([f for f, _n in plan.rows], ["keyboard", "steamdeck"])
        self.assertEqual(plan.start, 0)
        plan = keylabels.make_plan("auto", self.get, None, detect=lambda: "xbox")
        self.assertEqual([f for f, _n in plan.rows], ["keyboard", "keyboard"])
        self.assertEqual(plan.inputs()[9], 255)

    def test_fixed_set(self):
        plan = keylabels.make_plan("xbox", self.get, 0, detect=lambda: None)
        self.assertEqual(plan.rows[0], plan.rows[1])
        self.assertEqual(plan.rows[0][0], "xbox")

    def test_two_textures(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        spec = {"atlas": "a.png", "atlas_controller": "b.png", "inputs": {"va": "0x1"}, "cell": [4, 4]}
        plan = keylabels.make_plan("auto", self.get, 0, detect=lambda: "xbox")
        self.assertTrue(keylabels.switches(spec))
        self.assertEqual(keylabels.AtlasSource(tmp, spec, plan, "L", 0).rows[0][0], "keyboard")
        self.assertEqual(keylabels.AtlasSource(tmp, spec, plan, "L", 1).rows[0][0], "xbox")
        self.assertFalse(keylabels.switches({"atlas": "a.png", "inputs": {"va": "0x1"}}))

    def test_two_row_atlas(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        write(os.path.join(tmp, "keyboard", "A.png"), solid_png(2, 2, (255, 0, 0, 255)))
        write(os.path.join(tmp, "xbox", "A.png"), solid_png(2, 2, (0, 255, 0, 255)))
        png, _ = keylabels.build_atlas(tmp, [("keyboard", ["A"]), ("xbox", ["A"])], (4, 4), [(2, 2)])
        w, h, px = texture.read_png(png)
        self.assertEqual((w, h), (4, 8))
        self.assertEqual(tuple(px[(2 * w + 2) * 4:(2 * w + 2) * 4 + 4]), (255, 0, 0, 255))
        self.assertEqual(tuple(px[(6 * w + 2) * 4:(6 * w + 2) * 4 + 4]), (0, 255, 0, 255))

    def test_vk_codes(self):
        from idolarcade import sifacpatch
        for value, code in (("a", 0x41), ("B", 0x42), ("7", 0x37), (";", 0xBA), ("Space", 0x20),
                            ("0x60", 0x60), ("65", 65), ("F12", 0x7B), ("None", 0), ("", 0)):
            self.assertEqual(sifacpatch.vk_code(value), code, value)


class SectionTests(unittest.TestCase):
    """ll3.exe.patch.json can add a code section."""

    def exe(self):
        import struct
        data = bytearray(0x600)
        data[:2] = b"MZ"
        struct.pack_into("<I", data, 0x3C, 0x80)
        data[0x80:0x84] = b"PE\0\0"
        struct.pack_into("<HHIIIHH", data, 0x84, 0x8664, 1, 0x1234, 0, 0, 0xF0, 0x22)
        opt = 0x98
        struct.pack_into("<H", data, opt, 0x20B)
        struct.pack_into("<Q", data, opt + 24, 0x140000000)
        struct.pack_into("<II", data, opt + 32, 0x1000, 0x200)
        struct.pack_into("<I", data, opt + 56, 0x2000)
        struct.pack_into("<I", data, opt + 60, 0x400)
        struct.pack_into("<8sIIIIIIHHI", data, opt + 0xF0, b".text", 0x100, 0x1000, 0x200, 0x400,
                         0, 0, 0, 0, 0x60000020)
        data[0x400:0x402] = b"\x90\x90"
        return bytes(data)

    def test_add_section_and_hook(self):
        from idolarcade import patchers
        spec = {"sections": [{"name": ".new", "va": "0x140002000", "size": "0x1000",
                              "characteristics": "0xe0000060", "data": "c3 aa",
                              "patches": [{"va": "0x140001000", "original": "90 90", "patched": "eb fe"}]}]}
        out = patchers.patch_exe(self.exe(), spec, "test")
        base, secs = patchers.pe_sections(out)
        self.assertEqual(secs[-1][:2], (0x2000, 0x1000))
        self.assertEqual(out[patchers.va_to_offset(out, 0x140002000):][:2], b"\xc3\xaa")
        self.assertEqual(out[0x400:0x402], b"\xeb\xfe")
        import struct
        self.assertEqual(struct.unpack_from("<I", out, 0x98 + 56)[0], 0x3000)
        again = patchers.patch_exe(out, spec, "test")
        self.assertEqual(again, out)
        out2 = patchers.write_at_va(out, 0x140002001, b"\x55", "test")
        self.assertEqual(out2[patchers.va_to_offset(out2, 0x140002000):][:2], b"\xc3\x55")

    def test_sections_in_any_order(self):
        from idolarcade import patchers
        low = {"sections": [{"name": ".low", "va": "0x140002000", "size": "0x1000", "data": "c3"}]}
        high = {"sections": [{"name": ".high", "va": "0x140004000", "size": "0x2000", "data": "cc"}]}
        a = patchers.patch_exe(patchers.patch_exe(self.exe(), low, "t"), high, "t")
        b = patchers.patch_exe(patchers.patch_exe(self.exe(), high, "t"), low, "t")
        for out in (a, b):
            base, secs = patchers.pe_sections(out)
            self.assertEqual([s[0] for s in secs], [0x1000, 0x2000, 0x4000])
            self.assertEqual(out[patchers.va_to_offset(out, 0x140002000)], 0xC3)
            self.assertEqual(out[patchers.va_to_offset(out, 0x140004000)], 0xCC)
            import struct
            self.assertEqual(struct.unpack_from("<I", out, 0x98 + 56)[0], 0x6000)
        squeeze = {"sections": [{"name": ".mid", "va": "0x140003000", "size": "0x2000", "data": "90"}]}
        with self.assertRaises(patchers.PatchError):
            patchers.patch_exe(b, squeeze, "t")

    def test_full_header_makes_room(self):
        """The game's header only has room for two more sections; the PE header is moved up."""
        import struct
        from idolarcade import patchers
        pe = 0x280      # like ll3.exe: a DOS stub and build stamp before the PE header
        data = bytearray(0x600)
        data[:2] = b"MZ"
        data[0x40:pe] = bytes(i & 0xFF for i in range(pe - 0x40))
        hdr = self.exe()
        data[pe:pe + 0x130] = hdr[0x80:0x80 + 0x130]
        struct.pack_into("<I", data, 0x3C, pe)
        data[0x400:0x402] = b"\x90\x90"
        exe = bytes(data)
        out = exe
        for i in range(4):
            out = patchers.patch_exe(out, {"sections": [
                {"name": ".s%d" % i, "va": hex(0x140002000 + 0x1000 * i), "data": "c3"}]}, "t")
        base, secs = patchers.pe_sections(out)
        self.assertEqual([s[0] for s in secs], [0x1000, 0x2000, 0x3000, 0x4000, 0x5000])
        self.assertEqual(struct.unpack_from("<I", out, 0x3C)[0], 0x40)
        self.assertEqual(out[0x400:0x600], exe[0x400:0x600])       # section data did not move
        self.assertEqual(patchers.pe_timestamp(out), 0x1234)
        for i in range(4):
            self.assertEqual(out[patchers.va_to_offset(out, 0x140002000 + 0x1000 * i)], 0xC3)
        off = {"patches": [{"offset": "0x400", "original": "90 90", "patched": "eb fe"}]}
        self.assertEqual(patchers.patch_exe(out, off, "t")[0x400:0x402], b"\xeb\xfe")
        # Applying the same sections again changes nothing.
        again = patchers.patch_exe(out, {"sections": [
            {"name": ".s0", "va": "0x140002000", "data": "c3"}]}, "t")
        self.assertEqual(again, out)

    def test_overlap_refused(self):
        from idolarcade import patchers
        spec = {"sections": [{"name": ".new", "va": "0x140001000", "data": "c3"}]}
        with self.assertRaises(patchers.PatchError):
            patchers.patch_exe(self.exe(), spec, "test")


class NameHashTests(unittest.TestCase):
    def test_known_names(self):
        # as stored in the game's archives
        self.assertEqual(pac.name_hash("ui_ingame_judgering_base"), 0x850528BC)
        self.assertEqual(pac.name_hash("ui_ingame_judgering_ring"), 0x850E576C)
        self.assertEqual(pac.name_hash("arrow_s_blue"), 0xBA75A28E)


if __name__ == "__main__":
    unittest.main()
