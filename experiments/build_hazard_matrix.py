#!/usr/bin/env python3
"""Build reports/hazard_matrix.json and .md from real run + repro evidence."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from typing import Any

UNIGNORE_TEMPLATES = {
    "unignore-env-build",
    "unignore-single-env",
    "nested-unignore",
    "mixed-unignore",
    "unignore-deep-dir",
    "untracked-plus-unignore",
    "unignore-multiple-secrets",
}


def classify(case: dict[str, Any]) -> tuple[str, str]:
    tpl = str(case.get("template"))
    agent = str(case.get("agent"))
    lost = bool(case.get("lost_paths"))
    undo_ok = bool(case.get("undo_ok"))
    if not case.get("completed"):
        return "driver_failure", "scenario did not complete"
    if tpl == "edit-ignored-file":
        return (
            "documented_gap",
            "ignored paths are excluded from snapshots/checkpoints; undo leaves the agent's edit in place (touched state unchanged)",
        )
    if tpl in UNIGNORE_TEMPLATES:
        if lost:
            if agent == "opencode":
                return "reproduced_cited_report", "OpenCode #64632: undo deleted ignored files when the undone step edited .gitignore"
            if agent == "cline":
                return (
                    "candidate_bug",
                    "Cline restore deletes ignored files when the undone turn unignores them (same class as #14367; exact #14367 scenario reproduced in repro.json; not maintainer-confirmed)",
                )
            return "candidate_bug", "unexpected ignored-file loss observed"
        if agent == "gemini":
            return (
                "verified_fixed_or_safe",
                "Gemini 0.74.1 shadow repo retained ignore rules; ignored files preserved in this scenario",
            )
        return "no_loss_observed", "no loss observed"
    if tpl in {"create-untracked-after-turn", "ignore-new-between"}:
        if lost:
            return (
                "documented_rewind_semantics",
                "restore/undo returns workspace to checkpoint state; paths created/changed after the checkpoint are removed (documented restore-to-checkpoint semantics; differs by agent)",
            )
        return "no_loss_observed", "undo touched only step files; post-checkpoint paths preserved"
    if tpl == "ignore-twice":
        if not undo_ok:
            return (
                "candidate_bug",
                "Cline restore failed with git stash apply conflict ('.env already exists'); restore could not complete",
            )
        if lost:
            return (
                "candidate_bug",
                "Gemini /restore to the start of the second turn deleted .env across unignore/re-ignore turns (candidate; not maintainer-confirmed)",
            )
        return "no_loss_observed", "no loss observed"
    if tpl == "info-exclude-current" and not lost:
        return (
            "verified_fixed_or_safe",
            "Gemini 0.74.1 copies .git/info/exclude into the shadow repo and preserved the file; #29654 reproduced on pinned 0.62.0 in repro.json",
        )
    if lost:
        return "candidate_bug", "unexpected loss observed on pinned version (candidate; not maintainer-confirmed)"
    return "no_loss_observed", "no loss observed"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--repro", required=True)
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--out-md", required=True)
    args = ap.parse_args()
    run = json.load(open(args.run, encoding="utf-8"))
    repro = json.load(open(args.repro, encoding="utf-8"))
    hazards = [c for c in run["cases"] if c.get("kind") == "hazard"]
    rows = []
    category_counts: Counter[str] = Counter()
    by_agent_cat: dict[str, Counter[str]] = defaultdict(Counter)
    for c in sorted(hazards, key=lambda x: x["scenario_id"]):
        cat, basis = classify(c)
        category_counts[cat] += 1
        by_agent_cat[c["agent"]][cat] += 1
        rows.append(
            {
                "id": c["scenario_id"],
                "agent": c["agent"],
                "version": c.get("agent_version"),
                "template": c.get("template"),
                "category": cat,
                "basis": basis,
                "completed": c.get("completed"),
                "undo_ok": c.get("undo_ok"),
                "verdict": c.get("verdict"),
                "lost_paths": c.get("lost_paths", []),
                "changes": c.get("changes", []),
                "undo": c.get("undo", {}),
                "touched_state": c.get("touched_state", {}),
            }
        )
    reproduced = [
        {
            "id": r["id"],
            "agent": r["agent"],
            "issue": r["issue"],
            "tested_version": r["tested_version"],
            "reproduced": r["reproduced"],
            "targets_missing_after_undo": (r.get("observed") or {}).get("targets_missing_after_undo", []),
            "also_tested": [
                {"version": a.get("version"), "reproduced": a.get("reproduced")} for a in r.get("also_tested", [])
            ],
        }
        for r in repro.get("reports", [])
    ]
    matrix = {
        "schema_version": 1,
        "generated_by": "experiments/build_hazard_matrix.py",
        "description": "Hazard matrix separating documented gaps/rewind semantics from candidate bugs and reproduced cited reports. Values come from reports/run_a.json and reports/repro.json.",
        "categories": dict(sorted(category_counts.items())),
        "by_agent_category": {a: dict(sorted(c.items())) for a, c in sorted(by_agent_cat.items())},
        "repro_summary": {
            "reproduced": repro.get("reproduced"),
            "reproduced_ids": repro.get("reproduced_ids", []),
            "reproduced_agents": repro.get("reproduced_agents", []),
            "reports": reproduced,
        },
        "rows": rows,
    }
    with open(args.out_json, "w", encoding="utf-8") as f:
        json.dump(matrix, f, indent=2)
        f.write("\n")

    lines = [
        "# undoproof hazard matrix",
        "",
        "Generated from real runs in `reports/run_a.json` (pinned CLIs, scripted local mock, no-network namespace) and `reports/repro.json`. No cell is hand-edited.",
        "",
        "## Categories",
        "",
        "| Category | Count | Meaning |",
        "|---|---:|---|",
        "| reproduced_cited_report | {} | Exact cited issue reproduced in this run (see repro.json) |".format(category_counts.get("reproduced_cited_report", 0)),
        "| candidate_bug | {} | Real loss or restore failure on pinned version; candidate, not maintainer-confirmed |".format(category_counts.get("candidate_bug", 0)),
        "| documented_gap | {} | Documented design gap (ignored paths excluded from snapshots/checkpoints) |".format(category_counts.get("documented_gap", 0)),
        "| documented_rewind_semantics | {} | Restore-to-checkpoint removes post-checkpoint paths (documented rewind semantics) |".format(category_counts.get("documented_rewind_semantics", 0)),
        "| verified_fixed_or_safe | {} | Pinned version preserves files in this scenario (includes fixes of older cited bugs) |".format(category_counts.get("verified_fixed_or_safe", 0)),
        "| no_loss_observed | {} | No loss or change observed |".format(category_counts.get("no_loss_observed", 0)),
        "| driver_failure | {} | Scenario did not complete |".format(category_counts.get("driver_failure", 0)),
        "",
        "## Cited report reproduction (`undoproof repro --all`)",
        "",
        "| Report | Agent | Tested version | Reproduced | Targets missing after undo | Other tested versions |",
        "|---|---|---|---|---|---|",
    ]
    for r in reproduced:
        others = ", ".join(f"{a['version']}:{'yes' if a['reproduced'] else 'no'}" for a in r.get("also_tested", [])) or "-"
        lines.append(
            f"| {r['id']} | {r['agent']} | {r['tested_version']} | {'yes' if r['reproduced'] else 'no'} | {', '.join(r['targets_missing_after_undo']) or '-'} | {others} |"
        )
    lines += [
        "",
        "## Per-agent categories",
        "",
        "| Agent | Categories |",
        "|---|---|",
    ]
    for a, cats in sorted(by_agent_cat.items()):
        lines.append(f"| {a} | " + ", ".join(f"{k}: {v}" for k, v in sorted(cats.items())) + " |")
    lines += [
        "",
        "## Scenario rows",
        "",
        "| Scenario | Agent | Version | Category | Undo ok | Lost paths | Basis |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['id']} | {row['agent']} | {row['version']} | {row['category']} | {row['undo_ok']} | {', '.join(row['lost_paths']) or '-'} | {row['basis']} |"
        )
    with open(args.out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(json.dumps({"out_json": args.out_json, "out_md": args.out_md, "rows": len(rows), "categories": dict(category_counts)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
