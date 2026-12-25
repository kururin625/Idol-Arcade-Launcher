"""Frame rate: run the game at any frame rate with lives at their normal speed.

The game caps itself at 60 frames a second. Most of the engine already moves
by the real time between frames, but the live's clock does not: each frame it
moves towards the music's position by one 60 fps frame (16.67 ms), give or take
1 ms, and only jumps to the music when it is a whole second off. Faster than
60 fps it runs ahead and snaps back once a second (the camera jumps back to the
previous shot); slower, it falls behind and skips forward. The music clock it
follows adds a fixed 16.67 ms per frame while the song's audio is not playing.

This module builds an ``ll3.exe`` patch, used like a mod's ``ll3.exe.patch.json``,
that sets the frame cap and makes those three places use the real frame time:

* the frame limiter uses the chosen cap instead of the 60 the engine also
  scales time by (that 60 stays untouched);
* the live clock's two "one frame +-1 ms" windows become "this frame's time
  +-6 %", which is the same window at 60 fps;
* the music clock adds this frame's time instead of 16.67 ms;
* notes in the rhythm game: each frame a note moved 1/N of its way to the
  ring, N being its travel time in 60 fps frames, so faster than 60 fps notes
  flew in too fast. Now each frame puts a note where the song's position says
  it should be, the same sum the game already does when a note first appears.
"""

from __future__ import annotations

import json
import os
import struct
from typing import Any, Dict, Optional

DEFAULT = 60
UNLIMITED = 0          # config value for "no cap"
UNLIMITED_FPS = 1000   # what the limiter gets for "no cap" (it divides by the cap)
MIN_FPS = 20
MAX_FPS = 1000
CHOICES = [30, 60, 75, 90, 120, 144, 165, 240, UNLIMITED]
UNLIMITED_WARNING = ("Unlimited frame rate is untested and may not work properly. "
                     "If lives look wrong, pick a number instead.")

FOLDER = "Frame Rate"
SECTION_VA = 0x140C40000
FRAME_US = 0x140B4CE20   # int64: microseconds the last frame took (the game's own timer)
FRAME_TS = 0x140B4CE18   # int64: when this frame started, in microseconds (changes every frame)
STEP_US = 16667          # one 60 fps frame
MAX_STEPS = 4            # after a long hitch, catch up at most this many steps
STATE_VA = SECTION_VA + 0x800  # last_ts (8), carry (8), steps (4), scratch (4)
NOTE_UPDATE = 0x1402D05EE    # progress = step + progress (one 60 fps frame's worth)
NOTE_UPDATE_BACK = 0x1402D05FE
# Updates that move things a fixed amount per frame; run them 60 times a second.
FIXED_STEP = [
    # (vtable slot holding the update, the update, what it is)
    (0x140747E68, 0x1402CBD70, "Appeal Time particles in the rhythm game"),
]
# Countdowns that drop by one each frame before a member speaks: the idle lines
# on the live preparation screen (2 s after the last line ended) and the waits
# before some greetings (1 s). Each now drops by the frame's 1/60 s steps.
# (va, the store after "dec eax", what it is)
COUNTDOWNS = [
    (0x1401DABD5, "89 87 28 02 00 00", "live preparation: wait before the next idle line"),
    (0x1401DAC04, "89 87 28 02 00 00", "live preparation: the same, second mode"),
    (0x1401DAC33, "89 87 28 02 00 00", "live preparation: the same, third mode"),
    (0x14015D7AE, "89 81 b8 00 00 00", "another screen: wait before the next idle line"),
    (0x140164C2C, "89 83 88 00 00 00", "1 s wait before a member's voice line"),
    (0x14019B00A, "89 43 6c", "1 s wait before a member's voice line (another screen)"),
]
WINDOW = 0xF5C29         # 0.06 * 2**24: the window is frame_us * 6 %


def normalize(value: Any) -> int:
    """The configured frame rate as an int: UNLIMITED, or MIN_FPS..MAX_FPS."""
    try:
        fps = int(value)
    except (TypeError, ValueError):
        return DEFAULT
    if fps <= 0:
        return UNLIMITED
    return max(MIN_FPS, min(MAX_FPS, fps))


def label(fps: int) -> str:
    return "Unlimited" if fps == UNLIMITED else "%d fps" % fps


def _rel32(src_next: int, dst: int) -> bytes:
    return struct.pack("<i", dst - src_next)


def _jmp(at: int, dst: int) -> bytes:
    return b"\xe9" + _rel32(at + 5, dst)


def _rip(at: int, opcode: bytes, target: int) -> bytes:
    """An instruction *opcode* + rip-relative disp32 to *target*, placed at *at*."""
    return opcode + _rel32(at + len(opcode) + 4, target)


def _hex(b: bytes) -> str:
    return " ".join("%02x" % x for x in b)


def spec(fps: int) -> Dict[str, Any]:
    """The ``ll3.exe`` patch spec for *fps* (UNLIMITED or a number)."""
    cap = UNLIMITED_FPS if fps == UNLIMITED else fps
    code = bytearray()

    def here() -> int:
        return SECTION_VA + len(code)

    def load_frame_us(opcode: bytes) -> None:
        # mov <reg>, [rip + FRAME_US]
        start = here()
        code.extend(opcode + _rel32(start + len(opcode) + 4, FRAME_US))

    # Live clock, first window: wants rax = min, r8 = max; rcx and r9 are live.
    cave_a = here()
    load_frame_us(b"\x48\x8b\x15")                       # mov rdx, [frame_us]
    code += bytes.fromhex("4c 69 c2") + struct.pack("<I", WINDOW)  # imul r8, rdx, WINDOW
    code += bytes.fromhex("49 c1 e8 18")                 # shr r8, 24
    code += bytes.fromhex("48 89 d0")                    # mov rax, rdx
    code += bytes.fromhex("4c 29 c0")                    # sub rax, r8
    code += bytes.fromhex("49 01 d0")                    # add r8, rdx
    code += _jmp(here(), 0x1401266B2)

    # Live clock, second window: wants rax = min, rcx = max; r8, r9, r10 are live.
    cave_b = here()
    load_frame_us(b"\x48\x8b\x15")                       # mov rdx, [frame_us]
    code += bytes.fromhex("48 69 ca") + struct.pack("<I", WINDOW)  # imul rcx, rdx, WINDOW
    code += bytes.fromhex("48 c1 e9 18")                 # shr rcx, 24
    code += bytes.fromhex("48 89 d0")                    # mov rax, rdx
    code += bytes.fromhex("48 29 c8")                    # sub rax, rcx
    code += bytes.fromhex("48 01 d1")                    # add rcx, rdx
    code += _jmp(here(), 0x140126BD0)

    # Music clock without audio: add this frame's time instead of 16666 us.
    cave_c = here()
    code += b"\x50"                                      # push rax
    load_frame_us(b"\x48\x8b\x05")                       # mov rax, [frame_us]
    code += bytes.fromhex("01 43 30")                    # add [rbx+0x30], eax
    code += b"\x58"                                      # pop rax
    code += _jmp(here(), 0x140138C5B)

    # Notes: progress = (now - appear) / (hit - appear), the sum the game does
    # when a note appears. Here ebx = appear, r12d = hit, r15d = now (song
    # ticks); eax and ecx are free. Keep the old step if the window is empty.
    cave_d = here()
    scratch = STATE_VA + 20
    code += bytes.fromhex("44 89 e0")                    # mov eax, r12d
    code += bytes.fromhex("29 d8")                       # sub eax, ebx
    jle_at = len(code)
    code += bytes.fromhex("7e 00")                       # jle .old
    code += bytes.fromhex("f3 0f 2a c0")                 # cvtsi2ss xmm0, eax
    code += _rip(here(), b"\xf3\x0f\x11\x05", scratch)   # movss [scratch], xmm0
    code += bytes.fromhex("44 89 f8")                    # mov eax, r15d
    code += bytes.fromhex("29 d8")                       # sub eax, ebx
    code += bytes.fromhex("f3 0f 2a c0")                 # cvtsi2ss xmm0, eax
    code += _rip(here(), b"\xf3\x0f\x5e\x05", scratch)   # divss xmm0, [scratch]
    code += _jmp(here(), NOTE_UPDATE_BACK)
    code[jle_at + 1] = len(code) - (jle_at + 2)
    code += bytes.fromhex("f3 0f 10 86 28 01 00 00")     # .old: movss xmm0, [rsi+0x128]
    code += bytes.fromhex("f3 0f 58 86 20 01 00 00")     #       addss xmm0, [rsi+0x120]
    code += _jmp(here(), NOTE_UPDATE_BACK)

    # Fixed-step wrappers: once per frame, turn the frame's time (plus what was
    # left over) into a number of 1/60 s steps; each wrapped update runs that
    # many times (0 or 1 at 120 fps, 2 at 30 fps).
    steps_fn = here()
    code += _rip(here(), b"\x48\x8b\x05", FRAME_TS)            # mov rax, [frame_ts]
    code += _rip(here(), b"\x48\x3b\x05", STATE_VA)            # cmp rax, [last_ts]
    je_at = len(code)
    code += bytes.fromhex("74 00")                               # je .have (filled in below)
    code += _rip(here(), b"\x48\x89\x05", STATE_VA)            # mov [last_ts], rax
    code += _rip(here(), b"\x48\x8b\x05", STATE_VA + 8)        # mov rax, [carry]
    code += _rip(here(), b"\x48\x03\x05", FRAME_US)            # add rax, [frame_us]
    code += bytes.fromhex("31 d2")                               # xor edx, edx
    code += b"\xb9" + struct.pack("<I", STEP_US)                 # mov ecx, STEP_US
    code += bytes.fromhex("48 f7 f1")                            # div rcx  (rax = steps, rdx = rest)
    code += b"\x48\x3d" + struct.pack("<I", MAX_STEPS)          # cmp rax, MAX_STEPS
    code += bytes.fromhex("76 07")                               # jbe +7
    code += b"\xb8" + struct.pack("<I", MAX_STEPS)               # mov eax, MAX_STEPS
    code += bytes.fromhex("31 d2")                               # xor edx, edx
    code += _rip(here(), b"\x48\x89\x15", STATE_VA + 8)        # mov [carry], rdx
    code += _rip(here(), b"\x89\x05", STATE_VA + 16)            # mov [steps], eax
    have = here()
    code += _rip(here(), b"\x8b\x05", STATE_VA + 16)            # .have: mov eax, [steps]
    code += b"\xc3"                                               # ret
    code[je_at + 1] = have - (SECTION_VA + je_at + 2)

    wrapped = []
    for slot, target, _what in FIXED_STEP:
        wrap = here()
        code += bytes.fromhex("53 56 48 83 ec 28")               # push rbx; push rsi; sub rsp, 0x28
        code += bytes.fromhex("48 89 ce")                        # mov rsi, rcx
        code += b"\xe8" + _rel32(here() + 5, steps_fn)           # call steps_fn
        code += bytes.fromhex("89 c3")                           # mov ebx, eax
        loop = here()
        code += bytes.fromhex("85 db 74 00")                     # .loop: test ebx, ebx; jz .done
        jz_at = len(code) - 2
        code += bytes.fromhex("48 89 f1")                        # mov rcx, rsi
        code += b"\xe8" + _rel32(here() + 5, target)             # call target
        code += bytes.fromhex("ff cb")                           # dec ebx
        code += b"\xeb" + struct.pack("<b", loop - (here() + 2))  # jmp .loop
        code[jz_at + 1] = len(code) - (jz_at + 2)
        code += bytes.fromhex("48 83 c4 28 5e 5b c3")            # .done: add rsp, 0x28; pop rsi; pop rbx; ret
        wrapped.append({"va": hex(slot), "original": _hex(struct.pack("<Q", target)),
                        "patched": _hex(struct.pack("<Q", wrap)),
                        "note": "%s: 60 steps a second" % _what})

    # Countdowns: eax = max(0, eax - steps) instead of eax - 1; each site calls a
    # small cave that does that and the store the site had.
    countdowns = []
    if COUNTDOWNS:
        sub_steps = here()
        code += bytes.fromhex("51 52 50")                        # push rcx; push rdx; push rax
        code += b"\xe8" + _rel32(here() + 5, steps_fn)           # call steps_fn
        code += bytes.fromhex("89 c1 58 29 c8")                  # mov ecx, eax; pop rax; sub eax, ecx
        code += bytes.fromhex("7d 02 31 c0")                     # jge +2; xor eax, eax
        code += bytes.fromhex("5a 59 c3")                        # pop rdx; pop rcx; ret
    for va, store, what in COUNTDOWNS:
        cave = here()
        code += b"\xe8" + _rel32(here() + 5, sub_steps)          # call sub_steps
        code += bytes.fromhex(store) + b"\xc3"                   # the site's store; ret
        size = 2 + len(bytes.fromhex(store))
        countdowns.append({"va": hex(va), "original": "ff c8 " + store,
                           "patched": _hex(b"\xe8" + _rel32(va + 5, cave) + b"\x90" * (size - 5)),
                           "note": what + ": count 1/60 s steps, not frames"})
    assert len(code) <= STATE_VA - SECTION_VA

    return {
        "sections": [{
            "name": ".fps", "va": hex(SECTION_VA), "size": "0x1000",
            "characteristics": "0xe0000020",             # code, readable, writable (wrapper state), executable
            "data": _hex(bytes(code)),
            "patches": [
                {"va": "0x1401266a7", "original": "b8 32 3d 00 00 41 b8 02 45 00 00",
                 "patched": _hex(_jmp(0x1401266A7, cave_a) + b"\x90" * 6),
                 "note": "live clock: step by this frame's time +-6 % (was one 60 fps frame +-1 ms)"},
                {"va": "0x140126bc6", "original": "b8 32 3d 00 00 b9 02 45 00 00",
                 "patched": _hex(_jmp(0x140126BC6, cave_b) + b"\x90" * 5),
                 "note": "live clock (second copy): the same"},
                {"va": "0x140138c54", "original": "81 43 30 1a 41 00 00",
                 "patched": _hex(_jmp(0x140138C54, cave_c) + b"\x90" * 2),
                 "note": "music clock without audio: add this frame's time (was 16666 us)"},
                {"va": hex(NOTE_UPDATE),
                 "original": "f3 0f 10 86 28 01 00 00 f3 0f 58 86 20 01 00 00",
                 "patched": _hex(_jmp(NOTE_UPDATE, cave_d) + b"\x90" * 11),
                 "note": "notes: place each note by the song's position (was one 60 fps frame's step)"},
            ] + wrapped + countdowns,
        }],
        "patches": [
            {"va": "0x140264c97", "original": "e8 84 5c e5 ff 48 63 48 10",
             "patched": _hex(b"\xb9" + struct.pack("<I", cap) + b"\x90" * 4),
             "note": "frame limiter: cap at %s (was the 60 the engine scales time by)" % label(fps)},
        ],
    }


def write_mod(data_dir: str, value: Any) -> Optional[str]:
    """Write the built-in frame-rate mod under *data_dir*; return its folder.

    Returns None (and removes the folder) at the default 60 fps, so the game
    is left exactly as it is.
    """
    fps = normalize(value)
    folder = os.path.join(data_dir, "builtin", FOLDER)
    if fps == DEFAULT:
        for name in ("ll3.exe.patch.json", "mod.json"):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
        return None
    os.makedirs(folder, exist_ok=True)
    meta = {"name": "Frame rate: " + label(fps), "author": "kururin625",
            "description": "Set in the launcher's settings."}
    for name, data in (("mod.json", meta), ("ll3.exe.patch.json", spec(fps))):
        path = os.path.join(folder, name)
        text = json.dumps(data, indent=1)
        try:
            with open(path, encoding="utf-8") as fh:
                if fh.read() == text:
                    continue
        except OSError:
            pass
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    return folder
