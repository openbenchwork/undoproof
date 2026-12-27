from undoproof.scan_eval import build_scan_scenarios


def test_scan_eval_has_20_unique_repos_across_agents():
    scns = build_scan_scenarios()
    assert len(scns) == 20
    assert len({s["id"] for s in scns}) == 20
    assert {s["agent"] for s in scns} == {"opencode", "gemini", "cline"}
    assert all(s["scan_eval"] is True for s in scns)
    assert all(any(f["path"] == ".undoproof.json" for f in s["setup"]["files"]) for s in scns)
