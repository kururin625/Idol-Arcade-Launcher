import hashlib
import http.server
import json
import os
import shutil
import tempfile
import threading
import unittest

from idolarcade import updater


class VersionTest(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(updater.is_newer("v1.2.0", "1.1.0"))
        self.assertTrue(updater.is_newer("v1.1.1", "1.1"))
        self.assertTrue(updater.is_newer("2", "1.9.9"))
        self.assertFalse(updater.is_newer("v1.1.0", "1.1.0"))
        self.assertFalse(updater.is_newer("v1.1", "1.1.0"))
        self.assertFalse(updater.is_newer("v1.0.9", "1.1.0"))
        self.assertFalse(updater.is_newer("nightly", "1.1.0"))

    def test_assets(self):
        self.assertEqual(updater.asset_for("exe"), "Idol-Arcade-Launcher-Windows.exe")
        self.assertEqual(updater.asset_for("appimage"), "Idol-Arcade-Launcher-x86_64.AppImage")
        self.assertEqual(updater.asset_for("macapp", "arm64"), "Idol-Arcade-Launcher-macOS-AppleSilicon.zip")
        self.assertEqual(updater.asset_for("macapp", "x86_64"), "Idol-Arcade-Launcher-macOS-Intel.zip")
        self.assertIsNone(updater.asset_for(None))

    def test_sums(self):
        h = "a" * 64
        text = "%s  other.zip\n%s *Idol-Arcade-Launcher-Windows.exe\n" % ("b" * 64, h)
        self.assertEqual(updater.expected_hash(text, "Idol-Arcade-Launcher-Windows.exe"), h)
        self.assertIsNone(updater.expected_hash(text, "missing.exe"))


class _Server:
    """A fake GitHub: /api returns the release, other paths serve files."""
    def __init__(self, files, tag="v9.0.0", extra=None):
        self.files = files
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/api":
                    assets = [{"name": n, "browser_download_url": outer.url + "/" + n} for n in outer.files]
                    rel = dict({"tag_name": tag, "body": "notes", "html_url": outer.url + "/page",
                                "assets": assets}, **(extra or {}))
                    body = json.dumps(rel).encode()
                else:
                    body = outer.files.get(self.path[1:])
                    if body is None:
                        self.send_error(404)
                        return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.httpd = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_port
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def sums(files):
    return "".join("%s  %s\n" % (hashlib.sha256(d).hexdigest(), n) for n, d in files.items()).encode()


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def serve(self, files, sums_for=None, **kw):
        files = dict(files)
        files["SHA256SUMS"] = sums(sums_for if sums_for is not None else files)
        srv = _Server(files, **kw)
        self.addCleanup(srv.close)
        return srv

    def test_no_update_when_current(self):
        srv = self.serve({}, tag="v1.0.0")
        self.assertIsNone(updater.check("1.0.0", "exe", srv.url + "/api"))

    def test_no_release_yet(self):
        srv = self.serve({})
        self.assertIsNone(updater.check("1.0.0", "exe", srv.url + "/missing"))

    def test_prerelease_ignored(self):
        srv = self.serve({}, extra={"prerelease": True})
        self.assertIsNone(updater.check("1.0.0", "exe", srv.url + "/api"))

    def test_source_run_is_not_installable(self):
        srv = self.serve({"Idol-Arcade-Launcher-Windows.exe": b"new"})
        upd = updater.check("1.0.0", None, srv.url + "/api")
        self.assertEqual(upd.version, "9.0.0")
        self.assertFalse(upd.installable)

    def test_exe_swapped_and_old_cleaned_up(self):
        srv = self.serve({"Idol-Arcade-Launcher-Windows.exe": b"new exe"})
        target = os.path.join(self.tmp, "Idol-Arcade-Launcher-Windows.exe")
        with open(target, "wb") as fh:
            fh.write(b"old exe")
        upd = updater.check("1.0.0", "exe", srv.url + "/api")
        self.assertEqual(updater.install(upd, "exe", target), [target])
        with open(target, "rb") as fh:
            self.assertEqual(fh.read(), b"new exe")
        self.assertTrue(os.path.exists(target + ".old"))
        updater.cleanup("exe", target)
        self.assertEqual(os.listdir(self.tmp), ["Idol-Arcade-Launcher-Windows.exe"])

    def test_appimage_replaced_and_executable(self):
        srv = self.serve({"Idol-Arcade-Launcher-x86_64.AppImage": b"new appimage"})
        target = os.path.join(self.tmp, "My.AppImage")
        with open(target, "wb") as fh:
            fh.write(b"old")
        upd = updater.check("1.0.0", "appimage", srv.url + "/api")
        updater.install(upd, "appimage", target)
        with open(target, "rb") as fh:
            self.assertEqual(fh.read(), b"new appimage")
        self.assertTrue(os.access(target, os.X_OK))

    def test_bad_checksum_changes_nothing(self):
        srv = self.serve({"Idol-Arcade-Launcher-Windows.exe": b"tampered"},
                         sums_for={"Idol-Arcade-Launcher-Windows.exe": b"genuine"})
        target = os.path.join(self.tmp, "Idol-Arcade-Launcher-Windows.exe")
        with open(target, "wb") as fh:
            fh.write(b"old exe")
        upd = updater.check("1.0.0", "exe", srv.url + "/api")
        with self.assertRaises(updater.UpdateError):
            updater.install(upd, "exe", target)
        with open(target, "rb") as fh:
            self.assertEqual(fh.read(), b"old exe")
        self.assertEqual(os.listdir(self.tmp), ["Idol-Arcade-Launcher-Windows.exe"])

    def test_unlisted_download_refused(self):
        srv = self.serve({"Idol-Arcade-Launcher-Windows.exe": b"new"}, sums_for={})
        upd = updater.check("1.0.0", "exe", srv.url + "/api")
        target = os.path.join(self.tmp, "x.exe")
        open(target, "wb").close()
        with self.assertRaises(updater.UpdateError):
            updater.install(upd, "exe", target)


if __name__ == "__main__":
    unittest.main()
