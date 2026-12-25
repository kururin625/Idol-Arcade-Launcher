"""The game's ``btx`` textures: inspection and conversion to/from DDS and PNG.

btx header (little-endian)::

    0x00 "btx\\0"            0x04 u8 1, u8 1, u16 0
    0x08 u16 width, u16 height
    0x0C u32 row pitch of the top mip level (bytes per row / per block row)
    0x10 u8 pixel format      0x11 u8 0
    0x12 u8 mip levels - 1    0x13..0x16 constant 01 01 05 00
    0x17 u8 1 for cube maps
    0x18 u32 offset of the pixel data (after the NUL-terminated name at 0x30)
    0x1C u32 0xFF
    0x20 u32 total size rounded up to 0x40
    0x30 name
    pixel data: (face-major for cube maps) mip 0, mip 1, ...

Pixel data is in Direct3D 11 layouts, so a btx is a DDS with another header.
Everything here is pure Python; Pillow is used for PNG if it is installed,
only to make it faster.
"""
from __future__ import annotations

import struct
import zlib
from typing import Callable, List, Optional, Tuple

BTX_MAGIC = b"btx\0"
DDS_MAGIC = b"DDS "

# btx format code -> (name, DXGI format or 0, block bytes or 0, bytes per pixel)
# Codes 0x00, 0x01, 0x07, 0x09, 0x0D and 0x10 are all used by the game data
# (verified by decoding); 0x08 (BC2) is an educated guess kept for DDS input.
FORMATS = {
    0x00: ("BGRA8", 87, 0, 4),
    0x01: ("BGR8", 0, 0, 3),
    0x07: ("BC1", 71, 8, 0),
    0x08: ("BC2", 74, 16, 0),
    0x09: ("BC3", 77, 16, 0),
    0x0D: ("BC7", 98, 16, 0),
    0x10: ("R8", 61, 0, 1),
}
CONFIRMED_FORMATS = {0x00, 0x01, 0x07, 0x09, 0x0D, 0x10}
# DXGI format -> (btx format, swap red/blue when converting)
DXGI_TO_BTX = {87: (0x00, False), 91: (0x00, False), 28: (0x00, True), 29: (0x00, True),
               71: (0x07, False), 72: (0x07, False), 74: (0x08, False), 75: (0x08, False),
               77: (0x09, False), 78: (0x09, False), 98: (0x0D, False), 99: (0x0D, False),
               61: (0x10, False), 65: (0x10, False)}

ProgressFn = Optional[Callable[[float], None]]


class TextureError(Exception):
    pass


def _align(v: int, a: int) -> int:
    return (v + a - 1) // a * a


# --------------------------------------------------------------------------
# btx header
# --------------------------------------------------------------------------

class BtxInfo:
    def __init__(self, data: bytes):
        if data[:4] != BTX_MAGIC or len(data) < 0x30:
            raise TextureError("not a btx texture")
        self.width, self.height, self.pitch = struct.unpack_from("<HHI", data, 8)
        self.format = data[0x10]
        self.mips = data[0x12] + 1
        self.cube = bool(data[0x17])
        self.data_offset = struct.unpack_from("<I", data, 0x18)[0]
        self.name = data[0x30:self.data_offset].split(b"\0", 1)[0].decode("latin-1")
        self.header = data[:self.data_offset]
        self.pixels = data[self.data_offset:]

    @property
    def faces(self) -> int:
        return 6 if self.cube else 1

    @property
    def format_name(self) -> str:
        f = FORMATS.get(self.format)
        return f[0] if f else "unknown 0x%02X" % self.format

    @property
    def known(self) -> bool:
        return self.format in FORMATS

    def describe(self) -> str:
        parts = ["%dx%d" % (self.width, self.height), self.format_name]
        if self.format in FORMATS and self.format not in CONFIRMED_FORMATS:
            parts[-1] += " (guessed)"
        parts.append("%d mip level%s" % (self.mips, "" if self.mips == 1 else "s"))
        if self.cube:
            parts.append("cube map")
        return ", ".join(parts)


def is_btx(data: bytes) -> bool:
    return data[:4] == BTX_MAGIC


def level_size(fmt: int, w: int, h: int) -> int:
    name, _dxgi, block, bpp = FORMATS[fmt]
    if block:
        return max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block
    return w * h * bpp


def row_pitch(fmt: int, w: int) -> int:
    _n, _d, block, bpp = FORMATS[fmt]
    return max(1, (w + 3) // 4) * block if block else w * bpp


def mip_dims(w: int, h: int, levels: int) -> List[Tuple[int, int]]:
    dims = []
    for _ in range(levels):
        dims.append((w, h))
        w, h = max(1, w // 2), max(1, h // 2)
    return dims


def max_mips(w: int, h: int) -> int:
    n = 1
    while w > 1 or h > 1:
        w, h, n = max(1, w // 2), max(1, h // 2), n + 1
    return n


def build_btx(template: bytes, fmt: int, w: int, h: int, mips: int, cube: bool,
              pixels: bytes) -> bytes:
    """Make a btx using *template*'s header (name and constant fields)."""
    info = BtxInfo(template)
    header = bytearray(info.header)
    struct.pack_into("<HHI", header, 8, w, h, row_pitch(fmt, w))
    header[0x10] = fmt
    header[0x12] = mips - 1
    header[0x17] = 1 if cube else 0
    total = len(header) + len(pixels)
    struct.pack_into("<I", header, 0x20, _align(total, 0x40))
    return bytes(header) + pixels


def rename_btx(data: bytes, name: str) -> bytes:
    """*data* with the texture name in its header set to *name*."""
    info = BtxInfo(data)
    raw = name.encode("latin-1")
    room = info.data_offset - 0x30
    if len(raw) >= room:
        raise TextureError("texture name %r is too long" % name)
    return data[:0x30] + raw + b"\0" * (room - len(raw)) + data[info.data_offset:]


# --------------------------------------------------------------------------
# DDS
# --------------------------------------------------------------------------

DDSD_CAPS, DDSD_HEIGHT, DDSD_WIDTH, DDSD_PITCH = 0x1, 0x2, 0x4, 0x8
DDSD_PIXELFORMAT, DDSD_MIPMAPCOUNT, DDSD_LINEARSIZE = 0x1000, 0x20000, 0x80000
DDPF_ALPHAPIXELS, DDPF_FOURCC, DDPF_RGB, DDPF_LUMINANCE = 0x1, 0x4, 0x40, 0x20000
DDSCAPS_COMPLEX, DDSCAPS_TEXTURE, DDSCAPS_MIPMAP = 0x8, 0x1000, 0x400000
DDSCAPS2_CUBEMAP_ALL = 0xFE00


def btx_to_dds(data: bytes) -> bytes:
    info = BtxInfo(data)
    if not info.known:
        raise TextureError("texture format 0x%02X is not supported for DDS export" % info.format)
    name, dxgi, block, bpp = FORMATS[info.format]
    flags = DDSD_CAPS | DDSD_HEIGHT | DDSD_WIDTH | DDSD_PIXELFORMAT
    flags |= DDSD_LINEARSIZE if block else DDSD_PITCH
    caps = DDSCAPS_TEXTURE
    if info.mips > 1:
        flags |= DDSD_MIPMAPCOUNT
        caps |= DDSCAPS_COMPLEX | DDSCAPS_MIPMAP
    caps2 = 0
    if info.cube:
        caps |= DDSCAPS_COMPLEX
        caps2 = DDSCAPS2_CUBEMAP_ALL
    pitch = level_size(info.format, info.width, info.height) if block else row_pitch(info.format, info.width)
    dx10 = b""
    # Pixel format (32 bytes). Legacy forms are used where tools support them best.
    if name == "BGRA8":  # classic A8R8G8B8
        pf = struct.pack("<II4sIIIII", 32, DDPF_RGB | DDPF_ALPHAPIXELS, b"\0\0\0\0", 32,
                         0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000)
    elif name == "BGR8":  # classic R8G8B8 (stored B, G, R)
        pf = struct.pack("<II4sIIIII", 32, DDPF_RGB, b"\0\0\0\0", 24,
                         0x00FF0000, 0x0000FF00, 0x000000FF, 0)
    elif name == "R8":
        pf = struct.pack("<II4sIIIII", 32, DDPF_LUMINANCE, b"\0\0\0\0", 8, 0xFF, 0, 0, 0)
    elif name in ("BC1", "BC2", "BC3"):
        fourcc = {"BC1": b"DXT1", "BC2": b"DXT3", "BC3": b"DXT5"}[name]
        pf = struct.pack("<II4sIIIII", 32, DDPF_FOURCC, fourcc, 0, 0, 0, 0, 0)
    else:
        pf = struct.pack("<II4sIIIII", 32, DDPF_FOURCC, b"DX10", 0, 0, 0, 0, 0)
        dx10 = struct.pack("<IIIII", dxgi, 3, 0x4 if info.cube else 0, 1, 0)
    header = struct.pack("<IIIIIII44s", 124, flags, info.height, info.width, pitch, 0,
                         info.mips, b"\0" * 44) + pf + struct.pack("<IIIII", caps, caps2, 0, 0, 0)
    return DDS_MAGIC + header + dx10 + info.pixels


def parse_dds(data: bytes) -> Tuple[int, int, int, int, bool, bytes]:
    """Return (btx format, width, height, mips, cube, pixel data) for a DDS."""
    if data[:4] != DDS_MAGIC or len(data) < 128:
        raise TextureError("not a DDS file")
    size, flags, h, w, _pitch, _depth, mips = struct.unpack_from("<IIIIIII", data, 4)
    pf_flags, fourcc, bits, rmask, gmask, bmask, amask = struct.unpack_from("<I4sIIIII", data, 80)
    caps, caps2 = struct.unpack_from("<II", data, 108)
    offset = 128
    swap = False
    if pf_flags & DDPF_FOURCC:
        if fourcc == b"DX10":
            dxgi = struct.unpack_from("<I", data, 128)[0]
            offset += 20
        else:
            dxgi = {b"DXT1": 71, b"DXT2": 74, b"DXT3": 74, b"DXT4": 77, b"DXT5": 77}.get(fourcc)
            if dxgi is None:
                raise TextureError("unsupported DDS compression %r" % fourcc)
        if dxgi not in DXGI_TO_BTX:
            raise TextureError("DXGI format %d is not used by the game "
                               "(use BC7, BC3/DXT5, BC1/DXT1 or uncompressed BGRA/RGBA)" % dxgi)
        fmt, swap = DXGI_TO_BTX[dxgi]
    elif pf_flags & DDPF_RGB and bits == 32:
        if (rmask, gmask, bmask) == (0xFF0000, 0xFF00, 0xFF):
            fmt = 0x00
        elif (rmask, gmask, bmask) == (0xFF, 0xFF00, 0xFF0000):
            fmt, swap = 0x00, True
        else:
            raise TextureError("unsupported 32-bit DDS channel layout")
        if not (pf_flags & DDPF_ALPHAPIXELS) or amask == 0:
            raise TextureError("32-bit DDS without alpha (X8R8G8B8) is not supported; save with alpha")
    elif pf_flags & DDPF_RGB and bits == 24:
        if (rmask, gmask, bmask) == (0xFF0000, 0xFF00, 0xFF):
            fmt = 0x01
        elif (rmask, gmask, bmask) == (0xFF, 0xFF00, 0xFF0000):
            fmt, swap = 0x01, True
        else:
            raise TextureError("unsupported 24-bit DDS channel layout")
    elif bits == 8 and pf_flags & (DDPF_LUMINANCE | DDPF_RGB | DDPF_ALPHAPIXELS | 0x2):
        fmt = 0x10
    else:
        raise TextureError("unsupported DDS pixel format (use BC7, BC3/DXT5, BC1/DXT1 or BGRA8)")
    if not flags & DDSD_MIPMAPCOUNT or mips == 0:
        mips = 1
    cube = bool(caps2 & 0x200)
    pixels = data[offset:]
    if swap:
        pixels = _swap_rb(pixels, FORMATS[fmt][3])
    return fmt, w, h, mips, cube, pixels


def dds_to_btx(original: bytes, dds: bytes) -> bytes:
    """Replace *original* btx's pixels with a DDS's, keeping its header fields."""
    fmt, w, h, mips, cube, pixels = parse_dds(dds)
    expected = sum(level_size(fmt, mw, mh) for mw, mh in mip_dims(w, h, mips)) * (6 if cube else 1)
    if len(pixels) < expected:
        raise TextureError("DDS data is truncated (%d < %d bytes)" % (len(pixels), expected))
    return build_btx(original, fmt, w, h, mips, cube, bytes(pixels[:expected]))


def _swap_rb(px: bytes, step: int = 4) -> bytes:
    out = bytearray(px)
    out[0::step], out[2::step] = px[2::step], px[0::step]
    return bytes(out)


# --------------------------------------------------------------------------
# Decoding to RGBA
# --------------------------------------------------------------------------

def _expand565(c: int) -> Tuple[int, int, int]:
    r, g, b = (c >> 11) & 31, (c >> 5) & 63, c & 31
    return (r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)


def _bc1_colors(block: bytes, off: int, force4: bool):
    c0, c1, idx = struct.unpack_from("<HHI", block, off)
    r0, g0, b0 = _expand565(c0)
    r1, g1, b1 = _expand565(c1)
    if c0 > c1 or force4:
        pal = [(r0, g0, b0, 255), (r1, g1, b1, 255),
               ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3, 255),
               ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3, 255)]
    else:
        pal = [(r0, g0, b0, 255), (r1, g1, b1, 255),
               ((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2, 255), (0, 0, 0, 0)]
    return [pal[(idx >> (2 * i)) & 3] for i in range(16)]


def _bc3_alpha(block: bytes, off: int) -> List[int]:
    a0, a1 = block[off], block[off + 1]
    bits = int.from_bytes(block[off + 2:off + 8], "little")
    if a0 > a1:
        pal = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
    else:
        pal = [a0, a1] + [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)] + [0, 255]
    return [pal[(bits >> (3 * i)) & 7] for i in range(16)]


def decode_bc1(block: bytes, off: int = 0):
    return _bc1_colors(block, off, False)


def decode_bc2(block: bytes, off: int = 0):
    cols = _bc1_colors(block, off + 8, True)
    bits = int.from_bytes(block[off:off + 8], "little")
    return [(c[0], c[1], c[2], ((bits >> (4 * i)) & 15) * 17) for i, c in enumerate(cols)]


def decode_bc3(block: bytes, off: int = 0):
    alpha = _bc3_alpha(block, off)
    cols = _bc1_colors(block, off + 8, True)
    return [(c[0], c[1], c[2], a) for c, a in zip(cols, alpha)]


# ---- BC7 -------------------------------------------------------------------
# (subsets, partition bits, rotation bits, index-selection bit, color bits,
#  alpha bits, per-endpoint p-bits, shared p-bits, index bits, index2 bits)
_BC7_MODES = [
    (3, 4, 0, 0, 4, 0, 1, 0, 3, 0),
    (2, 6, 0, 0, 6, 0, 0, 1, 3, 0),
    (3, 6, 0, 0, 5, 0, 0, 0, 2, 0),
    (2, 6, 0, 0, 7, 0, 1, 0, 2, 0),
    (1, 0, 2, 1, 5, 6, 0, 0, 2, 3),
    (1, 0, 2, 0, 7, 8, 0, 0, 2, 2),
    (1, 0, 0, 0, 7, 7, 1, 0, 4, 0),
    (2, 6, 0, 0, 5, 5, 1, 0, 2, 0),
]
_BC7_WEIGHTS = {
    2: [0, 21, 43, 64],
    3: [0, 9, 18, 27, 37, 46, 55, 64],
    4: [0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64],
}
_P2 = [
    "0011001100110011", "0001000100010001", "0111011101110111", "0001001100110111",
    "0000000100010011", "0011011101111111", "0001001101111111", "0000000100110111",
    "0000000000010011", "0011011111111111", "0000000101111111", "0000000000010111",
    "0001011111111111", "0000000011111111", "0000111111111111", "0000000000001111",
    "0000100011101111", "0111000100000000", "0000000010001110", "0111001100010000",
    "0011000100000000", "0000100011001110", "0000000010001100", "0111001100110001",
    "0011000100010000", "0000100010001100", "0110011001100110", "0011011001101100",
    "0001011111101000", "0000111111110000", "0111000110001110", "0011100110011100",
    "0101010101010101", "0000111100001111", "0101101001011010", "0011001111001100",
    "0011110000111100", "0101010110101010", "0110100101101001", "0101101010100101",
    "0111001111001110", "0001001111001000", "0011001001001100", "0011101111011100",
    "0110100110010110", "0011110011000011", "0110011010011001", "0000011001100000",
    "0100111001000000", "0010011100100000", "0000001001110010", "0000010011100100",
    "0110110010010011", "0011011011001001", "0110001110011100", "0011100111000110",
    "0110110011001001", "0110001100111001", "0111111010000001", "0001100011100111",
    "0000111100110011", "0011001111110000", "0010001011101110", "0100010001110111",
]
_P3 = [
    "0011001102212222", "0001001122112221", "0000200122112211", "0222002200110111",
    "0000000011221122", "0011001100220022", "0022002211111111", "0011001122112211",
    "0000000011112222", "0000111111112222", "0000111122222222", "0012001200120012",
    "0112011201120112", "0122012201220122", "0011011211221222", "0011200122002220",
    "0001001101121122", "0111001120012200", "0000112211221122", "0022002200221111",
    "0111011102220222", "0001000122212221", "0000001101220122", "0000110022102210",
    "0122012200110000", "0012001211222222", "0110122112210110", "0000011012211221",
    "0022110211020022", "0110011020022222", "0011012201220011", "0000200022112221",
    "0000000211221222", "0222002200120011", "0011001200220222", "0120012001200120",
    "0000111122220000", "0120120120120120", "0120201212010120", "0011220011220011",
    "0011112222000011", "0101010122222222", "0000000021212121", "0022112200221122",
    "0022001100220011", "0220122102201221", "0101222222220101", "0000212121212121",
    "0101010101012222", "0222011102220111", "0002111200021112", "0000211221122112",
    "0222011101110222", "0002111211120002", "0110011001102222", "0000000021122112",
    "0110011022222222", "0022001100110022", "0022112211220022", "0000000000002112",
    "0002000100020001", "0222122202221222", "0101222222222222", "0111201122012220",
]
_P2 = [[int(c) for c in row] for row in _P2]
_P3 = [[int(c) for c in row] for row in _P3]
_A2 = [15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15,
       15, 2, 8, 2, 2, 8, 8, 15, 2, 8, 2, 2, 8, 8, 2, 2,
       15, 15, 6, 8, 2, 8, 15, 15, 2, 8, 2, 2, 2, 15, 15, 6,
       6, 2, 6, 8, 15, 15, 2, 2, 15, 15, 15, 15, 15, 2, 2, 15]
_A3A = [3, 3, 15, 15, 8, 3, 15, 15, 8, 8, 6, 6, 6, 5, 3, 3,
        3, 3, 8, 15, 3, 3, 6, 10, 5, 8, 8, 6, 8, 5, 15, 15,
        8, 15, 3, 5, 6, 10, 8, 15, 15, 3, 15, 5, 15, 15, 15, 15,
        3, 15, 5, 5, 5, 8, 5, 10, 5, 10, 8, 13, 15, 12, 3, 3]
_A3B = [15, 8, 8, 3, 15, 15, 3, 8, 15, 15, 15, 15, 15, 15, 15, 8,
        15, 8, 15, 3, 15, 8, 15, 8, 3, 15, 6, 10, 15, 15, 10, 8,
        15, 3, 15, 10, 10, 8, 9, 10, 6, 15, 8, 15, 3, 6, 6, 8,
        15, 3, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 3, 15, 15, 8]
_ZERO16 = [0] * 16


def decode_bc7(block: bytes, off: int = 0):
    v = int.from_bytes(block[off:off + 16], "little")
    if v & 0xFF == 0 and not v:
        return [(0, 0, 0, 0)] * 16
    mode = 0
    while mode < 8 and not (v >> mode) & 1:
        mode += 1
    if mode == 8:
        return [(0, 0, 0, 0)] * 16
    ns, pb, rb, isb, cb, ab, epb, spb, ib, ib2 = _BC7_MODES[mode]
    pos = mode + 1

    def take(n):
        nonlocal pos
        val = (v >> pos) & ((1 << n) - 1)
        pos += n
        return val

    part = take(pb)
    rot = take(rb)
    idxsel = take(isb)
    ne = ns * 2
    ep = [[0, 0, 0, 255] for _ in range(ne)]
    for ch in range(3):
        for e in range(ne):
            ep[e][ch] = take(cb)
    if ab:
        for e in range(ne):
            ep[e][3] = take(ab)
    cbits, abits = cb, ab
    if epb:
        for e in range(ne):
            p = take(1)
            for ch in range(4 if ab else 3):
                ep[e][ch] = (ep[e][ch] << 1) | p
        cbits += 1
        abits += 1 if ab else 0
    elif spb:
        for s in range(ns):
            p = take(1)
            for e in (2 * s, 2 * s + 1):
                for ch in range(3):
                    ep[e][ch] = (ep[e][ch] << 1) | p
        cbits += 1
    for e in range(ne):
        for ch in range(3):
            x = ep[e][ch] << (8 - cbits)
            ep[e][ch] = x | (x >> cbits)
        if ab:
            x = ep[e][3] << (8 - abits)
            ep[e][3] = x | (x >> abits)
    if ns == 1:
        subset, anchors = _ZERO16, (0,)
    elif ns == 2:
        subset, anchors = _P2[part], (0, _A2[part])
    else:
        subset, anchors = _P3[part], (0, _A3A[part], _A3B[part])
    idx = [take(ib - 1 if i in anchors else ib) for i in range(16)]
    idx2 = [take(ib2 - 1 if i == 0 else ib2) for i in range(16)] if ib2 else None
    w1 = _BC7_WEIGHTS[ib]
    out = []
    for i in range(16):
        s = subset[i]
        e0, e1 = ep[2 * s], ep[2 * s + 1]
        if idx2 is None:
            wc = wa = w1[idx[i]]
        elif idxsel:
            wc, wa = _BC7_WEIGHTS[ib2][idx2[i]], w1[idx[i]]
        else:
            wc, wa = w1[idx[i]], _BC7_WEIGHTS[ib2][idx2[i]]
        r = ((64 - wc) * e0[0] + wc * e1[0] + 32) >> 6
        g = ((64 - wc) * e0[1] + wc * e1[1] + 32) >> 6
        b = ((64 - wc) * e0[2] + wc * e1[2] + 32) >> 6
        a = ((64 - wa) * e0[3] + wa * e1[3] + 32) >> 6
        if rot == 1:
            r, a = a, r
        elif rot == 2:
            g, a = a, g
        elif rot == 3:
            b, a = a, b
        out.append((r, g, b, a))
    return out


_BLOCK_DECODERS = {0x07: decode_bc1, 0x08: decode_bc2, 0x09: decode_bc3, 0x0D: decode_bc7}


def decode_level(fmt: int, w: int, h: int, data: bytes, *, step: int = 1,
                 progress: ProgressFn = None) -> Tuple[int, int, bytearray]:
    """Decode one mip level to RGBA. With *step* > 1 only every step-th
    block/pixel is decoded (fast previews); the returned size shrinks."""
    if fmt in (0x00, 0x01):
        bpp = 4 if fmt == 0x00 else 3
        ow, oh = (w + step - 1) // step, (h + step - 1) // step
        if step == 1 and bpp == 4:
            src = bytearray(data[:w * h * 4])
            out = bytearray(src)
            out[0::4], out[2::4] = src[2::4], src[0::4]
            return w, h, out
        out = bytearray(ow * oh * 4)
        o = 0
        for y in range(0, h, step):
            row = y * w * bpp
            for x in range(0, w, step):
                i = row + x * bpp
                out[o] = data[i + 2]
                out[o + 1] = data[i + 1]
                out[o + 2] = data[i]
                out[o + 3] = data[i + 3] if bpp == 4 else 255
                o += 4
        return ow, oh, out
    if fmt == 0x10:
        ow, oh = (w + step - 1) // step, (h + step - 1) // step
        out = bytearray(ow * oh * 4)
        o = 0
        for y in range(0, h, step):
            for x in range(0, w, step):
                g = data[y * w + x]
                out[o:o + 4] = bytes((g, g, g, 255))
                o += 4
        return ow, oh, out
    dec = _BLOCK_DECODERS.get(fmt)
    if dec is None:
        raise TextureError("cannot decode format 0x%02X" % fmt)
    bsize = FORMATS[fmt][2]
    bw, bh = max(1, (w + 3) // 4), max(1, (h + 3) // 4)
    if step == 1:
        out = bytearray(w * h * 4)
        for by in range(bh):
            if progress and by % 16 == 0:
                progress(by / bh)
            for bx in range(bw):
                px = dec(data, (by * bw + bx) * bsize)
                for i, (r, g, b, a) in enumerate(px):
                    x, y = bx * 4 + (i & 3), by * 4 + (i >> 2)
                    if x < w and y < h:
                        o = (y * w + x) * 4
                        out[o] = r
                        out[o + 1] = g
                        out[o + 2] = b
                        out[o + 3] = a
        return w, h, out
    # Preview: one pixel (the block's 2nd row/col sample) per sampled block.
    bstep = max(1, step // 4)
    ow, oh = (bw + bstep - 1) // bstep, (bh + bstep - 1) // bstep
    out = bytearray(ow * oh * 4)
    o = 0
    for by in range(0, bh, bstep):
        for bx in range(0, bw, bstep):
            px = dec(data, (by * bw + bx) * bsize)[5]
            out[o:o + 4] = bytes(px)
            o += 4
    return ow, oh, out


def decode_btx(data: bytes, *, step: int = 1, progress: ProgressFn = None) -> Tuple[int, int, bytearray]:
    info = BtxInfo(data)
    if not info.known:
        raise TextureError("texture format 0x%02X is not supported" % info.format)
    size = level_size(info.format, info.width, info.height)
    return decode_level(info.format, info.width, info.height, info.pixels[:size],
                        step=step, progress=progress)


def preview_btx(data: bytes, max_side: int = 384) -> Tuple[int, int, bytearray]:
    info = BtxInfo(data)
    biggest = max(info.width, info.height)
    step = 1
    while biggest // step > max_side * 2:
        step *= 2
    if FORMATS.get(info.format, ("", 0, 0, 0))[2] and step < 4 and biggest > max_side * 2:
        step = 4
    return decode_btx(data, step=step)


# --------------------------------------------------------------------------
# Encoding from RGBA
# --------------------------------------------------------------------------

def downsample(w: int, h: int, px: bytes) -> Tuple[int, int, bytearray]:
    nw, nh = max(1, w // 2), max(1, h // 2)
    out = bytearray(nw * nh * 4)
    for y in range(nh):
        y0 = min(2 * y, h - 1) * w
        y1 = min(2 * y + 1, h - 1) * w
        for x in range(nw):
            x0, x1 = min(2 * x, w - 1), min(2 * x + 1, w - 1)
            a, b, c, d = (y0 + x0) * 4, (y0 + x1) * 4, (y1 + x0) * 4, (y1 + x1) * 4
            o = (y * nw + x) * 4
            for k in range(4):
                out[o + k] = (px[a + k] + px[b + k] + px[c + k] + px[d + k] + 2) >> 2
    return nw, nh, out


def _blocks(w: int, h: int, px: bytes):
    """Yield 16 RGBA tuples per 4x4 block (edges clamped), row-major."""
    for by in range(0, h, 4):
        rows = [min(by + i, h - 1) * w for i in range(4)]
        for bx in range(0, w, 4):
            cols = [min(bx + i, w - 1) for i in range(4)]
            blk = []
            for r in rows:
                for c in cols:
                    o = (r + c) * 4
                    blk.append((px[o], px[o + 1], px[o + 2], px[o + 3]))
            yield blk


def _to565(r: int, g: int, b: int) -> int:
    return ((r * 31 + 127) // 255 << 11) | ((g * 63 + 127) // 255 << 5) | ((b * 31 + 127) // 255)


def encode_bc3_block(blk) -> bytes:
    alphas = [p[3] for p in blk]
    amax, amin = max(alphas), min(alphas)
    if amax == amin:
        abytes = bytes((amax, amin)) + b"\0" * 6
    else:
        pal = [amax, amin] + [((7 - i) * amax + i * amin) // 7 for i in range(1, 7)]
        bits = 0
        for i, a in enumerate(alphas):
            best = min(range(8), key=lambda k: abs(pal[k] - a))
            bits |= best << (3 * i)
        abytes = bytes((amax, amin)) + bits.to_bytes(6, "little")
    # colour: endpoints along the bounding-box diagonal, inset a little
    rs, gs, bs = [p[0] for p in blk], [p[1] for p in blk], [p[2] for p in blk]
    mn = [min(rs), min(gs), min(bs)]
    mx = [max(rs), max(gs), max(bs)]
    # orient the diagonal using covariance sign against the widest channel
    spans = [mx[i] - mn[i] for i in range(3)]
    main = spans.index(max(spans))
    chans = (rs, gs, bs)
    mean = [sum(c) / 16 for c in chans]
    for k in range(3):
        if k != main:
            cov = sum((chans[main][i] - mean[main]) * (chans[k][i] - mean[k]) for i in range(16))
            if cov < 0:
                mn[k], mx[k] = mx[k], mn[k]
    inset = [(mx[i] - mn[i]) / 16 for i in range(3)]
    hi = [int(round(mx[i] - inset[i])) for i in range(3)]
    lo = [int(round(mn[i] + inset[i])) for i in range(3)]
    c0, c1 = _to565(*hi), _to565(*lo)
    if c0 < c1:
        c0, c1 = c1, c0
    if c0 == c1:
        return abytes + struct.pack("<HHI", c0, c1, 0)
    p0, p1 = _expand565(c0), _expand565(c1)
    pal = [p0, p1, tuple((2 * p0[i] + p1[i]) // 3 for i in range(3)),
           tuple((p0[i] + 2 * p1[i]) // 3 for i in range(3))]
    bits = 0
    for i, p in enumerate(blk):
        best, bestd = 0, 1 << 30
        for k, q in enumerate(pal):
            d = (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2
            if d < bestd:
                best, bestd = k, d
        bits |= best << (2 * i)
    return abytes + struct.pack("<HHI", c0, c1, bits)


def encode_bc1_block(blk) -> bytes:
    """Opaque BC1 (alpha is dropped: use BC3/BC7 for transparency)."""
    return encode_bc3_block([(p[0], p[1], p[2], 255) for p in blk])[8:]


def encode_bc7_block(blk) -> bytes:
    """Mode 6 (single subset, RGBA 7+1 bit endpoints, 4-bit indices)."""
    first = blk[0]
    if all(p == first for p in blk):
        lo = hi = first
        idx = [0] * 16
    else:
        mean = [sum(p[k] for p in blk) / 16.0 for k in range(4)]
        # principal axis via a few power iterations on the covariance matrix
        cov = [[0.0] * 4 for _ in range(4)]
        for p in blk:
            d = [p[k] - mean[k] for k in range(4)]
            for i in range(4):
                di = d[i]
                row = cov[i]
                for j in range(4):
                    row[j] += di * d[j]
        axis = [cov[i][i] for i in range(4)]
        if max(axis) <= 0:
            axis = [1.0, 1.0, 1.0, 1.0]
        for _ in range(4):
            nxt = [sum(cov[i][j] * axis[j] for j in range(4)) for i in range(4)]
            norm = max(abs(x) for x in nxt)
            if norm == 0:
                break
            axis = [x / norm for x in nxt]
        projs = [sum((p[k] - mean[k]) * axis[k] for k in range(4)) for p in blk]
        pmin, pmax = min(projs), max(projs)
        ln = sum(a * a for a in axis) or 1.0
        lo = [max(0.0, min(255.0, mean[k] + axis[k] * pmin / ln)) for k in range(4)]
        hi = [max(0.0, min(255.0, mean[k] + axis[k] * pmax / ln)) for k in range(4)]
        idx = None
    # choose p-bits per endpoint
    def quant(ep):
        best = None
        for p in (0, 1):
            q = [max(0, min(127, int(round((c - p) / 2.0)))) for c in ep]
            rec = [(x << 1) | p for x in q]
            err = sum((r - c) ** 2 for r, c in zip(rec, ep))
            if best is None or err < best[0]:
                best = (err, q, p, rec)
        return best[1], best[2], best[3]
    w = _BC7_WEIGHTS[4]

    def assign(r0, r1):
        pal = [[((64 - wt) * r0[k] + wt * r1[k] + 32) >> 6 for k in range(4)] for wt in w]
        dirv = [r1[k] - r0[k] for k in range(4)]
        dl = sum(d * d for d in dirv)
        out, err = [], 0
        for p in blk:
            if dl == 0:
                i = 0
            else:
                t = sum((p[k] - r0[k]) * dirv[k] for k in range(4)) / dl
                i = max(0, min(15, int(round(t * 15))))
            best, bestd = i, None
            for c in (i - 1, i, i + 1):
                if 0 <= c < 16:
                    q = pal[c]
                    d = sum((p[k] - q[k]) ** 2 for k in range(4))
                    if bestd is None or d < bestd:
                        best, bestd = c, d
            out.append(best)
            err += bestd
        return out, err

    q0, p0, r0 = quant(lo)
    q1, p1, r1 = quant(hi)
    if idx is None:
        idx, err = assign(r0, r1)
        # One least-squares refit of the endpoints for the chosen indices.
        ts = [w[i] / 64.0 for i in idx]
        a = sum((1 - t) * (1 - t) for t in ts)
        b = sum((1 - t) * t for t in ts)
        c = sum(t * t for t in ts)
        det = a * c - b * b
        if abs(det) > 1e-9:
            new_lo, new_hi = [], []
            for k in range(4):
                x = sum((1 - t) * p[k] for t, p in zip(ts, blk))
                y = sum(t * p[k] for t, p in zip(ts, blk))
                new_lo.append(max(0.0, min(255.0, (c * x - b * y) / det)))
                new_hi.append(max(0.0, min(255.0, (a * y - b * x) / det)))
            nq0, np0, nr0 = quant(new_lo)
            nq1, np1, nr1 = quant(new_hi)
            nidx, nerr = assign(nr0, nr1)
            if nerr < err:
                q0, p0, q1, p1, idx = nq0, np0, nq1, np1, nidx
    if idx[0] >= 8:  # anchor index must have its top bit clear
        q0, q1, p0, p1 = q1, q0, p1, p0
        idx = [15 - i for i in idx]
    v = 1 << 6  # mode 6
    pos = 7
    for ch in range(4):
        v |= q0[ch] << pos
        pos += 7
        v |= q1[ch] << pos
        pos += 7
    v |= p0 << pos
    pos += 1
    v |= p1 << pos
    pos += 1
    for i, ix in enumerate(idx):
        n = 3 if i == 0 else 4
        v |= ix << pos
        pos += n
    return v.to_bytes(16, "little")


def encode_level(fmt: int, w: int, h: int, px: bytes, progress: ProgressFn = None) -> bytes:
    if fmt in (0x00, 0x01):
        src = bytes(px[:w * h * 4])
        out = bytearray(src)
        out[0::4], out[2::4] = src[2::4], src[0::4]
        if fmt == 0x01:
            del out[3::4]
        return bytes(out)
    if fmt == 0x10:
        return bytes(px[0::4][:w * h])
    if fmt == 0x09:
        enc = encode_bc3_block
    elif fmt == 0x0D:
        enc = encode_bc7_block
    elif fmt == 0x07:
        enc = encode_bc1_block
    else:
        raise TextureError("encoding to %s is not supported; supply a DDS instead"
                           % FORMATS.get(fmt, ("0x%02X" % fmt,))[0])
    total = max(1, (w + 3) // 4) * max(1, (h + 3) // 4)
    parts = []
    for n, blk in enumerate(_blocks(w, h, px)):
        if progress and n % 2048 == 0:
            progress(n / total)
        parts.append(enc(blk))
    return b"".join(parts)


def rgba_to_btx(original: bytes, w: int, h: int, px: bytes, progress: ProgressFn = None) -> bytes:
    """Encode an RGBA image into the original btx's format (and mip count)."""
    info = BtxInfo(original)
    if info.cube:
        raise TextureError("cube maps can only be replaced with a DDS file")
    if not info.known:
        raise TextureError("unsupported texture format 0x%02X" % info.format)
    mips = min(info.mips, max_mips(w, h))
    levels = []
    cw, ch, cur = w, h, bytes(px)
    for level in range(mips):
        def prog(f, level=level):
            if progress:
                progress((level + f) / mips if mips > 1 else f)
        levels.append(encode_level(info.format, cw, ch, cur, prog))
        if level + 1 < mips:
            cw, ch, cur = downsample(cw, ch, cur)
    return build_btx(original, info.format, w, h, mips, False, b"".join(levels))


# --------------------------------------------------------------------------
# PNG (pure Python; Pillow is used when available because it is much faster)
# --------------------------------------------------------------------------

try:  # optional accelerator
    from PIL import Image as _PILImage  # type: ignore
except Exception:  # pragma: no cover - Pillow is optional
    _PILImage = None


def write_png(w: int, h: int, rgba: bytes) -> bytes:
    if _PILImage is not None:
        import io
        img = _PILImage.frombytes("RGBA", (w, h), bytes(rgba))
        bio = io.BytesIO()
        img.save(bio, "PNG")
        return bio.getvalue()
    stride = w * 4
    raw = b"".join(b"\0" + bytes(rgba[y * stride:(y + 1) * stride]) for y in range(h))

    def chunk(tag: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def read_png(data: bytes) -> Tuple[int, int, bytearray]:
    """Decode a PNG to RGBA8."""
    if _PILImage is not None:
        import io
        img = _PILImage.open(io.BytesIO(data)).convert("RGBA")
        return img.width, img.height, bytearray(img.tobytes())
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise TextureError("not a PNG file")
    pos, idat, palette, trns = 8, [], None, None
    w = h = depth = ctype = interlace = 0
    while pos < len(data):
        ln = struct.unpack_from(">I", data, pos)[0]
        tag = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if tag == b"IHDR":
            w, h, depth, ctype, _c, _f, interlace = struct.unpack(">IIBBBBB", body)
        elif tag == b"PLTE":
            palette = body
        elif tag == b"tRNS":
            trns = body
        elif tag == b"IDAT":
            idat.append(body)
        elif tag == b"IEND":
            break
    if interlace:
        raise TextureError("interlaced PNGs are not supported; re-save without interlacing")
    if depth not in (8, 16) and not (ctype == 3 and depth in (1, 2, 4)):
        raise TextureError("unsupported PNG bit depth %d" % depth)
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    bpp_bits = channels * depth
    stride = (w * bpp_bits + 7) // 8
    bpp = max(1, bpp_bits // 8)
    raw = zlib.decompress(b"".join(idat))
    prev = bytearray(stride)
    rows = []
    p = 0
    for _y in range(h):
        ftype = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if ftype == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif ftype == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif ftype == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif ftype == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 255
        rows.append(line)
        prev = line
    out = bytearray(w * h * 4)
    o = 0
    for line in rows:
        if depth == 16:
            line = line[0::2]
        if ctype == 3 and depth < 8:
            per = 8 // depth
            vals = []
            for byte in line:
                for k in range(per):
                    vals.append((byte >> (8 - depth * (k + 1))) & ((1 << depth) - 1))
            line = bytearray(vals[:w])
        for x in range(w):
            if ctype == 6:
                out[o:o + 4] = line[x * 4:x * 4 + 4]
            elif ctype == 2:
                out[o:o + 3] = line[x * 3:x * 3 + 3]
                out[o + 3] = 255
            elif ctype == 0:
                g = line[x]
                out[o:o + 4] = bytes((g, g, g, 255))
            elif ctype == 4:
                g = line[x * 2]
                out[o:o + 4] = bytes((g, g, g, line[x * 2 + 1]))
            else:  # palette
                i = line[x]
                out[o:o + 3] = palette[i * 3:i * 3 + 3]
                out[o + 3] = trns[i] if trns and i < len(trns) else 255
            o += 4
    return w, h, out


def btx_to_png(data: bytes, progress: ProgressFn = None) -> bytes:
    w, h, px = decode_btx(data, progress=progress)
    return write_png(w, h, px)


def png_to_btx(original: bytes, png: bytes, progress: ProgressFn = None) -> bytes:
    w, h, px = read_png(png)
    return rgba_to_btx(original, w, h, px, progress)
