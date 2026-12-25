"""The desktop's own file chooser on Linux, through the XDG desktop portal.

Desktops (KDE, GNOME and others) show their file dialog to any app that asks
the portal (``org.freedesktop.portal.FileChooser``) over the session D-Bus.
Asking needs a D-Bus client, and the launcher's downloads bundle a Python
without one, so this file speaks the small part of the D-Bus wire protocol it
needs: connect, authenticate, call a method and wait for a signal.

:func:`open_file` and :func:`save_file` block until the user closes the
dialog. They return the chosen paths (an empty list when cancelled) or raise
:class:`PortalError` when there is no portal to ask, so the caller can fall
back to another dialog.
"""

from __future__ import annotations

import os
import socket
import struct
import uuid
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import unquote, urlparse

PORTAL = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
CHOOSER = "org.freedesktop.portal.FileChooser"

Filters = Sequence[Tuple[str, Sequence[str]]]    # [(name, ["*.zip", ...]), ...]


class PortalError(Exception):
    """No portal file chooser could be used (no session bus, no portal, an error reply)."""


# ---- D-Bus wire format (little endian) -------------------------------------------------
_ALIGN = {"y": 1, "b": 4, "n": 2, "q": 2, "i": 4, "u": 4, "x": 8, "t": 8, "d": 8,
          "s": 4, "o": 4, "g": 1, "a": 4, "(": 8, "{": 8, "v": 1, "h": 4}
_FIXED = {"y": "B", "b": "I", "n": "h", "q": "H", "i": "i", "u": "I", "x": "q", "t": "Q", "d": "d", "h": "I"}


def _split(sig: str) -> List[str]:
    """Split a signature into its complete types."""
    out, i = [], 0
    while i < len(sig):
        j = _end(sig, i)
        out.append(sig[i:j])
        i = j
    return out


def _end(sig: str, i: int) -> int:
    c = sig[i]
    if c == "a":
        return _end(sig, i + 1)
    if c in "({":
        close = ")" if c == "(" else "}"
        depth, j = 0, i
        while True:
            if sig[j] in "({":
                depth += 1
            elif sig[j] in ")}":
                depth -= 1
                if depth == 0 and sig[j] == close:
                    return j + 1
            j += 1
    return i + 1


class _Writer:
    def __init__(self) -> None:
        self.buf = bytearray()

    def pad(self, n: int) -> None:
        self.buf += b"\0" * (-len(self.buf) % n)

    def write(self, sig: str, value: Any) -> None:
        c = sig[0]
        self.pad(_ALIGN[c])
        if c in _FIXED:
            self.buf += struct.pack("<" + _FIXED[c], int(value) if c != "d" else float(value))
        elif c in "so":
            data = value.encode()
            self.buf += struct.pack("<I", len(data)) + data + b"\0"
        elif c == "g":
            data = value.encode()
            self.buf += struct.pack("<B", len(data)) + data + b"\0"
        elif c == "v":
            inner, val = value                      # (signature, value)
            self.write("g", inner)
            self.write(inner, val)
        elif c == "a":
            elem = sig[1:]
            at = len(self.buf)
            self.buf += b"\0\0\0\0"
            self.pad(_ALIGN[elem[0]])
            start = len(self.buf)
            items = value.items() if elem[0] == "{" else value
            for item in items:
                self.write(elem, item)
            struct.pack_into("<I", self.buf, at, len(self.buf) - start)
        elif c in "({":
            for part, val in zip(_split(sig[1:-1]), value):
                self.write(part, val)
        else:
            raise ValueError("can't write D-Bus type %r" % sig)


class _Reader:
    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.data, self.pos = data, pos

    def pad(self, n: int) -> None:
        self.pos += -self.pos % n

    def read(self, sig: str) -> Any:
        c = sig[0]
        self.pad(_ALIGN[c])
        if c in _FIXED:
            fmt = "<" + _FIXED[c]
            (v,) = struct.unpack_from(fmt, self.data, self.pos)
            self.pos += struct.calcsize(fmt)
            return bool(v) if c == "b" else v
        if c in "so":
            (n,) = struct.unpack_from("<I", self.data, self.pos)
            v = self.data[self.pos + 4:self.pos + 4 + n].decode("utf-8", "replace")
            self.pos += 5 + n
            return v
        if c == "g":
            n = self.data[self.pos]
            v = self.data[self.pos + 1:self.pos + 1 + n].decode()
            self.pos += 2 + n
            return v
        if c == "v":
            return self.read(self.read("g"))
        if c == "a":
            (n,) = struct.unpack_from("<I", self.data, self.pos)
            self.pos += 4
            elem = sig[1:]
            self.pad(_ALIGN[elem[0]])
            end = self.pos + n
            if elem == "y":
                v = self.data[self.pos:end]
                self.pos = end
                return bytes(v)
            items = []
            while self.pos < end:
                items.append(self.read(elem))
            return dict(items) if elem[0] == "{" else items
        if c in "({":
            return tuple(self.read(part) for part in _split(sig[1:-1]))
        raise ValueError("can't read D-Bus type %r" % sig)


class _Bus:
    """One connection to the session bus."""

    def __init__(self, timeout: Optional[float] = 5.0) -> None:
        addr = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
        if not addr:
            run = os.environ.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())
            addr = "unix:path=%s/bus" % run
        self.sock = None
        for one in addr.split(";"):
            if not one.startswith("unix:"):
                continue
            opts = dict(kv.split("=", 1) for kv in one[5:].split(",") if "=" in kv)
            target = (opts.get("path") and unquote(opts["path"])) or \
                     (opts.get("abstract") and "\0" + unquote(opts["abstract"]))
            if not target:
                continue
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(timeout)
            try:
                s.connect(target)
            except OSError:
                s.close()
                continue
            self.sock = s
            break
        if self.sock is None:
            raise PortalError("no D-Bus session bus")
        self.serial = 0
        self.inbox = b""
        self._auth()
        self.name = self.call("org.freedesktop.DBus", "/org/freedesktop/DBus",
                              "org.freedesktop.DBus", "Hello")[0]

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    def _line(self) -> bytes:
        while b"\r\n" not in self.inbox:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise PortalError("D-Bus connection closed")
            self.inbox += chunk
        line, self.inbox = self.inbox.split(b"\r\n", 1)
        return line

    def _auth(self) -> None:
        uid = str(os.getuid()).encode().hex()
        self.sock.sendall(b"\0AUTH EXTERNAL " + uid.encode() + b"\r\n")
        if not self._line().startswith(b"OK"):
            raise PortalError("D-Bus authentication failed")
        self.sock.sendall(b"BEGIN\r\n")

    def send(self, kind: int, fields: Dict[int, Tuple[str, Any]], sig: str = "", body: Sequence[Any] = ()) -> int:
        self.serial += 1
        b = _Writer()
        for part, val in zip(_split(sig), body):
            b.write(part, val)
        if sig:
            fields = dict(fields)
            fields[8] = ("g", sig)
        h = _Writer()
        h.buf += struct.pack("<cBBBII", b"l", kind, 0, 1, len(b.buf), self.serial)
        h.write("a(yv)", sorted(fields.items()))
        h.pad(8)
        self.sock.sendall(bytes(h.buf) + bytes(b.buf))
        return self.serial

    def receive(self) -> Tuple[int, Dict[int, Any], Any]:
        """Next message: (type, header fields, body tuple)."""
        while True:
            if len(self.inbox) >= 16:
                body_len, _serial, fields_len = struct.unpack_from("<III", self.inbox, 4)
                total = 16 + fields_len + (-(16 + fields_len) % 8) + body_len
                if len(self.inbox) >= total:
                    msg, self.inbox = self.inbox[:total], self.inbox[total:]
                    break
            chunk = self.sock.recv(65536)
            if not chunk:
                raise PortalError("D-Bus connection closed")
            self.inbox += chunk
        r = _Reader(msg, 12)
        fields = dict(r.read("a(yv)"))
        r.pad(8)
        sig = fields.get(8, "")
        body = tuple(r.read(part) for part in _split(sig)) if sig else ()
        return msg[1], fields, body

    def call(self, dest: str, path: str, iface: str, member: str, sig: str = "", body: Sequence[Any] = ()) -> Any:
        serial = self.send(1, {1: ("o", path), 2: ("s", iface), 3: ("s", member), 6: ("s", dest)}, sig, body)
        while True:
            kind, fields, out = self.receive()
            if fields.get(5) != serial:
                continue
            if kind == 3:
                raise PortalError("%s: %s" % (fields.get(4), out[0] if out else ""))
            return out


# ---- the file chooser -------------------------------------------------------------------
def _uris_to_paths(uris: Sequence[str]) -> List[str]:
    out = []
    for u in uris:
        p = urlparse(u)
        if p.scheme == "file":
            out.append(unquote(p.path))
    return out


def _filters(filters: Optional[Filters]) -> List[Tuple[str, List[Tuple[int, str]]]]:
    out = []
    for name, patterns in filters or ():
        globs = [("*" if g in ("*.*", "*") else g) for g in patterns]
        out.append((name, [(0, g) for g in globs]))
    return out


def _choose(method: str, parent_window: str, title: str, options: Dict[str, Tuple[str, Any]]) -> List[str]:
    bus = _Bus()
    try:
        token = "sifac_" + uuid.uuid4().hex
        handle = "%s/request/%s/%s" % (PORTAL_PATH, bus.name.lstrip(":").replace(".", "_"), token)
        bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", "s",
                 ["type='signal',interface='org.freedesktop.portal.Request',member='Response',path='%s'" % handle])
        options = dict(options, handle_token=("s", token))
        (handle_out,) = bus.call(PORTAL, PORTAL_PATH, CHOOSER, method, "ssa{sv}", [parent_window, title, options])
        bus.sock.settimeout(None)                    # the user takes as long as they like
        while True:
            kind, fields, body = bus.receive()
            if kind == 4 and fields.get(3) == "Response" and fields.get(1) in (handle, handle_out):
                response, results = body
                if response != 0:                    # 1 cancelled, 2 other end
                    return []
                return _uris_to_paths(results.get("uris", []))
    except (OSError, ValueError, struct.error) as e:
        raise PortalError(str(e)) from e
    finally:
        bus.close()


def available() -> bool:
    """True when the session bus has a portal with a file chooser."""
    try:
        bus = _Bus(timeout=2.0)
    except (PortalError, OSError):
        return False
    try:
        (version,) = bus.call(PORTAL, PORTAL_PATH, "org.freedesktop.DBus.Properties", "Get", "ss",
                              [CHOOSER, "version"])
        return bool(version)
    except (PortalError, OSError, ValueError, struct.error):
        return False
    finally:
        bus.close()


def open_file(title: str, parent_window: str = "", directory: bool = False, multiple: bool = False,
              filters: Optional[Filters] = None, folder: Optional[str] = None) -> List[str]:
    """Ask for one or more existing files (or a folder, with *directory*)."""
    opts: Dict[str, Tuple[str, Any]] = {"modal": ("b", True), "multiple": ("b", multiple),
                                         "directory": ("b", directory)}
    if filters and not directory:
        opts["filters"] = ("a(sa(us))", _filters(filters))
    if folder and os.path.isdir(folder):
        opts["current_folder"] = ("ay", list(os.fsencode(folder) + b"\0"))
    return _choose("OpenFile", parent_window, title, opts)


def save_file(title: str, parent_window: str = "", name: str = "", folder: Optional[str] = None,
              filters: Optional[Filters] = None) -> List[str]:
    """Ask where to save a file."""
    opts: Dict[str, Tuple[str, Any]] = {"modal": ("b", True)}
    if name:
        opts["current_name"] = ("s", name)
    if folder and os.path.isdir(folder):
        opts["current_folder"] = ("ay", list(os.fsencode(folder) + b"\0"))
    if filters:
        opts["filters"] = ("a(sa(us))", _filters(filters))
    return _choose("SaveFile", parent_window, title, opts)
