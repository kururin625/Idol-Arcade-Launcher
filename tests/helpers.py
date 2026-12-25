"""Builders for synthetic test data (no game files are needed to run the tests)."""
import os
import struct
import zlib


def _align(v, a):
    return (v + a - 1) // a * a


def make_arc(entries, name="test.pac", share=None):
    """entries: list of (type, name, content bytes, compression None|'zlib'|'lzma').

    share: {entry index: earlier entry index} - the entry reuses that entry's data
    block (as effect archives do); its own content is ignored.
    """
    from idolarcade import pac

    share = share or {}
    n = len(entries)
    block_of, own = {}, []
    for i in range(n):
        if i in share:
            block_of[i] = block_of[share[i]]
        else:
            block_of[i] = len(own)
            own.append(entries[i])
    nb = len(own)
    table = bytearray()
    type_counts = {}
    for i, (typ, ename, _data, _c) in enumerate(entries):
        tidx = type_counts.get(typ, 0)
        type_counts[typ] = tidx + 1
        raw = ename.encode() + b"\0"
        rec = struct.pack("<4sHHIHHI", typ.encode().ljust(4, b"\0"), tidx, block_of[i],
                          zlib.crc32(raw) & 0xFFFFFFFF, 0, len(raw), 0) + raw
        table += rec + b"\0" * (_align(len(rec), 0x20) - len(rec))
    table_start = _align(0x30 + 4 * nb, 0x20)
    pos = _align(table_start + len(table), 0x80)
    offsets, blocks = [], bytearray()
    for typ, ename, data, comp in own:
        stored = pac.compress(data, comp) if comp else data
        code = {None: 0, "zlib": 1, "lzma": 2}[comp]
        hdr = struct.pack("<II", len(stored), (code << 16) | 0x80) + b"\0" * 0x78
        offsets.append(pos)
        block = hdr + stored
        block += b"\0" * (_align(len(block), 0x80) - len(block))
        blocks += block
        pos += len(block)
    head = bytearray(b"ARC\0" + struct.pack("<BBHI", 0, 1, n, nb) + b"\0" * 4)
    head += name.encode().ljust(32, b"\0")
    head += struct.pack("<%dI" % nb, *offsets)
    head += b"\0" * (table_start - len(head))
    head += table
    head += b"\0" * (_align(len(head), 0x80) - len(head))
    return bytes(head + blocks)


def make_btx(fmt, w, h, pixels, name="tex", mips=1):
    header = bytearray(0x30)
    header[0:4] = b"btx\0"
    header[4:8] = b"\x01\x01\x00\x00"
    from idolarcade import texture
    struct.pack_into("<HHI", header, 8, w, h, texture.row_pitch(fmt, w))
    header[0x10] = fmt
    header[0x12] = mips - 1
    header[0x13:0x17] = b"\x01\x01\x05\x00"
    raw_name = name.encode() + b"\0"
    data_off = _align(0x30 + len(raw_name), 0x10)
    struct.pack_into("<II", header, 0x18, data_off, 0xFF)
    full = bytes(header) + raw_name + b"\0" * (data_off - 0x30 - len(raw_name)) + pixels
    full = bytearray(full)
    struct.pack_into("<I", full, 0x20, _align(len(full), 0x40))
    return bytes(full)


def write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def snapshot(folder):
    """Map of every file/dir under *folder* to its size (detects deletions)."""
    out = {}
    for root, dirs, files in os.walk(folder):
        for d in dirs:
            out[os.path.relpath(os.path.join(root, d), folder)] = "dir"
        for f in files:
            p = os.path.join(root, f)
            out[os.path.relpath(p, folder)] = os.path.getsize(p)
    return out


def make_blbn(strings, records=None):
    """A BLBN table laid out like the game's.

    strings: {symbol name: text}; records: (symbol name, stride, rows) where a
    row is a list of 32-bit ints, or ("ptr", string symbol) for a 64-bit pointer.
    """
    from idolarcade.blbn import name_hash

    syms = list(strings)
    if records:
        syms = [records[0]] + syms
    # payloads
    rec_payload = bytearray()
    rec_ptrs = []          # (offset in rec payload, string symbol)
    if records:
        _n, stride, rows = records
        for row in rows:
            start = len(rec_payload)
            for item in row:
                if isinstance(item, tuple):
                    rec_ptrs.append((len(rec_payload), item[1]))
                    rec_payload += b"\0" * 8
                else:
                    rec_payload += struct.pack("<i", item)
            rec_payload += b"\0" * (start + stride - len(rec_payload))
    pool = bytearray()
    pool_pos = {}
    for name in strings:
        pool_pos[name] = len(pool)
        pool += strings[name].encode() + b"\0"
        pool += b"\0" * (_align(len(pool), 8) - len(pool))
    chunks = [(b"SYM\0", 4, 24) for _ in syms]
    if records:
        chunks.append((b"DATA", 8, len(rec_payload)))
    chunks.append((b"DATA", 8, len(pool)))
    for name in syms:
        chunks.append((b"DATA", 4, len(name.encode()) + 1))
    nptr = 2 * len(syms) + len(rec_ptrs)
    chunks.append((b"POF0", 4, 4 * (nptr + 1)))
    chunks.append((b"\0\0\0\0", 4, 0))
    starts, heads, pos = [], [], 12
    for tag, al, size in chunks:
        pos = _align(pos, 4)
        heads.append(pos)
        st = _align(pos + 12, al)
        starts.append(st)
        pos = st + size
    out = bytearray(pos)
    out[0:12] = b"BLBN" + struct.pack("<IHH", 0, 0, 4)
    ci = len(syms)
    rec_start = starts[ci] if records else None
    pool_start = starts[ci + (1 if records else 0)]
    name_start = ci + (2 if records else 1)
    slots = []
    for i, name in enumerate(syms):
        if records and i == 0:
            dpos, size = rec_start, len(rec_payload)
        else:
            dpos, size = pool_start + pool_pos[name], len(strings[name].encode()) + 1
        npos = starts[name_start + i]
        struct.pack_into("<QQII", out, starts[i], dpos, npos, name_hash(name.encode()), size)
        slots += [starts[i], starts[i] + 8]
        out[npos:npos + len(name) + 1] = name.encode() + b"\0"
    if records:
        out[rec_start:rec_start + len(rec_payload)] = rec_payload
        for off, sname in rec_ptrs:
            struct.pack_into("<Q", out, rec_start + off, pool_start + pool_pos[sname])
            slots.append(rec_start + off)
    out[pool_start:pool_start + len(pool)] = pool
    pof = starts[-2]
    struct.pack_into("<%dI" % (nptr + 1), out, pof, nptr + 1, *slots)
    for (tag, al, size), h in zip(chunks, heads):
        struct.pack_into("<4sIHH", out, h, tag, size, 0, al)
    return bytes(out)


def make_messages(texts):
    """A message archive (like common/common.pac/message.pac/#0)."""
    entries = []
    for t in texts:
        raw = t.encode()
        msg = struct.pack("<IIHHI", 0, 0x10, len(t), len(raw), 0) + raw + b"\0"
        entries.append(("bin", "", msg, None))
    return make_arc(entries, "common_msg.pac")
