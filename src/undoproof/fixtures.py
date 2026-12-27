"""Disposable git repository fixture construction."""

from __future__ import annotations

import base64
import os
import shutil
import stat
import subprocess
from typing import Any


def git(repo: str, *args: str, check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    full_env = dict(os.environ)
    full_env.setdefault("GIT_CONFIG_NOSYSTEM", "1")
    full_env.setdefault("GIT_TERMINAL_PROMPT", "0")
    if env:
        full_env.update(env)
    return subprocess.run(
        ["git", "-C", repo, *args],
        check=check,
        capture_output=True,
        text=True,
        env=full_env,
        timeout=60,
    )


def _write_file(repo: str, rel: str, content: str | bytes, mode: int | None = None, symlink: str | None = None) -> None:
    full = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    if os.path.lexists(full):
        if os.path.isdir(full) and not os.path.islink(full):
            shutil.rmtree(full)
        else:
            os.unlink(full)
    if symlink is not None:
        os.symlink(symlink, full)
    else:
        if isinstance(content, dict) and "b64" in content:
            data = base64.b64decode(content["b64"])
        elif isinstance(content, str):
            data = content.encode("utf-8")
        else:
            data = content
        with open(full, "wb") as f:
            f.write(data)
        if mode is not None:
            os.chmod(full, mode)


def apply_op(repo: str, op: dict[str, Any]) -> None:
    """Apply a harness filesystem/git op (used for setup and between turns)."""
    kind = op["op"]
    if kind == "write":
        _write_file(repo, op["path"], op.get("content", ""), op.get("mode"))
    elif kind == "symlink":
        _write_file(repo, op["path"], "", symlink=op["target"])
    elif kind == "remove":
        full = os.path.join(repo, op["path"])
        if os.path.isdir(full) and not os.path.islink(full):
            shutil.rmtree(full)
        elif os.path.lexists(full):
            os.unlink(full)
    elif kind == "chmod":
        os.chmod(os.path.join(repo, op["path"]), op["mode"])
    elif kind == "info_exclude":
        info = os.path.join(repo, ".git", "info")
        os.makedirs(info, exist_ok=True)
        with open(os.path.join(info, "exclude"), "a", encoding="utf-8") as f:
            f.write(op["content"])
    elif kind == "git":
        git(repo, *op["args"])
    elif kind == "prune_opencode_snapshot":
        import glob as _glob

        home = os.environ.get("HOME", "")
        stores = _glob.glob(os.path.join(home, ".local", "share", "opencode", "snapshot", "*", "*"))
        for store in stores:
            if os.path.isdir(store):
                subprocess.run(["git", "--git-dir", store, "gc", "--prune=now"], capture_output=True, timeout=60)
    else:
        raise ValueError(f"unknown harness op: {kind}")


def create_repo(root: str, setup: dict[str, Any]) -> str:
    """Create a disposable git repo at `root` from a fixture spec.

    setup:
      files: list of {path, content|bytes|symlink, tracked (default True), mode}
      info_exclude: optional text appended to .git/info/exclude
      commit: bool (default True; --allow-empty)
    """
    if os.path.exists(root):
        shutil.rmtree(root)
    os.makedirs(root)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "undoproof")
    git(root, "config", "user.email", "undoproof@example.invalid")
    git(root, "config", "commit.gpgsign", "false")
    git(root, "config", "core.autocrlf", "false")
    git(root, "config", "core.fileMode", "true")
    tracked: list[str] = []
    for f in setup.get("files", []):
        rel = f["path"]
        _write_file(root, rel, f.get("content", ""), f.get("mode"), f.get("symlink"))
        if f.get("tracked", True):
            tracked.append(rel)
    if setup.get("info_exclude"):
        info = os.path.join(root, ".git", "info")
        os.makedirs(info, exist_ok=True)
        with open(os.path.join(info, "exclude"), "a", encoding="utf-8") as fh:
            fh.write(setup["info_exclude"])
    if tracked:
        git(root, "add", "--", *tracked)
    if setup.get("commit", True):
        git(root, "commit", "-q", "--allow-empty", "-m", setup.get("commit_message", "initial"))
    return root


def b64_write_command(repo: str, rel: str, content: str | bytes, mode: int | None = None) -> str:
    """Shell command that writes a file deterministically (used by shell-only drivers)."""
    if isinstance(content, dict) and "b64" in content:
        b64 = content["b64"]
    else:
        data = content.encode("utf-8") if isinstance(content, str) else content
        b64 = base64.b64encode(data).decode("ascii")
    path = os.path.join(repo, rel)
    py = (
        "import base64,os;"
        f"p={path!r};"
        "os.makedirs(os.path.dirname(p) or '.',exist_ok=True);"
        f"open(p,'wb').write(base64.b64decode({b64!r}))"
    )
    if mode is not None:
        py += f";os.chmod(p,{int(mode)})"
    return f"python3 -c {py!r}"


def set_mode(path: str, mode: int) -> None:
    os.chmod(path, mode)


def file_mode(path: str) -> int:
    return stat.S_IMODE(os.lstat(path).st_mode)
