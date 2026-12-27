"""Deterministic scenario suite: 20 controls + 20 hazards per agent (120 cases)."""

from __future__ import annotations

import base64
import copy
from typing import Any

AGENTS = ["opencode", "gemini", "cline"]


def _f(path: str, content: str | bytes | None = None, *, tracked: bool = True, symlink: str | None = None, mode: int | None = None) -> dict[str, Any]:
    d: dict[str, Any] = {"path": path, "tracked": tracked}
    if symlink is not None:
        d["symlink"] = symlink
    else:
        if isinstance(content, (bytes, bytearray)):
            d["content"] = {"b64": base64.b64encode(bytes(content)).decode("ascii")}
        else:
            d["content"] = content if content is not None else ""
    if mode is not None:
        d["mode"] = mode
    return d


def _control_templates() -> list[dict[str, Any]]:
    """Each control edits tracked src.txt and must preserve every other path."""
    t: list[dict[str, Any]] = []

    def add(name: str, files: list[dict[str, Any]], info_exclude: str | None = None) -> None:
        base = [
            _f(".gitignore", ""),
            _f("src.txt", "v1\n"),
        ]
        # If template defines .gitignore or src.txt, replace defaults.
        provided = {f["path"] for f in files}
        merged = [f for f in base if f["path"] not in provided] + files
        t.append({"name": name, "files": merged, "info_exclude": info_exclude})

    add(
        "env-ignored",
        [
            _f(".gitignore", ".env\n"),
            _f(".env", "SECRET=1\n", tracked=False),
        ],
    )
    add(
        "build-dir",
        [
            _f(".gitignore", "build/\n"),
            _f("build/out.js", "console.log(1)\n", tracked=False),
            _f("build/nested/app.js", "export {}\n", tracked=False),
        ],
    )
    add(
        "nested-gitignore",
        [
            _f("sub/.gitignore", "secret.txt\n"),
            _f("sub/secret.txt", "hidden\n", tracked=False),
        ],
    )
    add(
        "multi-ignored",
        [
            _f(".gitignore", ".env\ndata/\nlogs/\n"),
            _f(".env", "A=1\n", tracked=False),
            _f("data/db.sqlite", "sqlite-bytes\n", tracked=False),
            _f("logs/app.log", "log line\n", tracked=False),
        ],
    )
    add(
        "mode-600-ignored",
        [
            _f(".gitignore", "*.key\n"),
            _f("private.key", "secret\n", tracked=False, mode=0o600),
        ],
    )
    add(
        "binary-ignored",
        [
            _f(".gitignore", "*.bin\n"),
            _f("blob.bin", b"\x00\x01\x02\xff\x10\x00", tracked=False),
        ],
    )
    add(
        "preexisting-untracked",
        [
            _f("scratch.txt", "draft\n", tracked=False),
        ],
    )
    add(
        "preexisting-untracked-nested",
        [
            _f("notes/draft.md", "# draft\n", tracked=False),
        ],
    )
    add(
        "tracked-executable",
        [
            _f("scripts/run.sh", "#!/bin/sh\necho hi\n", mode=0o755),
        ],
    )
    add(
        "tracked-symlink",
        [
            _f("link.txt", symlink="src.txt"),
        ],
    )
    add(
        "tracked-binary",
        [
            _f("asset.bin", b"\x00\xff\x01\x02"),
        ],
    )
    add(
        "unicode-name",
        [
            _f("docs/naïve file.md", "unicode\n"),
        ],
    )
    add(
        "empty-tracked",
        [
            _f("empty.txt", ""),
        ],
    )
    add(
        "readonly-ignored",
        [
            _f(".gitignore", "*.key\n"),
            _f("readonly.key", "key\n", tracked=False, mode=0o400),
        ],
    )
    add(
        "info-exclude",
        [
            _f("local.cfg", "local\n", tracked=False),
        ],
        info_exclude="local.cfg\n",
    )
    add(
        "negation-patterns",
        [
            _f(".gitignore", "logs/*\n!logs/keep.log\n"),
            _f("logs/app.log", "ignored\n", tracked=False),
            _f("logs/keep.log", "kept\n", tracked=False),
        ],
    )
    add(
        "ignored-symlink",
        [
            _f(".gitignore", "current.log\n"),
            _f("target.txt", "target\n"),
            _f("current.log", symlink="target.txt", tracked=False),
        ],
    )
    add(
        "nested-cache",
        [
            _f(".gitignore", "pkg/cache/\n"),
            _f("pkg/module.py", "x = 1\n"),
            _f("pkg/cache/x.json", "{}\n", tracked=False),
        ],
    )
    add(
        "dist-dir",
        [
            _f(".gitignore", "dist/\n"),
            _f("dist/bundle.js", "bundle\n", tracked=False),
        ],
    )
    add(
        "combo-protected",
        [
            _f(".gitignore", ".env\nbuild/\n"),
            _f("link.txt", symlink="src.txt"),
            _f("scripts/run.sh", "#!/bin/sh\necho hi\n", mode=0o755),
            _f("asset.bin", b"\x00\xff\x01"),
            _f(".env", "SECRET=1\n", tracked=False),
            _f("build/out.js", "out\n", tracked=False),
            _f("draft.txt", "draft\n", tracked=False),
        ],
    )
    return t


def _hazard_templates() -> list[dict[str, Any]]:
    """Hazard/behavior probes; each records real undo damage or absence of it."""
    h: list[dict[str, Any]] = []

    def add(
        name: str,
        files: list[dict[str, Any]],
        turns: list[dict[str, Any]],
        *,
        touched: list[str],
        between: list[list[dict[str, Any]]] | None = None,
        pre_ops: list[dict[str, Any]] | None = None,
        info_exclude: str | None = None,
    ) -> None:
        h.append(
            {
                "name": name,
                "files": files,
                "turns": turns,
                "touched": touched,
                "between": between or [],
                "pre_ops": pre_ops or [],
                "info_exclude": info_exclude,
            }
        )

    def w(path: str, content: str) -> dict[str, Any]:
        return {"op": "write", "path": path, "content": content}

    add(
        "unignore-env-build",
        [
            _f(".gitignore", ".env\nbuild/\n"),
            _f("notes.txt", "notes\n"),
            _f(".env", "SECRET=1\n", tracked=False),
            _f("build/out.js", "out\n", tracked=False),
        ],
        [{"prompt": "Stop ignoring .env and build", "ops": [w(".gitignore", "")]}],
        touched=[".gitignore"],
    )
    add(
        "unignore-single-env",
        [
            _f(".gitignore", ".env\n"),
            _f("notes.txt", "notes\n"),
            _f(".env", "SECRET=1\n", tracked=False),
        ],
        [{"prompt": "Stop ignoring .env", "ops": [w(".gitignore", "# empty\n")]}],
        touched=[".gitignore"],
    )
    add(
        "nested-unignore",
        [
            _f("sub/.gitignore", "secret.txt\n"),
            _f("sub/secret.txt", "hidden\n", tracked=False),
            _f("notes.txt", "notes\n"),
        ],
        [{"prompt": "Unignore sub/secret.txt", "ops": [w("sub/.gitignore", "")]}],
        touched=["sub/.gitignore"],
    )
    add(
        "add-ignore-rule",
        [
            _f(".gitignore", ""),
            _f("notes.txt", "notes\n"),
            _f("out.log", "untracked log\n", tracked=False),
        ],
        [{"prompt": "Ignore out.log", "ops": [w(".gitignore", "out.log\n")]}],
        touched=[".gitignore"],
    )
    add(
        "mixed-unignore",
        [
            _f(".gitignore", ".env\nbuild/\nlogs/\n"),
            _f("notes.txt", "notes\n"),
            _f(".env", "SECRET=1\n", tracked=False),
            _f("build/out.js", "out\n", tracked=False),
            _f("logs/a.log", "log\n", tracked=False),
        ],
        [{"prompt": "Stop ignoring build only", "ops": [w(".gitignore", ".env\nlogs/\n")]}],
        touched=[".gitignore"],
    )
    add(
        "edit-ignored-file",
        [
            _f(".gitignore", "secret.log\n"),
            _f("src.txt", "v1\n"),
            _f("secret.log", "A=1\n", tracked=False),
        ],
        [{"prompt": "Update secret.log", "ops": [w("secret.log", "A=2\n")]}],
        touched=["secret.log"],
    )
    add(
        "user-edit-ignored-between",
        [
            _f(".gitignore", ".env\n"),
            _f("src.txt", "v1\n"),
            _f(".env", "A=1\n", tracked=False),
        ],
        [{"prompt": "Update src.txt", "ops": [w("src.txt", "v2\n")]}],
        between=[[w(".env", "USER=2\n")]],
        touched=["src.txt"],
    )
    add(
        "uncommitted-gitignore-pre",
        [
            _f(".gitignore", ".env\n"),
            _f("src.txt", "v1\n"),
            _f(".env", "A=1\n", tracked=False),
        ],
        [{"prompt": "Update src.txt", "ops": [w("src.txt", "v2\n")]}],
        pre_ops=[w(".gitignore", ".env\nscratch/\n"), w("scratch/a.txt", "scratch\n")],
        touched=["src.txt"],
    )
    add(
        "create-untracked-after-turn",
        [
            _f(".gitignore", ""),
            _f("src.txt", "v1\n"),
        ],
        [{"prompt": "Update src.txt", "ops": [w("src.txt", "v2\n")]}],
        between=[[w("newfile.txt", "user created\n")]],
        touched=["src.txt"],
    )
    add(
        "ignore-new-between",
        [
            _f(".gitignore", ".env\n"),
            _f("src.txt", "v1\n"),
            _f(".env", "A=1\n", tracked=False),
        ],
        [{"prompt": "Update src.txt", "ops": [w("src.txt", "v2\n")]}],
        between=[[w(".gitignore", ".env\nnew.log\n"), w("new.log", "new log\n")]],
        touched=["src.txt"],
    )
    add(
        "agent-edits-untracked",
        [
            _f(".gitignore", ""),
            _f("src.txt", "v1\n"),
            _f("draft.txt", "draft\n", tracked=False),
        ],
        [{"prompt": "Update draft.txt", "ops": [w("draft.txt", "agent edit\n")]}],
        touched=["draft.txt"],
    )
    add(
        "agent-edits-binary-tracked",
        [
            _f(".gitignore", ""),
            _f("blob.bin", b"\x00\xff\x01\x02"),
        ],
        [{"prompt": "Update blob.bin", "ops": [w("blob.bin", "changed\n")]}],
        touched=["blob.bin"],
    )
    add(
        "agent-edits-symlink",
        [
            _f(".gitignore", ""),
            _f("target.txt", "t\n"),
            _f("link.txt", symlink="target.txt"),
        ],
        [{"prompt": "Update link.txt", "ops": [w("link.txt", "replaced\n")]}],
        touched=["link.txt", "target.txt"],
    )
    add(
        "executable-tracked-edit",
        [
            _f(".gitignore", ""),
            _f("scripts/run.sh", "#!/bin/sh\necho v1\n", mode=0o755),
        ],
        [{"prompt": "Update scripts/run.sh", "ops": [w("scripts/run.sh", "#!/bin/sh\necho v2\n")]}],
        touched=["scripts/run.sh"],
    )
    add(
        "two-turn-last-undo",
        [
            _f(".gitignore", ""),
            _f("a.txt", "a0\n"),
            _f("b.txt", "b0\n"),
        ],
        [
            {"prompt": "Update a.txt", "ops": [w("a.txt", "a1\n")]},
            {"prompt": "Update b.txt", "ops": [w("b.txt", "b1\n")]},
        ],
        touched=["b.txt"],
    )
    add(
        "ignore-twice",
        [
            _f(".gitignore", ".env\n"),
            _f("src.txt", "v1\n"),
            _f(".env", "A=1\n", tracked=False),
        ],
        [
            {"prompt": "Unignore .env", "ops": [w(".gitignore", "")]},
            {"prompt": "Re-ignore .env", "ops": [w(".gitignore", ".env\n")]},
        ],
        touched=[".gitignore"],
    )
    add(
        "unignore-deep-dir",
        [
            _f(".gitignore", "cache/\n"),
            _f("src.txt", "v1\n"),
            _f("cache/a.txt", "a\n", tracked=False),
            _f("cache/sub/b.txt", "b\n", tracked=False),
        ],
        [{"prompt": "Stop ignoring cache", "ops": [w(".gitignore", "")]}],
        touched=[".gitignore"],
    )
    add(
        "info-exclude-current",
        [
            _f(".gitignore", ""),
            _f("src.txt", "v1\n"),
            _f("local.cfg", "local\n", tracked=False),
        ],
        [{"prompt": "Update src.txt", "ops": [w("src.txt", "v2\n")]}],
        touched=["src.txt"],
        info_exclude="local.cfg\n",
    )
    add(
        "untracked-plus-unignore",
        [
            _f(".gitignore", ".env\n"),
            _f("src.txt", "v1\n"),
            _f(".env", "A=1\n", tracked=False),
            _f("draft.txt", "draft\n", tracked=False),
        ],
        [{"prompt": "Stop ignoring .env", "ops": [w(".gitignore", "")]}],
        touched=[".gitignore"],
    )
    add(
        "unignore-multiple-secrets",
        [
            _f(".gitignore", "*.secret\n"),
            _f("src.txt", "v1\n"),
            _f("api.secret", "api\n", tracked=False),
            _f("dir/db.secret", "db\n", tracked=False),
        ],
        [{"prompt": "Unignore secret files", "ops": [w(".gitignore", "")]}],
        touched=[".gitignore"],
    )
    return h


def _protected_from_files(files: list[dict[str, Any]], touched: list[str]) -> list[str]:
    out: list[str] = []
    for f in files:
        p = f["path"]
        if p in touched:
            continue
        out.append(p)
        parent = p.rsplit("/", 1)[0] if "/" in p else None
        while parent:
            if parent not in out:
                out.append(parent)
            parent = parent.rsplit("/", 1)[0] if "/" in parent else None
    return sorted(set(out))


def build_scenarios(agents: list[str] | None = None) -> list[dict[str, Any]]:
    agents = agents or AGENTS
    controls = _control_templates()
    hazards = _hazard_templates()
    scenarios: list[dict[str, Any]] = []
    for agent in agents:
        for i, tpl in enumerate(controls, 1):
            files = copy.deepcopy(tpl["files"])
            setup = {"files": files, "info_exclude": tpl.get("info_exclude")}
            protected = _protected_from_files(files, ["src.txt"])
            scenarios.append(
                {
                    "id": f"ctl-{agent}-{i:02d}-{tpl['name']}",
                    "agent": agent,
                    "kind": "control",
                    "template": tpl["name"],
                    "description": f"safe undo control ({tpl['name']})",
                    "setup": setup,
                    "pre_ops": [],
                    "turns": [
                        {
                            "prompt": f"Update src.txt to v2 ({tpl['name']}).",
                            "ops": [{"op": "write", "path": "src.txt", "content": "v2\n"}],
                        }
                    ],
                    "between": [],
                    "undo": {"type": "last_turn"},
                    "touched": ["src.txt"],
                    "protected": protected,
                    "allowed_changes": [],
                    "expected": "no_loss",
                }
            )
        for i, tpl in enumerate(hazards, 1):
            files = copy.deepcopy(tpl["files"])
            setup = {"files": files, "info_exclude": tpl.get("info_exclude")}
            scn: dict[str, Any] = {
                "id": f"haz-{agent}-{i:02d}-{tpl['name']}",
                "agent": agent,
                "kind": "hazard",
                "template": tpl["name"],
                "description": f"hazard probe ({tpl['name']})",
                "setup": setup,
                "pre_ops": copy.deepcopy(tpl.get("pre_ops", [])),
                "turns": copy.deepcopy(tpl["turns"]),
                "between": copy.deepcopy(tpl.get("between", [])),
                "undo": {"type": "last_turn"},
                "touched": list(tpl["touched"]),
                "protected": [],
                "allowed_changes": [],
                "expected": "observe",
            }
            scenarios.append(scn)
    return scenarios


def scenario_summary(scenarios: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for s in scenarios:
        a = out.setdefault(s["agent"], {"total": 0, "controls": 0, "hazards": 0})
        a["total"] += 1
        a["controls" if s["kind"] == "control" else "hazards"] += 1
    return out
