"""Filesystem helpers that never follow links when deleting."""
from __future__ import annotations

import os
import stat


class InstanceError(Exception):
    pass


def is_link(path: str) -> bool:
    """True for symlinks and Windows junctions/reparse points."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT


def location_inside(root: str, path: str) -> bool:
    """True if *path* itself (not what it points to) lies inside *root*, with
    no link anywhere between *root* and *path*.

    This is the guard that keeps the original game safe: once a folder in the
    instance becomes a link to the game, paths "below" it physically live in
    the game folder and must never be touched.
    """
    root_real = os.path.normcase(os.path.realpath(root))
    path = os.path.abspath(path)
    parent_real = os.path.normcase(os.path.realpath(os.path.dirname(path)))
    if parent_real != root_real and not parent_real.startswith(root_real + os.sep):
        return False
    # every component between root and the parent must be a real directory
    rel = os.path.relpath(os.path.dirname(path), root)
    if rel.startswith(".."):
        return False
    cur = root
    if rel != ".":
        for part in rel.split(os.sep):
            cur = os.path.join(cur, part)
            if is_link(cur) or not os.path.isdir(cur):
                return False
    return True


def safe_remove(path: str, root: str) -> None:
    """Delete *path*, which must physically live inside *root* (the instance).

    Links are removed without following them. Anything outside *root* raises
    :class:`InstanceError` instead of being deleted.
    """
    if not os.path.lexists(path):
        return
    if not location_inside(root, path):
        raise InstanceError("Refusing to delete %s: it is outside the launcher's game folder copy."
                            % path)
    if is_link(path):
        try:
            os.unlink(path)
        except (IsADirectoryError, PermissionError, OSError):
            os.rmdir(path)  # Windows directory junction / directory symlink
        return
    if os.path.isdir(path):
        for name in os.listdir(path):
            safe_remove(os.path.join(path, name), root)
        os.rmdir(path)
    else:
        try:
            os.unlink(path)
        except PermissionError:
            os.chmod(path, stat.S_IWRITE)
            os.unlink(path)


def remove_tree(path: str, root: str) -> None:
    """Delete folder *path* (inside *root*) without following any link."""
    safe_remove(path, root)
