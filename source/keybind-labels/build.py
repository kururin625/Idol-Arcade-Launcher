"""Build the Keybind Labels mod.

    python3 source/keybind-labels/build.py

Needs GNU binutils (as, ld, objcopy, nm) and Pillow. Writes, under
idolarcade/builtin_mods/Keybind Labels/ (the built-in mod):

  ll3.exe.patch.json   the code in keylabels.s and the two hooks into it
  mod.json             name, description and the key_labels block the
                       launcher reads to build the label texture
  icons/<set>/*.png    one label per key or controller button, for the sets
                       keyboard, xbox, playstation and steamdeck

The launcher picks the set and the nine icons from the player's bindings
when the game is built, so nothing here depends on how keys are bound.
"""
import json
import math
import os
import struct
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
MOD = os.path.join(REPO, "idolarcade", "builtin_mods", "Keybind Labels")

PE_TIMESTAMP = "0x5F9B8F31"            # Next Stage 2.4.1
# The code gets its own section, added to the launcher's copy of ll3.exe after
# the game's last one. Its first 0x800 bytes hold the code and the launcher's
# inputs; the label state follows (zero at start, not stored in the file).
SECTION = {"name": ".kblabel", "va": 0x140c3a000, "size": 0x1000, "characteristics": 0xe0000060}
CODE_ROOM = 0x800
HOOK_C, HOOK_C_ORIG = 0x1402cf9c9, "48 8b 5c 24 48"   # end of the ring screen's constructor
HOOK_B, HOOK_B_ORIG = 0x1402cebce, "89 41 28 f3 0f 10 43 fc"
HOOK_F, HOOK_F_ORIG = 0x1402ceb4e, "e8 7d 47 06 00"   # judge ring layer update: call BASE_UPDATE
HOOK_N, HOOK_N_ORIG = 0x1402cff1e, "83 bf 18 01 00 00 02"   # end of a note's constructor
HOOK_J, HOOK_J_ORIG = 0x1402d0b89, "83 7a 4c 01 0f 85 a0 00 00 00"   # a note is judged
SYMBOLS = {
    "STATE": SECTION["va"] + CODE_ROOM,
    "UICTX": 0x140bc2418, "TEXMGR": 0x140b4cdc8,
    "FIND_TEXTURE": 0x1402d9810, "MAKE_SPRITE": 0x1403330d0,
    "LAYER_CTOR": 0x140332f40, "ADD_CHILD": 0x1403133a0, "BASE_UPDATE": 0x1403332d0,
    "GET_MODULE_HANDLE_W": 0x140531438, "GET_PROC_ADDRESS": 0x140531440,
    "XINPUT_GET_STATE": 0x140531ad0,
    "BACK_C": 0x1402cf9ce, "BACK_B": 0x1402cebd6, "BACK_F": 0x1402ceb53,
    "BACK_N": 0x1402cff25, "BACK_J": 0x1402d0b93, "SKIP_J": 0x1402d0c33,
}

CELL = (192, 384)                      # one label cell; the ring centre is its middle
CENTRE = (96, 192)
CENTRE_ABOVE = (96, 72)                # button 5's ring is covered by the member icon


# --------------------------------------------------------------------------
# Code
# --------------------------------------------------------------------------
def assemble():
    with tempfile.TemporaryDirectory() as tmp:
        obj, elf, bin_ = (os.path.join(tmp, n) for n in ("k.o", "k.elf", "k.bin"))
        subprocess.run(["as", "--64", "-o", obj, os.path.join(HERE, "keylabels.s")], check=True)
        defs = []
        for k, v in SYMBOLS.items():
            defs += ["--defsym", "%s=0x%x" % (k, v)]
        subprocess.run(["ld", "-o", elf, "-Ttext=0x%x" % SECTION["va"], "-e", "_start"] + defs + [obj],
                       check=True)
        subprocess.run(["objcopy", "-O", "binary", "-j", ".text", elf, bin_], check=True)
        code = open(bin_, "rb").read()
        nm = subprocess.run(["nm", elf], capture_output=True, text=True, check=True).stdout
    syms = {p[2]: int(p[0], 16) for p in (l.split() for l in nm.splitlines()) if len(p) == 3}
    if len(code) > CODE_ROOM:
        sys.exit("the code is %d bytes; only %d fit" % (len(code), CODE_ROOM))
    return code, syms


def jump(frm, to, size):
    b = b"\xe9" + struct.pack("<i", to - (frm + 5))
    return (b + b"\x90" * (size - 5)).hex(" ")


def write_patch():
    code, syms = assemble()
    hooks = [
        {"va": "0x%x" % HOOK_C, "original": HOOK_C_ORIG, "patched": jump(HOOK_C, syms["hook_c"], 5)},
        {"va": "0x%x" % HOOK_B, "original": HOOK_B_ORIG, "patched": jump(HOOK_B, syms["hook_b"], 8)},
        {"va": "0x%x" % HOOK_F, "original": HOOK_F_ORIG, "patched": jump(HOOK_F, syms["hook_f"], 5)},
        {"va": "0x%x" % HOOK_N, "original": HOOK_N_ORIG, "patched": jump(HOOK_N, syms["hook_n"], 7)},
        {"va": "0x%x" % HOOK_J, "original": HOOK_J_ORIG, "patched": jump(HOOK_J, syms["hook_j"], 10)},
    ]
    spec = {
        "pe_timestamp": PE_TIMESTAMP,
        # the hooks sit in the section entry, so a launcher that can't add the
        # section leaves the game alone instead of jumping into nothing
        "sections": [{
            "name": SECTION["name"], "va": "0x%x" % SECTION["va"], "size": "0x%x" % SECTION["size"],
            "characteristics": "0x%08x" % SECTION["characteristics"], "data": code.hex(" "),
            "patches": hooks,
        }],
    }
    with open(os.path.join(MOD, "ll3.exe.patch.json"), "w", encoding="utf-8") as fh:
        json.dump(spec, fh, indent=1)
        fh.write("\n")
    return len(code), syms["INPUTS"]


def write_meta(inputs_va):
    centres = [list(CENTRE)] * 9
    centres[4] = list(CENTRE_ABOVE)
    meta = {
        "name": "Keybind Labels",
        "version": "1.2",
        "author": "kururin625",
        "description": "Shows which key or controller button plays each of the nine rhythm buttons, "
                       "on the buttons and on every note. The labels follow your bindings in Controls and "
                       "change as you play: keyboard keys when you use the keyboard, your "
                       "controller's buttons (Xbox, PlayStation or Steam Deck) when you use a "
                       "controller.",
        "key_labels": {
            "atlas": "ui/ui_ingame.pac/texture.pac/ui_zkeylabels.png",
            "atlas_controller": "ui/ui_ingame.pac/texture.pac/ui_zkeylabels_pad.png",
            "icons": "icons",
            "cell": list(CELL),
            "centres": centres,
            "inputs": {"file": "ll3.exe", "va": "0x%x" % inputs_va},
        },
    }
    with open(os.path.join(MOD, "mod.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
        fh.write("\n")


# --------------------------------------------------------------------------
# Icons (drawn at 4x and scaled down for smooth edges)
# --------------------------------------------------------------------------
SS = 4
W, H = 168, 104                        # icon canvas
FONT_DIRS = ["/usr/share/fonts/google-noto", "/usr/share/fonts/noto", "/usr/share/fonts/truetype/noto"]


def font(size, bold=True):
    names = ["NotoSans-Black.ttf", "NotoSans-Bold.ttf"] if bold else ["NotoSans-SemiBold.ttf", "NotoSans-Regular.ttf"]
    for d in FONT_DIRS:
        for n in names:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return ImageFont.truetype(p, size * SS)
    sys.exit("Noto Sans was not found (install the Noto fonts)")


def symbol_font(size):
    for d in FONT_DIRS:
        for n in ("NotoSansSymbols2-Regular.ttf", "NotoSansSymbols-Regular.ttf", "NotoSans-Bold.ttf"):
            p = os.path.join(d, n)
            if os.path.exists(p):
                return ImageFont.truetype(p, size * SS)
    return font(size)


def canvas():
    im = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def finish(im, path):
    im.resize((W, H), Image.LANCZOS).save(path, optimize=True)


def s(v):
    return int(round(v * SS))


def text_size(d, text, f):
    box = d.multiline_textbbox((0, 0), text, font=f, align="center", spacing=0)
    return box[2] - box[0], box[3] - box[1]


def fit_font(d, text, max_w, sizes):
    for size in sizes:
        f = font(size)
        if text_size(d, text, f)[0] <= s(max_w):
            return f
    return font(sizes[-1])


# Keyboard: a light keycap with a darker lip, like a real key seen from above.
def keycap(text, path, wide=None, small=None, arrow_dir=None):
    """*small* is a little caption above the main text (e.g. NUM); *arrow_dir* draws an arrow."""
    im, d = canvas()
    f = fit_font(d, text, 126, [46, 40, 34, 29, 25, 21])
    tw, th = text_size(d, text, f)
    kw = max(64, min(150, (tw / SS) + 34)) if wide is None else wide
    if small:
        kw = max(kw, 84)
    x0, x1 = (W - kw) / 2, (W + kw) / 2
    y0, y1 = 14, 92
    d.rounded_rectangle((s(x0), s(y0), s(x1), s(y1)), radius=s(16), fill=(36, 48, 79, 255))          # outline
    d.rounded_rectangle((s(x0 + 4), s(y0 + 4), s(x1 - 4), s(y1 - 4)), radius=s(13), fill=(150, 168, 196, 255))  # lip
    face = (s(x0 + 7), s(y0 + 6), s(x1 - 7), s(y1 - 13))
    d.rounded_rectangle(face, radius=s(11), fill=(246, 249, 253, 255))
    cy = (face[1] + face[3]) / 2
    ink = (29, 43, 74, 255)
    if arrow_dir:
        arrow(d, W / 2, cy / SS, arrow_dir, 22, ink)
    elif small:
        d.text((s(W / 2), face[1] + s(13)), small, font=font(17), fill=(90, 104, 134, 255), anchor="mm")
        d.text((s(W / 2), face[1] + s(41)), text, font=font(34), fill=ink, anchor="mm")
    else:
        d.text((s(W / 2), cy), text, font=f, fill=ink, anchor="mm")
    finish(im, path)


KEY_TEXT = {
    "Space": "Space", "Enter": "Enter", "Escape": "Esc", "Tab": "Tab", "Backspace": "Bksp",
    "Pause": "Pause", "CapsLock": "Caps", "PageUp": "PgUp", "PageDown": "PgDn", "End": "End",
    "Home": "Home", "Left": "", "Up": "", "Right": "", "Down": "",
    "PrintScreen": "PrtSc", "Insert": "Ins", "Delete": "Del", "NumLock": "NumLk",
    "ScrollLock": "ScrLk", "LeftShift": "L Shift", "RightShift": "R Shift", "LeftCtrl": "L Ctrl",
    "RightCtrl": "R Ctrl", "LeftAlt": "L Alt", "RightAlt": "R Alt",
    "Semicolon": ";", "Comma": ",", "Period": ".", "Slash": "/", "Minus": "-", "Equals": "=",
    "LeftBracket": "[", "RightBracket": "]", "Backslash": "\\", "Apostrophe": "'", "Grave": "`",
    "NumpadMultiply": "*", "NumpadAdd": "+", "NumpadSubtract": "-",
    "NumpadDecimal": ".", "NumpadDivide": "/",
}
KEY_TEXT.update({"Numpad%d" % i: "%d" % i for i in range(10)})
KEY_TEXT.update({chr(c): chr(c) for c in range(ord("A"), ord("Z") + 1)})
KEY_TEXT.update({str(i): str(i) for i in range(10)})
KEY_TEXT.update({"F%d" % i: "F%d" % i for i in range(1, 25)})


def keyboard_icons(out):
    os.makedirs(out, exist_ok=True)
    arrows = ("Left", "Up", "Right", "Down")
    for name, text in KEY_TEXT.items():
        wide = 150 if name == "Space" else (64 if name in arrows else None)
        keycap(text, os.path.join(out, name + ".png"), wide,
               small="NUM" if name.startswith("Numpad") else None,
               arrow_dir=name if name in arrows else None)
    keycap("?", os.path.join(out, "_unknown.png"))


# Controllers --------------------------------------------------------------
DARK = (30, 32, 38, 255)
RIM = (235, 238, 244, 255)


def disc(d, fill=DARK, r=36):
    cx, cy = W / 2, H / 2
    d.ellipse((s(cx - r - 4), s(cy - r - 4), s(cx + r + 4), s(cy + r + 4)), fill=RIM)
    d.ellipse((s(cx - r), s(cy - r), s(cx + r), s(cy + r)), fill=fill)


def pill(d, w=118, h=58, fill=DARK, radius=None):
    x0, y0, x1, y1 = (W - w) / 2, (H - h) / 2, (W + w) / 2, (H + h) / 2
    r = h / 2 if radius is None else radius
    d.rounded_rectangle((s(x0 - 4), s(y0 - 4), s(x1 + 4), s(y1 + 4)), radius=s(r + 4), fill=RIM)
    d.rounded_rectangle((s(x0), s(y0), s(x1), s(y1)), radius=s(r), fill=fill)


def centre_text(d, text, size, fill=(255, 255, 255, 255), dy=0):
    d.text((s(W / 2), s(H / 2 + dy)), text, font=font(size), fill=fill, anchor="mm")


def letter_button(path, letter, colour):
    im, d = canvas()
    disc(d)
    centre_text(d, letter, 42, colour)
    finish(im, path)


def shape_button(path, shape, colour):
    """PlayStation-style face button: a shape drawn with lines on a dark disc."""
    im, d = canvas()
    disc(d)
    cx, cy, r, lw = W / 2, H / 2, 17, 6
    if shape == "cross":
        d.line((s(cx - r), s(cy - r), s(cx + r), s(cy + r)), fill=colour, width=s(lw))
        d.line((s(cx - r), s(cy + r), s(cx + r), s(cy - r)), fill=colour, width=s(lw))
    elif shape == "circle":
        d.ellipse((s(cx - r), s(cy - r), s(cx + r), s(cy + r)), outline=colour, width=s(lw))
    elif shape == "square":
        d.rectangle((s(cx - r + 1), s(cy - r + 1), s(cx + r - 1), s(cy + r - 1)), outline=colour, width=s(lw))
    elif shape == "triangle":
        pts = [(cx, cy - r - 2), (cx + r + 2, cy + r - 3), (cx - r - 2, cy + r - 3)]
        d.polygon([(s(x), s(y)) for x, y in pts], outline=colour, width=s(lw))
    finish(im, path)


def text_pill(path, text, size=36, w=None, radius=None):
    im, d = canvas()
    f = fit_font(d, text, 120, [size, size - 6, size - 12, 18])
    tw = text_size(d, text, f)[0] / SS
    pill(d, w=w or max(86, tw + 34), radius=radius)
    d.text((s(W / 2), s(H / 2)), text, font=f, fill=(255, 255, 255, 255), anchor="mm")
    finish(im, path)


def trigger(path, text):
    """A trigger: a pill whose top edge is rounded more, like the real button."""
    im, d = canvas()
    x0, y0, x1, y1 = W / 2 - 52, H / 2 - 30, W / 2 + 52, H / 2 + 28
    for grow, colour in ((4, RIM), (0, DARK)):
        box = (s(x0 - grow), s(y0 - grow), s(x1 + grow), s(y1 + grow))
        d.rounded_rectangle(box, radius=s(24 + grow), fill=colour,
                            corners=(True, True, False, False))     # round top, square bottom
    d.text((s(W / 2), s(H / 2)), text, font=font(34), fill=(255, 255, 255, 255), anchor="mm")
    finish(im, path)


def dpad(path, direction):
    im, d = canvas()
    disc(d, r=38)
    cx, cy, a, t = W / 2, H / 2, 26, 9                  # arm length, half thickness
    grey, lit = (110, 116, 130, 255), (255, 255, 255, 255)
    d.rectangle((s(cx - t), s(cy - a), s(cx + t), s(cy + a)), fill=grey)
    d.rectangle((s(cx - a), s(cy - t), s(cx + a), s(cy + t)), fill=grey)
    arms = {"Up": (cx - t, cy - a, cx + t, cy - t), "Down": (cx - t, cy + t, cx + t, cy + a),
            "Left": (cx - a, cy - t, cx - t, cy + t), "Right": (cx + t, cy - t, cx + a, cy + t)}
    d.rectangle(tuple(s(v) for v in arms[direction]), fill=lit)
    finish(im, path)


def arrow(d, cx, cy, direction, size, colour):
    ang = {"Up": -90, "Down": 90, "Left": 180, "Right": 0}[direction]
    a = math.radians(ang)
    tip = (cx + math.cos(a) * size, cy + math.sin(a) * size)
    back = (cx - math.cos(a) * size * 0.2, cy - math.sin(a) * size * 0.2)
    left = (back[0] + math.cos(a + math.pi / 2) * size * 0.75, back[1] + math.sin(a + math.pi / 2) * size * 0.75)
    right = (back[0] - math.cos(a + math.pi / 2) * size * 0.75, back[1] - math.sin(a + math.pi / 2) * size * 0.75)
    d.polygon([(s(x), s(y)) for x, y in (tip, left, right)], fill=colour)


def stick(path, side, direction):
    """A thumbstick: L or R on a disc, with an arrow for the direction."""
    im, d = canvas()
    disc(d, r=38)
    cx, cy = W / 2, H / 2
    d.ellipse((s(cx - 22), s(cy - 22), s(cx + 22), s(cy + 22)), fill=(70, 75, 88, 255))
    d.text((s(cx), s(cy)), side, font=font(26), fill=(255, 255, 255, 255), anchor="mm")
    ox = {"Left": -1, "Right": 1}.get(direction, 0)
    oy = {"Up": -1, "Down": 1}.get(direction, 0)
    arrow(d, cx + ox * 31, cy + oy * 31, direction, 9, (255, 214, 64, 255))
    finish(im, path)


def menu_button(path, kind):
    """Small round system button: 'menu' (three lines) or 'view' (two windows)."""
    im, d = canvas()
    disc(d, r=30)
    cx, cy, c = W / 2, H / 2, (255, 255, 255, 255)
    if kind == "menu":
        for dy in (-9, 0, 9):
            d.rounded_rectangle((s(cx - 13), s(cy + dy - 2.5), s(cx + 13), s(cy + dy + 2.5)), radius=s(2), fill=c)
    else:
        d.rounded_rectangle((s(cx - 13), s(cy - 11), s(cx + 5), s(cy + 3)), radius=s(2), outline=c, width=s(3))
        d.rounded_rectangle((s(cx - 5), s(cy - 3), s(cx + 13), s(cy + 11)), radius=s(2), outline=c, width=s(3),
                            fill=DARK)
    finish(im, path)


def common_controller(out, sticks_label=("L", "R")):
    for direction in ("Up", "Down", "Left", "Right"):
        dpad(os.path.join(out, "DPad%s.png" % direction), direction)
        stick(os.path.join(out, "LeftStick%s.png" % direction), sticks_label[0], direction)
        stick(os.path.join(out, "RightStick%s.png" % direction), sticks_label[1], direction)
    text_pill(os.path.join(out, "_unknown.png"), "?")


def xbox_icons(out):
    os.makedirs(out, exist_ok=True)
    letter_button(os.path.join(out, "A.png"), "A", (98, 196, 48, 255))
    letter_button(os.path.join(out, "B.png"), "B", (232, 56, 60, 255))
    letter_button(os.path.join(out, "X.png"), "X", (48, 132, 230, 255))
    letter_button(os.path.join(out, "Y.png"), "Y", (246, 196, 30, 255))
    text_pill(os.path.join(out, "LeftShoulder.png"), "LB")
    text_pill(os.path.join(out, "RightShoulder.png"), "RB")
    trigger(os.path.join(out, "LeftTrigger.png"), "LT")
    trigger(os.path.join(out, "RightTrigger.png"), "RT")
    text_pill(os.path.join(out, "LeftThumb.png"), "LS", w=86)
    text_pill(os.path.join(out, "RightThumb.png"), "RS", w=86)
    menu_button(os.path.join(out, "Start.png"), "menu")
    menu_button(os.path.join(out, "Back.png"), "view")
    common_controller(out)


def playstation_icons(out):
    os.makedirs(out, exist_ok=True)
    shape_button(os.path.join(out, "A.png"), "cross", (124, 168, 240, 255))
    shape_button(os.path.join(out, "B.png"), "circle", (255, 102, 108, 255))
    shape_button(os.path.join(out, "X.png"), "square", (236, 140, 214, 255))
    shape_button(os.path.join(out, "Y.png"), "triangle", (64, 210, 164, 255))
    text_pill(os.path.join(out, "LeftShoulder.png"), "L1")
    text_pill(os.path.join(out, "RightShoulder.png"), "R1")
    trigger(os.path.join(out, "LeftTrigger.png"), "L2")
    trigger(os.path.join(out, "RightTrigger.png"), "R2")
    text_pill(os.path.join(out, "LeftThumb.png"), "L3", w=86)
    text_pill(os.path.join(out, "RightThumb.png"), "R3", w=86)
    text_pill(os.path.join(out, "Start.png"), "OPTIONS", size=26, w=128, radius=12)
    text_pill(os.path.join(out, "Back.png"), "SHARE", size=26, w=118, radius=12)
    common_controller(out)


def steamdeck_icons(out):
    os.makedirs(out, exist_ok=True)
    white = (244, 246, 250, 255)
    for b in "ABXY":
        letter_button(os.path.join(out, b + ".png"), b, white)
    text_pill(os.path.join(out, "LeftShoulder.png"), "L1")
    text_pill(os.path.join(out, "RightShoulder.png"), "R1")
    trigger(os.path.join(out, "LeftTrigger.png"), "L2")
    trigger(os.path.join(out, "RightTrigger.png"), "R2")
    text_pill(os.path.join(out, "LeftThumb.png"), "L3", w=86)
    text_pill(os.path.join(out, "RightThumb.png"), "R3", w=86)
    menu_button(os.path.join(out, "Start.png"), "menu")
    menu_button(os.path.join(out, "Back.png"), "view")
    common_controller(out)


def write_icons():
    icons = os.path.join(MOD, "icons")
    keyboard_icons(os.path.join(icons, "keyboard"))
    xbox_icons(os.path.join(icons, "xbox"))
    playstation_icons(os.path.join(icons, "playstation"))
    steamdeck_icons(os.path.join(icons, "steamdeck"))
    return sum(len(f) for _r, _d, f in os.walk(icons))


def main():
    os.makedirs(MOD, exist_ok=True)
    size, inputs_va = write_patch()
    write_meta(inputs_va)
    n = write_icons()
    print("code: %d bytes; icons: %d" % (size, n))


if __name__ == "__main__":
    main()
