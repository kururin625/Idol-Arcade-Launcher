"""Update check and self-update for the standalone downloads.

The newest release on GitHub is compared with this version. The Windows .exe,
the Linux AppImage and the macOS app can replace themselves: the new file is
downloaded next to the old one, checked against the release's SHA256SUMS and
swapped in, then the launcher restarts. Running from source, an update is only
reported (with a link to the download page).
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Callable, List, Optional, Tuple

from . import __version__
from .config import FROZEN, IS_MAC, IS_WINDOWS, LAUNCHER_DIR

REPO = "kururin625/Idol-Arcade-Launcher"
API_URL = "https://api.github.com/repos/%s/releases/latest" % REPO
RELEASES_URL = "https://github.com/%s/releases/latest" % REPO
SUMS_NAME = "SHA256SUMS"
MAC_STAGE = ".idol-arcade-launcher-update"   # temporary folder next to the .app


class UpdateError(Exception):
    pass


class Update:
    def __init__(self, version: str, notes: str, page_url: str,
                 asset_name: Optional[str], asset_url: Optional[str], sums_url: Optional[str]):
        self.version = version
        self.notes = notes
        self.page_url = page_url
        self.asset_name = asset_name
        self.asset_url = asset_url
        self.sums_url = sums_url

    @property
    def installable(self) -> bool:
        return bool(self.asset_url and self.sums_url)


def parse_version(text: str) -> Tuple[int, ...]:
    m = re.match(r"\s*v?(\d+(?:\.\d+)*)", text or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def is_newer(tag: str, current: str = __version__) -> bool:
    new, cur = parse_version(tag), parse_version(current)
    if not new:
        return False
    width = max(len(new), len(cur))
    return new + (0,) * (width - len(new)) > cur + (0,) * (width - len(cur))


# -- which build is this? ------------------------------------------------------
def install_kind() -> Optional[str]:
    """"exe", "appimage" or "macapp" for the standalone builds, None from source."""
    if os.environ.get("APPIMAGE"):
        return "appimage"
    if FROZEN and IS_WINDOWS:
        return "exe"
    if IS_MAC and (".app" + os.sep + "Contents") in LAUNCHER_DIR:
        return "macapp"
    return None


def install_target(kind: Optional[str]) -> Optional[str]:
    if kind == "appimage":
        return os.path.abspath(os.environ["APPIMAGE"])
    if kind == "exe":
        return os.path.abspath(sys.executable)
    if kind == "macapp":
        return LAUNCHER_DIR.split(".app" + os.sep + "Contents")[0] + ".app"
    return None


def asset_for(kind: Optional[str], machine: Optional[str] = None) -> Optional[str]:
    if kind == "exe":
        return "Idol-Arcade-Launcher-Windows.exe"
    if kind == "appimage":
        return "Idol-Arcade-Launcher-x86_64.AppImage"
    if kind == "macapp":
        machine = machine or platform.machine()
        return "Idol-Arcade-Launcher-macOS-%s.zip" % ("AppleSilicon" if machine == "arm64" else "Intel")
    return None


# -- network -----------------------------------------------------------------
def _open(url: str, timeout: float):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Idol-Arcade-Launcher/%s" % __version__,
        "Accept": "application/vnd.github+json" if "api.github.com" in url else "*/*",
    })
    return urllib.request.urlopen(req, timeout=timeout)


def check(current: str = __version__, kind: Optional[str] = None, api_url: str = API_URL,
          timeout: float = 15) -> Optional[Update]:
    """The newest release if it is newer than *current*, else None."""
    try:
        with _open(api_url, timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:   # no release published yet
            return None
        raise
    tag = str(data.get("tag_name") or "")
    if data.get("draft") or data.get("prerelease") or not is_newer(tag, current):
        return None
    assets = {a.get("name"): a.get("browser_download_url") for a in data.get("assets") or []}
    name = asset_for(kind)
    return Update(version=".".join(map(str, parse_version(tag))),
                  notes=str(data.get("body") or ""),
                  page_url=str(data.get("html_url") or RELEASES_URL),
                  asset_name=name,
                  asset_url=assets.get(name) if name else None,
                  sums_url=assets.get(SUMS_NAME))


def _download(url: str, dest: str, timeout: float,
              progress: Optional[Callable[[int, int], None]] = None) -> str:
    """Save *url* to *dest*; returns the file's SHA-256."""
    h = hashlib.sha256()
    with _open(url, timeout) as resp, open(dest, "wb") as fh:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = resp.read(1 << 16)
            if not chunk:
                break
            fh.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    return h.hexdigest()


def expected_hash(sums_text: str, name: str) -> Optional[str]:
    for line in sums_text.splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and parts[1].lstrip("*") == name and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            return parts[0].lower()
    return None


def fetch_verified(update: Update, dest: str, timeout: float = 60,
                   progress: Optional[Callable[[int, int], None]] = None) -> None:
    """Download the update to *dest* and check it against the release's SHA256SUMS."""
    if not update.installable:
        raise UpdateError("This release has no download for this system.")
    with _open(update.sums_url, timeout) as resp:
        want = expected_hash(resp.read().decode("utf-8", "replace"), update.asset_name)
    if not want:
        raise UpdateError("%s is not listed in the release's %s." % (update.asset_name, SUMS_NAME))
    try:
        got = _download(update.asset_url, dest, timeout, progress)
    except BaseException:
        _remove(dest)
        raise
    if got != want:
        _remove(dest)
        raise UpdateError("The download is damaged (checksum mismatch). Nothing was changed.")


# -- install -------------------------------------------------------------------
def _remove(path: str) -> None:
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        elif os.path.lexists(path):
            os.remove(path)
    except OSError:
        pass


def install(update: Update, kind: Optional[str] = None, target: Optional[str] = None,
            progress: Optional[Callable[[int, int], None]] = None) -> List[str]:
    """Download, verify and swap in the update. Returns the command that starts it."""
    kind = kind or install_kind()
    target = target or install_target(kind)
    if not kind or not target:
        raise UpdateError("Self-update only works in the downloaded builds.")
    folder = os.path.dirname(target)
    if not os.access(folder, os.W_OK):
        raise UpdateError("No permission to replace %s." % target)

    if kind in ("exe", "appimage"):
        new = target + ".new"
        fetch_verified(update, new, progress=progress)
        if kind == "appimage":
            os.chmod(new, 0o755)
            os.replace(new, target)   # the running copy stays readable until it exits
        else:
            old = target + ".old"
            _remove(old)
            os.replace(target, old)   # Windows can rename, but not overwrite, a running .exe
            try:
                os.replace(new, target)
            except OSError:
                os.replace(old, target)
                raise
        return [target]

    if kind == "macapp":
        stage = os.path.join(folder, MAC_STAGE)
        _remove(stage)
        os.makedirs(stage)
        archive = os.path.join(stage, "update.zip")
        fetch_verified(update, archive, progress=progress)
        unpacked = os.path.join(stage, "new")
        # ditto keeps the symlinks and permissions inside the app.
        subprocess.run(["ditto", "-x", "-k", archive, unpacked], check=True)
        apps = [n for n in os.listdir(unpacked) if n.endswith(".app")]
        if len(apps) != 1:
            raise UpdateError("The macOS download doesn't contain the app.")
        os.rename(target, os.path.join(stage, "old.app"))
        try:
            os.rename(os.path.join(unpacked, apps[0]), target)
        except OSError:
            os.rename(os.path.join(stage, "old.app"), target)
            raise
        return ["open", "-n", target]

    raise UpdateError("Unknown build type %r." % kind)


def cleanup(kind: Optional[str] = None, target: Optional[str] = None) -> None:
    """Remove what an earlier update left behind (the old .exe, a half download)."""
    kind = kind or install_kind()
    target = target or install_target(kind)
    if not target:
        return
    if kind in ("exe", "appimage"):
        _remove(target + ".old")
        _remove(target + ".new")
    elif kind == "macapp":
        _remove(os.path.join(os.path.dirname(target), MAC_STAGE))


def start(command: List[str]) -> None:
    """Start the new version, detached from this process."""
    env = dict(os.environ)
    # A PyInstaller one-file .exe started from another one must unpack itself again.
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for k in ("APPIMAGE", "APPDIR", "ARGV0", "OWD", "_MEIPASS2"):
        env.pop(k, None)
    kw = {"env": env, "close_fds": True}
    if IS_WINDOWS:
        kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen(command, **kw)
