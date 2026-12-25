# Idol Arcade Launcher

An unofficial, open-source launcher and mod manager for the arcade rhythm game
**Love Live! School idol festival \~after school ACTIVITY\~** (Next Stage 2.4.1),
for Windows, Linux and macOS.

[Download](../../releases/latest) · [Built-in mods](#built-in-mods) · [Making mods](#making-mods) · [Legal](#legal)

> [!IMPORTANT]
> Idol Arcade Launcher contains **no game files, no artwork from the game and no
> third-party binaries**. It has no game server, no keys and no mod that unlocks
> content. You need your own lawfully obtained copy of the game. This project does
> not say where to get the game or SifacPatch; issues asking for them will be closed.

## What it does

- **Play**: one button. Starts the game natively on Windows, or through
  Wine / Proton / umu-launcher on Linux and macOS. It finds what's installed
  and tells you how to fix anything that's missing.
- **SifacPatch setup**: installs SifacPatch (a separate community project that
  emulates the arcade hardware so the game runs on a PC) from a zip you already
  have, and edits its display, input and hardware settings for you.
- **Game settings and Controls**: change the display, input and hardware
  options with checkboxes, drop-downs and "press a key" buttons, instead of
  editing the INI file by hand. A controller's nine rhythm buttons default to
  L2/LT, L1/LB, Left, Down, Square/X, Cross/A, Circle/B, R1/RB, R2/RT (left to
  right).
- **Any frame rate**: the game is locked to 60 fps; pick 30, 75, 120, 144,
  240, any number you type, or Unlimited on the Game settings page. Lives keep
  their normal speed at every frame rate: notes, music, dances, camera cuts and
  effects stay in time. Unlimited is untested and may not work properly.
- **Any render resolution**: the game always draws at 1920×1080 and stretches
  that to your window. Pick any size on the Game settings page (or "Same as
  window size"): bigger for a sharp picture on 1440p and 4K screens, bigger
  than your window for smoother edges, or smaller for a slow computer. Buttons,
  notes and menus stay in place.
- **Menu controls**: move around the menus with WASD or the arrow keys (A / D
  pick the next item and turn the page at the end of a list, W / S turn pages),
  with the mouse (click an item to pick it, click it again to confirm,
  right-click to go back), or with a controller (D-pad or left stick to move, A
  to confirm, B to go back). Lives keep your rhythm keys and buttons. On by
  default; switch it off on the Controls page.
- **Goodbye screen on quit**: closing the game (Alt+F4 or the close button) in
  the middle of a play ends the play properly first, then the game closes.
  Close it again, or close it during the goodbye screen, to quit at once. On by
  default; switch it off on the Game settings page.
- **Hide the mouse**: the cursor disappears from the game window after 3
  seconds without moving and comes back when you move the mouse, or only during
  lives if you prefer. Change it on the Game settings page.
- **Built-in mods**: tick them on the Game settings page, nothing to download.
- **Your own mods**: install mods from a `.zip` or folder, turn them on and
  off, and change their order. Your game folder is **never modified**; mods are
  applied to a separate copy.
- **Asset explorer**: browse the `.pac` archives of your own copy, preview
  textures, export them as PNG/DDS, and start a mod from any file in two
  clicks. Replacement PNGs are converted back to the game's texture format
  (BC7/BC3/BC1…) automatically.
- **Feels like a normal app**: the launcher adds itself to your app menu (Start
  menu on Windows) when it starts, with a desktop shortcut if you want one
  (**Launcher settings → Shortcuts**). Messages and questions use your system's
  own dialogs. **Launcher settings → Delete Idol Arcade Launcher** removes the
  launcher and its shortcuts; you choose whether to keep your settings and
  mods. Your game folder is never touched.

## Requirements

- Only when running from source: Python **3.8+** with Tkinter (included with
  the python.org installers). The [downloads](#download) include their own
  Python. [Pillow](https://pypi.org/project/Pillow/) is optional and makes
  texture conversion faster.
- **Windows:** the game needs the
  [Visual C++ Redistributable (x64)](https://aka.ms/vs/17/release/vc_redist.x64.exe).
- **Linux:** Wine (with smart-card support, see below) or Proton (Steam's
  Proton, GE-Proton, or umu-launcher).
- **macOS:** a Wine build with Direct3D 11 support (for example CrossOver, or
  Wine with DXVK/MoltenVK). macOS support is experimental.

<a id="download"></a>

## Download

Ready-to-run builds are on the [Releases](../../releases/latest) page. They
include their own Python, so you don't need to install anything else:

| System | Download | How to start it |
|---|---|---|
| Windows | `Idol-Arcade-Launcher-Windows.exe` | Double-click it. |
| Linux | `Idol-Arcade-Launcher-x86_64.AppImage` | Make it executable (`chmod +x`, or *Properties → Allow executing*), then double-click it. |
| macOS (M1 and later) | `Idol-Arcade-Launcher-macOS-AppleSilicon.zip` | Unzip, move *Idol Arcade Launcher* to Applications, then right-click it and choose **Open** the first time. |
| macOS (Intel) | `Idol-Arcade-Launcher-macOS-Intel.zip` | The same. |

The builds aren't signed, so Windows SmartScreen may say "Windows protected
your PC": press **More info → Run anyway**. On macOS 15 and later, if
right-click → Open isn't offered, open **System Settings → Privacy & Security**
and press **Open Anyway**.

The downloads update themselves: when a new version is released, the launcher
asks when it starts, then downloads it, checks it against the release's
`SHA256SUMS` and restarts. Turn this off under **Launcher settings → Updates**
(*Check now* checks by hand). Running from source, new versions are only
announced.

The Windows .exe and the AppImage keep their settings in a `data` folder next
to the file when that folder is writable; the macOS app uses
`~/Library/Application Support/Idol Arcade Launcher`.

## Starting it from source

Download or clone this repository, then:

| System  | Double-click                            | or in a terminal            |
|---------|-----------------------------------------|-----------------------------|
| Windows | `Idol Arcade Launcher (Windows).bat`    | `py -3 -m idolarcade`       |
| macOS   | `Idol Arcade Launcher (macOS).command`  | `python3 -m idolarcade`     |
| Linux   | `Idol Arcade Launcher (Linux).sh`       | `python3 -m idolarcade`     |

On first start it asks for your game folder (the one containing `ll3.exe`) and
offers to install a SifacPatch zip if it finds one.

If Tkinter is missing on Linux, install it with the command for your
distribution:

| Distribution | Command |
|---|---|
| Fedora / RHEL | `sudo dnf install python3-tkinter` |
| Debian / Ubuntu / Mint | `sudo apt install python3-tk` |
| Arch / Manjaro / SteamOS | `sudo pacman -S tk` |
| openSUSE | `sudo zypper install python3-tk` |
| Void | `sudo xbps-install python3-tkinter` |
| Alpine | `sudo apk add python3-tkinter` |

### Linux: "winscard.dll not found"

The game uses Windows' smart-card API. Some distributions ship it in a
separate package (Fedora: `sudo dnf install wine-smartcard`). Steam's Proton
and GE-Proton include it. The launcher checks this before starting the game,
and in *Automatic* mode it picks a Wine/Proton that has everything the game
needs.

### Linux: the controller does nothing

The game reads one XInput controller slot (**Controls → Controller number**).
Two things can put your controller in another slot, and the launcher handles
both:

- Keyboards with analog keys (Wooting, Keychron HE and others) also act as a
  joystick, and Wine can give that joystick slot 0. The launcher hides the
  joystick part of such keyboards from the game.
- When you start the launcher from Steam, Steam Input picks the slot for its
  virtual controller, and may skip slot 0. With **Use the controller Steam
  Input gives the game** ticked (the default), the game reads the slot Steam
  picked.

<a id="built-in-mods"></a>

## Built-in mods

Tick the ones you want under **Built-in mods** on the **Game settings** page
(hover over one to see what it does), then press **Play**. They are all off
until you tick them, and turning one off undoes it completely. They only work
with Next Stage 2.4.1, and they all work together.

A mod is built in only if it contains **none of the game's own content** (no
text, images, sounds or models), **unlocks nothing** and **leaves the game's
online and card checks alone**. Free Play Mode changes one of the game's own
operator settings. Keybind Labels adds new code and icons, applied to the copy
the launcher makes of your own game.

| Mod | What it does |
|---|---|
| **Free Play Mode** | Start a game without inserting coins. It sets the operator setting **Play mode** to **Free play**; turn it off and the setting goes back. |
| **Keybind Labels** | Shows which key or controller button plays each rhythm button, on the nine buttons and on every note. The labels follow your bindings in **Controls** and switch as you play: keyboard keys when you use the keyboard, Xbox, PlayStation or Steam Deck buttons when you use a controller (or pick one set under **Controls → Button labels**). The icons are drawn by this project's own build script. |

Translations, and other mods that carry the game's text or art, are not built
in and are not hosted here. You can still add mods you have yourself on the
**Mods** page.

Had these as separate downloads from the old SIFAC Mods page? The launcher
notices the copies in your Mods list the first time it starts, ticks the
matching boxes for the ones that were on and removes the copies.

<a id="making-mods"></a>

## Making mods

A mod is a folder (or `.zip` of one) laid out **like the game folder**:

```
MyMod/
  mod.json                         (optional: name, version, author, description)
  preview.png                      (optional)
  ui/ui_title.pac/texture.pac/event_title_img_1.png
  sound/some_file.acb              (replaces a whole file)
```

- A path **through** a `.pac` archive replaces one entry inside that archive
  (nested archives work too, as in the example above).
- Textures can be `.png` or `.dds`. They are converted to the game's format,
  keeping the original's size and mip levels.
- A `.zip` or folder can also bundle several mods, each in its own folder with
  its own `mod.json`. Adding it adds every one of them.
- **Watch folder…** on the Mods page picks a folder (for example where you
  download mod zips). Every mod in it is added, and the launcher keeps checking
  it: a new zip or mod folder you put there is added within a few seconds, and
  a changed one replaces its old copy in the same place in the list. A mod you
  remove from the launcher isn't added again unless its file changes.
- Duplicates are hidden: two mods whose files hash the same (`mod.json` and
  readme files don't count) show up once, as the newest version. Different
  mods that share a name are both kept and shown as "Name", "Name (2)" and so
  on.
- Mods lower in the list win when two mods change the same file.
  *Check for conflicts* on the Mods page lists them.
- The easiest way to start: open the **Asset explorer**, select a texture, and
  press **Add to mod**. Then edit the PNG that appears in your mod folder.

`mod.json` example:

```json
{ "name": "Pink title screen", "version": "1.0", "author": "you", "description": "..." }
```

Archive entries are replaced by name. A `.png` or `.dds` whose name matches no
entry is **added** to the archive as a new texture (modelled on the archive's
own textures); other kinds of entries can only be replaced.

When you share a mod, share only your own work: a mod that contains files or
text copied from the game redistributes the rights holders' work.

### Button labels

A mod can draw the player's own bindings onto a texture. Add a `key_labels`
block to its `mod.json`:

```json
"key_labels": {
  "atlas": "ui/ui_ingame.pac/texture.pac/ui_zkeylabels.png",
  "icons": "icons",
  "cell": [192, 384],
  "centres": [[96, 192], [96, 192], "...nine in all, one per rhythm button"]
}
```

`icons/` holds one folder per label set: `keyboard`, `xbox`, `playstation` and
`steamdeck`, each with a PNG per key or button (`A.png`, `Space.png`,
`Semicolon.png`, `Numpad7.png`, `LeftTrigger.png`, `DPadLeft.png` and so on,
plus `_unknown.png` for anything missing). When you press Play the launcher
picks a set, looks up what each rhythm button is bound to in Controls and lays
the nine icons side by side into the `atlas` texture. Each icon is centred on
its button's point in `centres`, and the icons folder isn't copied to the game.

The set is chosen under **Controls → Button labels**. Automatic uses the
controller's set if one is connected: Microsoft pads get Xbox, Sony pads
PlayStation, and Valve hardware (Steam Deck, Steam controllers) Steam Deck.
Other gamepads get Xbox, whose layout XInput follows. With no controller, or
controller input turned off, it uses the keyboard.

A `key_labels` block with `"atlas_controller"` (a second texture path) and
`"inputs": {"file": "ll3.exe", "va": "0x..."}` makes labels that switch while
playing: `atlas` gets the keyboard labels, `atlas_controller` the
controller's, and the launcher writes 11 bytes at `va` in the patched
executable: the nine rhythm keys' Windows key codes, the XInput slot the game
reads (255 for none) and the set to show first (0 keyboard, 1 controller).

An `ll3.exe.patch.json` can change bytes and add a code section with
`"sections"` (see `idolarcade/patchers.py`). Bytes are checked against the
expected originals first, so a different game build is refused rather than
corrupted. A new section makes the game's image bigger, so the game's copy of
SifacPatch.ini gets the new size in its `[Version]` profile; your own
SifacPatch.ini is not changed.

## Command line

```
python3 -m idolarcade                 # GUI
python3 -m idolarcade status          # what's installed, what's missing
python3 -m idolarcade play            # build and start the game
python3 -m idolarcade install-loader SifacPatch-windows-x64.zip
python3 -m idolarcade mods | import <zip> | enable/disable/remove <name>
python3 -m idolarcade enable free_play      # built-in mods too (see `mods`)
python3 -m idolarcade ls ui/ui_title.pac texture.pac
python3 -m idolarcade extract ui/ui_title.pac out/ --images png
```

Use `--data <folder>` to keep settings somewhere else.

## Where things are stored

Everything goes into `data/` next to the launcher (portable mode). If that
folder isn't writable, it goes into your user data folder
(`%APPDATA%\Idol Arcade Launcher`,
`~/Library/Application Support/Idol Arcade Launcher` or
`~/.local/share/idol-arcade-launcher`). Override this with the
`IDOL_ARCADE_DATA` environment variable.

| Folder | Contents |
|---|---|
| `data/mods/` | your mods |
| `data/builtin/` | the built-in mods in use, and the launcher's own game patches |
| `data/loader/SifacPatch/` | the installed SifacPatch and its `SifacPatch.ini` |
| `data/instance/` | the copy the game runs from: links to your game files, plus patched files |
| `data/cache/` | patched archives, reused between launches |
| `data/drive_d/` | the game's `D:\` drive (Wine) |
| `data/wineprefix/`, `data/proton/` | Wine/Proton prefixes |
| `data/logs/` | game output from each launch |

## Development

```
python3 -m unittest discover -s tests -t .
```

`python3 packaging/build.py linux macos windows` makes the release downloads
(AppImage, macOS apps and the Windows .exe) on Linux; the Windows build needs
Wine.

The built-in mods live in `idolarcade/builtin_mods/`, laid out like any other
mod. Their sources are in `source/`:

- `source/keybind-labels/`: `keylabels.s` is the code Keybind Labels adds to
  `ll3.exe` (a section of its own at 0x140c3a000); `build.py` assembles it and
  draws the label icons (needs GNU binutils, Pillow and the Noto Sans fonts).
- `source/menu-controls/`, `source/quit-screen/`, `source/mouse-hide/` and
  `source/render-scale/` are the code of the launcher's own game patches.

Only the Python standard library is used. The tests create fake game folders in
a temporary directory and never touch a real installation.

Contributions follow the same rule as the built-in mods: no game files, game
text or game art in the repository, nothing that unlocks content, and nothing
that gets around copy protection, card checks or online checks.

<a id="legal"></a>

## Legal

- Idol Arcade Launcher is an unofficial fan project. It is not affiliated
  with, endorsed by or sponsored by the game's rights holders. It is free and
  takes no payments or donations.
- *Love Live!*, *Love Live! School idol festival* and *\~after school
  ACTIVITY\~* belong to their respective owners, as do the game and its
  characters, music, text and artwork. The names appear here only to say which
  game the launcher works with.
- This repository holds the project's own code and icons, and small patches for
  `ll3.exe`. Each patch lists the few original bytes it replaces, to check that
  it is changing the right version. The launcher works only with a copy of the
  game you supply, and changes only a separate copy it makes of it.
- SifacPatch is a separate project by its own authors. It is not included in,
  or linked from, this repository. It has options of its own that change checks
  the game makes; this launcher doesn't show or change those.
- **Rights holders:** if you believe something here infringes your rights,
  please open an issue or contact kururin625 through GitHub and it will be
  removed promptly. You can also use
  [GitHub's DMCA takedown process](https://docs.github.com/en/site-policy/content-removal-policies/dmca-takedown-policy).

License: MIT (see `LICENSE`). It covers this project's own code only.

Made by kururin625.
