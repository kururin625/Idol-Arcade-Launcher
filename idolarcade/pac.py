"""Reader and writer for the game's ``.pac`` archives.

File layout (all integers little-endian), worked out from the game data:

ARC container::

    0x00  "ARC\\0"
    0x04  u8 0, u8 1             (format version)
    0x06  u16 entry count
    0x08  u32 entry count
    0x10  char[32] archive name
    0x30  u32 offsets[count]     (absolute offset of each entry block)
    ....  entry table, starting at the next 0x20 boundary. One record per entry:
            char[4] type ("bin", "tex", "texs", "mot", ...)
            u16 index within its type, u16 global index
            u32 name hash
            u16 flags, u16 name length (including NUL)
            u32 reserved
            char[name length] name
          each record padded to a multiple of 0x20.
    data  each entry block starts on a boundary of its own alignment (usually 0x80;
          the message archives use 4):
            u32 stored size, u16 alignment, u16 compression (0/1 zlib/2 lzma);
            the data follows after align_up(8, alignment) bytes
            zero padding up to the header size, then the stored bytes,
            padded with zeros to the next 0x80 boundary.

Compression wrapper ("cmp")::

    0x00 "cmp\\0", 0x04 "zlib" | "lzma", 0x08 u32 payload size, 0x0C u32 raw size
    zlib: a normal zlib stream.  lzma: 5 property bytes + raw LZMA stream.

The name hash is the game's: ``h = h * 33 + byte`` over the name, then
``h + (h >> 5)`` (see :func:`name_hash`).  Replacing an entry's data is fully
supported, including in nested archives and compressed entries, and new
entries can be appended (new textures, for example).
"""
from __future__ import annotations

import io
import lzma
import mmap
import os
import re
import struct
import zlib
from collections import Counter
from typing import BinaryIO, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union

ARC_MAGIC = b"ARC\0"
CMP_MAGIC = b"cmp\0"
BLOCK_ALIGN = 0x80
COMP_NONE, COMP_ZLIB, COMP_LZMA = 0, 1, 2
COMP_NAMES = {COMP_NONE: None, COMP_ZLIB: "zlib", COMP_LZMA: "lzma"}

Buffer = Union[bytes, bytearray, memoryview, mmap.mmap]


class PacError(Exception):
    """Raised for malformed or unsupported archive data."""


def _align(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


# --------------------------------------------------------------------------
# cmp wrapper
# --------------------------------------------------------------------------

def cmp_algorithm(data: Buffer) -> Optional[str]:
    """Return ``"zlib"`` / ``"lzma"`` if *data* is cmp-wrapped, else ``None``."""
    if len(data) >= 16 and bytes(data[:4]) == CMP_MAGIC:
        algo = bytes(data[4:8])
        if algo == b"zlib":
            return "zlib"
        if algo == b"lzma":
            return "lzma"
        raise PacError("unknown compression %r" % algo)
    return None


def decompress(data: Buffer) -> bytes:
    """Unwrap a cmp container; data that is not compressed is returned as-is."""
    algo = cmp_algorithm(data)
    if algo is None:
        return bytes(data)
    payload_size, raw_size = struct.unpack_from("<II", data, 8)
    payload = bytes(data[16:16 + payload_size])
    if algo == "zlib":
        out = zlib.decompress(payload)
    else:
        if len(payload) < 5:
            raise PacError("truncated LZMA header")
        header = payload[:5] + struct.pack("<Q", raw_size)
        out = lzma.decompress(header + payload[5:], format=lzma.FORMAT_ALONE)
    if len(out) != raw_size:
        raise PacError("decompressed %d bytes, expected %d" % (len(out), raw_size))
    return out


def peek(data: Buffer, count: int = 16) -> bytes:
    """Return the first *count* bytes of the (decompressed) content cheaply."""
    algo = cmp_algorithm(data)
    if algo is None:
        return bytes(data[:count])
    payload_size, raw_size = struct.unpack_from("<II", data, 8)
    chunk = bytes(data[16:16 + min(payload_size, 1 << 16)])
    try:
        if algo == "zlib":
            return zlib.decompressobj().decompress(chunk, count)
        header = chunk[:5] + struct.pack("<Q", raw_size)
        dec = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
        return dec.decompress(header + chunk[5:], max_length=count)
    except (zlib.error, lzma.LZMAError):
        return b""


def compress(data: bytes, algo: str, *, template: Optional[Buffer] = None) -> bytes:
    """Wrap *data* in a cmp container using ``zlib`` or ``lzma``.

    *template* may be the original compressed bytes; its LZMA properties
    (lc/lp/pb and dictionary size) are reused so the game's decoder sees the
    same settings it was shipped with.
    """
    if algo == "zlib":
        payload = zlib.compress(data, 9)
    elif algo == "lzma":
        props_byte, dict_size = 0x5D, 1 << 24
        if template is not None and cmp_algorithm(template) == "lzma":
            props_byte = template[16]
            dict_size = struct.unpack_from("<I", template, 17)[0]
        pb, rem = divmod(props_byte, 45)
        lp, lc = divmod(rem, 9)
        dict_size = max(1 << 16, min(dict_size, 1 << 26))
        filters = [{"id": lzma.FILTER_LZMA1, "preset": 6, "dict_size": dict_size,
                    "lc": lc, "lp": lp, "pb": pb}]
        alone = lzma.compress(data, format=lzma.FORMAT_ALONE, filters=filters)
        # .lzma ("alone") = props(1) dict(4) size(8) stream; cmp keeps props+dict.
        payload = alone[:5] + alone[13:]
    else:
        raise PacError("unknown compression %r" % algo)
    return CMP_MAGIC + algo.encode() + struct.pack("<II", len(payload), len(data)) + payload


# --------------------------------------------------------------------------
# Archive model
# --------------------------------------------------------------------------

_WIN_RESERVED = set('<>:"/\\|?*%')


def key_to_filename(key: str) -> str:
    """Make an entry key safe to use as a file name on every OS (reversible)."""
    out = []
    for i, ch in enumerate(key):
        if ch in _WIN_RESERVED or ord(ch) < 32 or (ch in ". " and i == len(key) - 1):
            out.append("%%%02X" % ord(ch))
        else:
            out.append(ch)
    return "".join(out) or "%00"


def filename_to_key(name: str) -> str:
    out, i = [], 0
    while i < len(name):
        if name[i] == "%" and i + 3 <= len(name) and _ishex(name[i + 1:i + 3]):
            out.append(chr(int(name[i + 1:i + 3], 16)))
            i += 3
        else:
            out.append(name[i])
            i += 1
    return "".join(out).replace("\0", "")


def _ishex(s: str) -> bool:
    return len(s) == 2 and all(c in "0123456789abcdefABCDEF" for c in s)


def name_hash(name: str) -> int:
    """The hash the game stores (and looks entries up by) for an entry name."""
    h = 0
    for c in name.encode("latin-1"):
        h = (h * 33 + c) & 0xFFFFFFFF
    return (h + (h >> 5)) & 0xFFFFFFFF


_TRAILING_NUMBER = re.compile(r"_(\d+)$")


def _numbered_types(entries: Iterable["Entry"]) -> Set[str]:
    """Entry types whose entries named ``..._<number>`` all have that number as their
    index within the type (at least two of them, and at least one not equal to its
    position, so plain 0, 1, 2... numbering doesn't count)."""
    seen: Dict[str, List[bool]] = {}
    for e in entries:
        m = _TRAILING_NUMBER.search(e.name)
        if m:
            seen.setdefault(e.type, []).append(int(m.group(1)) == e.type_index)
    out = set()
    for typ, matches in seen.items():
        if len(matches) >= 2 and all(matches):
            nums = [e.type_index for e in entries if e.type == typ and _TRAILING_NUMBER.search(e.name)]
            if nums != list(range(len(nums))):
                out.add(typ)
    return out


class NewEntry:
    """An entry to append to an archive: *data* is stored as given."""

    def __init__(self, name: str, type_: str, data: bytes, like: "Entry"):
        self.name = name
        self.type = type_
        self.data = data
        self.like = like      # an existing entry whose flags and block layout are copied


class Entry:
    __slots__ = ("index", "type", "type_index", "global_index", "name_hash", "flags",
                 "name", "key", "offset", "header_size", "compression", "size",
                 "record_offset", "align")

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)

    @property
    def data_offset(self) -> int:
        return self.offset + self.header_size

    @property
    def compression_name(self) -> Optional[str]:
        return COMP_NAMES.get(self.compression, "unknown(%d)" % self.compression)

    def __repr__(self) -> str:
        return "<Entry %d %s %r size=%d comp=%s>" % (
            self.index, self.type, self.name, self.size, self.compression_name)


class Archive:
    """A parsed ARC archive held in a bytes-like buffer (bytes or mmap)."""

    def __init__(self, buf: Buffer, name: str = ""):
        self.buf = buf
        self.label = name
        if len(buf) < 0x30 or bytes(buf[:4]) != ARC_MAGIC:
            raise PacError("not an ARC archive")
        count, nblocks = struct.unpack_from("<HH", buf, 6)
        self.name = bytes(buf[0x10:0x30]).split(b"\0", 1)[0].decode("latin-1")
        # One offset per data block; entries name a block by their global index
        # (several entries may share one block, e.g. in effect archives).
        self.block_offsets: List[int] = list(struct.unpack_from("<%dI" % nblocks, buf, 0x30))
        pos = _align(0x30 + 4 * nblocks, 0x20)
        self.entries: List[Entry] = []
        for i in range(count):
            if pos + 20 > len(buf):
                raise PacError("entry table truncated")
            typ, tidx, gidx, h, flags, nlen, _res = struct.unpack_from("<4sHHIHHI", buf, pos)
            raw_name = bytes(buf[pos + 20:pos + 20 + max(nlen - 1, 0)])
            name = raw_name.split(b"\0", 1)[0].decode("latin-1")
            if gidx >= nblocks:
                raise PacError("entry %r names data block %d of %d" % (name, gidx, nblocks))
            off = self.block_offsets[gidx]
            if off + 8 > len(buf):
                raise PacError("entry %d points past the end of the archive" % i)
            size, hs = struct.unpack_from("<II", buf, off)
            align = (hs & 0xFFFF) or BLOCK_ALIGN
            entry = Entry(index=i, type=typ.rstrip(b"\0").decode("latin-1"), type_index=tidx,
                          global_index=gidx, name_hash=h, flags=flags, name=name, key=name,
                          offset=off, header_size=_align(8, align), compression=hs >> 16,
                          size=size, record_offset=pos, align=align)
            if entry.data_offset + size > len(buf):
                raise PacError("entry %r is truncated" % name)
            self.entries.append(entry)
            pos += _align(20 + nlen, 0x20)
        self.table_end = pos
        self._assign_keys()
        self._by_key = {e.key: e for e in self.entries}

    # -- construction helpers ------------------------------------------------
    @classmethod
    def from_bytes(cls, data: Buffer, name: str = "") -> "Archive":
        return cls(data, name)

    def _assign_keys(self) -> None:
        names = Counter(e.name for e in self.entries)
        typed = Counter((e.name, e.type) for e in self.entries)
        for e in self.entries:
            if not e.name:
                e.key = "#%d" % e.index
            elif names[e.name] == 1:
                e.key = e.name
            elif typed[(e.name, e.type)] == 1:
                e.key = "%s@%s" % (e.name, e.type)
            else:
                e.key = "%s#%d" % (e.name, e.index)

    # -- access ----------------------------------------------------------------
    def __len__(self) -> int:
        return len(self.entries)

    def __iter__(self):
        return iter(self.entries)

    def get(self, key: str) -> Optional[Entry]:
        entry = self._by_key.get(key)
        if entry is None:  # tolerate a plain name when it is ambiguous
            for e in self.entries:
                if e.name == key:
                    return e
        return entry

    def stored(self, entry: Entry) -> memoryview:
        """The bytes exactly as stored (possibly cmp-compressed)."""
        return memoryview(self.buf)[entry.data_offset:entry.data_offset + entry.size]

    def content(self, entry: Entry) -> bytes:
        """The entry's decompressed content."""
        return decompress(self.stored(entry))

    def content_magic(self, entry: Entry, count: int = 4) -> bytes:
        return peek(self.stored(entry), count)

    def is_archive(self, entry: Entry) -> bool:
        return self.content_magic(entry) == ARC_MAGIC

    def child(self, entry: Entry) -> "Archive":
        return Archive(self.content(entry), entry.key)

    # -- writing ---------------------------------------------------------------
    def write(self, out: BinaryIO, replacements: Optional[Dict[int, bytes]] = None,
              additions: Optional[List[NewEntry]] = None) -> int:
        """Write the archive to *out*, substituting stored data by entry index.

        Replacement bytes are written exactly as given; compressed data must
        already carry its cmp header (see :func:`compress`). *additions* are
        appended as new entries, each in a data block of its own.
        """
        replacements = replacements or {}
        if additions:
            return self._write_with_additions(out, replacements, additions)
        if not self.entries:
            out.write(bytes(self.buf))
            return len(self.buf)
        # The data of each block: the original, or the replacement given for an
        # entry that uses it.
        firsts: Dict[int, Entry] = {}
        new_data: Dict[int, bytes] = {}
        for e in self.entries:
            firsts.setdefault(e.global_index, e)
            if e.index in replacements:
                prev = new_data.get(e.global_index)
                if prev is not None and prev != replacements[e.index]:
                    raise PacError("entries sharing the data of %r were given different contents" % e.key)
                new_data[e.global_index] = replacements[e.index]
        first = min(self.block_offsets)
        header = bytearray(self.buf[:first])
        pos = first
        blocks: List[Tuple[Entry, Buffer, bool]] = []
        for b in range(len(self.block_offsets)):
            e = firsts.get(b)
            if e is None:
                raise PacError("data block %d is not used by any entry" % b)
            data = new_data.get(b)
            replaced = data is not None
            if data is None:
                data = self.stored(e)
            struct.pack_into("<I", header, 0x30 + 4 * b, pos)
            blocks.append((e, data, replaced))
            pos = _align(pos + e.header_size + len(data), e.align)
        out.write(header)
        written = len(header)
        for e, data, replaced in blocks:
            hdr = bytearray(self.buf[e.offset:e.offset + e.header_size])
            if replaced:
                algo = cmp_algorithm(data)
                comp = COMP_ZLIB if algo == "zlib" else COMP_LZMA if algo == "lzma" else COMP_NONE
            else:
                comp = e.compression
            struct.pack_into("<II", hdr, 0, len(data), (comp << 16) | e.align)
            out.write(hdr)
            out.write(data)
            written += len(hdr) + len(data)
            pad = _align(written, e.align) - written
            if pad:
                out.write(b"\0" * pad)
                written += pad
        return written

    def _write_with_additions(self, out: BinaryIO, replacements: Dict[int, bytes],
                              additions: List[NewEntry]) -> int:
        names = {e.name for e in self.entries}
        for a in additions:
            if a.name in names:
                raise PacError("%s already has an entry named %r" % (self.name or self.label, a.name))
            names.add(a.name)
        nblocks = len(self.block_offsets) + len(additions)
        count = len(self.entries) + len(additions)
        if nblocks > 0xFFFF:
            raise PacError("too many entries")
        # Entry table: the original records, then the new ones.
        table = bytearray()
        for e in self.entries:
            start = e.record_offset
            nlen = struct.unpack_from("<H", self.buf, start + 14)[0]
            table += bytes(self.buf[start:start + _align(20 + nlen, 0x20)])
        next_index: Dict[str, int] = {}
        for e in self.entries:
            next_index[e.type] = max(next_index.get(e.type, 0), e.type_index + 1)
        numbered = _numbered_types(self.entries)
        used = {(e.type, e.type_index) for e in self.entries}
        new_blocks = []
        for k, a in enumerate(additions):
            raw = a.name.encode("latin-1") + b"\0"
            # Archives whose entries are numbered after their names (song covers:
            # cd_cover_0240 has index 240, which is how the game finds it) number
            # new entries the same way.
            m = _TRAILING_NUMBER.search(a.name)
            if a.type in numbered and m and int(m.group(1)) <= 0xFFFF \
                    and (a.type, int(m.group(1))) not in used:
                tidx = int(m.group(1))
            else:
                tidx = next_index.get(a.type, 0)
                next_index[a.type] = tidx + 1
            used.add((a.type, tidx))
            next_index[a.type] = max(next_index.get(a.type, 0), tidx + 1)
            gidx = len(self.block_offsets) + k
            rec = struct.pack("<4sHHIHHI", a.type.encode("latin-1"), tidx, gidx, name_hash(a.name),
                              a.like.flags, len(raw), 0) + raw
            table += rec + b"\0" * (_align(len(rec), 0x20) - len(rec))
            new_blocks.append((a.like, a.data))
        header = bytearray(self.buf[:0x30])
        struct.pack_into("<HH", header, 6, count, nblocks)
        table_start = _align(0x30 + 4 * nblocks, 0x20)
        first = _align(table_start + len(table), BLOCK_ALIGN)
        # Data blocks: originals (or replacements), then the new ones.
        blocks: List[Tuple[Entry, Buffer, bool]] = []
        firsts: Dict[int, Entry] = {}
        new_data: Dict[int, bytes] = {}
        for e in self.entries:
            firsts.setdefault(e.global_index, e)
            if e.index in replacements:
                new_data[e.global_index] = replacements[e.index]
        for b in range(len(self.block_offsets)):
            e = firsts.get(b)
            if e is None:
                raise PacError("data block %d is not used by any entry" % b)
            data = new_data.get(b)
            blocks.append((e, data if data is not None else self.stored(e), data is not None))
        for like, data in new_blocks:
            blocks.append((like, data, True))
        offsets = []
        pos = first
        for e, data, _r in blocks:
            pos = _align(pos, e.align)
            offsets.append(pos)
            pos += e.header_size + len(data)
        head = header + struct.pack("<%dI" % nblocks, *offsets)
        head += b"\0" * (table_start - len(head)) + table
        head += b"\0" * (first - len(head))
        out.write(head)
        written = len(head)
        for (e, data, replaced), off in zip(blocks, offsets):
            if off > written:
                out.write(b"\0" * (off - written))
                written = off
            hdr = bytearray(self.buf[e.offset:e.offset + e.header_size])
            if replaced:
                algo = cmp_algorithm(data)
                comp = COMP_ZLIB if algo == "zlib" else COMP_LZMA if algo == "lzma" else COMP_NONE
            else:
                comp = e.compression
            struct.pack_into("<II", hdr, 0, len(data), (comp << 16) | e.align)
            out.write(hdr)
            out.write(data)
            written += len(hdr) + len(data)
        pad = _align(written, BLOCK_ALIGN) - written
        if pad:
            out.write(b"\0" * pad)
            written += pad
        return written

    def to_bytes(self, replacements: Optional[Dict[int, bytes]] = None,
                 additions: Optional[List[NewEntry]] = None) -> bytes:
        bio = io.BytesIO()
        self.write(bio, replacements, additions)
        return bio.getvalue()


class PacFile:
    """Open a ``.pac`` file from disk (memory-mapped, decompressed if needed)."""

    def __init__(self, path: str):
        self.path = path
        self._fh = open(path, "rb")
        size = os.fstat(self._fh.fileno()).st_size
        if size == 0:
            raise PacError("empty file")
        self._map = mmap.mmap(self._fh.fileno(), 0, access=mmap.ACCESS_READ)
        self.compression = cmp_algorithm(self._map)
        if self.compression:
            data: Buffer = decompress(self._map)
        else:
            data = self._map
        self.archive = Archive(data, os.path.basename(path))

    def close(self) -> None:
        self.archive = None  # type: ignore[assignment]
        try:
            self._map.close()
        except BufferError:
            pass  # a memoryview is still alive; the GC will release it
        self._fh.close()

    def __enter__(self) -> "PacFile":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def is_pac_file(path: str) -> bool:
    try:
        with open(path, "rb") as fh:
            head = fh.read(16)
    except OSError:
        return False
    if head[:4] == ARC_MAGIC:
        return True
    if head[:4] == CMP_MAGIC:
        with open(path, "rb") as fh:
            return peek(fh.read(1 << 16), 4) == ARC_MAGIC
    return False


# --------------------------------------------------------------------------
# Patching (used by the mod builder)
# --------------------------------------------------------------------------

# A content source returns the *decompressed* content for an entry. It receives
# the original content (or None) so converters (e.g. DDS/PNG -> btx) can reuse
# the original header.
ContentSource = Callable[[Optional[bytes]], bytes]


class PatchNode:
    """Tree of pending changes inside an archive.

    ``replace`` swaps the whole node's content; ``transforms`` then edit it in
    order (each takes and returns decompressed content); ``children`` patch
    entries inside it (applied last).
    """

    __slots__ = ("replace", "transforms", "children", "origin")

    def __init__(self) -> None:
        self.replace: Optional[ContentSource] = None
        self.transforms: List[Callable[[bytes], bytes]] = []
        self.children: Dict[str, "PatchNode"] = {}
        self.origin: str = ""

    def _node(self, path: Sequence[str]) -> "PatchNode":
        node = self
        for part in path:
            node = node.children.setdefault(part, PatchNode())
        return node

    def add(self, path: Sequence[str], source: ContentSource, origin: str = "") -> None:
        node = self._node(path)
        # A later whole replacement overrides earlier edits.
        node.replace = source
        node.transforms = []
        node.children = {}
        node.origin = origin

    def add_transform(self, path: Sequence[str], fn: Callable[[bytes], bytes], origin: str = "") -> None:
        node = self._node(path)
        node.transforms.append(fn)
        node.origin = node.origin or origin

    def is_empty(self) -> bool:
        return self.replace is None and not self.transforms and not self.children


def _run_transforms(content: bytes, node: PatchNode) -> bytes:
    for fn in node.transforms:
        content = fn(content)
    return content


def apply_patches(content: bytes, node: PatchNode, where: str = "") -> bytes:
    """Return *content* (an ARC archive) with *node*'s children applied."""
    if not node.children:
        return content
    arc = Archive(content, where)
    replacements: Dict[int, bytes] = {}
    additions: List[NewEntry] = []
    for key in sorted(node.children):
        child = node.children[key]
        entry = arc.get(key)
        if entry is None:
            stem, ext = os.path.splitext(key)
            if ext.lower() in (".png", ".dds"):  # "<texture>.png" replaces "<texture>"
                entry = arc.get(stem)
                if entry is None and child.replace is not None and not child.children:
                    additions.append(_new_texture(arc, stem, child, where))
                    continue
        if entry is None:
            raise PacError("%s: no entry named %r (only new .png/.dds textures can be added)"
                           % (where or arc.name, key))
        stored = arc.stored(entry)
        algo = cmp_algorithm(stored)
        original: Optional[bytes] = None
        if child.replace is not None:
            needs_original = getattr(child.replace, "needs_original", False)
            if needs_original or child.children or child.transforms:
                original = decompress(stored)
            new_content = child.replace(original)
            if new_content[:4] == CMP_MAGIC:  # already compressed by the modder
                if child.children or child.transforms:
                    new_content = decompress(new_content)
                else:
                    replacements[entry.index] = new_content
                    continue
        else:
            new_content = decompress(stored)
        new_content = _run_transforms(new_content, child)
        if child.children:
            new_content = apply_patches(new_content, child, (where + "/" + key).lstrip("/"))
        replacements[entry.index] = compress(new_content, algo, template=stored) if algo else new_content
    return arc.to_bytes(replacements, additions)


def _new_texture(arc: Archive, name: str, child: PatchNode, where: str) -> NewEntry:
    """A new texture entry made from a PNG/DDS, modelled on the archive's textures."""
    from . import texture  # local import: texture doesn't depend on pac
    best = None
    for e in arc.entries:
        if e.type != "tex":
            continue
        data = arc.content(e)        # (compressed textures are fine models: new entries are stored plain)
        if not texture.is_btx(data):
            continue
        info = texture.BtxInfo(data)
        if info.cube or not info.known:
            continue
        # Prefer a format with full alpha (BC7, then BC3, then 32-bit).
        rank = {0x0D: 0, 0x09: 1, 0x00: 2}.get(info.format, 9)
        if best is None or rank < best[0]:
            best = (rank, e, data)
    if best is None:
        raise PacError("%s: %r can't be added: the archive has no textures to model it on"
                       % (where or arc.name, name))
    _rank, like, template = best
    if len(name.encode("latin-1")) >= texture.BtxInfo(template).data_offset - 0x30:
        raise PacError("%s: texture name %r is too long" % (where or arc.name, name))
    data = child.replace(template)
    data = _run_transforms(data, child)
    if not texture.is_btx(data):
        raise PacError("%s: %r is not a texture" % (where or arc.name, name))
    data = texture.rename_btx(data, name)
    return NewEntry(name, "tex", data, like)


def patch_file(src_path: str, node: PatchNode, dst_path: str,
               base_source: Optional[ContentSource] = None) -> None:
    """Write *src_path* (or *base_source*'s data) with *node* applied to *dst_path*."""
    if base_source is not None:
        raw = base_source(None)
    else:
        with open(src_path, "rb") as fh:
            raw = fh.read()
    algo = cmp_algorithm(raw)
    content = decompress(raw) if algo else raw
    content = _run_transforms(content, node)
    patched = apply_patches(content, node, os.path.basename(src_path))
    out = compress(patched, algo, template=raw) if algo else patched
    tmp = dst_path + ".tmp"
    os.makedirs(os.path.dirname(dst_path) or ".", exist_ok=True)
    with open(tmp, "wb") as fh:
        fh.write(out)
    os.replace(tmp, dst_path)


# --------------------------------------------------------------------------
# Extraction
# --------------------------------------------------------------------------

def extract(archive: Archive, dest: str, *, recursive: bool = True,
            convert: Optional[Callable[[str, bytes], Iterable[Tuple[str, bytes]]]] = None,
            progress: Optional[Callable[[str], None]] = None,
            entries: Optional[Iterable[Entry]] = None) -> int:
    """Extract entries to *dest* (a folder). Nested archives become folders
    when *recursive* is set, so the output can be dropped straight into a mod.
    Returns the number of files written."""
    count = 0
    os.makedirs(dest, exist_ok=True)
    for entry in (entries if entries is not None else archive.entries):
        target = os.path.join(dest, key_to_filename(entry.key))
        data = archive.content(entry)
        if recursive and data[:4] == ARC_MAGIC:
            count += extract(Archive(data, entry.key), target, recursive=True,
                             convert=convert, progress=progress)
            continue
        if progress:
            progress(target)
        outputs = list(convert(target, data)) if convert else [(target, data)]
        for path, blob in outputs:
            with open(path, "wb") as fh:
                fh.write(blob)
            count += 1
    return count
