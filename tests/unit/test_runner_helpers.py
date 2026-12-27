from undoproof.runner import normalized_hash


def _case(sid, changes):
    return {
        "scenario_id": sid,
        "agent": "opencode",
        "agent_version": "2.6.7",
        "kind": "hazard",
        "template": "t",
        "completed": True,
        "undo_ok": True,
        "verdict": "loss" if changes else "no_loss",
        "changes": changes,
        "lost_paths": [c["path"] for c in changes],
        "protected_violations": [],
        "touched_state": {},
        "turns": [],
        "pre_file_count": 1,
        "post_file_count": 1,
        "network_probe": {"mechanism": "bwrap --unshare-net"},
    }


def test_normalized_hash_is_order_independent_and_sensitive():
    a = _case("a", [{"path": ".env", "kind": "removed"}])
    b = _case("b", [])
    assert normalized_hash([a, b]) == normalized_hash([b, a])
    assert normalized_hash([a, b]) != normalized_hash([_case("a", []), b])


def test_normalized_hash_ignores_checkpoint_timestamp_prefix():
    a = _case("a", [])
    b = _case("a", [])
    a["turns"] = [{"turn": 0, "mock": {}, "checkpoints": ["2026-12-27T23-43-26_515Z-src.txt-write_file.json"], "finish_reason": None}]
    b["turns"] = [{"turn": 0, "mock": {}, "checkpoints": ["2026-12-28T01-02-03_004Z-src.txt-write_file.json"], "finish_reason": None}]
    assert normalized_hash([a]) == normalized_hash([b])
    b["turns"][0]["checkpoints"] = ["2026-12-28T01-02-03_004Z-other.txt-write_file.json"]
    assert normalized_hash([a]) != normalized_hash([b])
