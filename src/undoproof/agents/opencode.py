"""OpenCode v2 driver via the real local HTTP API (opencode serve)."""

from __future__ import annotations

import base64
import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any

from ..mock_model import ScriptedMockServer
from ..runtime import OPENCODE_V2_BIN
from .translate import opencode_actions


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class OpenCodeDriver:
    def __init__(self, mock: ScriptedMockServer, worker_root: str, *, version: str = "2.6.7") -> None:
        self.mock = mock
        self.worker_root = os.path.abspath(worker_root)
        self.version = version
        self.bin = OPENCODE_V2_BIN
        self.home = os.path.join(self.worker_root, "home")
        self.config_dir = os.path.join(self.home, ".config")
        self.data_dir = os.path.join(self.home, ".local", "share")
        self.cache_dir = os.path.join(self.home, ".cache")
        self.state_dir = os.path.join(self.home, ".local", "state")
        self.port = _free_port()
        self.password: str | None = None
        self.proc: subprocess.Popen[str] | None = None
        self.log_path = os.path.join(self.worker_root, "opencode-serve.log")
        self._initialized = False

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            {
                "HOME": self.home,
                "XDG_CONFIG_HOME": self.config_dir,
                "XDG_DATA_HOME": self.data_dir,
                "XDG_CACHE_HOME": self.cache_dir,
                "XDG_STATE_HOME": self.state_dir,
                "MOCK_API_KEY": "dummy",
                "GIT_TERMINAL_PROMPT": "0",
            }
        )
        env.pop("OPENCODE_SERVER_PASSWORD", None)
        return env

    def setup(self) -> None:
        if self._initialized:
            return
        for d in (self.home, self.config_dir, self.data_dir, self.cache_dir, self.state_dir):
            os.makedirs(d, exist_ok=True)
        cfg_dir = os.path.join(self.config_dir, "opencode")
        os.makedirs(cfg_dir, exist_ok=True)
        cfg = {
            "$schema": "https://opencode.ai/config.json",
            "model": "mock/scripted",
            "update": "disable",
            "share": "disabled",
            "providers": {
                "mock": {
                    "name": "Mock",
                    "package": "@opencode/ai/providers/openai-compatible",
                    "env": ["MOCK_API_KEY"],
                    "settings": {"baseURL": f"{self.mock.base_url}/v1"},
                    "models": {
                        "scripted": {
                            "name": "scripted",
                            "limit": {"context": 128000, "output": 4096},
                            "cost": {"input": 0, "output": 0},
                        }
                    },
                }
            },
        }
        with open(os.path.join(cfg_dir, "opencode.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        logf = open(self.log_path, "w", encoding="utf-8")
        self.proc = subprocess.Popen(
            [
                str(self.bin),
                "serve",
                "--hostname=127.0.0.1",
                f"--port={self.port}",
            ],
            cwd=self.worker_root,
            env=self._env(),
            stdout=logf,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
        )
        deadline = time.time() + 30
        password = None
        while time.time() < deadline:
            try:
                text = open(self.log_path, encoding="utf-8").read()
            except FileNotFoundError:
                text = ""
            if "server password " in text:
                for line in text.splitlines():
                    if "server password " in line:
                        password = line.split("server password ", 1)[1].strip()
                        break
                if password:
                    break
            if self.proc.poll() is not None:
                raise RuntimeError(f"opencode serve exited early: {text[-1000:]}")
            time.sleep(0.05)
        if not password:
            raise RuntimeError(f"opencode serve did not become ready: {open(self.log_path).read()[-1000:]}")
        self.password = password
        # wait until API accepts authenticated request
        while time.time() < deadline:
            status, _body = self._request("GET", "/api/session?limit=1")
            if status == 200:
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("opencode server API not ready")
        self._initialized = True

    def _request(self, method: str, path: str, data: dict[str, Any] | None = None, timeout: int = 120) -> tuple[int, str]:
        assert self.password is not None
        url = f"http://127.0.0.1:{self.port}{path}"
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("content-type", "application/json")
        req.add_header("authorization", "Basic " + base64.b64encode(f"opencode:{self.password}".encode()).decode())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", errors="replace")

    def run_scenario(self, scenario: dict[str, Any], repo: str, pre_undo: Any = None) -> dict[str, Any]:
        self.setup()
        status, body = self._request(
            "POST",
            "/api/session",
            {"title": scenario["id"], "location": {"directory": os.path.abspath(repo)}},
        )
        if status != 200:
            # Fallback: no explicit location (server cwd)
            status, body = self._request("POST", "/api/session", {"title": scenario["id"]})
        if status != 200:
            return {
                "completed": False,
                "error": f"session.create failed {status}: {body[:500]}",
                "undo_ok": False,
                "undo": {"ok": False, "kind": "opencode_revert"},
                "turns": [],
                "agent_version": self.version,
            }
        sid = json.loads(body)["data"]["id"]
        user_msg_ids: list[str] = []
        turn_logs: list[dict[str, Any]] = []
        error: str | None = None
        for turn_index, turn in enumerate(scenario["turns"]):
            actions = opencode_actions(scenario, turn_index)
            self.mock.set_script(f"{scenario['id']}#t{turn_index}", actions)
            st, b = self._request("POST", f"/api/session/{sid}/prompt", {"text": turn["prompt"]})
            if st != 200:
                error = f"prompt failed {st}: {b[:500]}"
                break
            user_msg_ids.append(json.loads(b)["data"]["id"])
            st, b = self._request("POST", f"/api/experimental/session/{sid}/wait", timeout=180)
            summary = self.mock.summary()
            turn_logs.append(
                {
                    "turn": turn_index,
                    "wait_status": st,
                    "mock": summary,
                }
            )
            if st not in (200, 204) or summary["consumed"] != summary["scripted_actions"] or summary["extra_requests"]:
                error = f"opencode turn {turn_index} failed wait={st} mock={summary['consumed']}/{summary['scripted_actions']}+{summary['extra_requests']} body={b[:300]}"
                break
            between = scenario.get("between", [])
            if turn_index < len(between):
                from .translate import apply_harness_ops

                apply_harness_ops(repo, between[turn_index])
        undo_info: dict[str, Any] = {"ok": False, "kind": "opencode_revert"}
        if pre_undo is not None:
            pre_undo(repo)
        if error is None:
            und = scenario.get("undo", {"type": "last_turn"})
            target_turn = int(und.get("turn", len(scenario["turns"]) - 1))
            if target_turn >= len(user_msg_ids):
                error = f"no user message id for turn {target_turn}"
            else:
                st, b = self._request(
                    "POST",
                    f"/api/session/{sid}/revert/stage",
                    {"messageID": user_msg_ids[target_turn]},
                )
                undo_info = {
                    "ok": st == 200,
                    "kind": "opencode_revert",
                    "target_turn": target_turn,
                    "message_id": user_msg_ids[target_turn],
                    "status": st,
                    "detail": b[:1000],
                }
                if st != 200:
                    # HTTP error from the real revert endpoint is an observed outcome
                    undo_info["detail"] = b[:1000]
        return {
            "completed": error is None,
            "error": error,
            "undo_ok": bool(undo_info.get("ok")),
            "undo": undo_info,
            "turns": turn_logs,
            "session_id": sid,
            "agent_version": self.version,
        }

    def close(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
