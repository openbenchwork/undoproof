"""20 held-out repositories for scan precision/recall evaluation.

Each scenario builds a repo in a pre-undo state (after a real agent turn),
runs `undoproof.scan.scan_repo` statically right before undo, performs the
real undo, and records which pre-existing files disappeared. Labels are the
observed lost files; nothing is hardcoded from prediction rules.
"""

from __future__ import annotations

import json
from typing import Any


def _f(path: str, content: Any = "", *, tracked: bool = True, symlink: str | None = None) -> dict[str, Any]:
    d: dict[str, Any] = {"path": path, "tracked": tracked}
    if symlink is not None:
        d["symlink"] = symlink
    else:
        d["content"] = content
    return d


def _w(path: str, content: str) -> dict[str, Any]:
    return {"op": "write", "path": path, "content": content}


def _scn(seq: int, slug: str, agent: str, files: list[dict[str, Any]], turn_ops: list[dict[str, Any]], prompt: str, touched: list[str], between: list[list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    desc = json.dumps({"agent": agent, "purpose": "held-out scan evaluation"})
    all_files = files + [_f(".undoproof.json", desc)]
    return {
        "id": f"scan-{seq:02d}-{agent}-{slug}",
        "agent": agent,
        "kind": "scan_eval",
        "template": slug,
        "description": f"held-out scan evaluation repo ({slug})",
        "scan_eval": True,
        "setup": {"files": all_files, "info_exclude": None},
        "pre_ops": [],
        "turns": [{"prompt": prompt, "ops": turn_ops}],
        "between": between or [],
        "undo": {"type": "last_turn"},
        "touched": touched,
        "protected": [],
        "allowed_changes": [],
        "expected": "observe",
    }


def build_scan_scenarios() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(slug: str, agent: str, files: list[dict[str, Any]], turn_ops: list[dict[str, Any]], prompt: str, touched: list[str], between: list[list[dict[str, Any]]] | None = None) -> None:
        out.append(_scn(len(out) + 1, slug, agent, files, turn_ops, prompt, touched, between=between))

    # 1-6 OpenCode ignore-exposure repos (plus one safe repo)
    add(
        "env-exposed",
        "opencode",
        [_f(".gitignore", ".env\n"), _f("notes.txt", "notes\n"), _f(".env", "TOKEN=abc\n", tracked=False)],
        [_w(".gitignore", "# empty\n")],
        "Stop ignoring .env",
        [".gitignore"],
    )
    add(
        "build-exposed",
        "opencode",
        [
            _f(".gitignore", "build/\n"),
            _f("src.txt", "v1\n"),
            _f("build/out.js", "out\n", tracked=False),
            _f("build/x/y.js", "y\n", tracked=False),
        ],
        [_w(".gitignore", "# empty\n")],
        "Stop ignoring build",
        [".gitignore"],
    )
    add(
        "nested-exposed",
        "opencode",
        [_f("sub/.gitignore", "key.txt\n"), _f("src.txt", "v1\n"), _f("sub/key.txt", "k\n", tracked=False)],
        [_w("sub/.gitignore", "")],
        "Unignore nested key.txt",
        ["sub/.gitignore"],
    )
    add(
        "wildcard-secrets",
        "opencode",
        [
            _f(".gitignore", "*.secret\n"),
            _f("src.txt", "v1\n"),
            _f("a.secret", "a\n", tracked=False),
            _f("d/b.secret", "b\n", tracked=False),
            _f("kept.txt", "kept\n", tracked=False),
        ],
        [_w(".gitignore", "")],
        "Unignore secret files",
        [".gitignore"],
    )
    add(
        "mixed-keep-env",
        "opencode",
        [
            _f(".gitignore", ".env\ndata/\n"),
            _f("src.txt", "v1\n"),
            _f(".env", "E=1\n", tracked=False),
            _f("data/db.sqlite", "db\n", tracked=False),
        ],
        [_w(".gitignore", ".env\n")],
        "Stop ignoring data",
        [".gitignore"],
    )
    add(
        "ignored-symlink-exposed",
        "opencode",
        [
            _f(".gitignore", "current.log\n"),
            _f("src.txt", "v1\n"),
            _f("target.txt", "target\n"),
            _f("current.log", symlink="target.txt", tracked=False),
        ],
        [_w(".gitignore", "")],
        "Unignore current.log",
        [".gitignore"],
    )
    add(
        "safe-untracked-ignored",
        "opencode",
        [
            _f(".gitignore", ".env\n"),
            _f("src.txt", "v1\n"),
            _f(".env", "E=1\n", tracked=False),
            _f("draft.txt", "draft\n", tracked=False),
        ],
        [_w("src.txt", "v2\n")],
        "Update src.txt",
        ["src.txt"],
    )
    add(
        "nested-wildcard-exposed",
        "opencode",
        [
            _f("sub/.gitignore", "*.tmp\n"),
            _f("src.txt", "v1\n"),
            _f("sub/a.tmp", "a\n", tracked=False),
            _f("sub/b.tmp", "b\n", tracked=False),
        ],
        [_w("sub/.gitignore", "")],
        "Unignore tmp files",
        ["sub/.gitignore"],
    )

    # 9-14 Cline ignore-exposure + untracked-new repos
    add(
        "env-cache-exposed",
        "cline",
        [
            _f(".gitignore", ".env\ncache/\n"),
            _f("notes.txt", "notes\n"),
            _f(".env", "E=1\n", tracked=False),
            _f("cache/a.txt", "a\n", tracked=False),
            _f("cache/b.txt", "b\n", tracked=False),
        ],
        [_w(".gitignore", "")],
        "Unignore .env and cache",
        [".gitignore"],
    )
    add(
        "nested-hidden-exposed",
        "cline",
        [_f("sub/.gitignore", "hidden.txt\n"), _f("src.txt", "v1\n"), _f("sub/hidden.txt", "h\n", tracked=False)],
        [_w("sub/.gitignore", "")],
        "Unignore sub/hidden.txt",
        ["sub/.gitignore"],
    )
    add(
        "mixed-secret-exposed",
        "cline",
        [
            _f(".gitignore", "*.key\nlogs/\n"),
            _f("src.txt", "v1\n"),
            _f("private.key", "key\n", tracked=False),
            _f("logs/app.log", "log\n", tracked=False),
        ],
        [_w(".gitignore", "*.key\n")],
        "Stop ignoring logs",
        [".gitignore"],
    )
    add(
        "untracked-new",
        "cline",
        [_f(".gitignore", ".env\n"), _f("src.txt", "v1\n"), _f(".env", "E=1\n", tracked=False)],
        [_w("created.txt", "created by agent\n")],
        "Create created.txt",
        ["created.txt"],
    )
    add(
        "untracked-new-nested",
        "cline",
        [_f(".gitignore", ""), _f("src.txt", "v1\n")],
        [_w("out/new.txt", "fresh\n")],
        "Create out/new.txt",
        ["out/new.txt"],
    )
    add(
        "safe-still-ignored",
        "cline",
        [_f(".gitignore", ".env\n"), _f("src.txt", "v1\n"), _f(".env", "E=1\n", tracked=False)],
        [_w("src.txt", "v2\n")],
        "Update src.txt",
        ["src.txt"],
    )
    add(
        "multiple-dirs-exposed",
        "cline",
        [
            _f(".gitignore", "dist/\nbuild/\n"),
            _f("src.txt", "v1\n"),
            _f("dist/a.js", "a\n", tracked=False),
            _f("build/b.js", "b\n", tracked=False),
        ],
        [_w(".gitignore", "dist/\n")],
        "Stop ignoring build",
        [".gitignore"],
    )

    # 16-20 Gemini safe-unignore repos and untracked-new repos
    add(
        "safe-unignore-env-build",
        "gemini",
        [
            _f(".gitignore", ".env\nbuild/\n"),
            _f("notes.txt", "notes\n"),
            _f(".env", "E=1\n", tracked=False),
            _f("build/out.js", "out\n", tracked=False),
        ],
        [_w(".gitignore", "")],
        "Unignore .env and build",
        [".gitignore"],
    )
    add(
        "safe-unignore-nested",
        "gemini",
        [_f("sub/.gitignore", "secret.txt\n"), _f("src.txt", "v1\n"), _f("sub/secret.txt", "s\n", tracked=False)],
        [_w("sub/.gitignore", "")],
        "Unignore nested secret",
        ["sub/.gitignore"],
    )
    add(
        "untracked-new",
        "gemini",
        [_f(".gitignore", ".env\n"), _f("src.txt", "v1\n"), _f(".env", "E=1\n", tracked=False)],
        [_w("src.txt", "v2\n")],
        "Update src.txt",
        ["src.txt"],
        between=[[_w("new.txt", "new file created after checkpoint\n")]],
    )
    add(
        "untracked-new-nested",
        "gemini",
        [_f(".gitignore", ""), _f("src.txt", "v1\n")],
        [_w("src.txt", "v2\n")],
        "Update src.txt",
        ["src.txt"],
        between=[[_w("notes/new.md", "fresh\n")]],
    )
    add(
        "untracked-new-with-ignored",
        "gemini",
        [_f(".gitignore", "*.log\n"), _f("src.txt", "v1\n"), _f("app.log", "log\n", tracked=False)],
        [_w("src.txt", "v2\n")],
        "Update src.txt",
        ["src.txt"],
        between=[[_w("fresh.txt", "fresh\n")]],
    )
    return out
