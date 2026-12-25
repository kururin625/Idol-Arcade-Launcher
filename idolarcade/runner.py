"""Starting the game: natively on Windows, through Wine / Proton elsewhere."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

from . import controllers
from .config import IS_LINUX, IS_MAC, IS_WINDOWS, Config, parse_env, split_command

Log = Callable[[str], None]

RUNNER_LABELS = {
    "auto": "Automatic",
    "native": "Native (Windows)",
    "wine": "Wine",
    "umu": "umu-launcher (Proton)",
    "proton": "Proton (from Steam)",
    "custom": "Custom command",
}

# DLLs that, when shipped by a mod/loader next to ll3.exe, must be preferred
# over Wine's built-in copies.
OVERRIDABLE_DLLS = {"winhttp", "dxgi", "d3d11", "d3d9", "dinput8", "winmm", "version",
                    "xinput1_3", "xinput1_4", "opengl32", "d3dcompiler_43", "d3dcompiler_47"}


class RunnerError(Exception):
    pass


# --------------------------------------------------------------------------
# Discovery
# --------------------------------------------------------------------------

def _mac_wine_candidates() -> List[str]:
    home = glob.escape(os.path.expanduser("~"))
    pats = [
        "/Applications/Wine Stable.app/Contents/Resources/wine/bin/wine*",
        "/Applications/Wine Staging.app/Contents/Resources/wine/bin/wine*",
        "/Applications/Wine Devel.app/Contents/Resources/wine/bin/wine*",
        "/Applications/Wine*.app/Contents/Resources/wine/bin/wine*",
        "/Applications/CrossOver.app/Contents/SharedSupport/CrossOver/bin/wine",
        "/Applications/Sikarugir.app/Contents/**/bin/wine*",
        "/Applications/Kegworks*.app/Contents/**/bin/wine*",
        home + "/Library/Application Support/com.isaacmarovitz.Whisky/Libraries/Wine/bin/wine*",
        home + "/Applications/Wine*.app/Contents/Resources/wine/bin/wine*",
        "/opt/homebrew/bin/wine*", "/usr/local/bin/wine*",
    ]
    found = []
    for pat in pats:
        for p in sorted(glob.glob(pat, recursive=True)):
            base = os.path.basename(p)
            if base in ("wine", "wine64") and os.access(p, os.X_OK) and p not in found:
                found.append(p)
    return found


def find_wine() -> List[str]:
    found = []
    for name in ("wine", "wine64"):
        p = shutil.which(name)
        if p and p not in found:
            found.append(p)
    if IS_MAC:
        for p in _mac_wine_candidates():
            if p not in found:
                found.append(p)
    return found


def find_umu() -> Optional[str]:
    return shutil.which("umu-run")


def find_proton() -> List[str]:
    roots = [os.path.expanduser(p) for p in (
        "~/.steam/steam/steamapps/common", "~/.local/share/Steam/steamapps/common",
        "~/.var/app/com.valvesoftware.Steam/data/Steam/steamapps/common",
        "~/.steam/root/compatibilitytools.d", "~/.local/share/Steam/compatibilitytools.d")]
    found, seen = [], set()
    for r in roots:
        for p in sorted(glob.glob(os.path.join(glob.escape(r), "*", "proton"))):
            real = os.path.realpath(p)  # ~/.steam/steam is usually a link to ~/.local/share/Steam
            if real not in seen:
                seen.add(real)
                found.append(p)
    return found


def find_winetricks() -> Optional[str]:
    return shutil.which("winetricks")


def _required_binaries(cfg: Config) -> List[str]:
    return [cfg.game_exe, os.path.join(cfg.loader_dir, "winhttp.dll")]


def default_proton(cfg: Config) -> str:
    """The configured Proton, else the first one found that has every DLL the game needs."""
    if cfg["proton_path"]:
        return cfg["proton_path"]
    found = find_proton()
    for p in found:
        if not _missing_for_proton(cfg, p):
            return p
    return found[0] if found else ""


def resolve_runner(cfg: Config) -> str:
    kind = cfg["runner"] or "auto"
    if kind != "auto":
        return kind
    if IS_WINDOWS:
        return "native"
    has_wine = bool(cfg["wine_path"] or find_wine())
    if has_wine and not missing_wine_dlls(cfg, "wine", _required_binaries(cfg)):
        return "wine"
    proton = default_proton(cfg)
    if proton and not _missing_for_proton(cfg, proton):
        return "proton"
    if find_umu():
        return "umu"
    return "wine" if has_wine or not proton else "proton"


def wine_binary(cfg: Config) -> str:
    if cfg["wine_path"]:
        return cfg["wine_path"]
    found = find_wine()
    if not found:
        raise RunnerError(install_hint())
    return found[0]


def install_hint() -> str:
    if IS_MAC:
        return ("Wine was not found. Install a Wine build with Direct3D 11 support, for example "
                "CrossOver, or Wine Stable/Staging from https://github.com/Gcenx/macOS_Wine_builds "
                "(brew install --cask --no-quarantine wine-stable), then pick it in Launcher "
                "settings. Apple Silicon Macs also need Rosetta 2.")
    distro = linux_package_manager()
    cmd = {
        "dnf": "sudo dnf install wine", "apt": "sudo apt install wine wine64",
        "pacman": "sudo pacman -S wine", "zypper": "sudo zypper install wine",
        "xbps-install": "sudo xbps-install wine", "emerge": "sudo emerge app-emulation/wine-vanilla",
        "apk": "sudo apk add wine", "nix-env": "nix-env -iA nixpkgs.wineWowPackages.stable",
        "eopkg": "sudo eopkg it wine", "swupd": "sudo swupd bundle-add wine",
    }.get(distro, "install Wine with your distribution's package manager")
    return ("Wine was not found. Install it (%s), or install umu-launcher / Steam Proton and "
            "choose it in Launcher settings." % cmd)


def linux_package_manager() -> str:
    for pm in ("dnf", "apt", "pacman", "zypper", "xbps-install", "emerge", "apk", "nix-env",
               "eopkg", "swupd"):
        if shutil.which(pm):
            return pm
    return ""


def runner_status(cfg: Config) -> Tuple[bool, str]:
    ok, msg = _runner_status(cfg)
    if ok and not IS_WINDOWS:
        kind = resolve_runner(cfg)
        missing = missing_wine_dlls(cfg, kind, _required_binaries(cfg))
        if missing:
            return False, missing_dll_hint(missing)
    return ok, msg


def _runner_status(cfg: Config) -> Tuple[bool, str]:
    kind = resolve_runner(cfg)
    if kind == "native":
        if not IS_WINDOWS:
            return False, "Native mode only works on Windows."
        return True, "Runs natively on Windows."
    if kind == "wine":
        try:
            path = wine_binary(cfg)
        except RunnerError as exc:
            return False, str(exc)
        return True, "Wine: %s (%s)" % (path, wine_version(path))
    if kind == "umu":
        p = find_umu()
        return (bool(p), "umu-launcher: %s" % p if p else "umu-run was not found in PATH.")
    if kind == "proton":
        p = default_proton(cfg)
        return (bool(p), "Proton: %s" % p if p else "No Proton installation was found.")
    if kind == "custom":
        cmd = split_command(cfg["custom_command"])
        return (bool(cmd), "Custom: %s" % " ".join(cmd) if cmd else "No custom command set.")
    return False, "Unknown runner %r" % kind


# --------------------------------------------------------------------------
# Checking that Wine/Proton provides every DLL the game imports
# --------------------------------------------------------------------------

def pe_imports(path: str) -> List[str]:
    """Names of the DLLs a Windows executable imports (lower-case)."""
    import struct
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:2] != b"MZ":
        return []
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        return []
    nsec, = struct.unpack_from("<H", data, pe + 6)
    opt_size, = struct.unpack_from("<H", data, pe + 20)
    opt = pe + 24
    magic, = struct.unpack_from("<H", data, opt)
    dirs = opt + (112 if magic == 0x20B else 96)
    imp_rva, _imp_size = struct.unpack_from("<II", data, dirs + 8)
    sections = []
    for i in range(nsec):
        off = opt + opt_size + 40 * i
        vsize, va, rsize, rptr = struct.unpack_from("<IIII", data, off + 8)
        sections.append((va, max(vsize, rsize), rptr))

    def rva2off(rva: int) -> int:
        for va, size, ptr in sections:
            if va <= rva < va + size:
                return ptr + rva - va
        raise ValueError("bad rva")

    names = []
    try:
        pos = rva2off(imp_rva)
        while True:
            oft, _ts, _fc, name_rva, ft = struct.unpack_from("<IIIII", data, pos)
            if not (oft or name_rva or ft):
                break
            start = rva2off(name_rva)
            end = data.index(b"\0", start)
            names.append(data[start:end].decode("latin-1").lower())
            pos += 20
    except (ValueError, struct.error):
        pass
    return names


def wine_dll_dirs(cfg: Config, kind: str) -> List[str]:
    """Folders holding the 64-bit DLLs of the chosen Wine/Proton build."""
    cands: List[str] = []
    if kind == "proton":
        proton = default_proton(cfg)
        if proton:
            base = os.path.dirname(proton)
            cands += [os.path.join(base, "files", "lib", "wine", "x86_64-windows"),
                      os.path.join(base, "files", "lib64", "wine", "x86_64-windows"),
                      os.path.join(base, "dist", "lib64", "wine", "x86_64-windows")]
    elif kind == "wine":
        try:
            binary = os.path.realpath(wine_binary(cfg))
        except RunnerError:
            return []
        root = os.path.dirname(os.path.dirname(binary))
        # lib64/wine (most), lib64/wine-wow64/wine (Fedora WoW64), lib/x86_64-linux-gnu/wine (Debian)
        for pat in ("lib*/wine/x86_64-windows", "lib*/wine*/wine/x86_64-windows",
                    "lib/*-linux-gnu/wine/x86_64-windows", "lib/*-linux-gnu/wine*/wine/x86_64-windows"):
            cands += sorted(glob.glob(os.path.join(glob.escape(root), pat)))
        if not cands:  # Wine < 6 kept built-in DLLs as .dll.so files in lib*/wine
            cands += sorted(glob.glob(os.path.join(glob.escape(root), "lib*", "wine")))
    return [c for c in cands if os.path.isdir(c)]


_dll_cache: Dict[tuple, List[str]] = {}


def missing_wine_dlls(cfg: Config, kind: str, binaries: List[str]) -> List[str]:
    """DLLs imported by *binaries* that neither ship with the game nor with Wine."""
    dirs = wine_dll_dirs(cfg, kind)
    if not dirs:
        return []  # unknown layout (macOS app bundles, custom commands): don't guess
    key = (tuple(dirs), tuple(binaries))
    if key in _dll_cache:
        return _dll_cache[key]
    have = set()
    for d in dirs:
        try:
            have |= {n.lower() for n in os.listdir(d)}
        except OSError:
            pass
    missing = []
    for exe in binaries:
        if not os.path.isfile(exe):
            continue
        local = {n.lower() for n in os.listdir(os.path.dirname(exe))}
        for dll in pe_imports(exe):
            if dll in local or dll in have or dll + ".so" in have or dll.startswith(("api-ms-", "ext-ms-")):
                continue
            if dll not in missing:
                missing.append(dll)
    _dll_cache[key] = missing
    return missing


def _missing_for_proton(cfg: Config, proton: str) -> List[str]:
    base = os.path.dirname(proton)
    dirs = [d for d in (os.path.join(base, "files", "lib", "wine", "x86_64-windows"),
                        os.path.join(base, "files", "lib64", "wine", "x86_64-windows"),
                        os.path.join(base, "dist", "lib64", "wine", "x86_64-windows")) if os.path.isdir(d)]
    if not dirs:
        return []
    have = set()
    for d in dirs:
        have |= {n.lower() for n in os.listdir(d)}
    out = []
    for exe in _required_binaries(cfg):
        if os.path.isfile(exe):
            local = {n.lower() for n in os.listdir(os.path.dirname(exe))}
            out += [d for d in pe_imports(exe) if d not in local and d not in have
                    and not d.startswith(("api-ms-", "ext-ms-")) and d not in out]
    return out


def missing_dll_hint(missing: List[str]) -> str:
    pm = linux_package_manager() if IS_LINUX else ""
    names = ", ".join(missing)
    if "winscard.dll" in missing and pm == "dnf":
        fix = "sudo dnf install wine-smartcard"
    elif pm == "dnf":
        fix = "sudo dnf install wine"
    elif pm == "zypper":
        fix = "sudo zypper install wine"
    else:
        fix = "install your distribution's complete Wine package"
    return ("Your Wine is missing %s, which the game needs (smart-card support for the card reader "
            "API). Fix: %s - or choose a Proton runner (e.g. GE-Proton) in Launcher settings." % (names, fix))


_version_cache: Dict[str, str] = {}


def wine_version(path: str) -> str:
    if path not in _version_cache:
        try:
            out = subprocess.run([path, "--version"], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=15).stdout
            _version_cache[path] = out.decode(errors="replace").strip() or "unknown version"
        except (OSError, subprocess.SubprocessError):
            _version_cache[path] = "version unknown"
    return _version_cache[path]


# --------------------------------------------------------------------------
# Command construction
# --------------------------------------------------------------------------

def game_arguments(cfg: Config, loader_installed: bool) -> List[str]:
    args: List[str] = []
    if not loader_installed:
        if cfg["raw_window_mode"]:
            args.append("-windowmode")
        if cfg["raw_single_monitor"]:
            args.append("-singlemonitor")
        if cfg["raw_high_quality"]:
            args.append("-highquality")
        args += ["-sw", str(cfg["raw_width"]), "-sh", str(cfg["raw_height"])]
    args += split_command(cfg["extra_args"])
    return args


def dll_overrides(cfg: Config, instance_dir: str) -> str:
    names = set()
    try:
        for n in os.listdir(instance_dir):
            stem, ext = os.path.splitext(n)
            if ext.lower() == ".dll" and stem.lower() in OVERRIDABLE_DLLS:
                names.add(stem.lower())
    except OSError:
        pass
    names.add("winhttp")
    parts = ["%s=n,b" % n for n in sorted(names)]
    extra = (cfg["dll_overrides"] or "").strip().strip(";")
    if extra:
        parts.append(extra)
    return ";".join(parts)


def prefix_dir(cfg: Config, kind: str) -> str:
    """The Wine prefix (the folder holding drive_c and dosdevices)."""
    if kind == "proton":
        return os.path.join(cfg.sub("proton"), "pfx")
    return cfg.wine_prefix


def build_command(cfg: Config, instance_dir: str, loader_installed: bool
                  ) -> Tuple[List[str], Dict[str, str], str]:
    kind = resolve_runner(cfg)
    exe = os.path.join(instance_dir, "ll3.exe")
    args = game_arguments(cfg, loader_installed)
    env = dict(os.environ)
    wrapper = split_command(cfg["wrapper"])
    if kind == "native":
        cmd = [exe] + args
    else:
        env["WINEDLLOVERRIDES"] = dll_overrides(cfg, instance_dir)
        if cfg["wine_debug_quiet"]:
            env.setdefault("WINEDEBUG", "-all")
        if kind == "wine":
            env["WINEPREFIX"] = cfg.wine_prefix
            env.setdefault("WINEARCH", "win64")
            cmd = [wine_binary(cfg), exe] + args
        elif kind == "umu":
            umu = find_umu()
            if not umu:
                raise RunnerError("umu-run was not found in PATH.")
            env["WINEPREFIX"] = cfg.wine_prefix
            env.setdefault("GAMEID", "umu-default")
            if cfg["proton_path"]:
                env["PROTONPATH"] = os.path.dirname(cfg["proton_path"])
            cmd = [umu, exe] + args
        elif kind == "proton":
            proton = default_proton(cfg)
            if not proton:
                raise RunnerError("No Proton installation was found; set its path in Launcher settings.")
            compat = cfg.sub("proton")
            os.makedirs(compat, exist_ok=True)
            env["STEAM_COMPAT_DATA_PATH"] = compat
            env.setdefault("STEAM_COMPAT_CLIENT_INSTALL_PATH", os.path.expanduser("~/.steam/steam"))
            launcher = [proton] if os.access(proton, os.X_OK) else [shutil.which("python3") or "python3", proton]
            cmd = launcher + ["run", exe] + args
        elif kind == "custom":
            base = split_command(cfg["custom_command"])
            if not base:
                raise RunnerError("Set a custom command in Launcher settings.")
            env["WINEPREFIX"] = cfg.wine_prefix
            cmd = base + [exe] + args
        else:
            raise RunnerError("Unknown runner %r" % kind)
        if not IS_WINDOWS:
            # Keyboards with analog keys can take XInput slot 0 under Wine.
            hide = controllers.keyboard_joysticks(controllers.read_input_devices())
            if hide:
                env[controllers.IGNORE_VAR] = controllers.ignore_list(env.get(controllers.IGNORE_VAR, ""), hide)
    env.update(parse_env(cfg["env"]))
    return wrapper + cmd, env, instance_dir


# --------------------------------------------------------------------------
# Prefix preparation (Wine/umu/Proton) and the D: drive
# --------------------------------------------------------------------------

def prepare_prefix(cfg: Config, log: Log) -> None:
    kind = resolve_runner(cfg)
    if kind in ("native",):
        return
    prefix = prefix_dir(cfg, kind)
    if kind in ("wine", "custom") and not os.path.exists(os.path.join(prefix, "system.reg")):
        os.makedirs(prefix, exist_ok=True)
        log("Creating the Wine prefix at %s (first run only, this can take a minute)..." % prefix)
        env = dict(os.environ, WINEPREFIX=prefix, WINEARCH="win64", WINEDEBUG="-all",
                   WINEDLLOVERRIDES="mscoree,mshtml=")
        if kind == "wine":
            wine = wine_binary(cfg)
            cmd = [wine, "wineboot", "--init"]
        else:
            cmd = split_command(cfg["custom_command"]) + ["wineboot", "--init"]
        try:
            proc = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  timeout=600)
            tail = proc.stdout.decode(errors="replace").strip().splitlines()[-5:]
            for line in tail:
                log("  " + line)
        except (OSError, subprocess.SubprocessError) as exc:
            raise RunnerError("Could not create the Wine prefix: %s" % exc)
    if cfg["map_d_drive"]:
        map_wine_drive_d(prefix, cfg.drive_d, log)


def map_wine_drive_d(prefix: str, target: str, log: Log) -> None:
    os.makedirs(os.path.join(target, "LL3"), exist_ok=True)
    dosdevices = os.path.join(prefix, "dosdevices")
    if not os.path.isdir(dosdevices):
        return  # umu/Proton create the prefix on first launch; mapped next time
    link = os.path.join(dosdevices, "d:")
    if os.path.islink(link):
        if os.path.realpath(link) == os.path.realpath(target):
            return
        cur = os.readlink(link)
        if "drive_d" not in cur:
            log("Wine drive D: already points to %s; leaving it alone." % cur)
            return
        os.unlink(link)
    elif os.path.exists(link):
        return
    os.symlink(target, link)
    log("Mapped Wine drive D: to %s" % target)


def windows_drive_free(letter: str = "D") -> bool:
    return not os.path.exists("%s:\\" % letter)


def windows_subst_d(target: str, log: Log) -> bool:
    """Create a temporary D: drive with subst. Returns True if we created it."""
    if not IS_WINDOWS or not windows_drive_free("D"):
        return False
    os.makedirs(os.path.join(target, "LL3"), exist_ok=True)
    res = subprocess.run(["subst", "D:", target], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if res.returncode == 0:
        log("Created drive D: -> %s (removed again when the game exits)" % target)
        return True
    log("Could not create drive D: (%s)" % res.stdout.decode(errors="replace").strip())
    return False


def windows_unsubst_d() -> None:
    subprocess.run(["subst", "D:", "/D"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def windows_vcruntime_missing() -> bool:
    if not IS_WINDOWS:
        return False
    sysdir = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    return not os.path.exists(os.path.join(sysdir, "vcruntime140.dll"))


VC_REDIST_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"


# --------------------------------------------------------------------------
# Process handling
# --------------------------------------------------------------------------

class GameProcess:
    """Runs the game, streams its output to *log* and to a log file."""

    def __init__(self, cmd: List[str], env: Dict[str, str], cwd: str, log_file: str,
                 log: Log, on_exit: Callable[[int], None]):
        self.cmd, self.env, self.cwd = cmd, env, cwd
        self.log, self.on_exit = log, on_exit
        self.log_file = log_file
        self.proc: Optional[subprocess.Popen] = None
        self.started = 0.0

    def start(self) -> None:
        os.makedirs(os.path.dirname(self.log_file), exist_ok=True)
        flags = 0
        if IS_WINDOWS:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.proc = subprocess.Popen(self.cmd, env=self.env, cwd=self.cwd,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, creationflags=flags)
        except OSError as exc:
            raise RunnerError("Could not start the game: %s" % exc)
        self.started = time.time()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        assert self.proc is not None
        with open(self.log_file, "w", encoding="utf-8", errors="replace") as fh:
            fh.write("$ %s\n" % " ".join(self.cmd))
            for raw in iter(self.proc.stdout.readline, b""):
                line = raw.decode("utf-8", errors="replace").rstrip()
                fh.write(line + "\n")
                fh.flush()
                self.log(line)
        code = self.proc.wait()
        self.on_exit(code)

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self, cfg: Optional[Config] = None) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if cfg is not None and not IS_WINDOWS:
            kill_wine_game(cfg, self.cwd)


def _wineserver_for(cfg: Config, kind: str) -> Tuple[str, str]:
    """(wineserver program, prefix) for the chosen runner."""
    if kind == "proton":
        base = os.path.dirname(default_proton(cfg))
        for cand in ("files/bin/wineserver", "dist/bin/wineserver"):
            path = os.path.join(base, cand)
            if os.path.exists(path):
                return path, prefix_dir(cfg, kind)
        return "", prefix_dir(cfg, kind)
    if kind == "umu":
        roots = [os.path.dirname(cfg["proton_path"])] if cfg["proton_path"] else []
        roots += sorted(glob.glob(os.path.expanduser("~/.local/share/Steam/compatibilitytools.d/UMU-Proton*")))
        for r in roots:
            path = os.path.join(r, "files", "bin", "wineserver")
            if os.path.exists(path):
                return path, cfg.wine_prefix
        return shutil.which("wineserver") or "", cfg.wine_prefix
    try:
        wine = wine_binary(cfg)
        server = os.path.join(os.path.dirname(wine), "wineserver")
        if not os.path.exists(server):
            server = shutil.which("wineserver") or ""
    except RunnerError:
        server = shutil.which("wineserver") or ""
    return server, cfg.wine_prefix


def kill_wine_game(cfg: Config, instance_dir: str) -> None:
    """Stop the game and every Wine process of its prefix."""
    kind = resolve_runner(cfg)
    server, prefix = _wineserver_for(cfg, kind)
    if server:
        try:
            subprocess.run([server, "-k"], env=dict(os.environ, WINEPREFIX=prefix), timeout=20,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass
    # Fallback: any ll3.exe started from the launcher's own game folder copy.
    import signal
    needles = {os.path.join(instance_dir, "ll3.exe").replace("/", "\\").lower(),
               os.path.join(instance_dir, "ll3.exe").lower()}
    for pid, cmd in _processes():
        low = cmd.lower()
        if any(n in low for n in needles):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def _processes() -> List[Tuple[int, str]]:
    out: List[Tuple[int, str]] = []
    if os.path.isdir("/proc"):
        for name in os.listdir("/proc"):
            if name.isdigit():
                try:
                    with open("/proc/%s/cmdline" % name, "rb") as fh:
                        out.append((int(name), fh.read().replace(b"\0", b" ").decode(errors="replace")))
                except OSError:
                    pass
        return out
    try:
        res = subprocess.run(["ps", "-axo", "pid=,command="], stdout=subprocess.PIPE, timeout=10)
        for line in res.stdout.decode(errors="replace").splitlines():
            pid, _, cmd = line.strip().partition(" ")
            if pid.isdigit():
                out.append((int(pid), cmd))
    except (OSError, subprocess.SubprocessError):
        pass
    return out
