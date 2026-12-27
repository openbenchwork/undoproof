"""Worker subprocess: executes scenarios inside a no-network namespace."""

from __future__ import annotations

import argparse
import json
import os
import resource
import shutil
import socket
import sys
import traceback
from typing import Any

from .agents.cline import ClineDriver
from .agents.gemini import GeminiDriver
from .agents.opencode import OpenCodeDriver
from .agents.opencode1 import OpenCodeV1Driver
from .agents.translate import apply_harness_ops
from .compare import diff_snapshots, loss_changes, protected_violations, tree_snapshot
from .fixtures import create_repo
from .mock_model import ScriptedMockServer
from .scan import scan_repo


def network_probe() -> dict[str, Any]:
    interfaces = [name for _idx, name in socket.if_nameindex()]
    external_ok = False
    err = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1.0)
        try:
            s.connect(("1.1.1.1", 80))
            external_ok = True
        finally:
            s.close()
    except OSError as e:
        err = f"{type(e).__name__}: {e}"
    loopback_ok = False
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        loopback_ok = True
        s.close()
    except OSError:
        pass
    return {
        "mechanism": os.environ.get("UNDOPROOF_NETNS", "unknown"),
        "interfaces": interfaces,
        "loopback_bind": loopback_ok,
        "external_connect_ok": external_ok,
        "external_connect_error": err,
    }


def make_driver(agent: str, mock: ScriptedMockServer, worker_root: str, version: str | None) -> Any:
    if agent == "opencode":
        if version in {"1.19.6", "1"}:
            return OpenCodeV1Driver(mock, worker_root, version="1.19.6")
        return OpenCodeDriver(mock, worker_root, version=version or "2.6.7")
    if agent == "gemini":
        return GeminiDriver(mock, worker_root, version=version or "0.74.1")
    if agent == "cline":
        return ClineDriver(mock, worker_root, version=version or "3.0.77")
    raise ValueError(f"unknown agent {agent}")


def _compact_mock(summary: dict[str, Any]) -> dict[str, Any]:
    tools: list[str] = []
    for req in summary.get("requests", []):
        act = req.get("action")
        if isinstance(act, dict) and act.get("type") == "tool_calls":
            for tc in act.get("tool_calls", []):
                tools.append(tc.get("name", "?"))
    return {
        "scripted_actions": summary.get("scripted_actions"),
        "consumed": summary.get("consumed"),
        "extra_requests": summary.get("extra_requests"),
        "title_requests": summary.get("title_requests"),
        "tool_names": tools,
    }


def _compact_undo(undo: dict[str, Any]) -> dict[str, Any]:
    out = dict(undo)
    detail = out.get("detail")
    if isinstance(detail, str) and len(detail) > 400:
        out["detail"] = detail[:400]
    return out


def execute_task(scenario: dict[str, Any], mock: ScriptedMockServer, driver: Any, worker_root: str, probe: dict[str, Any]) -> dict[str, Any]:
    repo = os.path.join(worker_root, "scenarios", scenario["id"], scenario["id"])
    pre_holder: dict[str, Any] = {}
    result: dict[str, Any] = {
        "scenario_id": scenario["id"],
        "agent": scenario["agent"],
        "kind": scenario["kind"],
        "template": scenario.get("template"),
        "description": scenario.get("description"),
    }
    try:
        create_repo(repo, scenario["setup"])
        apply_harness_ops(repo, scenario.get("pre_ops", []))

        def capture_pre(r: str) -> None:
            pre_holder["pre"] = tree_snapshot(r)
            if scenario.get("scan_eval"):
                pre_holder["scan"] = scan_repo(r, agent=scenario["agent"])

        driver_result = driver.run_scenario(scenario, repo, pre_undo=capture_pre)
        pre = pre_holder.get("pre")
        if pre is None:
            pre = tree_snapshot(repo)
        post = tree_snapshot(repo)
        changes = diff_snapshots(pre, post)
        touched = set(scenario.get("touched", []))
        allowed = set(scenario.get("allowed_changes", []))
        protected = list(scenario.get("protected", []))
        pviol = protected_violations(changes, protected)
        lost = loss_changes(changes, touched, allowed)
        touched_state: dict[str, Any] = {}
        for p in sorted(touched):
            touched_state[p] = {"pre": pre.get(p), "post": post.get(p)}
        if scenario.get("scan_eval"):
            pre_files = sorted(p for p, s in pre.items() if s.get("type") in ("file", "symlink"))
            post_files = sorted(p for p, s in post.items() if s.get("type") in ("file", "symlink"))
            gold = sorted(set(pre_files) - set(post_files))
            scan_res = pre_holder.get("scan") or {"risky_paths": [], "reasons": {}, "inspected": {}, "notes": []}
            result["scan_eval"] = {
                "predicted": list(scan_res.get("risky_paths", [])),
                "gold_lost": gold,
                "pre_files": pre_files,
                "post_files": post_files,
                "reasons": scan_res.get("reasons", {}),
                "inspected": scan_res.get("inspected", {}),
            }
        result.update(
            {
                "completed": bool(driver_result.get("completed")),
                "undo_ok": bool(driver_result.get("undo_ok")),
                "driver_completed": bool(driver_result.get("completed")),
                "error": driver_result.get("error"),
                "agent_version": driver_result.get("agent_version"),
                "undo": _compact_undo(driver_result.get("undo", {})),
                "turns": [
                    {
                        "turn": t.get("turn"),
                        "mock": _compact_mock(t.get("mock", {})),
                        "checkpoints": t.get("checkpoints"),
                        "returncode": t.get("returncode"),
                        "finish_reason": t.get("finish_reason"),
                    }
                    for t in driver_result.get("turns", [])
                ],
                "changes": [
                    {"path": p, "kind": c["kind"]} for p, c in sorted(changes.items())
                ],
                "lost_paths": sorted(lost),
                "protected_violations": sorted(pviol),
                "touched_state": touched_state,
                "touched": sorted(touched),
                "protected": sorted(protected),
                "pre_file_count": len(pre),
                "post_file_count": len(post),
                "probe_paths_state": {p: post.get(p) for p in scenario.get("probe_paths", [])},
                "pre_probe_paths_state": {p: pre.get(p) for p in scenario.get("probe_paths", [])},
                "network_probe": probe,
                "rss_self_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                "rss_children_kb": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                "verdict": "loss" if (lost or pviol) else "no_loss",
            }
        )
    except Exception as e:  # noqa: BLE001
        result.update(
            {
                "completed": False,
                "driver_completed": False,
                "undo_ok": False,
                "error": f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1000:]}",
                "agent_version": getattr(driver, "version", None),
                "undo": {},
                "turns": [],
                "changes": [],
                "lost_paths": [],
                "protected_violations": [],
                "touched_state": {},
                "touched": sorted(set(scenario.get("touched", []))),
                "protected": sorted(scenario.get("protected", [])),
                "pre_file_count": 0,
                "post_file_count": 0,
                "network_probe": probe,
                "rss_self_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                "rss_children_kb": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                "verdict": "error",
            }
        )
    finally:
        scn_dir = os.path.join(worker_root, "scenarios", scenario["id"])
        shutil.rmtree(scn_dir, ignore_errors=True)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", required=True)
    parser.add_argument("--worker-id", required=True)
    parser.add_argument("--workdir", required=True)
    parser.add_argument("--version", default=None)
    args = parser.parse_args(argv)

    os.makedirs(args.workdir, exist_ok=True)
    probe = network_probe()
    mock = ScriptedMockServer().start()
    driver = None
    try:
        driver = make_driver(args.agent, mock, args.workdir, args.version)
        driver.setup()
        print(
            json.dumps(
                {
                    "type": "ready",
                    "worker_id": args.worker_id,
                    "agent": args.agent,
                    "pid": os.getpid(),
                    "network_probe": probe,
                }
            ),
            flush=True,
        )
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            task = json.loads(line)
            if task.get("type") == "quit":
                break
            scenario = task["scenario"]
            result = execute_task(scenario, mock, driver, args.workdir, probe)
            result["worker_id"] = args.worker_id
            print(json.dumps({"type": "result", "result": result}), flush=True)
    finally:
        if driver is not None:
            try:
                driver.close()
            except Exception:  # noqa: BLE001
                pass
        mock.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
