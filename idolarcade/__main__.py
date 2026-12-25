"""Entry point: ``python -m idolarcade`` opens the GUI; subcommands are for scripting."""
from __future__ import annotations

import argparse
import os
import sys


def _cli(argv) -> int:
    from . import builtinmods, pac, texture
    from .core import Launcher, __version__

    ap = argparse.ArgumentParser(prog="idolarcade",
                                 description="Idol Arcade Launcher - run and mod the game (no arguments opens the GUI).")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--data", help="use another data folder")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("gui", help="open the graphical launcher (default)")
    sub.add_parser("status", help="show what is set up and what is missing")
    sub.add_parser("build", help="prepare the game folder with the enabled mods")
    sub.add_parser("play", help="build and start the game, wait for it to exit")
    p = sub.add_parser("set-game", help="set the game folder")
    p.add_argument("folder")
    p = sub.add_parser("install-loader", help="install SifacPatch from its zip")
    p.add_argument("zip")
    sub.add_parser("mods", help="list the built-in mods and the added mods in load order")
    p = sub.add_parser("import", help="import a mod (.zip or folder; a bundle of several mods adds each one)")
    p.add_argument("path")
    for name in ("enable", "disable", "remove"):
        p = sub.add_parser(name, help="%s a mod (enable/disable also take a built-in mod's name, "
                                      "e.g. free_play)" % name)
        p.add_argument("mod_id")
    p = sub.add_parser("ls", help="list an archive (optionally inside a nested archive)")
    p.add_argument("pac")
    p.add_argument("inner", nargs="?", default="", help="path inside, e.g. texture.pac")
    p = sub.add_parser("extract", help="extract an archive into a folder")
    p.add_argument("pac")
    p.add_argument("dest")
    p.add_argument("--images", choices=["none", "png", "dds"], default="none",
                   help="also convert textures to PNG or DDS")
    p = sub.add_parser("export-text", help="write the game's text as *.patch.json templates (for translations)")
    p.add_argument("dest")
    p.add_argument("--all", action="store_true", help="include text without Japanese characters")
    args = ap.parse_args(argv)

    if args.cmd in (None, "gui"):
        from .gui.app import main as gui_main
        return gui_main(args.data)

    if args.cmd in ("ls", "extract"):
        with pac.PacFile(args.pac) as pf:
            arc = pf.archive
            for part in [p for p in args.inner.replace("\\", "/").split("/") if p]:
                e = arc.get(part)
                if e is None:
                    print("no entry %r" % part, file=sys.stderr)
                    return 1
                arc = arc.child(e)
            if args.cmd == "ls":
                for e in arc:
                    kind = "archive" if arc.is_archive(e) else ""
                    magic = arc.content_magic(e)
                    if magic == texture.BTX_MAGIC:
                        kind = "texture"
                    print("%-6s %10d  %-5s %-8s %s" % (e.type, e.size, e.compression_name or "",
                                                         kind, e.key))
                return 0
            conv = None
            if args.images != "none":
                def conv(path, data, mode=args.images):
                    yield path, data
                    if data[:4] == texture.BTX_MAGIC:
                        try:
                            if mode == "png":
                                yield path + ".png", texture.btx_to_png(data)
                            else:
                                yield path + ".dds", texture.btx_to_dds(data)
                        except texture.TextureError as exc:
                            print("  (no %s for %s: %s)" % (mode, os.path.basename(path), exc))
            n = pac.extract(arc, args.dest, convert=conv)
            print("%d files extracted to %s" % (n, args.dest))
            return 0

    from .config import Config
    launcher = Launcher(Config(args.data) if args.data else None)
    cfg = launcher.cfg
    for line in launcher.notices:
        print(line)
    if args.cmd == "export-text":
        from . import patchers
        if not cfg.game_dir:
            print("Set the game folder first (set-game).", file=sys.stderr)
            return 1
        n = patchers.export_text(cfg.game_dir, args.dest, not args.all)
        print("%d files written to %s" % (n, args.dest))
        return 0
    if args.cmd == "status":
        from . import runner, sifacpatch
        print("Game folder : %s" % (cfg.game_dir or "(not set)"))
        if os.path.isfile(cfg.game_exe):
            print("Client      : %s" % sifacpatch.identify_client(cfg.game_exe))
        print("Loader      : %s" % launcher.loader.describe())
        print("Runner      : %s" % runner.runner_status(cfg)[1])
        print("Data folder : %s" % cfg.data_dir)
        print("Built-in    : %s" % (", ".join(b.name for b in builtinmods.enabled(cfg)) or "none on"))
        print("Mods        : %d (%d enabled)" % (len(launcher.library.ordered()), len(launcher.library.enabled())))
        for p in launcher.problems():
            print("  ! " + p)
        return 0
    if args.cmd == "set-game":
        cfg["game_dir"] = os.path.abspath(args.folder)
        cfg.save()
        print("Game folder set to %s" % cfg.game_dir)
        return 0
    if args.cmd == "install-loader":
        print(launcher.install_loader(args.zip).describe())
        return 0
    if args.cmd == "mods":
        on_keys = builtinmods.states(cfg)
        for b in builtinmods.BUILTINS:
            print("[%s] %-30s %s (built in)" % ("x" if on_keys[b.key] else " ", b.key, b.name))
        for mod, on in launcher.library.ordered():
            print("[%s] %-30s %s" % ("x" if on else " ", mod.id, mod.name))
        return 0
    if args.cmd == "import":
        for mod in launcher.library.import_all(args.path, cfg.game_dir):
            print("Imported %s (%d files)" % (mod.id, len(mod.files())))
        for name in launcher.library.skipped_builtin:
            print("Skipped %s: it is built in now (idolarcade enable %s)"
                  % (name, builtinmods.find(name).key if builtinmods.find(name) else name))
        cfg.save()
        return 0
    if args.cmd in ("enable", "disable"):
        b = builtinmods.find(args.mod_id) if args.mod_id not in launcher.library.mods else None
        if b:
            builtinmods.set_enabled(cfg, b.key, args.cmd == "enable")
            print("%s (built in): %s" % (b.name, "on" if args.cmd == "enable" else "off"))
        else:
            launcher.library.set_enabled(args.mod_id, args.cmd == "enable")
        cfg.save()
        return 0
    if args.cmd == "remove":
        launcher.library.remove(args.mod_id)
        cfg.save()
        return 0
    if args.cmd == "build":
        launcher.build()
        return 0
    if args.cmd == "play":
        import threading
        done = threading.Event()
        code = [0]

        def on_exit(c):
            code[0] = c
            done.set()
        launcher.launch(print, on_exit)
        try:
            done.wait()
        except KeyboardInterrupt:
            launcher.stop()
        return code[0]
    ap.print_help()
    return 0


def main() -> None:
    sys.exit(_cli(sys.argv[1:]))


if __name__ == "__main__":
    main()
