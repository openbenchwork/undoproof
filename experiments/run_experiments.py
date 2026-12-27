#!/usr/bin/env python3
"""Regenerate all checked-in evidence reports from real runs.

Order:
  1. hash source baselines (canonical fixture source repos, reference clones, suite specs)
  2. reports/environment.json (pinned versions)
  3. reports/run_a.json  (full 120-scenario run)
  4. reports/run_b.json  (second independent full run)
  5. reports/run_resume.json + reports/reproducibility.json (SIGKILL mid-run, resume from SQLite ledger)
  6. reports/repro.json  (six cited reports on pinned real CLIs)
  7. reports/scan_eval.json (20 held-out repos, real undo vs scan)
  8. reports/source_integrity.json (verify source hashes unchanged)
  9. reports/hazard_matrix.json/.md
 10. reports/gate.json (experiments/check_gate.py)

Run with: uv run python experiments/run_experiments.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from undoproof.compare import tree_snapshot  # noqa: E402
from undoproof.fixtures import create_repo, git  # noqa: E402
from undoproof.repro import build_repro_cases  # noqa: E402
from undoproof.runtime import (  # noqa: E402
    CLINE_049_BIN,
    CLINE_077_BIN,
    GEMINI_062_BIN,
    GEMINI_074_BIN,
    NODE,
    OPENCODE_V1_BIN,
    OPENCODE_V2_BIN,
    RUNTIME_DIR,
)
from undoproof.scan_eval import build_scan_scenarios  # noqa: E402
from undoproof.scenarios import build_scenarios  # noqa: E402


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def repo_hash(repo: str) -> str:
    snap = json.dumps(tree_snapshot(repo), sort_keys=True, separators=(",", ":"))
    head = git(repo, "rev-parse", "HEAD", check=False).stdout.strip()
    status = git(repo, "status", "--porcelain=v1", "-z", check=False).stdout
    return sha256_text(json.dumps({"snapshot": sha256_text(snap), "head": head, "status": status}, sort_keys=True))


def clone_repo_hash(path: str) -> str:
    if not os.path.isdir(os.path.join(path, ".git")):
        return "MISSING"
    head = subprocess.run(["git", "-C", path, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    status = subprocess.run(["git", "-C", path, "status", "--porcelain=v1"], capture_output=True, text=True).stdout
    return sha256_text(json.dumps({"head": head, "status": status}, sort_keys=True))


def suite_spec_hash() -> str:
    payload = {
        "suite": build_scenarios(),
        "scan_eval": build_scan_scenarios(),
        "repro": [
            {
                "id": c["id"],
                "agent": c["agent"],
                "version": c["version"],
                "scenario": c["scenario"],
                "targets": c["targets"],
                "also_tested": c.get("also_tested", []),
            }
            for c in build_repro_cases()
        ],
    }
    return sha256_text(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def make_source_baselines() -> dict[str, str]:
    base = os.path.join(str(RUNTIME_DIR), "tmp", "source_repos")
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base, exist_ok=True)
    specs = {
        "source-mixed": {
            "files": [
                {"path": ".gitignore", "content": ".env\nbuild/\n"},
                {"path": "src.txt", "content": "v1\n"},
                {"path": "docs/readme.md", "content": "# fixture\n"},
                {"path": ".env", "content": "SECRET=fixture\n", "tracked": False},
                {"path": "build/out.js", "content": "out\n", "tracked": False},
            ]
        },
        "source-gitignore-edit": {
            "files": [
                {"path": ".gitignore", "content": ".env\nbuild/\n"},
                {"path": "notes.txt", "content": "notes\n"},
                {"path": ".env", "content": "SECRET=fixture\n", "tracked": False},
            ]
        },
        "source-untracked": {
            "files": [
                {"path": ".gitignore", "content": "*.log\n"},
                {"path": "src.txt", "content": "v1\n"},
                {"path": "draft.txt", "content": "draft\n", "tracked": False},
                {"path": "app.log", "content": "log\n", "tracked": False},
            ]
        },
    }
    out: dict[str, str] = {}
    for name, spec in specs.items():
        repo = os.path.join(base, name)
        create_repo(repo, spec)
        out[name] = repo_hash(repo)
    return out


def environment_report() -> dict[str, Any]:
    def run(cmd: list[str], env: dict[str, str] | None = None) -> str:
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=env).stdout.strip().splitlines()[0]
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    node_env = dict(os.environ)
    node_env["PATH"] = f"{NODE.parent}:{node_env.get('PATH', '')}"
    binaries = {
        "node": str(NODE),
        "opencode_v2": str(OPENCODE_V2_BIN),
        "opencode_v1": str(OPENCODE_V1_BIN),
        "gemini_0741": str(GEMINI_074_BIN),
        "gemini_0620": str(GEMINI_062_BIN),
        "cline_3077": str(CLINE_077_BIN),
        "cline_3049": str(CLINE_049_BIN),
    }
    out = {
        "schema_version": 1,
        "generated_by": "experiments/run_experiments.py",
        "os": run(["uname", "-a"]),
        "python": sys.version.split()[0],
        "git": run(["git", "--version"]),
        "bwrap": run(["bwrap", "--version"]),
        "node": run([str(NODE), "--version"]),
        "versions": {
            "opencode_v2": run([str(OPENCODE_V2_BIN), "--version"]),
            "opencode_v1": run([str(OPENCODE_V1_BIN), "--version"]),
            "gemini_0741": run([str(GEMINI_074_BIN), "--version"], env=node_env),
            "gemini_0620": run([str(GEMINI_062_BIN), "--version"], env=node_env),
            "cline_3077": run([str(CLINE_077_BIN), "--version"], env=node_env),
            "cline_3049": run([str(CLINE_049_BIN), "--version"], env=node_env),
        },
        "pins": {
            "node": "v24.24.0 (linux-x64)",
            "opencode_v2": "v2.6.7 GitHub release opencode-linux-x64.tar.gz",
            "opencode_v1": "v1.19.6 GitHub release opencode-linux-x64.tar.gz",
            "gemini_0741": "@google/gemini-cli@0.74.1 npm",
            "gemini_0620": "@google/gemini-cli@0.62.0 npm",
            "cline_3077": "cline@3.0.77 npm",
            "cline_3049": "cline@3.0.49 npm",
        },
        "binary_sha256": {k: sha256_file(v) if os.path.exists(v) else "MISSING" for k, v in binaries.items()},
    }
    return out


def run_cmd(cmd: list[str], log_path: str, timeout: int = 3600) -> tuple[int, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.path.join(ROOT, "src")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "w", encoding="utf-8") as logf:
        res = subprocess.run(cmd, cwd=ROOT, env=env, stdout=logf, stderr=subprocess.STDOUT, timeout=timeout)
    with open(log_path, encoding="utf-8", errors="replace") as f:
        tail = f.read()[-1500:]
    return res.returncode, tail


def ledger_count(path: str) -> int:
    if not os.path.exists(path):
        return 0
    try:
        con = sqlite3.connect(path, timeout=5)
        n = int(con.execute("SELECT COUNT(*) FROM cases").fetchone()[0])
        con.close()
        return n
    except Exception:  # noqa: BLE001
        return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers-per-agent", type=int, default=2)
    ap.add_argument("--skip-full-runs", action="store_true", help="reuse existing run_a.json/run_b.json/run_resume.json")
    args = ap.parse_args()

    reports = os.path.join(ROOT, "reports")
    logs = os.path.join(str(RUNTIME_DIR), "logs")
    ledgers = os.path.join(str(RUNTIME_DIR), "ledgers")
    os.makedirs(reports, exist_ok=True)
    os.makedirs(logs, exist_ok=True)
    os.makedirs(ledgers, exist_ok=True)
    py = sys.executable

    # Source baseline before
    source_before = make_source_baselines()
    upstream_paths = {
        "opencode2": os.path.join(str(RUNTIME_DIR), "src", "opencode2"),
        "opencode1": os.path.join(str(RUNTIME_DIR), "src", "opencode1"),
        "gemini": os.path.join(str(RUNTIME_DIR), "src", "gemini"),
        "cline": os.path.join(str(RUNTIME_DIR), "src", "cline"),
    }
    upstream_before = {k: clone_repo_hash(v) for k, v in upstream_paths.items()}
    specs_before = suite_spec_hash()
    with open(os.path.join(reports, "environment.json"), "w", encoding="utf-8") as f:
        json.dump(environment_report(), f, indent=2)
        f.write("\n")

    run_cmd([py, "-m", "undoproof", "run", "--out", os.path.join(reports, "run_a.json"), "--ledger", os.path.join(ledgers, "run_a.sqlite"), "--workers-per-agent", str(args.workers_per_agent)], os.path.join(logs, "run_a.log"))
    run_cmd([py, "-m", "undoproof", "run", "--out", os.path.join(reports, "run_b.json"), "--ledger", os.path.join(ledgers, "run_b.sqlite"), "--workers-per-agent", str(args.workers_per_agent)], os.path.join(logs, "run_b.log"))

    # Killed-and-resumed run
    resume_out = os.path.join(reports, "run_resume.json")
    resume_ledger = os.path.join(ledgers, "run_resume.sqlite")
    for p in (resume_out, resume_ledger):
        if os.path.exists(p):
            os.remove(p)
    env = dict(os.environ)
    env["PYTHONPATH"] = os.path.join(ROOT, "src")
    kill_target = 24
    kill_log = open(os.path.join(logs, "run_resume_killed.log"), "w", encoding="utf-8")
    proc = subprocess.Popen(
        [py, "-m", "undoproof", "run", "--out", resume_out, "--ledger", resume_ledger, "--workers-per-agent", str(args.workers_per_agent)],
        cwd=ROOT,
        env=env,
        stdout=kill_log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    killed_ledger_cases = 0
    killed = False
    deadline = time.time() + 900
    while time.time() < deadline:
        n = ledger_count(resume_ledger)
        if n >= kill_target and proc.poll() is None:
            killed_ledger_cases = n
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            killed = True
            break
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        pass
    kill_log.close()
    time.sleep(1.5)
    # if any child survived in the old process group, kill group again
    if killed:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            pass
    exit_code = proc.returncode
    killed_file_written = os.path.exists(resume_out)
    resumed_rc, resumed_tail = run_cmd(
        [py, "-m", "undoproof", "run", "--out", resume_out, "--ledger", resume_ledger, "--workers-per-agent", str(args.workers_per_agent)],
        os.path.join(logs, "run_resume_resumed.log"),
    )
    with open(resume_out, encoding="utf-8") as f:
        resume_report = json.load(f)
    with open(os.path.join(reports, "run_a.json"), encoding="utf-8") as f:
        run_a = json.load(f)
    with open(os.path.join(reports, "run_b.json"), encoding="utf-8") as f:
        run_b = json.load(f)
    reprod = {
        "schema_version": 1,
        "generated_by": "experiments/run_experiments.py",
        "run_a_normalized_hash": run_a.get("normalized_hash"),
        "run_b_normalized_hash": run_b.get("normalized_hash"),
        "run_resume_normalized_hash": resume_report.get("normalized_hash"),
        "two_full_runs_match": run_a.get("normalized_hash") == run_b.get("normalized_hash"),
        "resumed_matches": run_a.get("normalized_hash") == resume_report.get("normalized_hash"),
        "kill_and_resume": {
            "interrupted": bool(killed and not killed_file_written),
            "kill_signal": "SIGKILL",
            "kill_method": "SIGKILL to process group of `undoproof run` after ledger threshold",
            "kill_target_ledger_cases": kill_target,
            "killed_ledger_cases": killed_ledger_cases,
            "killed_exit_code": exit_code,
            "killed_report_written": killed_file_written,
            "resumed_cases": int(resume_report.get("resumed_cases", 0)),
            "resumed_exit_code": resumed_rc,
            "resumed_report_total_cases": int((resume_report.get("counts") or {}).get("total", 0)),
            "resumed_log_tail": resumed_tail[-500:],
        },
    }
    with open(os.path.join(reports, "reproducibility.json"), "w", encoding="utf-8") as f:
        json.dump(reprod, f, indent=2)
        f.write("\n")

    # Repro six cited reports
    run_cmd([py, "-m", "undoproof", "repro", "--all", "--out", os.path.join(reports, "repro.json")], os.path.join(logs, "repro.log"))
    # Scan eval 20 held-out repos
    run_cmd([py, os.path.join(ROOT, "experiments", "run_scan_eval.py"), "--out", os.path.join(reports, "scan_eval.json")], os.path.join(logs, "scan_eval.log"))

    # Source integrity after: hash the same source dirs in place (do not recreate)
    source_base = os.path.join(str(RUNTIME_DIR), "tmp", "source_repos")
    source_after = {k: repo_hash(os.path.join(source_base, k)) for k in source_before}
    upstream_after = {k: clone_repo_hash(v) for k, v in upstream_paths.items()}
    specs_after = suite_spec_hash()
    integrity = {
        "schema_version": 1,
        "generated_by": "experiments/run_experiments.py",
        "description": "Canonical fixture source repos, reference clones and scenario suite specs hashed before/after experiments; all scenario work happens in fresh disposable repos.",
        "source_repos": [
            {"repo": k, "path": os.path.join(".runtime/tmp/source_repos", k), "before_hash": source_before[k], "after_hash": source_after[k], "unchanged": source_before[k] == source_after[k]}
            for k in sorted(source_before)
        ],
        "upstream_source_repos": [
            {"repo": f"reference-clone:{k}", "path": os.path.relpath(v, ROOT), "before_hash": upstream_before[k], "after_hash": upstream_after[k], "unchanged": upstream_before[k] == upstream_after[k]}
            for k, v in upstream_paths.items()
        ],
        "suite_spec_hash_before": specs_before,
        "suite_spec_hash_after": specs_after,
        "all_unchanged": bool(
            all(source_before[k] == source_after[k] for k in source_before)
            and all(upstream_before[k] == upstream_after[k] for k in upstream_paths)
            and specs_before == specs_after
        ),
    }
    with open(os.path.join(reports, "source_integrity.json"), "w", encoding="utf-8") as f:
        json.dump(integrity, f, indent=2)
        f.write("\n")

    # Hazard matrix
    run_cmd([py, os.path.join(ROOT, "experiments", "build_hazard_matrix.py"), "--run", os.path.join(reports, "run_a.json"), "--repro", os.path.join(reports, "repro.json"), "--out-json", os.path.join(reports, "hazard_matrix.json"), "--out-md", os.path.join(reports, "hazard_matrix.md")], os.path.join(logs, "hazard_matrix.log"))
    # Gate
    rc, tail = run_cmd([py, os.path.join(ROOT, "experiments", "check_gate.py")], os.path.join(logs, "check_gate.log"))
    print(tail)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
