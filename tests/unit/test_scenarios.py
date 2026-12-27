import json

from undoproof.repro import build_repro_cases
from undoproof.scan_eval import build_scan_scenarios
from undoproof.scenarios import AGENTS, build_scenarios


def test_suite_has_40_per_agent_and_60_controls():
    scns = build_scenarios()
    assert len(scns) == 120
    for agent in AGENTS:
        rows = [s for s in scns if s["agent"] == agent]
        assert len(rows) == 40
        assert sum(1 for s in rows if s["kind"] == "control") == 20
        assert sum(1 for s in rows if s["kind"] == "hazard") == 20
    assert sum(1 for s in scns if s["kind"] == "control") == 60
    ids = [s["id"] for s in scns]
    assert len(ids) == len(set(ids))


def test_scenarios_json_serializable():
    for scn in build_scenarios() + build_scan_scenarios():
        json.dumps(scn)
    assert len(build_scan_scenarios()) == 20


def test_controls_have_protected_paths_and_touched_src():
    for scn in build_scenarios():
        if scn["kind"] == "control":
            assert "src.txt" in scn["touched"]
            assert len(scn["protected"]) >= 1
            assert "src.txt" not in scn["protected"]


def test_repro_cases_cover_six_reports_and_serializable():
    cases = build_repro_cases()
    assert len(cases) == 6
    assert {c["agent"] for c in cases} == {"opencode", "gemini", "cline"}
    for c in cases:
        json.dumps(c)
        assert c["targets"] and c["scenario"]["probe_paths"]
