"""Edits described by ``*.patch.json`` files in mods.

A mod file named ``<target>.patch.json`` edits the game's ``<target>`` instead
of replacing it, so several mods can change the same file. ``<target>`` may be
a file in the game folder (``ll3.exe.patch.json``) or an entry inside an
archive (``common/common.pac/message.pac/#0.patch.json``). Edits of different
mods are applied in mod order.

What the JSON contains depends on what it edits:

Message archives (``message.pac/#0``, ``#1``)::

    {"messages": {"2": "Your new text", ...}}

    Keys are message numbers (as listed by the launcher's message export).

Data tables (BLBN ``*_datas.bin``)::

    {"strings": {"s_music_title_0": "Your new title"},
     "records": [{"symbol": "s_music_datas", "stride": 200,
                  "where": {"3": 9999}, "set": {"3": 2000}}]}

    ``records`` changes 32-bit words (numbered from 0) of fixed-size records;
    ``where`` (optional) selects records by word values, ``index`` (optional)
    picks one record. Values may be ints or floats (``{"f": 1.5}``).

Iggy UI files (``ui/*.pac/swf.pac/*.iggy``)::

    {"texts": {"サンプルのもじれつを\n表示していません": "This sample\nis not visible"}}

    Keys are a text field's plain text (lines separated by ``\n``). The new
    text keeps the field's font, size and colour; it must fit in the space of
    the original markup (the launcher reports how much too long it is).
    A value starting with ``<`` is used as raw HTML.

Executables (``ll3.exe``)::

    {"pe_timestamp": "0x5F9B8F31",
     "patches": [{"va": "0x14016e8a2", "original": "74 05", "patched": "eb 05"}]}

    Bytes are checked against ``original`` first; a different game build is
    refused rather than corrupted.

    ``sections`` adds new sections to the end of the executable, for code
    that does not fit in the game's own spare space::

        "sections": [{"name": ".kblabel", "va": "0x140c3a000", "size": "0x1000",
                      "characteristics": "0xe0000020", "data": "53 48 ...",
                      "patches": [...]}]

    ``data`` is the start of the section (the rest is zero); ``patches`` are
    edits that need the section (such as jumps into it) and are applied with
    it. A section that is already there with the same data is left alone.
"""

from __future__ import annotations

import html
import json
import os
import re
import struct
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import blbn, pac

SUFFIX = ".patch.json"


class PatchError(Exception):
    pass


# Problems that skip one change but not the whole file (drained by the builder).
WARNINGS: List[str] = []


def take_warnings() -> List[str]:
    out = WARNINGS[:]
    del WARNINGS[:]
    return out


# --------------------------------------------------------------------------
# Message archives
# --------------------------------------------------------------------------

MSG_HEADER = struct.Struct("<IIHHI")


def decode_message(data: bytes) -> str:
    if len(data) < 16:
        raise PatchError("message too short")
    _z, kind, chars, nbytes, _z2 = MSG_HEADER.unpack_from(data)
    return data[16:16 + nbytes].decode("utf-8")


def encode_message(text: str, template: bytes) -> bytes:
    raw = text.encode("utf-8")
    z, kind, _c, _b, z2 = MSG_HEADER.unpack_from(template)
    if len(raw) > 0xFFFF:
        raise PatchError("message longer than 65535 bytes")
    return MSG_HEADER.pack(z, kind, len(text), len(raw), z2) + raw + b"\0"


def is_message_archive(content: bytes) -> bool:
    if content[:4] != pac.ARC_MAGIC:
        return False
    try:
        arc = pac.Archive(content)
    except pac.PacError:
        return False
    if not arc.entries:
        return False
    for e in arc.entries[:4]:
        d = arc.content(e)
        if len(d) < 16 or MSG_HEADER.unpack_from(d)[1] != 0x10:
            return False
    return True


def read_messages(content: bytes) -> List[str]:
    arc = pac.Archive(content)
    return [decode_message(arc.content(e)) for e in arc.entries]


def patch_messages(content: bytes, spec: Dict[str, Any], where: str) -> bytes:
    msgs = spec.get("messages")
    if not isinstance(msgs, dict):
        raise PatchError("%s: expected {\"messages\": {number: text}}" % where)
    arc = pac.Archive(content)
    repl: Dict[int, bytes] = {}
    for key, text in msgs.items():
        try:
            idx = int(str(key).lstrip("#"))
        except ValueError:
            raise PatchError("%s: %r is not a message number" % (where, key))
        if not 0 <= idx < len(arc.entries):
            raise PatchError("%s: message %d does not exist (0-%d)" % (where, idx, len(arc.entries) - 1))
        if not isinstance(text, str):
            raise PatchError("%s: message %s must be text" % (where, key))
        entry = arc.entries[idx]
        repl[idx] = encode_message(text, arc.content(entry))
    return arc.to_bytes(repl) if repl else content


# --------------------------------------------------------------------------
# BLBN tables
# --------------------------------------------------------------------------

def _value(v: Any) -> Tuple[Any, str]:
    if isinstance(v, bool):
        return int(v), "i"
    if isinstance(v, int):
        return v, ("I" if v > 0x7FFFFFFF else "i")
    if isinstance(v, float):
        return v, "f"
    if isinstance(v, dict) and len(v) == 1:
        (k, x), = v.items()
        if k in ("i", "I", "f", "h", "H", "b", "B") and isinstance(x, (int, float)):
            return x, k
    raise PatchError("unsupported value %r" % (v,))


def patch_blbn(content: bytes, spec: Dict[str, Any], where: str) -> bytes:
    try:
        table = blbn.load(content)
        for name, text in (spec.get("strings") or {}).items():
            if not isinstance(text, str):
                raise PatchError("%s: string %s must be text" % (where, name))
            table.set_string(name, text)
        for rule in spec.get("records") or []:
            sym = rule.get("symbol")
            stride = int(rule.get("stride", 0))
            if not sym or stride <= 0:
                raise PatchError("%s: each record rule needs \"symbol\" and \"stride\"" % where)
            _c, _r, count = table.records(sym, stride)
            if "index" in rule:
                indices = [int(rule["index"])]
            else:
                indices = list(range(count))
            cond = {int(k): v for k, v in (rule.get("where") or {}).items()}
            changes = {int(k): _value(v) for k, v in (rule.get("set") or {}).items()}
            hit = 0
            for i in indices:
                if any(table.get_field(sym, stride, i, w, _value(v)[1]) != _value(v)[0]
                       for w, v in cond.items()):
                    continue
                for w, (val, kind) in changes.items():
                    table.set_field(sym, stride, i, w, val, kind)
                hit += 1
            if not hit and rule.get("required", False):
                raise PatchError("%s: no %s record matched %r" % (where, sym, rule.get("where")))
        return table.to_bytes()
    except blbn.BlbnError as exc:
        raise PatchError("%s: %s" % (where, exc))


# --------------------------------------------------------------------------
# Executables
# --------------------------------------------------------------------------

def pe_timestamp(data: bytes) -> int:
    if data[:2] != b"MZ":
        raise PatchError("not a Windows executable")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        raise PatchError("not a Windows executable")
    return struct.unpack_from("<I", data, pe + 8)[0]


def size_of_image(data: bytes) -> int:
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        raise PatchError("not a Windows executable")
    return struct.unpack_from("<I", data, pe + 24 + 56)[0]


def pe_sections(data: bytes) -> Tuple[int, List[Tuple[int, int, int, int]]]:
    """(image base, [(rva, virtual size, raw offset, raw size)])."""
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    nsec = struct.unpack_from("<H", data, pe + 6)[0]
    opt_size = struct.unpack_from("<H", data, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    base = struct.unpack_from("<Q", data, opt + 24)[0] if magic == 0x20B else \
        struct.unpack_from("<I", data, opt + 28)[0]
    secs = []
    sec = opt + opt_size
    for i in range(nsec):
        vsize, rva, rsize, roff = struct.unpack_from("<IIII", data, sec + 40 * i + 8)
        secs.append((rva, vsize, roff, rsize))
    return base, secs


def va_to_offset(data: bytes, va: int) -> int:
    base, secs = pe_sections(data)
    rva = va - base
    for s_rva, vsize, roff, rsize in secs:
        if s_rva <= rva < s_rva + min(vsize, rsize):
            return roff + rva - s_rva
    raise PatchError("address 0x%x is not in the file" % va)


def _hex(s: Any) -> bytes:
    if not isinstance(s, str):
        raise PatchError("expected a hex string, got %r" % (s,))
    try:
        return bytes.fromhex(s.replace(" ", ""))
    except ValueError:
        raise PatchError("bad hex string %r" % s)


def _int(s: Any) -> int:
    return int(s, 0) if isinstance(s, str) else int(s)


def patch_exe(content: bytes, spec: Dict[str, Any], where: str) -> bytes:
    want = spec.get("pe_timestamp")
    if want is not None:
        have = pe_timestamp(content)
        allowed = want if isinstance(want, list) else [want]
        if have not in [_int(w) for w in allowed]:
            raise PatchError("%s: made for a different game build (this ll3.exe is 0x%08X)"
                             % (where, have))
    data = bytearray(content)
    patches = list(spec.get("patches") or [])
    for sec in spec.get("sections") or []:
        add_section(data, sec, where)
        patches += list(sec.get("patches") or [])
    for p in patches:
        if "va" in p:
            off = va_to_offset(bytes(data), _int(p["va"]))
        else:
            off = _int(p["offset"])
        orig, new = _hex(p.get("original", "")), _hex(p.get("patched", ""))
        if len(orig) != len(new):
            raise PatchError("%s: original and patched must be the same length" % where)
        cur = bytes(data[off:off + len(orig)])
        if cur == new:
            continue        # already applied (another mod did the same)
        if cur != orig:
            raise PatchError("%s: unexpected bytes at 0x%x (%s); is this the right game build?"
                             % (where, _int(p.get("va", off)), cur.hex()))
        data[off:off + len(new)] = new
    return bytes(data)


def _align(n: int, a: int) -> int:
    return (n + a - 1) // a * a


def _make_header_room(data: bytearray, name: bytes, where: str) -> None:
    """Make room for one more section header if the header area is full.

    The section table sits right after the PE headers, which compilers place
    after the DOS stub and the "Rich" build stamp (neither is used by Windows).
    Moving the PE headers down to just after the DOS header frees that space
    for more section headers without moving any section data, so every file
    offset (including mods' ``offset`` patches) stays valid.
    """
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    nsec = struct.unpack_from("<H", data, pe + 6)[0]
    opt = pe + 24
    opt_size = struct.unpack_from("<H", data, pe + 20)[0]
    size_of_headers = struct.unpack_from("<I", data, opt + 60)[0]
    end = opt + opt_size + 40 * nsec
    if any(data[h:h + 8].rstrip(b"\0") == name for h in range(opt + opt_size, end, 40)):
        return      # already there: nothing is added
    if end + 40 <= size_of_headers and not any(data[end:end + 40]):
        return
    new_pe = 0x40
    if pe <= new_pe or any(data[end:size_of_headers]):
        raise PatchError("%s: no room for another section" % where)
    # Nothing may live in the header area apart from the headers themselves.
    ndirs = min(struct.unpack_from("<I", data, opt + 108)[0], 16)
    for i in range(ndirs):
        rva, size = struct.unpack_from("<II", data, opt + 112 + 8 * i)
        # (entry 4, the certificate table, holds a file offset rather than an address)
        if size and rva < size_of_headers:
            raise PatchError("%s: no room for another section" % where)
    if end - (pe - new_pe) + 40 > size_of_headers:
        raise PatchError("%s: no room for another section" % where)
    headers = bytes(data[pe:end])
    data[new_pe:end] = headers + b"\0" * (end - new_pe - len(headers))
    struct.pack_into("<I", data, 0x3C, new_pe)


def add_section(data: bytearray, sec: Dict[str, Any], where: str) -> None:
    """Append the section described by *sec* to the executable in *data*."""
    name = str(sec.get("name", "")).encode("ascii")
    if not name or len(name) > 8:
        raise PatchError("%s: a section needs a name of 1-8 characters" % where)
    body = _hex(sec.get("data", ""))
    _make_header_room(data, name, where)
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    nsec = struct.unpack_from("<H", data, pe + 6)[0]
    opt = pe + 24
    if struct.unpack_from("<H", data, opt)[0] != 0x20B:
        raise PatchError("%s: sections can only be added to 64-bit executables" % where)
    hdrs = opt + struct.unpack_from("<H", data, pe + 20)[0]
    base = struct.unpack_from("<Q", data, opt + 24)[0]
    sec_align, file_align = struct.unpack_from("<II", data, opt + 32)
    rva = _int(sec["va"]) - base
    vsize = _int(sec.get("size", len(body)))
    if vsize < len(body) or rva % sec_align:
        raise PatchError("%s: bad size or address for section %s" % (where, name.decode()))
    # Section headers stay sorted by address, so mods that add sections can be
    # applied in any order: the new header goes before the first section above it.
    end, slot = 0, nsec
    for i in range(nsec):
        h = hdrs + 40 * i
        s_rva, s_raw_size, s_raw = struct.unpack_from("<I", data, h + 12)[0], \
            *struct.unpack_from("<II", data, h + 16)
        if data[h:h + 8].rstrip(b"\0") == name:
            if s_rva != rva or bytes(data[s_raw:s_raw + len(body)]) != body:
                raise PatchError("%s: the executable already has a different %s section"
                                 % (where, name.decode()))
            return
        if s_raw + s_raw_size > len(data):
            raise PatchError("%s: unexpected executable layout" % where)
        if s_rva > rva:
            if slot == nsec:
                slot = i
                if rva + vsize > s_rva:
                    raise PatchError("%s: section %s would overlap another" % (where, name.decode()))
            continue
        end = max(end, s_rva + struct.unpack_from("<I", data, h + 8)[0])
    if rva < _align(end, sec_align):
        raise PatchError("%s: section %s would overlap the game's own" % (where, name.decode()))
    last = hdrs + 40 * nsec
    if last + 40 > struct.unpack_from("<I", data, opt + 60)[0] or any(data[last:last + 40]):
        raise PatchError("%s: no room for another section" % where)
    h = hdrs + 40 * slot
    data[h + 40:last + 40] = data[h:last]
    raw = _align(len(data), file_align)
    raw_size = _align(max(len(body), 1), file_align)
    data.extend(b"\0" * (raw - len(data)))
    data.extend(body + b"\0" * (raw_size - len(body)))
    struct.pack_into("<8sIIIIIIHHI", data, h, name, vsize, rva, raw_size, raw, 0, 0, 0, 0,
                     _int(sec.get("characteristics", 0x60000020)))
    struct.pack_into("<H", data, pe + 6, nsec + 1)
    struct.pack_into("<I", data, opt + 56, max(struct.unpack_from("<I", data, opt + 56)[0],
                                              _align(rva + vsize, sec_align)))


def write_at_va(content: bytes, va: int, payload: bytes, where: str) -> bytes:
    """*content* with *payload* written at virtual address *va*."""
    off = va_to_offset(content, va)
    if off + len(payload) > len(content):
        raise PatchError("%s: address 0x%x is not in the file" % (where, va))
    return content[:off] + payload + content[off + len(payload):]


# --------------------------------------------------------------------------
# Iggy (Flash UI) text fields
# --------------------------------------------------------------------------

IGGY_MAGIC = b"Ig\n\xed"
_P_START = "<p ".encode("utf-16-le")
_TAG = re.compile(r"<[^>]*>")


def _html_to_plain(markup: str) -> str:
    text = re.sub(r"(?i)<br\s*/?>", "\n", markup)
    text = re.sub(r"(?i)</p>\s*<p[^>]*>", "\n", text)
    text = _TAG.sub("", text)
    return html.unescape(text)


def iggy_texts(content: bytes) -> List[Tuple[int, int, str]]:
    """(byte offset, byte length, html) of every HTML text field in an Iggy file."""
    out = []
    i = content.find(_P_START)
    while i != -1:
        if i % 2:
            i = content.find(_P_START, i + 1)
            continue
        j = i
        while j + 1 < len(content) and content[j:j + 2] != b"\0\0":
            j += 2
        try:
            out.append((i, j - i, content[i:j].decode("utf-16-le")))
        except UnicodeDecodeError:
            pass
        i = content.find(_P_START, j)
    return out


def _attrs(tag: str) -> List[Tuple[str, str]]:
    return re.findall(r'(\w+)="([^"]*)"', tag)


def _fit_html(new: str, original: str, nbytes: int) -> str:
    """Make *new* exactly *nbytes* long in UTF-16 by padding inside its first tag."""
    have = len(new.encode("utf-16-le"))
    if have > nbytes:
        raise ValueError(have - nbytes)
    pad = (nbytes - have) // 2
    k = new.find(" ")
    if k == -1 or not new.startswith("<"):
        raise ValueError(0)
    return new[:k] + " " * pad + new[k:]


def build_iggy_html(text: str, original: str, nbytes: int) -> str:
    """Lay *text* out with the original field's style, as compact as needed to fit."""
    if text.startswith("<"):
        return _fit_html(text, original, nbytes)
    p_tag = re.search(r"<p\b[^>]*>", original)
    f_tag = re.search(r"<font\b[^>]*>", original)
    bold = "<b>" in original.lower()
    p_attrs = [(k, v) for k, v in _attrs(p_tag.group())] if p_tag else []
    f_attrs = _attrs(f_tag.group()) if f_tag else []
    body = "<br>".join(html.escape(line, quote=False) for line in text.split("\n"))
    drop_orders = [(), ("letterSpacing", "kerning"), ("letterSpacing", "kerning", "color"),
                   ("letterSpacing", "kerning", "color", "align")]
    short = 0
    for drop in drop_orders:
        pa = " ".join('%s="%s"' % kv for kv in p_attrs if kv[0] not in drop)
        fa = " ".join('%s="%s"' % kv for kv in f_attrs if kv[0] not in drop)
        out = "<p %s>" % pa if pa else "<p >"
        if fa:
            out += "<font %s>" % fa
        out += ("<b>%s</b>" % body) if bold else body
        out += ("</font>" if fa else "") + "</p>"
        try:
            return _fit_html(out, original, nbytes)
        except ValueError as exc:
            short = exc.args[0]
    raise PatchError("too long by %d characters" % ((short + 1) // 2))


def patch_iggy(content: bytes, spec: Dict[str, Any], where: str) -> bytes:
    texts = spec.get("texts")
    if not isinstance(texts, dict):
        raise PatchError("%s: expected {\"texts\": {original: new}}" % where)
    data = bytearray(content)
    used = set()
    for off, nbytes, markup in iggy_texts(content):
        plain = _html_to_plain(markup)
        new = texts.get(plain)
        if new is None or new == plain:
            continue
        if not isinstance(new, str):
            raise PatchError("%s: the text for %r must be a string" % (where, plain))
        try:
            fitted = build_iggy_html(new, markup, nbytes)
        except PatchError as exc:
            WARNINGS.append("%s: %r was skipped: %s (the space is fixed by the original text)"
                            % (where, new, exc))
            continue
        data[off:off + nbytes] = fitted.encode("utf-16-le")
        used.add(plain)
    return bytes(data)


# --------------------------------------------------------------------------
# Dispatch
# --------------------------------------------------------------------------

def apply_spec(content: bytes, spec: Dict[str, Any], where: str) -> bytes:
    if content[:2] == b"MZ":
        return patch_exe(content, spec, where)
    if blbn.is_blbn(content):
        return patch_blbn(content, spec, where)
    if content[:4] == IGGY_MAGIC:
        return patch_iggy(content, spec, where)
    if "messages" in spec and is_message_archive(content):
        return patch_messages(content, spec, where)
    raise PatchError("%s: don't know how to edit this kind of file" % where)


class JsonTransform:
    """A ``*.patch.json`` file as a :class:`pac.PatchNode` transform."""

    def __init__(self, path: str, mod_name: str, target: str):
        self.path = path
        self.mod_name = mod_name
        self.target = target

    def load(self) -> Dict[str, Any]:
        try:
            with open(self.path, encoding="utf-8") as fh:
                spec = json.load(fh)
        except (OSError, ValueError) as exc:
            raise PatchError("%s (%s): %s" % (os.path.basename(self.path), self.mod_name, exc))
        if not isinstance(spec, dict):
            raise PatchError("%s (%s): expected a JSON object" % (os.path.basename(self.path), self.mod_name))
        return spec

    def __call__(self, content: bytes) -> bytes:
        return apply_spec(content, self.load(), "%s (%s)" % (self.target, self.mod_name))

    def fingerprint(self) -> str:
        st = os.stat(self.path)
        return "T%s|%d|%d" % (self.path, st.st_size, int(st.st_mtime_ns))


# --------------------------------------------------------------------------
# Export (templates for translators)
# --------------------------------------------------------------------------

TEXT_ARCHIVES = ("common/common.pac", "talk", "ui/")
_SKIP_TOP = ("sound", "movie")


def _string_symbols(table: "blbn.Table") -> Dict[str, str]:
    out = {}
    for name, sym in table.symbols.items():
        try:
            text = table.string_at(sym.pos)
        except (blbn.BlbnError, UnicodeDecodeError, ValueError):
            continue
        if len(text.encode("utf-8")) + 1 == sym.size:
            out[name] = text
    return out


def _has_japanese(text: str) -> bool:
    return any("　" <= ch <= "鿿" or "＀" <= ch <= "￯" for ch in text)


def iter_text(game_dir: str, japanese_only: bool = True):
    """Yield (relative entry path, spec) for every message archive and string table."""
    def walk(arc: "pac.Archive", path: str):
        for e in arc.entries:
            magic = arc.content_magic(e)
            if magic == pac.ARC_MAGIC:
                content = arc.content(e)
                if is_message_archive(content):
                    msgs = read_messages(content)
                    keep = {str(i): t for i, t in enumerate(msgs)
                            if t and (not japanese_only or _has_japanese(t))}
                    if keep:
                        yield path + "/" + pac.key_to_filename(e.key), {"messages": keep}
                else:
                    yield from walk(pac.Archive(content), path + "/" + pac.key_to_filename(e.key))
            elif magic == IGGY_MAGIC:
                texts = {}
                for _o, _n, markup in iggy_texts(arc.content(e)):
                    plain = _html_to_plain(markup)
                    if plain and (not japanese_only or _has_japanese(plain)):
                        texts[plain] = plain
                if texts:
                    yield path + "/" + pac.key_to_filename(e.key), {"texts": texts}
            elif magic == blbn.MAGIC:
                try:
                    strings = _string_symbols(blbn.load(arc.content(e)))
                except blbn.BlbnError:
                    continue
                keep = {k: v for k, v in strings.items() if v and (not japanese_only or _has_japanese(v))}
                if keep:
                    yield path + "/" + pac.key_to_filename(e.key), {"strings": keep}

    for root, dirs, files in os.walk(game_dir):
        dirs.sort()
        rel_root = os.path.relpath(root, game_dir).replace(os.sep, "/")
        if rel_root.split("/")[0] in _SKIP_TOP:
            dirs[:] = []
            continue
        for f in sorted(files):
            rel = f if rel_root == "." else rel_root + "/" + f
            if not rel.startswith(TEXT_ARCHIVES):
                continue
            path = os.path.join(root, f)
            if not pac.is_pac_file(path):
                continue
            with pac.PacFile(path) as pf:
                yield from walk(pf.archive, rel)


def export_text(game_dir: str, dest: str, japanese_only: bool = True) -> int:
    """Write ``*.patch.json`` templates (original text) under *dest*. Returns the file count."""
    n = 0
    for rel, spec in iter_text(game_dir, japanese_only):
        out = os.path.join(dest, *rel.split("/")) + SUFFIX
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(spec, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        n += 1
    return n
