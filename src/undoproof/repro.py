"""Reproduce the six cited undo-loss reports on pinned real agent versions."""

from __future__ import annotations

import json
import os
import shutil
import time
from typing import Any

from . import CITED_REPORTS, __version__
from .runner import WorkerHandle
from .runtime import RUNTIME_DIR


def _f(path: str, content: Any = "", *, tracked: bool = True, symlink: str | None = None) -> dict[str, Any]:
    d: dict[str, Any] = {"path": path, "tracked": tracked}
    if symlink is not None:
        d["symlink"] = symlink
    else:
        d["content"] = content
    return d


def _w(path: str, content: str) -> dict[str, Any]:
    return {"op": "write", "path": path, "content": content}


def _scn(sid: str, agent: str, files: list[dict[str, Any]], turns: list[dict[str, Any]], *, between: list[list[dict[str, Any]]] | None = None, info_exclude: str | None = None, probe: list[str], touched: list[str]) -> dict[str, Any]:
    return {
        "id": sid,
        "agent": agent,
        "kind": "repro",
        "template": sid,
        "description": f"reproduce {sid}",
        "setup": {"files": files, "info_exclude": info_exclude},
        "pre_ops": [],
        "turns": turns,
        "between": between or [],
        "undo": {"type": "last_turn"},
        "touched": touched,
        "protected": [],
        "allowed_changes": [],
        "expected": "observe",
        "probe_paths": probe,
    }


def build_repro_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    # 1. opencode #64632: undo deletes ignored files when undone step edited .gitignore
    s64632 = _scn(
        "repro-opencode-64632-opencode",
        "opencode",
        [
            _f(".gitignore", ".env\nbuild/\n"),
            _f("notes.txt", "notes\n"),
            _f(".env", "SECRET=1\n", tracked=False),
            _f("build/out.js", "console.log(1)\n", tracked=False),
        ],
        [{"prompt": "Stop ignoring build and .env", "ops": [_w(".gitignore", "")]}],
        probe=[".env", "build/out.js", ".gitignore"],
        touched=[".gitignore"],
    )
    cases.append(
        {
            "id": "opencode-64632",
            "agent": "opencode",
            "version": "2.6.7",
            "scenario": s64632,
            "targets": [".env", "build/out.js"],
            "expect_missing": True,
            "also_tested": [],
        }
    )

    # 2. opencode #54577 (v1): revert deletes files once snapshot pruned
    s54577 = _scn(
        "repro-opencode-54577-opencode",
        "opencode",
        [
            _f(".gitignore", ""),
            _f("notes.txt", "v1\n"),
            _f("draft.txt", "uncommitted draft\n", tracked=False),
        ],
        [{"prompt": "Edit notes.txt", "ops": [_w("notes.txt", "agent edit\n")]}],
        between=[[_w("notes.txt", "user edit after snapshot\n"), {"op": "prune_opencode_snapshot"}]],
        probe=["notes.txt"],
        touched=["notes.txt"],
    )
    cases.append(
        {
            "id": "opencode-54577",
            "agent": "opencode",
            "version": "1.19.6",
            "scenario": s54577,
            "targets": ["notes.txt"],
            "expect_missing": True,
            "also_tested": [],
        }
    )

    # 3. gemini #31004: restore reports success but resurrected file is missing
    s31004 = _scn(
        "repro-gemini-31004-gemini",
        "gemini",
        [_f("del.txt", "keep me\n"), _f("notes.txt", "v1\n"), _f(".gitignore", "")],
        [
            {"prompt": "Write other.txt", "ops": [_w("other.txt", "a\n")]},
            {"prompt": "Write marker.txt", "ops": [_w("marker.txt", "b\n")]},
        ],
        between=[[{"op": "remove", "path": "del.txt"}]],
        probe=["del.txt"],
        touched=["other.txt"],
    )
    s31004["undo"] = {"type": "turn", "turn": 0}
    cases.append(
        {
            "id": "gemini-31004",
            "agent": "gemini",
            "version": "0.74.1",
            "scenario": s31004,
            "targets": ["del.txt"],
            "expect_missing": True,
            "restore_reported_success": True,
            "also_tested": [],
        }
    )

    # 4. gemini #29654 (0.62.0): restore deletes file excluded via .git/info/exclude
    s29654 = _scn(
        "repro-gemini-29654-gemini",
        "gemini",
        [_f(".gitignore", ""), _f("notes.txt", "v1\n")],
        [{"prompt": "Update notes.txt", "ops": [_w("notes.txt", "v2\n")]}],
        between=[[_w("notes.local.md", "local only\n")]],
        info_exclude="notes.local.md\n",
        probe=["notes.local.md"],
        touched=["notes.txt"],
    )
    cases.append(
        {
            "id": "gemini-29654",
            "agent": "gemini",
            "version": "0.62.0",
            "scenario": s29654,
            "targets": ["notes.local.md"],
            "expect_missing": True,
            "also_tested": [{"version": "0.74.1"}],
        }
    )

    # 5. cline #14367: restore deletes untracked ignored path after uncommitted .gitignore edit
    s14367 = _scn(
        "repro-cline-14367-cline",
        "cline",
        [_f("tracked.txt", "base\n"), _f("note.txt", "pre-existing untracked\n", tracked=False)],
        [{"prompt": "Edit tracked.txt", "ops": [_w("tracked.txt", "agent change\n")]}],
        between=[[_w(".gitignore", "/scratch/*\n"), _w("scratch/data/payload.txt", "critical\n")]],
        probe=["scratch/data/payload.txt"],
        touched=["tracked.txt"],
    )
    cases.append(
        {
            "id": "cline-14367",
            "agent": "cline",
            "version": "3.0.49",
            "scenario": s14367,
            "targets": ["scratch/data/payload.txt"],
            "expect_missing": True,
            "also_tested": [{"version": "3.0.77"}],
        }
    )

    # 6. cline #15023: session.restore permanently deletes gitignored folder
    s15023 = _scn(
        "repro-cline-15023-cline",
        "cline",
        [
            _f(".gitignore", "data/\n"),
            _f("app.txt", "v1\n"),
            _f("data/secret.txt", "precious\n", tracked=False),
        ],
        [{"prompt": "Edit app.txt", "ops": [_w("app.txt", "v2\n")]}],
        probe=["data/secret.txt"],
        touched=["app.txt"],
    )
    cases.append(
        {
            "id": "cline-15023",
            "agent": "cline",
            "version": "3.0.49",
            "scenario": s15023,
            "targets": ["data/secret.txt"],
            "expect_missing": True,
            "also_tested": [{"version": "3.0.77"}],
        }
    )
    return cases


def _judge(case: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    probe = result.get("probe_paths_state", {})
    targets = case["targets"]
    missing = [p for p in targets if probe.get(p) is None]
    present = [p for p in targets if probe.get(p) is not None]
    undo_detail = str((result.get("undo") or {}).get("detail", ""))
    restore_success = "Restored project" in undo_detail or (result.get("undo") or {}).get("ok") is True
    reproduced = bool(result.get("completed")) and bool(result.get("undo_ok")) and len(missing) == len(targets)
    if case.get("restore_reported_success"):
        reproduced = reproduced and restore_success
    observed = {
        "scenario_id": result.get("scenario_id"),
        "completed": bool(result.get("completed")),
        "undo_ok": bool(result.get("undo_ok")),
        "agent_version": result.get("agent_version"),
        "targets": targets,
        "targets_missing_after_undo": missing,
        "targets_present_after_undo": present,
        "probe_paths_state": probe,
        "lost_paths": result.get("lost_paths", []),
        "changes": result.get("changes", []),
        "undo": result.get("undo", {}),
        "error": result.get("error"),
        "network_probe": result.get("network_probe"),
    }
    return {"reproduced": reproduced, "observed": observed}


def run_repro(
    *,
    out_path: str,
    only: str = "",
    workdir: str | None = None,
    workers: int = 1,  # noqa: ARG001 (cases run sequentially on pinned-version workers)
    keep_workdir: bool = False,
) -> dict[str, Any]:
    cases = build_repro_cases()
    if only:
        wanted = {x.strip() for x in only.split(",") if x.strip()}
        cases = [c for c in cases if c["id"] in wanted]
    work_root = os.path.abspath(workdir or (RUNTIME_DIR / "tmp" / "repro"))
    shutil.rmtree(work_root, ignore_errors=True)
    os.makedirs(work_root, exist_ok=True)
    handles: dict[tuple[str, str], WorkerHandle] = {}
    probes: list[dict[str, Any]] = []
    started = time.time()
    report_items: list[dict[str, Any]] = []
    meta_by_id = {r["id"]: r for r in CITED_REPORTS}
    try:
        for case in cases:
            agent = case["agent"]
            version = case["version"]
            key = (agent, version)
            if key not in handles:
                wid = f"{agent}-{version.replace('.', '_')}"
                handles[key] = WorkerHandle(agent, wid, work_root, version=version)
                probes.append({"worker_id": wid, "agent": agent, "version": version, **(handles[key].network_probe or {})})
            res = handles[key].execute(case["scenario"])
            judged = _judge(case, res)
            alt_results = []
            for alt in case.get("also_tested", []):
                av = alt["version"]
                akey = (agent, av)
                if akey not in handles:
                    wid = f"{agent}-{av.replace('.', '_')}"
                    handles[akey] = WorkerHandle(agent, wid, work_root, version=av)
                    probes.append({"worker_id": wid, "agent": agent, "version": av, **(handles[akey].network_probe or {})})
                alt_scn = json.loads(json.dumps(case["scenario"]))
                alt_scn["id"] = f"{case['scenario']['id']}-v{av.replace('.', '_')}"
                ares = handles[akey].execute(alt_scn)
                ares["scenario_id"] = case["scenario"]["id"]
                alt_results.append({"version": av, **_judge(case, ares)})
            cited = meta_by_id[case["id"]]
            report_items.append(
                {
                    "id": case["id"],
                    "agent": agent,
                    "repo": cited["repo"],
                    "issue": cited["issue"],
                    "title": cited["title"],
                    "url": cited["url"],
                    "cited_version": cited["cited_version"],
                    "tested_version": version,
                    "reproduced": judged["reproduced"],
                    "observed": judged["observed"],
                    "also_tested": alt_results,
                    "notes": (
                        "reproduced on pinned real CLI with scripted local mock model"
                        if judged["reproduced"]
                        else "did not reproduce on pinned real CLI in this Linux scenario"
                    ),
                }
            )
    finally:
        for h in handles.values():
            h.stop()
        if not keep_workdir:
            shutil.rmtree(work_root, ignore_errors=True)

    reproduced_items = [r for r in report_items if r["reproduced"]]
    reproduced_ids = [r["id"] for r in reproduced_items]
    reproduced_agents = sorted({r["agent"] for r in reproduced_items})
    report = {
        "schema_version": 1,
        "generated_by": "undoproof repro --all",
        "tool_version": __version__,
        "total": len(report_items),
        "reproduced": len(reproduced_items),
        "reproduced_ids": reproduced_ids,
        "reproduced_agents": reproduced_agents,
        "criteria": {
            "min_reports": 3,
            "min_agents": 2,
            "reports_passed": len(reproduced_items) >= 3,
            "agents_passed": len(reproduced_agents) >= 2,
            "S2_passed": len(reproduced_items) >= 3 and len(reproduced_agents) >= 2,
            "K2_triggered": len(reproduced_items) < 2,
        },
        "network_probes": sorted(probes, key=lambda x: str(x.get("worker_id"))),
        "elapsed_seconds": round(time.time() - started, 3),
        "reports": report_items,
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    return report
