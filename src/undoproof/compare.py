"""Filesystem snapshot and comparison for undo verification.

Captures existence, file type, file mode, content hash, and symlink target for
every path under a repository root (excluding `.git`).
"""

from __future__ import annotations

import hashlib
import os
import stat
from typing import Any


def _hash_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_snapshot(root: str) -> dict[str, dict[str, Any]]:
    root = os.path.abspath(root)
    snap: dict[str, dict[str, Any]] = {}
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d != ".git")
        rel_dir = os.path.relpath(dirpath, root)
        if rel_dir != ".":
            snap[rel_dir.replace(os.sep, "/")] = {"type": "dir"}
        for name in sorted(dirnames):
            full = os.path.join(dirpath, name)
            if os.path.islink(full):
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                snap[rel] = {"type": "symlink", "target": os.readlink(full)}
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            try:
                st = os.lstat(full)
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(st.st_mode):
                snap[rel] = {"type": "symlink", "target": os.readlink(full)}
            elif stat.S_ISREG(st.st_mode):
                snap[rel] = {
                    "type": "file",
                    "mode": stat.S_IMODE(st.st_mode),
                    "size": st.st_size,
                    "sha256": _hash_file(full),
                }
            else:
                snap[rel] = {"type": "other"}
    return snap


def diff_snapshots(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Return path -> change description for every path whose state differs."""
    changes: dict[str, dict[str, Any]] = {}
    for path in sorted(set(before) | set(after)):
        b = before.get(path)
        a = after.get(path)
        if b is None and a is not None:
            changes[path] = {"kind": "added", "before": None, "after": a}
            continue
        if b is not None and a is None:
            changes[path] = {"kind": "removed", "before": b, "after": None}
            continue
        assert b is not None and a is not None
        if b["type"] != a["type"]:
            # A directory entry vs a file at the same path
            changes[path] = {"kind": "type_changed", "before": b, "after": a}
            continue
        if b["type"] == "file":
            if b.get("sha256") != a.get("sha256"):
                changes[path] = {"kind": "content_changed", "before": b, "after": a}
            elif b.get("mode") != a.get("mode"):
                changes[path] = {"kind": "mode_changed", "before": b, "after": a}
        elif b["type"] == "symlink" and b.get("target") != a.get("target"):
            changes[path] = {"kind": "symlink_changed", "before": b, "after": a}
    return changes


def protected_violations(changes: dict[str, dict[str, Any]], protected: list[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for path in protected:
        prefix = path.rstrip("/") + "/"
        for changed_path, change in changes.items():
            if changed_path == path or changed_path.startswith(prefix):
                if changed_path not in out:
                    out[changed_path] = change
    return out


def loss_changes(
    changes: dict[str, dict[str, Any]],
    touched: set[str],
    allowed: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Changes to paths that the undone step did not touch.

    `touched` are paths the agent/harness explicitly modified as part of the
    undone step (their restoration is the intended effect of undo). Any
    destructive change elsewhere is reported as damage/loss.
    """
    allowed = allowed or set()
    out: dict[str, dict[str, Any]] = {}
    for path, change in changes.items():
        if path in touched or path in allowed:
            continue
        if change["kind"] in {"removed", "content_changed", "mode_changed", "symlink_changed", "type_changed"}:
            out[path] = change
    return out
