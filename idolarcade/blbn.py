"""BLBN data tables (``*_datas.bin``, ``*_master.bin``).

Layout (little endian)::

    "BLBN" u32 0, u16 0, u16 4
    chunks, each starting on a 4-byte boundary:
        tag[4], u32 payload size, u16 0, u16 alignment, payload (aligned)
    "SYM\\0"  u64 data offset, u64 name offset, u32 name hash, u32 data size
    "DATA"   raw data: records, the string pool, symbol names
    "POF0"   u32 count, then u32 file offsets of every 64-bit pointer in the file
    "\\0\\0\\0\\0" end marker (empty)

Pointers are plain file offsets (relocated by the game at load time), which
the POF0 list enumerates. Symbols are looked up by :func:`name_hash` and then
compared by name.

:class:`Table` can change strings (any length) and integer/float fields and
writes a new, consistent file: every pointer is moved along with its target.
"""

from __future__ import annotations

import struct
from typing import Dict, List, Optional, Tuple

MAGIC = b"BLBN"


class BlbnError(Exception):
    pass


def name_hash(name: bytes) -> int:
    """The game's name hash (also used for ARC entry names)."""
    h = 0
    for c in name:
        h = (h * 33 + c) & 0xFFFFFFFF
    return (h + (h >> 5)) & 0xFFFFFFFF


def _align(v: int, a: int) -> int:
    return (v + a - 1) // a * a


def is_blbn(data: bytes) -> bool:
    return data[:4] == MAGIC


class Chunk:
    __slots__ = ("tag", "align", "flags", "data", "offset", "length")

    def __init__(self, tag: bytes, align: int, flags: int, data: bytearray, offset: int):
        self.tag = tag
        self.align = align
        self.flags = flags
        self.data = data            # payload (mutable)
        self.offset = offset        # payload offset in the original file
        self.length = len(data)     # payload length in the original file


class Symbol:
    __slots__ = ("name", "chunk", "pos", "size")

    def __init__(self, name: str, chunk: "Chunk", pos: int, size: int):
        self.name = name
        self.chunk = chunk      # the SYM chunk
        self.pos = pos          # data offset (original file)
        self.size = size


class Table:
    def __init__(self, data: bytes):
        if data[:4] != MAGIC:
            raise BlbnError("not a BLBN file")
        self.header = bytes(data[:12])
        self.chunks: List[Chunk] = []
        pos = 12
        while pos + 12 <= len(data):
            pos = _align(pos, 4)
            tag = bytes(data[pos:pos + 4])
            size, flags, align = struct.unpack_from("<IHH", data, pos + 4)
            if align == 0:
                align = 4
            start = _align(pos + 12, align)
            self.chunks.append(Chunk(tag, align, flags, bytearray(data[start:start + size]), start))
            pos = start + size
            if tag == b"\0\0\0\0":
                break
        else:
            raise BlbnError("missing end marker")
        pof = [c for c in self.chunks if c.tag == b"POF0"]
        if len(pof) != 1:
            raise BlbnError("expected one POF0 chunk")
        self.pof = pof[0]
        n = len(self.pof.data) // 4
        words = struct.unpack_from("<%dI" % n, self.pof.data)
        if not words or words[0] != n:
            raise BlbnError("unexpected POF0 layout")
        self.pointers: List[int] = list(words[1:])
        self._data = data
        # Symbols
        self.symbols: Dict[str, Symbol] = {}
        for c in self.chunks:
            if c.tag == b"SYM\0":
                dpos, npos, h, size = struct.unpack_from("<QQII", c.data)
                end = data.index(b"\0", npos)
                name = data[npos:end].decode("utf-8")
                if name_hash(name.encode("utf-8")) != h:
                    raise BlbnError("symbol %r has an unexpected hash" % name)
                self.symbols[name] = Symbol(name, c, dpos, size)
        self._strings: Dict[int, bytes] = {}   # original offset -> new bytes (no NUL)
        self._pointer_set = set(self.pointers)

    # -- locating ----------------------------------------------------------------
    def chunk_at(self, offset: int) -> Tuple[Chunk, int]:
        """The chunk holding an offset of the original file (and the offset in it)."""
        for c in self.chunks:
            if c.offset <= offset < c.offset + max(c.length, 1):
                return c, offset - c.offset
        raise BlbnError("offset 0x%x is outside every chunk" % offset)

    def symbol(self, name: str) -> Symbol:
        try:
            return self.symbols[name]
        except KeyError:
            raise BlbnError("no symbol named %r" % name) from None

    # -- reading -------------------------------------------------------------------
    def string_at(self, offset: int) -> str:
        if offset in self._strings:
            return self._strings[offset].decode("utf-8")
        c, rel = self.chunk_at(offset)
        end = self._data.index(b"\0", offset)
        return bytes(self._data[offset:end]).decode("utf-8")

    def get_string(self, name: str) -> str:
        return self.string_at(self.symbol(name).pos)

    def records(self, name: str, stride: int) -> Tuple[Chunk, int, int]:
        sym = self.symbol(name)
        c, rel = self.chunk_at(sym.pos)
        if sym.size % stride:
            raise BlbnError("%s: size %d is not a multiple of %d" % (name, sym.size, stride))
        return c, rel, sym.size // stride

    def get_field(self, name: str, stride: int, index: int, word: int, kind: str = "i") -> float:
        c, rel, count = self.records(name, stride)
        if not 0 <= index < count:
            raise BlbnError("%s: record %d out of range (0-%d)" % (name, index, count - 1))
        return struct.unpack_from("<" + kind, c.data, rel + index * stride + word * 4)[0]

    # -- editing -------------------------------------------------------------------
    def set_string(self, name: str, text: str) -> None:
        """Replace the string a symbol points at (also seen by every pointer to it)."""
        self.set_string_at(self.symbol(name).pos, text)

    def set_string_at(self, offset: int, text: str) -> None:
        self.string_at(offset)  # validates the offset
        self._strings[offset] = text.encode("utf-8")

    def set_field(self, name: str, stride: int, index: int, word: int, value, kind: str = "i") -> None:
        c, rel, count = self.records(name, stride)
        if not 0 <= index < count:
            raise BlbnError("%s: record %d out of range (0-%d)" % (name, index, count - 1))
        off = rel + index * stride + word * 4
        if self._is_pointer(c.offset + off):
            raise BlbnError("%s[%d] word %d is a pointer; change the string instead" % (name, index, word))
        struct.pack_into("<" + kind, c.data, off, value)

    def _is_pointer(self, offset: int) -> bool:
        return offset in self._pointer_set or offset - 4 in self._pointer_set

    # -- writing -------------------------------------------------------------------
    def _old_chunk_at(self, offset: int) -> Tuple[Chunk, int]:
        """Like chunk_at, but against the original layout (payloads may have changed)."""
        for c in self.chunks:
            if c.offset <= offset < c.offset + max(c.length, 1):
                return c, offset - c.offset
        raise BlbnError("offset 0x%x is outside every chunk" % offset)

    def _rebuild_strings(self) -> Dict[int, Dict[int, int]]:
        """Re-lay out every chunk holding an edited string.

        The chunk is cut at every place something points to; untouched pieces are
        copied byte for byte, edited strings are written NUL-terminated and padded
        to 8 bytes like the originals. Returns chunk id -> {old rel: new rel}.
        """
        moved: Dict[int, Dict[int, int]] = {}
        by_chunk: Dict[int, List[int]] = {}
        for off in self._strings:
            c, rel = self._old_chunk_at(off)
            by_chunk.setdefault(id(c), []).append(rel)
        for c in self.chunks:
            if id(c) not in by_chunk:
                continue
            old = self._data[c.offset:c.offset + c.length]
            cuts = {0}
            for slot in self.pointers:
                target = struct.unpack_from("<Q", self._data, slot)[0]
                if c.offset <= target < c.offset + c.length:
                    cuts.add(target - c.offset)
            cuts.update(by_chunk[id(c)])
            cuts = sorted(cuts)
            new = bytearray()
            mapping: Dict[int, int] = {}
            for i, rel in enumerate(cuts):
                nxt = cuts[i + 1] if i + 1 < len(cuts) else c.length
                mapping[rel] = len(new)
                text = self._strings.get(c.offset + rel)
                if text is None:
                    new += old[rel:nxt]
                    continue
                end = old.index(b"\0", rel)
                if end >= nxt:
                    raise BlbnError("another pointer points inside the string at 0x%x"
                                    % (c.offset + rel))
                new += text + b"\0"
                new += b"\0" * (_align(len(new), 8) - len(new))
                # keep whatever followed the original string's padding
                tail = _align(end + 1, 8)
                if tail < nxt:
                    new += old[tail:nxt]
            c.data = new
            moved[id(c)] = mapping
        return moved

    def to_bytes(self) -> bytes:
        moved = self._rebuild_strings() if self._strings else {}
        # Lay the chunks out (POF0 keeps its size: the pointer count never changes).
        layout: Dict[int, int] = {}
        pos = 12
        for c in self.chunks:
            pos = _align(pos, 4)
            start = _align(pos + 12, c.align)
            layout[id(c)] = start
            pos = start + len(c.data)

        def new_offset(old: int, slot_or_target: str) -> int:
            c, rel = self._old_chunk_at(old)
            m = moved.get(id(c))
            if m is not None:
                if rel not in m:
                    raise BlbnError("%s 0x%x lies in a rebuilt chunk but is not a cut point"
                                    % (slot_or_target, old))
                rel = m[rel]
            return layout[id(c)] + rel

        new_slots = []
        for slot in self.pointers:
            target = struct.unpack_from("<Q", self._data, slot)[0]
            sc, srel = self._old_chunk_at(slot)
            if id(sc) in moved:
                raise BlbnError("pointer slot 0x%x lies inside a string chunk" % slot)
            struct.pack_into("<Q", sc.data, srel, new_offset(target, "target"))
            new_slots.append(layout[id(sc)] + srel)
        for sym in self.symbols.values():
            if sym.pos in self._strings:
                struct.pack_into("<I", sym.chunk.data, 20, len(self._strings[sym.pos]) + 1)
        self.pof.data = bytearray(struct.pack("<%dI" % (len(new_slots) + 1),
                                              len(new_slots) + 1, *new_slots))
        out = bytearray(self.header)
        for c in self.chunks:
            out += b"\0" * (_align(len(out), 4) - len(out))
            start = _align(len(out) + 12, c.align)
            out += c.tag + struct.pack("<IHH", len(c.data), c.flags, c.align)
            out += b"\0" * (start - len(out))
            out += c.data
        return bytes(out)


def load(data: bytes) -> Table:
    return Table(data)
