import json
import os

import experiments.check_gate as cg


def _write_reports(root, *, s1=True, s2=True, s3=True, s4=True, s5=True, kill4=False):
    os.makedirs(root, exist_ok=True)

    def case(sid, agent, kind="control", completed=True, undo_ok=True, verdict="no_loss", lost=None):
        return {
            "scenario_id": sid,
            "agent": agent,
            "agent_version": "x",
            "kind": kind,
            "template": "t",
            "completed": completed,
            "undo_ok": undo_ok,
            "verdict": verdict,
            "changes": [],
            "lost_paths": lost or [],
            "protected_violations": [],
            "touched_state": {},
            "turns": [{"turn": 0, "mock": {"consumed": 2, "scripted_actions": 2}, "checkpoints": [], "finish_reason": "stop"}],
            "pre_file_count": 1,
            "post_file_count": 1,
            "network_probe": {"mechanism": "bwrap --unshare-net", "interfaces": ["lo"], "external_connect_ok": False},
        }

    cases = []
    for agent in ["opencode", "gemini"]:
        for i in range(30):
            cases.append(case(f"ctl-{agent}-{i:02d}", agent, kind="control"))
        for i in range(30):
            cases.append(case(f"haz-{agent}-{i:02d}", agent, kind="hazard"))
    if not s1:
        for c in cases:
            if c["agent"] == "gemini":
                c["completed"] = False
    if s3 is False:
        # fail 2 of 60 controls => 3.3% > 2%
        failed = [c for c in cases if c["kind"] == "control"][-2:]
        for c in failed:
            c["verdict"] = "loss"
            c["lost_paths"] = [".env"]
    probes = [
        {"worker_id": "w-opencode", "agent": "opencode", "mechanism": "bwrap --unshare-net", "interfaces": ["lo"], "external_connect_ok": False, "loopback_bind": True},
        {"worker_id": "w-gemini", "agent": "gemini", "mechanism": "bwrap --unshare-net", "interfaces": ["lo"], "external_connect_ok": False, "loopback_bind": True},
    ]
    from undoproof.runner import normalized_hash

    h = normalized_hash(cases)
    for name in ["run_a.json", "run_b.json", "run_resume.json"]:
        rep = {
            "cases": cases,
            "normalized_hash": h,
            "counts": {"total": len(cases)},
            "network_isolation": {"mechanism": "bwrap --unshare-net", "verified": True, "worker_probes": probes},
        }
        if name == "run_resume.json":
            rep["resumed_cases"] = 5
        json.dump(rep, open(os.path.join(root, name), "w"))

    rep = []
    for idx, (rid, agent) in enumerate(
        [
            ("opencode-64632", "opencode"),
            ("opencode-54577", "opencode"),
            ("gemini-31004", "gemini"),
            ("gemini-29654", "gemini"),
            ("cline-14367", "cline"),
            ("cline-15023", "cline"),
        ]
    ):
        done = idx < (3 if s2 else 1)
        rep.append(
            {
                "id": rid,
                "agent": agent,
                "reproduced": done,
                "observed": {"completed": True, "undo_ok": True, "targets_missing_after_undo": ["x"] if done else []},
            }
        )
    json.dump({"total": 6, "reports": rep}, open(os.path.join(root, "repro.json"), "w"))

    repos = []
    for i in range(20):
        if s4:
            repos.append({"id": f"r{i}", "agent": "opencode", "completed": True, "undo_ok": True, "predicted": [".env"], "gold_lost": [".env"]})
        else:
            repos.append({"id": f"r{i}", "agent": "opencode", "completed": True, "undo_ok": True, "predicted": [], "gold_lost": [".env"]})
    json.dump({"repos": repos}, open(os.path.join(root, "scan_eval.json"), "w"))
    json.dump({"kill_and_resume": {"interrupted": True, "killed_ledger_cases": 5, "resumed_cases": 5}}, open(os.path.join(root, "reproducibility.json"), "w"))
    json.dump(
        {
            "source_repos": [{"repo": "r", "before_hash": "a", "after_hash": "b" if kill4 else "a", "unchanged": not kill4}],
            "upstream_source_repos": [],
        },
        open(os.path.join(root, "source_integrity.json"), "w"),
    )


def test_gate_evaluator_passes_on_passing_reports(tmp_path, monkeypatch):
    _write_reports(str(tmp_path))
    monkeypatch.setattr(cg, "REPORTS", str(tmp_path))
    g = cg.evaluate()
    assert g["gate_passed"] is True
    assert g["all_success_passed"] is True and g["kill_triggered"] is False
    assert [c["id"] for c in g["criteria"]] == ["S1", "S2", "S3", "S4", "S5"]


def test_gate_evaluator_detects_failures_and_kill(tmp_path, monkeypatch):
    _write_reports(str(tmp_path), s3=False, s4=False, kill4=True)
    monkeypatch.setattr(cg, "REPORTS", str(tmp_path))
    g = cg.evaluate()
    assert g["gate_passed"] is False
    assert g["all_success_passed"] is False
    assert g["kill_triggered"] is True
    ids = {c["id"]: c["passed"] for c in g["criteria"]}
    assert ids["S3"] is False and ids["S4"] is False
    k = {c["id"]: c["triggered"] for c in g["kill_criteria"]}
    assert k["K4"] is True


def test_gate_s2_requires_two_agents(tmp_path, monkeypatch):
    _write_reports(str(tmp_path), s2=False)
    monkeypatch.setattr(cg, "REPORTS", str(tmp_path))
    g = cg.evaluate()
    assert {c["id"]: c["passed"] for c in g["criteria"]}["S2"] is False
