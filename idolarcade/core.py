"""High-level operations shared by the GUI and the command line."""
from __future__ import annotations

import glob
import os
import struct
import time
from typing import Callable, List, Optional

from . import arcade_settings, builtinmods, framerate, instance, menucontrols, mods, mousehide, quitscreen, renderscale, runner, sifacpatch
from . import mods as mods_module
from .config import IS_WINDOWS, LAUNCHER_DIR, Config, check_game_dir

Log = Callable[[str], None]
__version__ = "1.0.0"


class Launcher:
    def __init__(self, cfg: Optional[Config] = None):
        self.cfg = cfg or Config()
        self.library = mods.ModLibrary(self.cfg.mods_dir, self.cfg.values.setdefault("mods", []),
                                       superseded=builtinmods.match)
        self.game: Optional[runner.GameProcess] = None
        self._subst_created = False
        self.notices: List[str] = []   # things to tell the user once (shown in the log)
        self._migrate_controller_layout()
        if builtinmods.migrate(self.cfg, self.library, self.notices.append):
            self.cfg.save()

    # -- mods ------------------------------------------------------------------
    def active_mods(self) -> List[mods_module.Mod]:
        """Every mod that is on: the built-in ones first, then the Mods list in its order."""
        return builtinmods.active_mods(self.cfg) + self.library.enabled()

    def active_count(self) -> int:
        return len(builtinmods.enabled(self.cfg)) + len(self.library.enabled())

    def _migrate_controller_layout(self) -> None:
        """Once: move an ini still on SifacPatch's controller layout to the launcher's."""
        if self.cfg.values.get("controller_layout_v2"):
            return
        loader = self.loader
        if not loader.installed:
            return
        try:
            sifacpatch.use_launcher_layout(loader.ini_path, only_if_stock=True)
            sifacpatch.use_launcher_layout(loader.ini_path + ".default")
        except OSError:
            return
        self.cfg.values["controller_layout_v2"] = True
        self.cfg.save()

    # -- loader ----------------------------------------------------------------
    @property
    def loader(self) -> sifacpatch.LoaderInfo:
        return sifacpatch.LoaderInfo(self.cfg.loader_dir)

    def install_loader(self, source: str) -> sifacpatch.LoaderInfo:
        info = sifacpatch.install(source, self.cfg.loader_dir)
        return info

    def find_loader_zips(self) -> List[str]:
        """SifacPatch release zips sitting in the game folder or next to it."""
        found = []
        dirs = [self.cfg.game_dir, os.path.dirname(self.cfg.game_dir or ""), LAUNCHER_DIR,
                os.path.expanduser("~/Downloads")]
        for d in dirs:
            if not d or not os.path.isdir(d):
                continue
            for p in sorted(glob.glob(os.path.join(glob.escape(d), "*.zip"))):
                if p not in found and "sifac" in os.path.basename(p).lower() and sifacpatch.zip_is_sifacpatch(p):
                    found.append(p)
        return found

    # -- checks ------------------------------------------------------------------
    def problems(self) -> List[str]:
        out = check_game_dir(self.cfg.game_dir)
        ok, msg = runner.runner_status(self.cfg)
        if not ok:
            out.append(msg)
        if not self.loader.installed:
            out.append("SifacPatch is not installed - the game needs it to run without arcade "
                       "hardware.")
        if runner.windows_vcruntime_missing():
            out.append("The Microsoft Visual C++ 2015-2022 runtime (x64) is missing; SifacPatch "
                       "needs it: " + runner.VC_REDIST_URL)
        return out

    # -- build / launch ------------------------------------------------------------
    def build(self, log: Log = print) -> instance.BuildResult:
        self.library.refresh()
        loader = self.loader
        files = loader.files() if loader.installed else []
        mods = self.active_mods()
        n = len(self.library.enabled())   # the Mods list; Free play and Button labels are settings
        for b in builtinmods.enabled(self.cfg):
            log("%s: on." % builtinmods.label(b.key))
        labels = self.key_labels(log) if any(m.key_labels for m in mods) else None
        fps_folder = framerate.write_mod(self.cfg.data_dir, self.cfg["frame_rate"])
        if fps_folder:
            mods = mods + [mods_module.Mod(fps_folder)]
            fps = framerate.normalize(self.cfg["frame_rate"])
            log("Frame rate: %s." % framerate.label(fps))
            if fps == framerate.UNLIMITED:
                log("WARNING: " + framerate.UNLIMITED_WARNING)
        rs_folder = renderscale.write_mod(self.cfg.data_dir, self.cfg["render_size"], self._ini_get())
        if rs_folder:
            mods = mods + [mods_module.Mod(rs_folder)]
            size = renderscale.resolve(renderscale.normalize(self.cfg["render_size"]), self._ini_get())
            log("Render resolution: %dx%d." % size)
        nav_folder = menucontrols.write_mod(self.cfg.data_dir, bool(self.cfg["menu_controls"]),
                                            self._ini_get())
        if nav_folder:
            mods = mods + [mods_module.Mod(nav_folder)]
            log("Menu controls: on.")
        quit_folder = quitscreen.write_mod(self.cfg.data_dir, bool(self.cfg["quit_screen"]))
        if quit_folder:
            mods = mods + [mods_module.Mod(quit_folder)]
            log("Goodbye screen on quit: on.")
        live_only = bool(self.cfg["hide_mouse_live_only"])
        mouse_folder = mousehide.write_mod(self.cfg.data_dir, bool(self.cfg["hide_mouse"]), live_only)
        if mouse_folder:
            mods = mods + [mods_module.Mod(mouse_folder)]
            log("Hide the mouse: on%s." % (" (lives only)" if live_only else ""))
        res = instance.build(self.cfg.game_dir, self.cfg.instance_dir, self.cfg.cache_dir,
                             loader_files=files, mods=mods,
                             skip_paths=[LAUNCHER_DIR, self.cfg.data_dir], log=log, key_labels=labels)
        log("Game folder ready: %d mod%s active, %d archive%s rebuilt, %d reused." % (
            n, "" if n == 1 else "s", len(res.rebuilt), "" if len(res.rebuilt) == 1 else "s",
            len(res.reused)))
        for w in res.warnings:
            log("WARNING: " + w)
        return res

    def _ini_get(self):
        """A (section, key) -> value reader for SifacPatch.ini, or None if there is none."""
        if self.loader.installed and os.path.isfile(self.loader.ini_path):
            doc = sifacpatch.IniDocument.load(self.loader.ini_path)
            return doc.get
        return None

    def key_labels(self, log: Log = print):
        """The :class:`keylabels.LabelPlan` for button-label mods, from SifacPatch.ini."""
        from . import controllers, keylabels
        doc = None
        if self.loader.installed and os.path.isfile(self.loader.ini_path):
            doc = sifacpatch.IniDocument.load(self.loader.ini_path)

        def ini_get(section, key):
            return doc.get(section, key) if doc else None

        steam = self.steam_slot(os.environ)
        plan = keylabels.make_plan(self.cfg["button_labels"], ini_get, self.game_slot(ini_get, steam),
                                   steam=steam is not None)
        log("Button labels: %s" % plan.describe())
        return plan

    def steam_slot(self, env) -> Optional[int]:
        """Steam Input's controller slot, if the game is to read it (see _controller_setup)."""
        from . import controllers
        if self.cfg["controller_slot"] != "auto":
            return None
        return controllers.steam_input_slot(env)

    @staticmethod
    def game_slot(ini_get, steam: Optional[int]) -> Optional[int]:
        """The XInput slot SifacPatch reads, or None if its controller support is off."""
        if str(ini_get("Controller", "Enabled") or "true").strip().lower() in ("false", "0", "no"):
            return None
        if steam is not None:
            return steam
        try:
            return max(0, min(3, int((ini_get("Controller", "UserIndex") or "0").strip())))
        except ValueError:
            return 0

    def launch(self, log: Log = print, on_exit: Callable[[int], None] = lambda c: None
               ) -> runner.GameProcess:
        if self.game and self.game.running:
            raise runner.RunnerError("The game is already running.")
        problems = check_game_dir(self.cfg.game_dir)
        if problems:
            raise runner.RunnerError(" ".join(problems))
        self.build(log)
        runner.prepare_prefix(self.cfg, log)
        if IS_WINDOWS and self.cfg["windows_subst_d"]:
            self._subst_created = runner.windows_subst_d(self.cfg.drive_d, log)
        for w in arcade_settings.apply(self.cfg, self.active_mods(), log):
            log("Warning: " + w)
        cmd, env, cwd = runner.build_command(self.cfg, self.cfg.instance_dir, self.loader.installed)
        self._controller_setup(env, log)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        log_file = os.path.join(self.cfg.logs_dir, "game-%s.log" % stamp)
        self._prune_logs()


        def exited(code: int) -> None:
            if self._subst_created:
                runner.windows_unsubst_d()
                self._subst_created = False
            on_exit(code)

        log("Starting: %s" % " ".join(cmd))
        self.game = runner.GameProcess(cmd, env, cwd, log_file, log, exited)
        self.game.start()
        return self.game

    def _controller_setup(self, env, log: Log) -> None:
        """Log hidden keyboard joysticks, and point SifacPatch at Steam Input's controller."""
        from . import controllers
        hidden = env.get(controllers.IGNORE_VAR, "")
        for vendor, product, name in controllers.keyboard_joysticks(controllers.read_input_devices()):
            if "0x%04x/0x%04x" % (vendor, product) in hidden and not IS_WINDOWS:
                log("Controller: hiding the joystick part of %s, so it can't take the controller's place."
                    % (name or "a keyboard"))
        if not self.loader.installed:
            return
        changes = {}
        doc = sifacpatch.IniDocument.load(self.loader.ini_path)
        slot = self.steam_slot(env)
        if slot is not None and (doc.get("Controller", "UserIndex") or "0").strip() != str(slot):
            changes[("Controller", "UserIndex")] = str(slot)
            log("Controller: Steam Input put your controller in slot %d; the game reads that slot this time."
                % slot)
        changes.update(self._version_profile(doc))
        if not changes:
            return
        for (section, key), value in changes.items():
            doc.set(section, key, value)
        target = os.path.join(self.cfg.instance_dir, "SifacPatch.ini")
        tmp = target + ".tmp"
        doc.save(tmp)
        os.replace(tmp, target)  # a new file, so a hard link to your own ini is never written through

    def _version_profile(self, doc) -> dict:
        """SifacPatch recognises the game by its [Version] profile, which includes the
        image size. Mods that add code to ll3.exe make the image bigger, so the game's
        copy of the ini gets the patched size (and the profile, if the ini has none)."""
        from . import patchers
        exe = os.path.join(self.cfg.instance_dir, "ll3.exe")
        try:
            with open(exe, "rb") as fh:
                head = fh.read(0x1000)
            stamp = patchers.pe_timestamp(head)
            size = patchers.size_of_image(head)
        except (OSError, patchers.PatchError, struct.error):
            return {}
        profile = doc.sections().get("Version") or {}
        if not profile:
            default = self.loader.ini_path + ".default"
            if os.path.isfile(default):
                profile = sifacpatch.IniDocument.load(default).sections().get("Version") or {}
        try:
            if int(profile.get("TimeDateStamp", "0"), 0) != stamp:
                return {}
            if int(profile.get("SizeOfImage", "0"), 0) == size and doc.sections().get("Version"):
                return {}
        except ValueError:
            return {}
        out = {("Version", k): v for k, v in profile.items()}
        out[("Version", "SizeOfImage")] = "0x%08X" % size
        return out

    def stop(self) -> None:
        if self.game:
            self.game.stop(self.cfg)

    def _prune_logs(self, keep: int = 20) -> None:
        logs = sorted(glob.glob(os.path.join(glob.escape(self.cfg.logs_dir), "game-*.log")))
        for old in logs[:-keep]:
            try:
                os.remove(old)
            except OSError:
                pass

    def sifacpatch_log(self) -> str:
        return os.path.join(self.cfg.instance_dir, "SifacPatch.log")
