"""Which controller the game reads, when it runs under Wine or Proton on Linux.

SifacPatch reads one XInput slot (``[Controller] UserIndex``). Two things can
put the player's controller in a slot other than 0:

* Keyboards with analog keys (Wooting, Keychron HE and the like) add a
  joystick interface. Wine counts it as a game controller and it can take
  slot 0. :func:`keyboard_joysticks` finds those, and the launcher hides them
  from Wine with SDL's ignore list.
* Steam Input gives its virtual controller the slot Steam picked, which it
  lists in the file named by ``SteamVirtualGamepadInfo``. Steam can reserve
  slot 0 for another device (such a keyboard, for example), so the controller
  ends up in slot 1. :func:`steam_input_slot` reads that file.
"""
from __future__ import annotations

import os
import re
from typing import Dict, List, Mapping, Optional, Tuple

BTN_GAMEPAD = 0x130
IGNORE_VAR = "SDL_GAMECONTROLLER_IGNORE_DEVICES"


def _has_key(bitmap: str, code: int) -> bool:
    """Whether a /proc/bus/input/devices ``B: KEY=`` bitmap (64-bit words,
    most significant first) has *code* set."""
    words = bitmap.split()
    idx = len(words) - 1 - code // 64
    return 0 <= idx < len(words) and bool(int(words[idx], 16) >> (code % 64) & 1)


def input_devices(text: str) -> List[Dict]:
    """The entries of /proc/bus/input/devices."""
    out = []
    for block in text.split("\n\n"):
        ident = re.search(r"^I: .*Vendor=([0-9a-fA-F]{4}) Product=([0-9a-fA-F]{4})", block, re.M)
        if not ident:
            continue
        handlers = re.search(r"^H: Handlers=(.*)$", block, re.M)
        keys = re.search(r"^B: KEY=(.*)$", block, re.M)
        name = re.search(r'^N: Name="(.*)"$', block, re.M)
        hs = handlers.group(1).split() if handlers else []
        out.append({
            "vendor": int(ident.group(1), 16), "product": int(ident.group(2), 16),
            "name": name.group(1) if name else "",
            "joystick": any(re.fullmatch(r"js\d+", h) for h in hs),
            "keyboard": "kbd" in hs,
            "gamepad": bool(keys) and _has_key(keys.group(1), BTN_GAMEPAD),
        })
    return out


def read_input_devices() -> List[Dict]:
    try:
        with open("/proc/bus/input/devices", encoding="utf-8", errors="replace") as fh:
            return input_devices(fh.read())
    except OSError:
        return []


def gamepad_vendors(devices: List[Dict]) -> List[int]:
    return [d["vendor"] for d in devices if d["joystick"] and d["gamepad"]]


def keyboard_joysticks(devices: List[Dict]) -> List[Tuple[int, int, str]]:
    """(vendor, product, name) of joystick interfaces that belong to a keyboard.

    A device counts when it has a joystick interface without gamepad buttons
    and the same USB device is also a keyboard. Arcade sticks and other real
    controllers are left alone.
    """
    keyboards = {(d["vendor"], d["product"]) for d in devices if d["keyboard"]}
    out = []
    for d in devices:
        key = (d["vendor"], d["product"])
        if d["joystick"] and not d["gamepad"] and key in keyboards and key not in [o[:2] for o in out]:
            out.append((d["vendor"], d["product"], d["name"]))
    return out


def ignore_list(existing: str, devices: List[Tuple[int, int, str]]) -> str:
    """*existing* (an SDL ignore list) with *devices* added."""
    items = [i for i in (existing or "").split(",") if i.strip()]
    have = {i.strip().lower() for i in items}
    for vendor, product, _name in devices:
        item = "0x%04x/0x%04x" % (vendor, product)
        if item not in have:
            items.append(item)
            have.add(item)
    return ",".join(items)


def steam_input_slot(env: Mapping[str, str]) -> Optional[int]:
    """The XInput slot of Steam Input's first virtual controller, if Steam
    started us with one."""
    path = env.get("SteamVirtualGamepadInfo")
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            slots = [int(m) for m in re.findall(r"^\[slot (\d+)\]", fh.read(), re.M)]
    except OSError:
        return None
    slots = [s for s in slots if 0 <= s <= 3]
    return min(slots) if slots else None
