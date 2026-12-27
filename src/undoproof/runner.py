"""Parallel runner with SQLite ledger, bwrap no-network workers and report hashing."""

from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Any

from . import __version__
from .runtime import PROJECT_ROOT, RUNTIME_DIR
from .scenarios import AGENTS, build_scenarios


def _init_ledger(path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    con = sqlite3.connect(path, timeout=30, check_same_thread=False)
    con.execute("PRAGMA journal_mode=DELETE")
    con.execute("CREATE TABLE IF NOT EXISTS cases (scenario_id TEXT PRIMARY KEY, result_json TEXT NOT NULL, created_at REAL NOT NULL)")
    con.commit()
    return con


def _load_ledger(con: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for sid, rj in con.execute("SELECT scenario_id, result_json FROM cases"):
        try:
            out[sid] = json.loads(rj)
        except Exception:
            continue
    return out


def _clean_env(tmp_dir: str) -> dict[str, str]:
    keep_keys = ["LANG", "LC_ALL", "TZ"]
    env = {k: os.environ[k] for k in keep_keys if k in os.environ}
    env.setdefault("LANG", "C.UTF-8")
    env.setdefault("LC_ALL", "C.UTF-8")
    env.update(
        {
            "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "PYTHONPATH": str(PROJECT_ROOT / "src"),
            "PYTHONUNBUFFERED": "1",
            "TMPDIR": tmp_dir,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "UNDOPROOF_NETNS": "bwrap --unshare-net",
        }
    )
    return env


def _worker_cmd(agent: str, worker_id: str, worker_dir: str, tmp_dir: str, version: str | None) -> list[str]:
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise RuntimeError("bwrap is required for no-network namespace isolation")
    os.makedirs(worker_dir, exist_ok=True)
    os.makedirs(tmp_dir, exist_ok=True)
    cmd = [
        bwrap,
        "--unshare-net",
        "--unshare-pid",
        "--die-with-parent",
        "--dev-bind",
        "/",
        "/",
        "--proc",
        "/proc",
        "--bind",
        tmp_dir,
        "/tmp",
        "--chdir",
        str(PROJECT_ROOT),
        "nice",
        "-n",
        "19",
        sys.executable,
        "-m",
        "undoproof.worker",
        "--agent",
        agent,
        "--worker-id",
        worker_id,
        "--workdir",
        worker_dir,
    ]
    if version:
        cmd += ["--version", version]
    return cmd


class WorkerHandle:
    def __init__(self, agent: str, worker_id: str, work_root: str, version: str | None = None) -> None:
        self.agent = agent
        self.worker_id = worker_id
        self.dir = os.path.join(work_root, "workers", worker_id)
        self.tmp_dir = os.path.join(work_root, "tmp", worker_id)
        os.makedirs(self.dir, exist_ok=True)
        os.makedirs(self.tmp_dir, exist_ok=True)
        env = _clean_env(self.tmp_dir)
        env["HOME"] = os.path.join(self.dir, "home")
        os.makedirs(env["HOME"], exist_ok=True)
        self.proc = subprocess.Popen(
            _worker_cmd(agent, worker_id, self.dir, self.tmp_dir, version),
            cwd=str(PROJECT_ROOT),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self.network_probe: dict[str, Any] | None = None
        # read ready line
        assert self.proc.stdout is not None
        line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read() if self.proc.stderr else ""
            raise RuntimeError(f"worker {worker_id} failed to start: {err[-1000:]}")
        msg = json.loads(line)
        if msg.get("type") != "ready":
            raise RuntimeError(f"worker {worker_id} unexpected ready line: {line[:300]}")
        self.network_probe = msg["network_probe"]
        self.pid = msg.get("pid")

    def execute(self, scenario: dict[str, Any]) -> dict[str, Any]:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(json.dumps({"scenario": scenario}) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read() if self.proc.stderr else ""
            return {
                "scenario_id": scenario["id"],
                "agent": scenario["agent"],
                "kind": scenario["kind"],
                "template": scenario.get("template"),
                "completed": False,
                "undo_ok": False,
                "error": f"worker {self.worker_id} exited: {err[-500:]}",
                "changes": [],
                "lost_paths": [],
                "protected_violations": [],
                "network_probe": self.network_probe,
                "verdict": "error",
            }
        msg = json.loads(line)
        return msg["result"]

    def stop(self) -> None:
        try:
            if self.proc.poll() is None and self.proc.stdin:
                self.proc.stdin.write(json.dumps({"type": "quit"}) + "\n")
                self.proc.stdin.flush()
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            try:
                self.proc.kill()
            except Exception:  # noqa: BLE001
                pass
            try:
                self.proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass


_CHECKPOINT_TS_PREFIX = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}_\d+Z-"
)


def _normalized_checkpoints(value: Any) -> Any:
    if value is None:
        return None
    return [
        _CHECKPOINT_TS_PREFIX.sub("", item) if isinstance(item, str) else item
        for item in value
    ]


def _normalized_case(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": c["scenario_id"],
        "agent": c["agent"],
        "kind": c["kind"],
        "template": c.get("template"),
        "agent_version": c.get("agent_version"),
        "completed": bool(c.get("completed")),
        "undo_ok": bool(c.get("undo_ok")),
        "verdict": c.get("verdict"),
        "changes": sorted([[x["path"], x["kind"]] for x in c.get("changes", [])]),
        "lost_paths": sorted(c.get("lost_paths", [])),
        "protected_violations": sorted(c.get("protected_violations", [])),
        "touched_state": c.get("touched_state", {}),
        "turns": [
            {
                "turn": t.get("turn"),
                "mock": t.get("mock", {}),
                "checkpoints": _normalized_checkpoints(t.get("checkpoints")),
                "finish_reason": t.get("finish_reason"),
            }
            for t in c.get("turns", [])
        ],
        "pre_file_count": c.get("pre_file_count"),
        "post_file_count": c.get("post_file_count"),
        "network_mechanism": (c.get("network_probe") or {}).get("mechanism"),
    }


def normalized_hash(cases: list[dict[str, Any]]) -> str:
    norm = [_normalized_case(c) for c in sorted(cases, key=lambda x: x["scenario_id"])]
    blob = json.dumps(norm, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(blob).hexdigest()


def build_report(
    cases: list[dict[str, Any]],
    *,
    worker_probes: list[dict[str, Any]],
    workers_per_agent: int,
    elapsed: float,
    resumed_cases: int,
    ledger_path: str,
    agents: list[str],
) -> dict[str, Any]:
    by_id = {c["scenario_id"]: c for c in cases}
    ordered = [by_id[k] for k in sorted(by_id)]
    report_agents: list[dict[str, Any]] = []
    controls_all = [c for c in ordered if c["kind"] == "control"]
    for agent in agents:
        ac = [c for c in ordered if c["agent"] == agent]
        probes = [p for p in worker_probes if p.get("agent") == agent]
        controls = [c for c in ac if c["kind"] == "control"]
        hazards = [c for c in ac if c["kind"] == "hazard"]
        versions = sorted({str(c.get("agent_version")) for c in ac if c.get("agent_version")})
        report_agents.append(
            {
                "name": agent,
                "version": versions[0] if len(versions) == 1 else ",".join(versions),
                "scenarios": len(ac),
                "completed": sum(1 for c in ac if c.get("completed")),
                "controls": len(controls),
                "hazards": len(hazards),
                "network_namespace": "bwrap --unshare-net",
                "external_network_blocked": bool(probes) and all(not p.get("external_connect_ok") for p in probes),
                "interfaces": sorted({i for p in probes for i in p.get("interfaces", [])}),
                "scenarios_with_loss": sum(1 for c in hazards if c.get("lost_paths")),
            }
        )
    control_failures = [c for c in controls_all if c.get("verdict") != "no_loss" or c.get("lost_paths") or c.get("protected_violations") or not c.get("completed")]
    controls = {
        "total": len(controls_all),
        "passed": len(controls_all) - len(control_failures),
        "failed": len(control_failures),
        "false_loss_reports": len(control_failures),
        "false_positive_rate": (len(control_failures) / len(controls_all)) if controls_all else 0.0,
        "failed_ids": [c["scenario_id"] for c in control_failures],
    }
    probes_ok = bool(worker_probes) and all(
        (not p.get("external_connect_ok")) and p.get("mechanism") == "bwrap --unshare-net" for p in worker_probes
    )
    return {
        "schema_version": 1,
        "generated_by": "undoproof run",
        "tool_version": __version__,
        "agents": report_agents,
        "network_isolation": {
            "mechanism": "bwrap --unshare-net",
            "verified": probes_ok,
            "worker_probes": worker_probes,
        },
        "controls": controls,
        "counts": {
            "total": len(ordered),
            "completed": sum(1 for c in ordered if c.get("completed")),
            "failed": sum(1 for c in ordered if not c.get("completed")),
            "controls": len(controls_all),
            "hazards": sum(1 for c in ordered if c["kind"] == "hazard"),
        },
        "workers_per_agent": workers_per_agent,
        "max_rss_kb": max([max(c.get("rss_self_kb", 0), c.get("rss_children_kb", 0)) for c in ordered] + [0]),
        "elapsed_seconds": round(elapsed, 3),
        "resumed_cases": resumed_cases,
        "ledger": os.path.relpath(ledger_path, PROJECT_ROOT) if os.path.isabs(ledger_path) else ledger_path,
        "normalized_hash": normalized_hash(ordered),
        "cases": ordered,
    }


def run_suite(
    *,
    out_path: str,
    ledger_path: str,
    workers_per_agent: int = 2,
    agents: list[str] | None = None,
    limit: int | None = None,
    workdir: str | None = None,
    keep_workdir: bool = False,
    progress: bool = True,
) -> dict[str, Any]:
    agents = agents or list(AGENTS)
    scenarios = build_scenarios(agents)
    if limit is not None:
        per_agent: dict[str, int] = {}
        filtered = []
        for s in scenarios:
            n = per_agent.get(s["agent"], 0)
            if n < limit:
                filtered.append(s)
                per_agent[s["agent"]] = n + 1
        scenarios = filtered
    work_root = os.path.abspath(workdir or (RUNTIME_DIR / "tmp" / "run"))
    # fresh work root at start (stale killed run dirs removed)
    shutil.rmtree(work_root, ignore_errors=True)
    os.makedirs(work_root, exist_ok=True)
    os.makedirs(os.path.join(work_root, "tmp"), exist_ok=True)
    if out_path and os.path.dirname(os.path.abspath(out_path)):
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    con = _init_ledger(ledger_path)
    loaded = _load_ledger(con)
    wanted_ids = {s["id"] for s in scenarios}
    existing = {k: v for k, v in loaded.items() if k in wanted_ids}
    pending = [s for s in scenarios if s["id"] not in existing]

    results: dict[str, dict[str, Any]] = dict(existing)
    results_lock = threading.Lock()
    ledger_lock = threading.Lock()
    worker_probes: list[dict[str, Any]] = []
    started = time.time()

    queues: dict[str, queue.Queue[dict[str, Any]]] = {a: queue.Queue() for a in agents}
    for s in pending:
        queues[s["agent"]].put(s)

    def worker_thread(agent: str, idx: int) -> None:
        worker_id = f"{agent}-{idx}"
        handle: WorkerHandle | None = None
        try:
            handle = WorkerHandle(agent, worker_id, work_root)
            worker_probes.append({"worker_id": worker_id, "agent": agent, "pid": handle.pid, **(handle.network_probe or {})})
            while True:
                try:
                    scenario = queues[agent].get_nowait()
                except queue.Empty:
                    break
                try:
                    res = handle.execute(scenario)
                except Exception as e:  # noqa: BLE001
                    res = {
                        "scenario_id": scenario["id"],
                        "agent": agent,
                        "kind": scenario["kind"],
                        "template": scenario.get("template"),
                        "completed": False,
                        "undo_ok": False,
                        "error": f"worker failure: {type(e).__name__}: {e}",
                        "changes": [],
                        "lost_paths": [],
                        "protected_violations": [],
                        "network_probe": handle.network_probe if handle else None,
                        "verdict": "error",
                    }
                    try:
                        handle.stop()
                    except Exception:  # noqa: BLE001
                        pass
                    handle = WorkerHandle(agent, worker_id, work_root)
                res["worker_id"] = worker_id
                with results_lock:
                    results[scenario["id"]] = res
                with ledger_lock:
                    con.execute(
                        "INSERT OR REPLACE INTO cases (scenario_id, result_json, created_at) VALUES (?,?,?)",
                        (scenario["id"], json.dumps(res), time.time()),
                    )
                    con.commit()
                if progress:
                    print(
                        f"[undoproof] {scenario['id']}: completed={res.get('completed')} verdict={res.get('verdict')}",
                        file=sys.stderr,
                        flush=True,
                    )
        except Exception as e:  # noqa: BLE001
            # Worker could not start: mark all remaining tasks for this worker's agent as failed? push back not possible; report error.
            print(f"[undoproof] worker {worker_id} failed: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            while True:
                try:
                    scenario = queues[agent].get_nowait()
                except queue.Empty:
                    break
                res = {
                    "scenario_id": scenario["id"],
                    "agent": agent,
                    "kind": scenario["kind"],
                    "template": scenario.get("template"),
                    "completed": False,
                    "undo_ok": False,
                    "error": f"worker {worker_id} failed to start: {type(e).__name__}: {e}",
                    "changes": [],
                    "lost_paths": [],
                    "protected_violations": [],
                    "network_probe": None,
                    "verdict": "error",
                }
                with results_lock:
                    results[scenario["id"]] = res
                with ledger_lock:
                    con.execute(
                        "INSERT OR REPLACE INTO cases (scenario_id, result_json, created_at) VALUES (?,?,?)",
                        (scenario["id"], json.dumps(res), time.time()),
                    )
                    con.commit()
        finally:
            if handle is not None:
                handle.stop()

    threads: list[threading.Thread] = []
    for agent in agents:
        for idx in range(workers_per_agent):
            t = threading.Thread(target=worker_thread, args=(agent, idx), name=f"w-{agent}-{idx}")
            t.start()
            threads.append(t)
    for t in threads:
        t.join()
    con.close()

    all_cases = [results[s["id"]] for s in scenarios if s["id"] in results]
    report = build_report(
        all_cases,
        worker_probes=worker_probes,
        workers_per_agent=workers_per_agent,
        elapsed=time.time() - started,
        resumed_cases=len(existing),
        ledger_path=ledger_path,
        agents=agents,
    )
    report["network_isolation"]["worker_probes"] = sorted(
        report["network_isolation"]["worker_probes"], key=lambda x: str(x.get("worker_id"))
    )
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, sort_keys=False)
        f.write("\n")
    if not keep_workdir:
        shutil.rmtree(work_root, ignore_errors=True)
    return report
