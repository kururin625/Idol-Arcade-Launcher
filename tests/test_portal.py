import struct
import unittest
from unittest import mock

from idolarcade import portal


class WireFormatTest(unittest.TestCase):
    def roundtrip(self, sig, value):
        w = portal._Writer()
        w.write(sig, value)
        return portal._Reader(bytes(w.buf)).read(sig)

    def test_basic_types(self):
        self.assertEqual(self.roundtrip("u", 7), 7)
        self.assertEqual(self.roundtrip("s", "hello~"), "hello~")
        self.assertEqual(self.roundtrip("b", True), True)
        self.assertEqual(self.roundtrip("ay", list(b"/home\0")), b"/home\0")

    def test_response_body(self):
        # what the portal's Response signal carries: (u response, a{sv} results)
        w = portal._Writer()
        w.write("u", 0)
        w.write("a{sv}", {"uris": ("as", ["file:///home/user/My%20Mods/a.zip", "file:///tmp/b.zip"]),
                          "current_filter": ("(sa(us))", ("Zip files", [(0, "*.zip")]))})
        r = portal._Reader(bytes(w.buf))
        self.assertEqual(r.read("u"), 0)
        results = r.read("a{sv}")
        self.assertEqual(portal._uris_to_paths(results["uris"]), ["/home/user/My Mods/a.zip", "/tmp/b.zip"])
        self.assertEqual(results["current_filter"], ("Zip files", [(0, "*.zip")]))

    def test_alignment_follows_the_message_start(self):
        w = portal._Writer()
        w.write("y", 1)
        w.write("t", 2)                                  # 8-byte aligned
        self.assertEqual(len(w.buf), 16)
        self.assertEqual(struct.unpack_from("<Q", w.buf, 8)[0], 2)

    def test_split(self):
        self.assertEqual(portal._split("ssa{sv}"), ["s", "s", "a{sv}"])
        self.assertEqual(portal._split("a(sa(us))u"), ["a(sa(us))", "u"])

    def test_filters(self):
        self.assertEqual(portal._filters([("All files", ["*.*"]), ("Zip", ["*.zip"])]),
                         [("All files", [(0, "*")]), ("Zip", [(0, "*.zip")])])

    def test_no_bus_is_reported(self):
        with mock.patch.dict("os.environ", {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/bus"}):
            self.assertFalse(portal.available())


class FallbackTest(unittest.TestCase):
    def test_tk_dialog_off_linux(self):
        from idolarcade.gui import filedialogs
        with mock.patch.object(filedialogs, "_linux", return_value=False), \
                mock.patch.object(filedialogs._tk, "askdirectory", return_value="/x") as tk_dir:
            self.assertEqual(filedialogs.askdirectory(parent=None, title="t"), "/x")
            tk_dir.assert_called_once()

    def test_portal_answer_is_used(self):
        from idolarcade.gui import filedialogs
        with mock.patch.object(filedialogs, "_linux", return_value=True), \
                mock.patch.object(filedialogs, "_portal", return_value=["/a.zip", "/b.zip"]), \
                mock.patch.object(filedialogs._tk, "askopenfilenames") as tk_files:
            self.assertEqual(filedialogs.askopenfilenames(parent=None, title="t"), ("/a.zip", "/b.zip"))
            tk_files.assert_not_called()

    def test_save_adds_the_default_extension(self):
        from idolarcade.gui import filedialogs
        with mock.patch.object(filedialogs, "_linux", return_value=True), \
                mock.patch.object(filedialogs, "_portal", return_value=["/out/texture"]):
            self.assertEqual(filedialogs.asksaveasfilename(parent=None, defaultextension=".png"), "/out/texture.png")

    def test_cancel_gives_empty(self):
        from idolarcade.gui import filedialogs
        with mock.patch.object(filedialogs, "_linux", return_value=True), \
                mock.patch.object(filedialogs, "_portal", return_value=[]):
            self.assertEqual(filedialogs.askdirectory(parent=None), "")


if __name__ == "__main__":
    unittest.main()
