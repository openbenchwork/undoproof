"""Cline CLI driver: headless one-shot runs + Cline core session.restore."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..mock_model import ScriptedMockServer
from ..runtime import (
    CLINE_049_BIN,
    CLINE_049_CORE,
    CLINE_077_BIN,
    CLINE_077_CORE,
    CLINE_077_VERSION,
    HELPERS_DIR,
    NODE,
    NODE_BIN_DIR,
)
from .translate import cline_actions


class ClineDriver:
    def __init__(
        self,
        mock: ScriptedMockServer,
        worker_root: str,
        *,
        version: str = "3.0.77",
    ) -> None:
        self.mock = mock
        self.worker_root = os.path.abspath(worker_root)
        self.version = version
        if version == "3.0.49":
            self.bin = CLINE_049_BIN
            self.core = CLINE_049_CORE
        else:
            self.version = CLINE_077_VERSION
            self.bin = CLINE_077_BIN
            self.core = CLINE_077_CORE
        self.home = os.path.join(self.worker_root, "home")
        self.cfg = os.path.join(self.worker_root, "cfg")
        self.auth_data = os.path.join(self.worker_root, "authdata")
        self.provider_settings = os.path.join(self.worker_root, "providers.json")
        self._initialized = False

    def _base_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            {
                "HOME": self.home,
                "PATH": f"{NODE_BIN_DIR}:{self.bin.parent}:{os.environ.get('PATH', '')}",
                "CLINE_DIR": self.cfg,
                "CLINE_TRUST_WORKSPACE": "1",
                "DO_NOT_TRACK": "1",
                "CLINE_TELEMETRY_DISABLED": "true",
                "CLINE_DISABLE_CLINE_PASS_NOTICE": "1",
                "CLINE_NO_INTERACTIVE": "1",
                "GIT_TERMINAL_PROMPT": "0",
            }
        )
        return env

    def setup(self) -> None:
        if self._initialized:
            return
        for d in (self.home, self.cfg, self.auth_data):
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d, exist_ok=True)
        env = self._base_env()
        env["CLINE_DATA_DIR"] = self.auth_data
        cmd = [
            str(self.bin),
            "auth",
            "-p",
            "openai-compatible",
            "-k",
            "dummy",
            "-m",
            "scripted",
            "-b",
            f"{self.mock.base_url}/v1",
            "--config",
            self.cfg,
            "--data-dir",
            self.auth_data,
        ]
        res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=90)
        if res.returncode != 0:
            raise RuntimeError(f"cline auth failed rc={res.returncode}: {res.stdout[-1000:]} {res.stderr[-1000:]}")
        candidates = [
            os.path.join(self.auth_data, "settings", "providers.json"),
            os.path.join(self.cfg, "data", "settings", "providers.json"),
            os.path.join(self.cfg, "settings", "providers.json"),
        ]
        found = next((p for p in candidates if os.path.exists(p)), None)
        if not found:
            for root, _dirs, files in os.walk(self.worker_root):
                if "providers.json" in files:
                    found = os.path.join(root, "providers.json")
                    break
        if not found:
            raise RuntimeError("cline auth did not write providers.json")
        shutil.copy2(found, self.provider_settings)
        raw = Path(self.provider_settings).read_text(encoding="utf-8")
        if f"127.0.0.1:{self.mock.port}" not in raw:
            raise RuntimeError(f"cline auth provider settings missing mock baseURL: {raw[:500]}")
        self._initialized = True

    def _env_for_scenario(self, data_dir: str) -> dict[str, str]:
        env = self._base_env()
        env["CLINE_DATA_DIR"] = data_dir
        env["CLINE_PROVIDER_SETTINGS_PATH"] = os.path.join(data_dir, "settings", "providers.json")
        return env

    def _run_cli(self, args: list[str], env: dict[str, str], timeout: int = 150) -> tuple[int, str, str]:
        try:
            res = subprocess.run(
                args,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
                stdin=subprocess.DEVNULL,
            )
            return res.returncode, res.stdout, res.stderr
        except subprocess.TimeoutExpired as e:
            return 124, str(e.stdout or ""), f"timeout after {timeout}s: {e.stderr or ''}"

    def _session_id(self, data_dir: str) -> str | None:
        sessions = os.path.join(data_dir, "sessions")
        if not os.path.isdir(sessions):
            return None
        dirs = [d for d in os.listdir(sessions) if os.path.isdir(os.path.join(sessions, d))]
        if not dirs:
            return None
        dirs.sort(key=lambda d: os.path.getmtime(os.path.join(sessions, d)))
        return dirs[-1]

    def run_scenario(self, scenario: dict[str, Any], repo: str, pre_undo: Any = None) -> dict[str, Any]:
        self.setup()
        scn_dir = os.path.join(self.worker_root, "run-data", scenario["id"])
        shutil.rmtree(scn_dir, ignore_errors=True)
        data_dir = os.path.join(scn_dir, "data")
        os.makedirs(os.path.join(data_dir, "settings"), exist_ok=True)
        shutil.copy2(self.provider_settings, os.path.join(data_dir, "settings", "providers.json"))
        env = self._env_for_scenario(data_dir)
        session_id: str | None = None
        session_ids: list[str] = []
        turn_logs: list[dict[str, Any]] = []
        error: str | None = None
        for turn_index, turn in enumerate(scenario["turns"]):
            actions = cline_actions(scenario, turn_index, repo)
            self.mock.set_script(f"{scenario['id']}#t{turn_index}", actions)
            cmd = [
                str(self.bin),
                "--json",
                "-P",
                "openai-compatible",
                "-k",
                "dummy",
                "-m",
                "scripted",
                "-c",
                repo,
                "--config",
                self.cfg,
                "--data-dir",
                data_dir,
            ]
            cmd.append(turn["prompt"])
            rc, out, err = self._run_cli(cmd, env)
            summary = self.mock.summary()
            sid_now = self._session_id(data_dir)
            finish_reason = None
            run_error = None
            for line in out.splitlines():
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if obj.get("type") == "run_result":
                    finish_reason = obj.get("finishReason")
                if obj.get("type") == "error":
                    run_error = obj.get("message")
                if obj.get("type") == "run_start" and obj.get("sessionId"):
                    sid_now = obj["sessionId"]
            session_id = sid_now
            if session_id:
                session_ids.append(session_id)
            turn_logs.append(
                {
                    "turn": turn_index,
                    "returncode": rc,
                    "finish_reason": finish_reason,
                    "run_error": run_error,
                    "session_id": session_id,
                    "mock": summary,
                    "stderr_tail": err[-500:],
                }
            )
            script_ok = summary["consumed"] == summary["scripted_actions"]
            if rc != 0 or finish_reason != "completed" or not script_ok or not session_id:
                error = f"cline turn {turn_index} failed rc={rc} finish={finish_reason} err={run_error or err[-300:]} mock={summary['consumed']}/{summary['scripted_actions']}+{summary['extra_requests']}"
                break
            # apply between-turn harness ops after this turn
            between = scenario.get("between", [])
            if turn_index < len(between):
                from .translate import apply_harness_ops

                apply_harness_ops(repo, between[turn_index])

        undo_info: dict[str, Any] = {"ok": False, "kind": "cline_restore"}
        if pre_undo is not None:
            pre_undo(repo)
        if error is None and session_id:
            undo_spec = scenario.get("undo", {"type": "last_turn"})
            target_turn = int(undo_spec.get("turn", len(scenario["turns"]) - 1))
            restore_session = session_ids[target_turn] if target_turn < len(session_ids) else session_id
            run_count = 1
            helper = str(HELPERS_DIR / "restore_cline.mjs")
            herr = self._run_cli(
                [str(NODE), helper, str(self.core), restore_session, str(run_count), repo],
                env,
                timeout=90,
            )
            rc, out, err = herr
            parsed = None
            for line in out.splitlines():
                line = line.strip()
                if line.startswith("{"):
                    try:
                        parsed = json.loads(line)
                    except Exception:
                        pass
            undo_info = {
                "ok": bool(parsed and parsed.get("ok")),
                "kind": "cline_restore",
                "run_count": run_count,
                "session_id": restore_session,
                "returncode": rc,
                "detail": parsed,
                "stderr_tail": err[-500:],
            }
            if not undo_info["ok"]:
                # A restore error reported by Cline is a real observed outcome,
                # not a driver failure: keep the scenario completed.
                undo_info["detail"] = {
                    "ok": False,
                    "error": (parsed or {}).get("error", err[-500:]),
                }
        return {
            "completed": error is None and bool(session_id),
            "error": error,
            "undo_ok": bool(undo_info.get("ok")),
            "undo": undo_info,
            "turns": turn_logs,
            "session_id": session_id,
            "agent_version": self.version,
        }

    def close(self) -> None:
        return None
