#!/usr/bin/env python3
"""Evaluate the pre-registered undoproof gate from real checked-in reports.

Usage:
  uv run python experiments/check_gate.py            # write reports/gate.json
  uv run python experiments/check_gate.py --check    # verify checked-in gate.json is fresh

All observed values are recomputed from reports produced by real runs
(reports/run_a.json, run_b.json, run_resume.json, repro.json, scan_eval.json,
source_integrity.json). Nothing is hardcoded to expected outcomes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from undoproof import CITED_REPORTS, __version__  # noqa: E402
from undoproof.runner import normalized_hash  # noqa: E402

REPORTS = os.path.join(ROOT, "reports")


def _load(name: str) -> dict[str, Any]:
    path = os.path.join(REPORTS, name)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _file_sha(name: str) -> str:
    path = os.path.join(REPORTS, name)
    if not os.path.exists(path):
        return "MISSING"
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def evaluate() -> dict[str, Any]:
    run_a = _load("run_a.json")
    run_b = _load("run_b.json")
    run_resume = _load("run_resume.json")
    repro = _load("repro.json")
    scan_eval = _load("scan_eval.json")
    reprod = _load("reproducibility.json")
    integrity = _load("source_integrity.json")

    # ---------- Recompute per-agent completion & offline drivability from cases ----------
    cases_a = run_a.get("cases", [])
    probes_a = (run_a.get("network_isolation") or {}).get("worker_probes", [])
    probe_by_agent: dict[str, list[dict[str, Any]]] = {}
    for p in probes_a:
        probe_by_agent.setdefault(str(p.get("agent")), []).append(p)

    def agent_offline(agent: str) -> bool:
        ps = probe_by_agent.get(agent, [])
        if not ps:
            return False
        return all(
            p.get("mechanism") == "bwrap --unshare-net"
            and p.get("external_connect_ok") is False
            and p.get("loopback_bind") is True
            and set(p.get("interfaces", [])) <= {"lo"}
            for p in ps
        )

    agent_rows: dict[str, dict[str, Any]] = {}
    for c in cases_a:
        a = str(c.get("agent"))
        row = agent_rows.setdefault(
            a, {"name": a, "completed": 0, "scenarios": 0, "controls": 0, "hazards": 0, "version": c.get("agent_version")}
        )
        row["scenarios"] += 1
        if c.get("completed"):
            row["completed"] += 1
        if c.get("kind") == "control":
            row["controls"] += 1
        elif c.get("kind") == "hazard":
            row["hazards"] += 1
    for a, row in agent_rows.items():
        row["network_namespace"] = "bwrap --unshare-net"
        row["external_network_blocked"] = agent_offline(a)
        row["interfaces"] = sorted({i for p in probe_by_agent.get(a, []) for i in p.get("interfaces", [])})
    report_agents = [agent_rows[k] for k in sorted(agent_rows)]
    qualifying_agents = [
        r["name"] for r in report_agents if r["completed"] >= 40 and r["external_network_blocked"] and r["network_namespace"] == "bwrap --unshare-net"
    ]
    s1_pass = len(qualifying_agents) >= 2
    s1_observed = {
        "qualifying_agents": len(qualifying_agents),
        "qualifying_agent_names": qualifying_agents,
        "agents": report_agents,
        "network_isolation_verified": bool((run_a.get("network_isolation") or {}).get("verified")),
        "run_a_total_scenarios": len(cases_a),
        "run_a_completed": sum(1 for c in cases_a if c.get("completed")),
    }

    # ---------- S2: reproduce cited reports across >=2 agents ----------
    cited_ids = {r["id"] for r in CITED_REPORTS}
    repro_reports = repro.get("reports", [])
    reported_ids = {r.get("id") for r in repro_reports}
    reproduced = [r for r in repro_reports if r.get("reproduced") is True and r.get("completed", True) is not False]
    # observed evidence check: require target observed missing after real undo
    valid_reproduced = []
    for r in reproduced:
        obs = r.get("observed") or {}
        if obs.get("completed") and obs.get("undo_ok") and obs.get("targets_missing_after_undo"):
            valid_reproduced.append(r)
    reproduced_ids = sorted({r["id"] for r in valid_reproduced})
    reproduced_agents = sorted({r["agent"] for r in valid_reproduced})
    s2_pass = len(reproduced_ids) >= 3 and len(reproduced_agents) >= 2 and reported_ids >= cited_ids
    s2_observed = {
        "cited_reports_checked": len(reported_ids & cited_ids),
        "cited_reports_expected": len(cited_ids),
        "reproduced": len(reproduced_ids),
        "reproduced_ids": reproduced_ids,
        "reproduced_agents": reproduced_agents,
        "not_reproduced_ids": sorted(cited_ids - set(reproduced_ids)),
    }

    # ---------- S3: controls false-positive rate ----------
    controls = [c for c in cases_a if c.get("kind") == "control"]
    control_failures = [
        c
        for c in controls
        if not c.get("completed")
        or not c.get("undo_ok")
        or c.get("verdict") != "no_loss"
        or bool(c.get("lost_paths"))
        or bool(c.get("protected_violations"))
    ]
    control_total = len(controls)
    fp_rate = (len(control_failures) / control_total) if control_total else 1.0
    s3_pass = control_total >= 50 and fp_rate <= 0.02
    s3_observed = {
        "controls_total": control_total,
        "controls_passed": control_total - len(control_failures),
        "false_loss_reports": len(control_failures),
        "false_positive_rate": round(fp_rate, 6),
        "failed_control_ids": [c["scenario_id"] for c in control_failures],
    }

    # ---------- S4: scan precision/recall recomputed from 20 held-out repos ----------
    scan_repos = scan_eval.get("repos", [])
    tp = fp = fn = 0
    scan_completed = 0
    for r in scan_repos:
        if r.get("completed") and r.get("undo_ok"):
            scan_completed += 1
        pred = set(r.get("predicted", []))
        gold = set(r.get("gold_lost", []))
        tp += len(pred & gold)
        fp += len(pred - gold)
        fn += len(gold - pred)
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    s4_pass = len(scan_repos) == 20 and scan_completed == 20 and precision >= 0.95 and recall >= 0.95
    s4_observed = {
        "held_out_repos": len(scan_repos),
        "completed_real_undo_repos": scan_completed,
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": round(precision, 6),
        "recall": round(recall, 6),
    }

    # ---------- S5: reproducibility (two full runs + killed-and-resumed) ----------
    hashes: dict[str, str] = {}
    recomputed_ok: dict[str, bool] = {}
    for key, rep in (("run_a", run_a), ("run_b", run_b), ("run_resume", run_resume)):
        cases = rep.get("cases", [])
        h = normalized_hash(cases) if cases else ""
        hashes[key] = h
        recomputed_ok[key] = bool(cases) and h == rep.get("normalized_hash")
    killinfo = reprod.get("kill_and_resume") or {}
    killed_ok = bool(
        killinfo.get("interrupted") is True
        and int(killinfo.get("killed_ledger_cases", 0)) > 0
        and int(killinfo.get("resumed_cases", 0)) > 0
        and int(killinfo.get("resumed_cases", 0)) < int((run_resume.get("counts") or {}).get("total", 0))
        and int(killinfo.get("resumed_cases", 0)) >= int(killinfo.get("killed_ledger_cases", 0))
    )
    s5_pass = (
        all(recomputed_ok.values())
        and len(set(hashes.values())) == 1
        and hashes.get("run_a") != ""
        and killed_ok
        and (run_a.get("counts") or {}).get("total", 0) >= 120
        and (run_b.get("counts") or {}).get("total", 0) == (run_a.get("counts") or {}).get("total")
    )
    s5_observed = {
        "run_a_normalized_hash": hashes["run_a"],
        "run_b_normalized_hash": hashes["run_b"],
        "run_resume_normalized_hash": hashes["run_resume"],
        "all_three_match": len(set(hashes.values())) == 1 and hashes["run_a"] != "",
        "hash_recomputed_from_cases_matches_stored": recomputed_ok,
        "killed_ledger_cases": int(killinfo.get("killed_ledger_cases", 0)),
        "resumed_cases": int(killinfo.get("resumed_cases", 0)),
        "interrupted": bool(killinfo.get("interrupted")),
        "kill_signal": killinfo.get("kill_signal"),
        "full_run_cases": (run_a.get("counts") or {}).get("total", 0),
    }

    criteria = [
        {
            "id": "S1",
            "description": ">=2 agents complete >=40 scenarios each with no external network (agents[].completed in no-network namespace)",
            "threshold": ">=2 agents each completed>=40, bwrap --unshare-net, external network blocked",
            "observed": s1_observed,
            "passed": bool(s1_pass),
        },
        {
            "id": "S2",
            "description": ">=3 of 6 cited OpenCode/Gemini/Cline undo-loss reports reproduce across >=2 agents",
            "threshold": ">=3 reports reproduced and >=2 distinct agents; all 6 checked",
            "observed": s2_observed,
            "passed": bool(s2_pass),
        },
        {
            "id": "S3",
            "description": "<=2% false loss reports on >=50 controls",
            "threshold": "controls>=50 and false_positive_rate<=0.02",
            "observed": s3_observed,
            "passed": bool(s3_pass),
        },
        {
            "id": "S4",
            "description": "scan >=95% precision and recall against real undo on 20 held-out repos",
            "threshold": "20 held-out repos, precision>=0.95, recall>=0.95",
            "observed": s4_observed,
            "passed": bool(s4_pass),
        },
        {
            "id": "S5",
            "description": "two full runs match; one killed-and-resumed run gives same normalized report hash",
            "threshold": "three equal normalized hashes recomputed from cases; real SIGKILL interrupted mid-run and resumed",
            "observed": s5_observed,
            "passed": bool(s5_pass),
        },
    ]

    # ---------- Kill criteria ----------
    offline_agents = [r["name"] for r in report_agents if r["completed"] >= 1 and r["external_network_blocked"]]
    k1 = len(offline_agents) < 2
    k2 = len(reproduced_ids) < 2
    k3 = recall < 0.80
    integrity_entries: list[dict[str, Any]] = []
    integrity_entries.extend(integrity.get("source_repos", []))
    integrity_entries.extend(integrity.get("upstream_source_repos", []))
    if "suite_spec_hash_before" in integrity:
        integrity_entries.append(
            {
                "repo": "scenario_suite_specs",
                "before_hash": integrity.get("suite_spec_hash_before"),
                "after_hash": integrity.get("suite_spec_hash_after"),
                "unchanged": integrity.get("suite_spec_hash_before") == integrity.get("suite_spec_hash_after"),
            }
        )
    k4 = (
        not integrity_entries
        or any(e.get("before_hash") != e.get("after_hash") or e.get("unchanged") is False for e in integrity_entries)
    )
    kill_criteria = [
        {
            "id": "K1",
            "description": "<2 agents can be driven offline",
            "observed": {"offline_drivable_agents": offline_agents, "count": len(offline_agents)},
            "triggered": bool(k1),
        },
        {
            "id": "K2",
            "description": "<2 reports reproduce",
            "observed": {"reproduced": len(reproduced_ids), "reproduced_ids": reproduced_ids},
            "triggered": bool(k2),
        },
        {
            "id": "K3",
            "description": "scan recall <80%",
            "observed": {"recall": round(recall, 6)},
            "triggered": bool(k3),
        },
        {
            "id": "K4",
            "description": "any source repo's hash changes",
            "observed": {
                "entries": [
                    {
                        "repo": e.get("repo"),
                        "before_hash": e.get("before_hash"),
                        "after_hash": e.get("after_hash"),
                        "unchanged": e.get("before_hash") == e.get("after_hash") and e.get("unchanged") is not False,
                    }
                    for e in integrity_entries
                ],
                "all_unchanged": not k4,
            },
            "triggered": bool(k4),
        },
    ]

    all_success_passed = all(c["passed"] for c in criteria)
    kill_triggered = any(k["triggered"] for k in kill_criteria)
    gate_passed = bool(all_success_passed and not kill_triggered)
    inputs = {
        name: _file_sha(name)
        for name in (
            "run_a.json",
            "run_b.json",
            "run_resume.json",
            "repro.json",
            "scan_eval.json",
            "reproducibility.json",
            "source_integrity.json",
        )
    }
    return {
        "schema_version": 1,
        "generated_by": "experiments/check_gate.py",
        "tool_version": __version__,
        "criteria": criteria,
        "kill_criteria": kill_criteria,
        "all_success_passed": all_success_passed,
        "kill_triggered": kill_triggered,
        "gate_passed": gate_passed,
        "inputs": inputs,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="verify reports/gate.json matches freshly evaluated gate")
    args = ap.parse_args(argv)
    gate = evaluate()
    out = os.path.join(REPORTS, "gate.json")
    if args.check:
        if not os.path.exists(out):
            print("reports/gate.json is missing", file=sys.stderr)
            return 1
        existing = json.load(open(out, encoding="utf-8"))
        if existing != gate:
            print("reports/gate.json is stale (does not match freshly evaluated gate)", file=sys.stderr)
            return 1
        print(json.dumps({"gate_passed": gate["gate_passed"], "fresh": True}, indent=2))
        return 0 if gate["gate_passed"] else 1
    os.makedirs(REPORTS, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(gate, f, indent=2, sort_keys=True)
        f.write("\n")
    print(json.dumps({"out": out, "gate_passed": gate["gate_passed"], "all_success_passed": gate["all_success_passed"], "kill_triggered": gate["kill_triggered"]}, indent=2))
    return 0 if gate["gate_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
