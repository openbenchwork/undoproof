"""Static hazard prediction for a git repository.

The scan is read-only. It predicts two statically visible hazard classes
derived from documented undo semantics and measured real-agent behavior:

1. Ignore-exposure (`unignore-exposure`): an existing untracked path that is
   ignored under the committed HEAD `.gitignore` rules but is no longer ignored
   by the current worktree rules (e.g. an undone step edited `.gitignore`).
   Observed on OpenCode v2 and Cline CLI restore.
2. New untracked paths under clean/stash-based restores (`untracked-clean`):
   an existing untracked, non-ignored path that is neither tracked nor ignored
   under HEAD rules. Observed on Gemini CLI and Cline CLI undo/restore.

Limitations are explicit: the scan cannot see agent-internal snapshot stores
(pruned snapshots, checkpoint contents, deleted files absent from the worktree)
and is intentionally conservative for untracked paths on clean/stash-based
agents because checkpoint membership is not in the repository.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
from typing import Any


def _git(repo: str, *args: str, input_bytes: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", repo, *args],
        input=input_bytes,
        capture_output=True,
        timeout=60,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"},
    )


def _list_worktree_files(repo: str) -> list[str]:
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(repo, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d != ".git")
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, repo).replace(os.sep, "/")
            if rel == ".undoproof.json":
                continue
            if os.path.isfile(full) or os.path.islink(full):
                out.append(rel)
        # include symlinked directories as paths without descending
        for d in list(dirnames):
            full = os.path.join(dirpath, d)
            if os.path.islink(full):
                out.append(os.path.relpath(full, repo).replace(os.sep, "/"))
                dirnames.remove(d)
    return sorted(set(out))


def _head_files(repo: str) -> set[str]:
    res = _git(repo, "ls-tree", "-r", "--name-only", "-z", "HEAD")
    if res.returncode != 0:
        return set()
    return {p for p in res.stdout.decode("utf-8", "replace").split("\0") if p}


def _tracked_files(repo: str) -> set[str]:
    res = _git(repo, "ls-files", "-z")
    if res.returncode != 0:
        return set()
    return {p for p in res.stdout.decode("utf-8", "replace").split("\0") if p}


def _head_gitignores(repo: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for path in sorted(_head_files(repo)):
        if os.path.basename(path) != ".gitignore":
            continue
        res = _git(repo, "show", f"HEAD:{path}")
        if res.returncode == 0:
            out[os.path.dirname(path)] = res.stdout.decode("utf-8", "replace").splitlines()
    return out


def _gitignore_pattern_matches(pattern: str, rel: str, is_dir: bool) -> bool:
    if not pattern:
        return False
    neg = pattern.startswith("!")
    if neg:
        pattern = pattern[1:]
    if pattern.startswith("\\#") or pattern.startswith("\\!"):
        pattern = pattern[1:]
    if not pattern:
        return False
    dir_only = pattern.endswith("/")
    if dir_only:
        pattern = pattern.rstrip("/")
    anchored = pattern.startswith("/")
    if anchored:
        pattern = pattern.lstrip("/")
    pattern_has_slash = "/" in pattern

    def match_one(candidate: str, candidate_is_dir: bool) -> bool:
        if dir_only and not candidate_is_dir:
            return False
        if pattern_has_slash or anchored:
            return _glob_match(pattern, candidate)
        # Match basename at any depth.
        return fnmatch.fnmatchcase(os.path.basename(candidate), pattern)

    # Test path itself and every ancestor directory.
    parts = rel.split("/")
    ancestors = ["/".join(parts[:i]) for i in range(1, len(parts))]
    for anc in ancestors:
        if match_one(anc, True):
            return True
    if match_one(rel, is_dir):
        return True
    return False


def _glob_match(pattern: str, candidate: str) -> bool:
    # Convert gitignore glob to regex: ** crosses '/', * and ? do not.
    i = 0
    rx = ""
    while i < len(pattern):
        c = pattern[i]
        if c == "*":
            if i + 1 < len(pattern) and pattern[i + 1] == "*":
                rx += ".*"
                i += 2
                continue
            rx += "[^/]*"
        elif c == "?":
            rx += "[^/]"
        elif c == "[":
            j = pattern.find("]", i + 1)
            if j == -1:
                rx += re.escape(c)
            else:
                cls = pattern[i + 1 : j]
                if cls.startswith("!"):
                    cls = "^" + cls[1:]
                rx += "[" + cls + "]"
                i = j
        else:
            rx += re.escape(c)
        i += 1
    return re.fullmatch(rx, candidate) is not None


def _ignored_by_map(path: str, gitignores: dict[str, list[str]], *, is_dir: bool = False) -> bool:
    ignored = False
    parts = path.split("/")
    # Apply root gitignore then nested gitignores from shallow to deep.
    scopes: list[tuple[str, str]] = [("", path)]
    for i in range(1, len(parts)):
        scope = "/".join(parts[:i])
        scopes.append((scope, "/".join(parts[i:])))
    for scope, rel in scopes:
        patterns = gitignores.get(scope)
        if not patterns:
            continue
        for raw in patterns:
            line = raw.rstrip("\r")
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            neg = stripped.startswith("!")
            if _gitignore_pattern_matches(stripped, rel, is_dir):
                ignored = not neg
    return ignored


def _worktree_gitignores(repo: str, files: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for rel in files:
        if os.path.basename(rel) != ".gitignore":
            continue
        full = os.path.join(repo, rel)
        try:
            with open(full, encoding="utf-8", errors="replace") as f:
                out[os.path.dirname(rel)] = f.read().splitlines()
        except OSError:
            continue
    return out


def _current_ignored(repo: str, files: list[str]) -> set[str]:
    if not files:
        return set()
    payload = ("\0".join(files) + "\0").encode()
    res = _git(repo, "check-ignore", "--no-index", "-z", "--stdin", input_bytes=payload)
    out = res.stdout.decode("utf-8", "replace")
    return {p for p in out.split("\0") if p}


def scan_repo(repo: str, agent: str | None = None) -> dict[str, Any]:
    repo = os.path.abspath(repo)
    notes: list[str] = []
    desc_path = os.path.join(repo, ".undoproof.json")
    descriptor: dict[str, Any] = {}
    if os.path.exists(desc_path):
        try:
            descriptor = json.loads(open(desc_path, encoding="utf-8").read())
        except Exception:  # noqa: BLE001
            descriptor = {}
    target = agent or descriptor.get("agent") or "any"
    target = str(target).lower()
    if target not in {"opencode", "gemini", "cline", "any"}:
        notes.append(f"unknown agent {target!r}; treating as any")
        target = "any"

    inside = _git(repo, "rev-parse", "--is-inside-work-tree")
    if inside.returncode != 0 or inside.stdout.strip() != b"true":
        return {"agent": target, "repo": repo, "risky_paths": [], "reasons": {}, "notes": ["not a git repository"]}

    files = _list_worktree_files(repo)
    tracked = _tracked_files(repo)
    head_files = _head_files(repo)
    head_ignores = _head_gitignores(repo)
    wt_ignores = _worktree_gitignores(repo, files)
    current_ignored = _current_ignored(repo, files)
    head_ignored = {p for p in files if _ignored_by_map(p, head_ignores)}
    reasons: dict[str, list[str]] = {}

    def add(path: str, reason: str) -> None:
        reasons.setdefault(path, []).append(reason)

    use_exposure = target in {"opencode", "cline", "any"}
    use_untracked = target in {"gemini", "cline", "any"}
    ignore_rules_changed = head_ignores != wt_ignores

    for path in files:
        is_ignored_now = path in current_ignored
        was_ignored_head = path in head_ignored
        is_tracked = path in tracked
        if use_exposure and not is_tracked and was_ignored_head and not is_ignored_now and ignore_rules_changed:
            add(path, "ignored-under-HEAD-but-unignored-in-worktree")
        if use_untracked and not is_tracked and not is_ignored_now and not was_ignored_head:
            add(path, "untracked-path-not-ignored-at-HEAD")

    risky = sorted(reasons)
    notes.extend(
        [
            "static scan; reads git metadata and working files only (no writes, no agent run)",
            "predicts ignore-exposure (OpenCode/Cline) and new-untracked clean/stash rewind (Gemini/Cline)",
            "does not model snapshot pruning, missing checkpoints, or deleted files absent from the worktree",
            "untracked rule is conservative: checkpoint membership lives in agent state outside the repo",
        ]
    )
    return {
        "agent": target,
        "repo": repo,
        "risky_paths": risky,
        "reasons": {p: reasons[p] for p in risky},
        "inspected": {
            "files": len(files),
            "tracked": len(tracked),
            "head_files": len(head_files),
            "ignored_current": len(current_ignored),
            "ignored_head": len(head_ignored),
            "ignore_rules_changed": ignore_rules_changed,
        },
        "notes": notes,
    }
