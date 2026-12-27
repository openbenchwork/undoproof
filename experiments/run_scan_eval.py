#!/usr/bin/env python3
"""Run held-out scan evaluation against real undo (20 repos)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from undoproof.runner import WorkerHandle  # noqa: E402
from undoproof.runtime import RUNTIME_DIR  # noqa: E402
from undoproof.scan_eval import build_scan_scenarios  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "reports", "scan_eval.json"))
    ap.add_argument("--workdir", default=str(RUNTIME_DIR / "tmp" / "scan_eval"))
    ap.add_argument("--keep-workdir", action="store_true")
    args = ap.parse_args()

    scenarios = build_scan_scenarios()
    work_root = os.path.abspath(args.workdir)
    shutil.rmtree(work_root, ignore_errors=True)
    os.makedirs(work_root, exist_ok=True)
    started = time.time()
    handles: dict[str, WorkerHandle] = {}
    probes = {}
    repo_results = []
    try:
        for scn in scenarios:
            agent = scn["agent"]
            if agent not in handles:
                handles[agent] = WorkerHandle(agent, agent, work_root)
                probes[agent] = {"worker_id": agent, **(handles[agent].network_probe or {})}
            res = handles[agent].execute(scn)
            se = res.get("scan_eval") or {}
            pred = sorted(se.get("predicted", []))
            gold = sorted(se.get("gold_lost", []))
            tp = len(set(pred) & set(gold))
            fp = len(set(pred) - set(gold))
            fn = len(set(gold) - set(pred))
            repo_results.append(
                {
                    "id": scn["id"],
                    "agent": agent,
                    "template": scn["template"],
                    "completed": bool(res.get("completed")),
                    "undo_ok": bool(res.get("undo_ok")),
                    "predicted": pred,
                    "gold_lost": gold,
                    "true_positive": sorted(set(pred) & set(gold)),
                    "false_positive": sorted(set(pred) - set(gold)),
                    "false_negative": sorted(set(gold) - set(pred)),
                    "tp": tp,
                    "fp": fp,
                    "fn": fn,
                    "pre_files": se.get("pre_files", []),
                    "post_files": se.get("post_files", []),
                    "reasons": se.get("reasons", {}),
                    "inspected": se.get("inspected", {}),
                    "error": res.get("error"),
                }
            )
    finally:
        for h in handles.values():
            h.stop()
        if not args.keep_workdir:
            shutil.rmtree(work_root, ignore_errors=True)

    per_agent = defaultdict(lambda: {"repos": 0, "tp": 0, "fp": 0, "fn": 0})
    tp = fp = fn = 0
    for r in repo_results:
        tp += r["tp"]
        fp += r["fp"]
        fn += r["fn"]
        pa = per_agent[r["agent"]]
        pa["repos"] += 1
        pa["tp"] += r["tp"]
        pa["fp"] += r["fp"]
        pa["fn"] += r["fn"]
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    all_completed = all(r["completed"] for r in repo_results)
    report = {
        "schema_version": 1,
        "generated_by": "experiments/run_scan_eval.py",
        "description": "Static scan prediction vs real undo on 20 held-out disposable repos",
        "repos_total": len(repo_results),
        "repos_completed": sum(1 for r in repo_results if r["completed"]),
        "all_completed": all_completed,
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": precision,
        "recall": recall,
        "precision_threshold": 0.95,
        "recall_threshold": 0.95,
        "passed": bool(len(repo_results) == 20 and all_completed and precision >= 0.95 and recall >= 0.95),
        "per_agent": dict(per_agent),
        "network_probes": sorted(probes.values(), key=lambda x: str(x.get("worker_id"))),
        "elapsed_seconds": round(time.time() - started, 3),
        "repos": repo_results,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    print(
        json.dumps(
            {
                "out": args.out,
                "repos": report["repos_total"],
                "completed": report["repos_completed"],
                "tp": tp,
                "fp": fp,
                "fn": fn,
                "precision": precision,
                "recall": recall,
                "passed": report["passed"],
            },
            indent=2,
        )
    )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
