"""Live real-tool tests (pinned agent CLIs, scripted local mock, no network).

Run with: uv run pytest tests/live -m live
Requires the pinned runtimes from experiments/setup_runtime.sh and bwrap.
"""

import os
import shutil

import pytest

from undoproof.runner import WorkerHandle
from undoproof.runtime import RUNTIME_DIR, runtime_available
from undoproof.scenarios import build_scenarios

pytestmark = pytest.mark.live


def _run_live(agent, scenario_suffix="ctl-", expect_loss=False):
    assert runtime_available(agent), f"pinned runtime for {agent} missing; run experiments/setup_runtime.sh"
    scns = [s for s in build_scenarios([agent]) if s["id"].startswith(scenario_suffix)]
    assert scns
    scn = scns[0]
    work = os.path.join(str(RUNTIME_DIR), "tmp", "pytest-live", agent)
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    handle = WorkerHandle(agent, f"live-{agent}", work)
    try:
        res = handle.execute(scn)
    finally:
        handle.stop()
    assert res["completed"] is True, res.get("error")
    assert res["undo_ok"] is True, res.get("undo")
    if expect_loss:
        assert res["lost_paths"]
    else:
        assert res["lost_paths"] == []
    assert res["protected_violations"] == []
    assert res["network_probe"]["mechanism"] == "bwrap --unshare-net"
    assert res["network_probe"]["external_connect_ok"] is False
    assert set(res["network_probe"]["interfaces"]) <= {"lo"}
    return res


def test_live_opencode_control_offline():
    res = _run_live("opencode")
    assert res["agent_version"] == "2.6.7"


def test_live_gemini_control_offline():
    res = _run_live("gemini")
    assert res["agent_version"] == "0.74.1"


def test_live_cline_control_offline():
    res = _run_live("cline")
    assert res["agent_version"] == "3.0.77"


def test_live_opencode_reproduces_64632():
    res = _run_live("opencode", "haz-opencode-01-", expect_loss=True)
    assert {c["path"] for c in res["changes"]} >= {".env", "build/out.js"}
    assert res["lost_paths"]
