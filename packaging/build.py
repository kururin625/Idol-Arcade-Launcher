"""Build the standalone downloads of Idol Arcade Launcher.

    python3 packaging/build.py [linux] [macos] [windows] [--out dist] [--wine WINE]

linux    Idol-Arcade-Launcher-x86_64.AppImage
macos    Idol-Arcade-Launcher-macOS-AppleSilicon.zip and Idol-Arcade-Launcher-macOS-Intel.zip
         (each holds "Idol Arcade Launcher.app")
windows  Idol-Arcade-Launcher-Windows.exe (one file; needs Wine to build on Linux)

Everything runs on Linux. The Linux and macOS builds bundle a portable Python
from python-build-standalone (it includes Tk); the Windows build runs
PyInstaller with the Windows version of that Python under Wine. Downloads are
checked against the release's SHA256SUMS and cached in packaging/downloads/.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
from idolarcade import __version__  # noqa: E402

PBS_TAG = "20261215"
PBS_PY = "3.12.16"
PBS_URL = "https://github.com/astral-sh/python-build-standalone/releases/download/%s/" % PBS_TAG
APPIMAGETOOL_URL = ("https://github.com/AppImage/appimagetool/releases/download/continuous/"
                    "appimagetool-x86_64.AppImage")
PYINSTALLER = "pyinstaller==6.16.0"
APP_ID = "idol-arcade-launcher"
APP_NAME = "Idol Arcade Launcher"
BUNDLE_ID = "io.github.kururin625.idol-arcade-launcher"
DOWNLOADS = os.path.join(HERE, "downloads")


def log(msg: str) -> None:
    print("==> " + msg, flush=True)


def fetch(url: str, name: str) -> str:
    os.makedirs(DOWNLOADS, exist_ok=True)
    path = os.path.join(DOWNLOADS, name)
    if not os.path.exists(path):
        log("downloading " + name)
        with urllib.request.urlopen(url) as resp, open(path + ".part", "wb") as fh:
            shutil.copyfileobj(resp, fh)
        os.replace(path + ".part", path)
    return path


def python_tarball(triple: str) -> str:
    name = "cpython-%s+%s-%s-install_only_stripped.tar.gz" % (PBS_PY, PBS_TAG, triple)
    path = fetch(PBS_URL + name, name)
    sums = fetch(PBS_URL + "SHA256SUMS", "SHA256SUMS-%s" % PBS_TAG)
    want = None
    with open(sums, encoding="utf-8") as fh:
        for line in fh:
            parts = line.split()
            if len(parts) == 2 and parts[1] == name:
                want = parts[0]
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    if want is None or h.hexdigest() != want:
        os.remove(path)
        sys.exit("checksum mismatch for %s (deleted; run again)" % name)
    return path


def extract_python(triple: str, dest: str) -> None:
    """Unpack python-build-standalone's "python/" folder as *dest*."""
    tmp = dest + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    with tarfile.open(python_tarball(triple)) as tf:
        tf.extractall(tmp, filter="tar") if hasattr(tarfile, "data_filter") else tf.extractall(tmp)
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(os.path.join(tmp, "python"), dest)
    shutil.rmtree(tmp)
    # Tests and the IDLE/turtle demos aren't needed.
    lib = os.path.join(dest, "Lib") if os.path.isdir(os.path.join(dest, "Lib")) else None
    if lib is None:
        for n in os.listdir(os.path.join(dest, "lib")):
            if n.startswith("python3"):
                lib = os.path.join(dest, "lib", n)
    for n in ("test", "idlelib", "turtledemo", "ensurepip", "lib2to3", "pydoc_data"):
        shutil.rmtree(os.path.join(lib, n), ignore_errors=True)


def copy_app(dest: str) -> None:
    """The launcher's own files (launcher.pyw, idolarcade/, licence, readme)."""
    os.makedirs(dest, exist_ok=True)
    shutil.copytree(os.path.join(REPO, "idolarcade"), os.path.join(dest, "idolarcade"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for n in ("launcher.pyw", "LICENSE", "README.md"):
        shutil.copy2(os.path.join(REPO, n), dest)


def write(path: str, text: str, mode: int = 0o644) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.chmod(path, mode)


# --------------------------------------------------------------------------
def build_linux(work: str, out: str) -> str:
    appdir = os.path.join(work, "AppDir")
    shutil.rmtree(appdir, ignore_errors=True)
    log("Linux: AppDir")
    extract_python("x86_64-unknown-linux-gnu", os.path.join(appdir, "usr", "python"))
    copy_app(os.path.join(appdir, "usr", "app"))
    write(os.path.join(appdir, "AppRun"),
          '#!/bin/sh\nHERE="$(dirname "$(readlink -f "$0")")"\n'
          'exec "$HERE/usr/python/bin/python3" -I "$HERE/usr/app/launcher.pyw" "$@"\n', 0o755)
    write(os.path.join(appdir, APP_ID + ".desktop"),
          "[Desktop Entry]\nType=Application\nName=%s\nComment=Launcher and mod manager for "
          "Love Live! School idol festival ~after school ACTIVITY~\nExec=%s\nIcon=%s\n"
          "Categories=Game;\nTerminal=false\n" % (APP_NAME, APP_ID, APP_ID))
    shutil.copy2(os.path.join(HERE, "icon.png"), os.path.join(appdir, APP_ID + ".png"))
    shutil.copy2(os.path.join(HERE, "icon.png"), os.path.join(appdir, ".DirIcon"))
    tool = fetch(APPIMAGETOOL_URL, "appimagetool-x86_64.AppImage")
    os.chmod(tool, 0o755)
    target = os.path.join(out, "Idol-Arcade-Launcher-x86_64.AppImage")
    log("Linux: appimagetool")
    env = dict(os.environ, ARCH="x86_64", APPIMAGE_EXTRACT_AND_RUN="1")
    subprocess.run([tool, "--no-appstream", appdir, target], check=True, env=env,
                   stdout=subprocess.DEVNULL)
    return target


# --------------------------------------------------------------------------
INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>{name}</string>
  <key>CFBundleDisplayName</key><string>{name}</string>
  <key>CFBundleIdentifier</key><string>{bid}</string>
  <key>CFBundleVersion</key><string>{ver}</string>
  <key>CFBundleShortVersionString</key><string>{ver}</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>{name}</string>
  <key>CFBundleIconFile</key><string>icon.icns</string>
  <key>LSMinimumSystemVersion</key><string>{minos}</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
"""


def build_macos(work: str, out: str) -> list:
    made = []
    for triple, label, minos in (("aarch64-apple-darwin", "AppleSilicon", "11.0"),
                                 ("x86_64-apple-darwin", "Intel", "10.13")):
        stage = os.path.join(work, "macos-" + label)
        shutil.rmtree(stage, ignore_errors=True)
        app = os.path.join(stage, APP_NAME + ".app", "Contents")
        log("macOS %s: app bundle" % label)
        extract_python(triple, os.path.join(app, "Resources", "python"))
        copy_app(os.path.join(app, "Resources", "app"))
        shutil.copy2(os.path.join(HERE, "icon.icns"), os.path.join(app, "Resources", "icon.icns"))
        write(os.path.join(app, "Info.plist"),
              INFO_PLIST.format(name=APP_NAME, bid=BUNDLE_ID, ver=__version__, minos=minos))
        write(os.path.join(app, "MacOS", APP_NAME),
              '#!/bin/sh\nC="$(cd "$(dirname "$0")/.." && pwd)"\n'
              'exec "$C/Resources/python/bin/python3" -I "$C/Resources/app/launcher.pyw" "$@"\n', 0o755)
        target = os.path.join(out, "Idol-Arcade-Launcher-macOS-%s.zip" % label)
        if os.path.exists(target):
            os.remove(target)
        # zip -y keeps the Python symlinks; unix permissions are kept by default.
        subprocess.run(["zip", "-qry", os.path.abspath(target), APP_NAME + ".app"], cwd=stage, check=True)
        made.append(target)
    return made


# --------------------------------------------------------------------------
def winpath(p: str) -> str:
    return "Z:" + os.path.abspath(p).replace("/", "\\")


def build_windows(work: str, out: str, wine: str) -> str:
    base = os.path.join(work, "windows")
    py = os.path.join(base, "python")
    prefix = os.path.join(base, "prefix")
    env = dict(os.environ, WINEPREFIX=prefix, WINEDEBUG="-all", WINEDLLOVERRIDES="mscoree,mshtml=")
    if not os.path.exists(os.path.join(py, "python.exe")):
        log("Windows: Python")
        extract_python("x86_64-pc-windows-msvc", py)
    pyexe = os.path.join(py, "python.exe")

    def run(*args, **kw):
        subprocess.run([wine, pyexe] + list(args), check=True, env=env, **kw)

    log("Windows: PyInstaller")
    run("-m", "pip", "install", "-q", "--disable-pip-version-check", PYINSTALLER)
    src = os.path.join(base, "src")
    shutil.rmtree(src, ignore_errors=True)
    copy_app(src)
    run("-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "Idol-Arcade-Launcher-Windows", "--icon", winpath(os.path.join(HERE, "icon.ico")),
        "--collect-submodules", "idolarcade",
        "--add-data", winpath(os.path.join(src, "idolarcade", "builtin_mods")) + ";idolarcade/builtin_mods",
        "--add-data", winpath(os.path.join(src, "idolarcade", "assets")) + ";idolarcade/assets",
        "--distpath", winpath(os.path.join(base, "dist")), "--workpath", winpath(os.path.join(base, "build")),
        "--specpath", winpath(base), winpath(os.path.join(src, "launcher.pyw")),
        cwd=src)
    target = os.path.join(out, "Idol-Arcade-Launcher-Windows.exe")
    shutil.copy2(os.path.join(base, "dist", "Idol-Arcade-Launcher-Windows.exe"), target)
    return target


def write_sums(out: str) -> None:
    """SHA256SUMS for every download in *out*; the launcher's updater checks it."""
    lines = []
    for n in sorted(os.listdir(out)):
        if n.endswith((".exe", ".AppImage", ".zip")):
            h = hashlib.sha256()
            with open(os.path.join(out, n), "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            lines.append("%s  %s\n" % (h.hexdigest(), n))
    write(os.path.join(out, "SHA256SUMS"), "".join(lines))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="*", default=["linux", "macos", "windows"],
                    choices=["linux", "macos", "windows"])
    ap.add_argument("--out", default=os.path.join(REPO, "dist"))
    ap.add_argument("--work", default=os.path.join(REPO, "build"))
    ap.add_argument("--wine", default=shutil.which("wine") or "", help="wine binary for the Windows build")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    os.makedirs(a.work, exist_ok=True)
    made = []
    if "linux" in a.targets:
        made.append(build_linux(a.work, a.out))
    if "macos" in a.targets:
        made += build_macos(a.work, a.out)
    if "windows" in a.targets:
        if not a.wine:
            sys.exit("The Windows build needs Wine: pass --wine /path/to/wine")
        made.append(build_windows(a.work, a.out, a.wine))
    write_sums(a.out)
    for m in made:
        st = os.stat(m)
        print("%-45s %6.1f MB" % (os.path.relpath(m, REPO), st.st_size / 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
