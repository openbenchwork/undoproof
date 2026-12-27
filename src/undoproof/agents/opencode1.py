"""OpenCode v1 driver via the real local HTTP API (opencode serve)."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any

from ..mock_model import ScriptedMockServer
from ..runtime import OPENCODE_V1_BIN
from .translate import marker_for


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class OpenCodeV1Driver:
    def __init__(self, mock: ScriptedMockServer, worker_root: str, *, version: str = "1.19.6") -> None:
        self.mock = mock
        self.worker_root = os.path.abspath(worker_root)
        self.version = version
        self.home = os.path.join(self.worker_root, "home")
        self.config_dir = os.path.join(self.home, ".config")
        self.data_dir = os.path.join(self.home, ".local", "share")
        self.cache_dir = os.path.join(self.home, ".cache")
        self.state_dir = os.path.join(self.home, ".local", "state")
        self.configured_for: str | None = None
        self.proc: subprocess.Popen[str] | None = None
        self.port: int | None = None

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            {
                "HOME": self.home,
                "XDG_CONFIG_HOME": self.config_dir,
                "XDG_DATA_HOME": self.data_dir,
                "XDG_CACHE_HOME": self.cache_dir,
                "XDG_STATE_HOME": self.state_dir,
                "GIT_TERMINAL_PROMPT": "0",
            }
        )
        return env

    def setup(self) -> None:
        for d in (self.home, self.config_dir, self.data_dir, self.cache_dir, self.state_dir):
            os.makedirs(d, exist_ok=True)
        cfg_dir = os.path.join(self.config_dir, "opencode")
        os.makedirs(cfg_dir, exist_ok=True)
        cfg = {
            "$schema": "https://opencode.ai/config.json",
            "model": "mock/scripted",
            "autoupdate": False,
            "share": "disabled",
            "provider": {
                "mock": {
                    "npm": "@ai-sdk/openai-compatible",
                    "name": "Mock",
                    "options": {"baseURL": f"{self.mock.base_url}/v1", "apiKey": "dummy"},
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

    def _start_server(self, repo: str) -> None:
        self.stop_server()
        self.port = _free_port()
        log_path = os.path.join(self.worker_root, "opencode1-serve.log")
        logf = open(log_path, "w", encoding="utf-8")
        self.proc = subprocess.Popen(
            [str(OPENCODE_V1_BIN), "serve", "--hostname", "127.0.0.1", "--port", str(self.port)],
            cwd=repo,
            env=self._env(),
            stdout=logf,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
        )
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                text = open(log_path, encoding="utf-8").read()
            except FileNotFoundError:
                text = ""
            if "listening on http://127.0.0.1" in text:
                break
            if self.proc.poll() is not None:
                raise RuntimeError(f"opencode v1 serve exited: {text[-1000:]}")
            time.sleep(0.05)
        else:
            raise RuntimeError(f"opencode v1 serve not ready: {open(log_path).read()[-1000:]}")
        while time.time() < deadline:
            status, _ = self._request("GET", "/session")
            if status == 200:
                return
            time.sleep(0.05)
        raise RuntimeError("opencode v1 API not ready")

    def stop_server(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def _request(self, method: str, path: str, data: dict[str, Any] | None = None, timeout: int = 120) -> tuple[int, str]:
        url = f"http://127.0.0.1:{self.port}{path}"
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("content-type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", errors="replace")

    def _actions(self, scenario: dict[str, Any], turn_index: int, repo: str) -> list[dict[str, Any]]:
        turn = scenario["turns"][turn_index]
        actions: list[dict[str, Any]] = []
        for i, op in enumerate(turn.get("ops", [])):
            if op["op"] == "write":
                actions.append(
                    {
                        "type": "tool_calls",
                        "tool_calls": [
                            {
                                "id": f"call_{turn_index}_{i}",
                                "name": "write",
                                "arguments": {
                                    "filePath": os.path.join(repo, op["path"]),
                                    "content": op.get("content", ""),
                                },
                            }
                        ],
                    }
                )
            else:
                raise ValueError(f"unsupported v1 op {op['op']}")
        actions.append({"type": "text", "text": marker_for(scenario["id"])})
        return actions

    def run_scenario(self, scenario: dict[str, Any], repo: str, pre_undo: Any = None) -> dict[str, Any]:
        self.setup()
        self._start_server(repo)
        turn_logs: list[dict[str, Any]] = []
        user_msg_ids: list[str] = []
        error: str | None = None
        sid: str | None = None
        undo_info: dict[str, Any] = {"ok": False, "kind": "opencode1_revert"}
        try:
            st, body = self._request("POST", "/session", {"title": scenario["id"]})
            if st != 200:
                raise RuntimeError(f"v1 session create failed {st}: {body[:500]}")
            sid = json.loads(body)["id"]
            for turn_index, turn in enumerate(scenario["turns"]):
                actions = self._actions(scenario, turn_index, repo)
                self.mock.set_script(f"{scenario['id']}#t{turn_index}", actions)
                payload = {
                    "model": {"providerID": "mock", "modelID": "scripted"},
                    "parts": [{"type": "text", "text": turn["prompt"]}],
                }
                # ModelRef in v1 uses providerID + modelID fields; fall back if accepted as id.
                st, body = self._request("POST", f"/session/{sid}/message", payload, timeout=180)
                summary = self.mock.summary()
                turn_logs.append({"turn": turn_index, "status": st, "mock": summary, "body_tail": body[-300:]})
                if st != 200:
                    # try alternate ModelRef shape
                    payload["model"] = {"providerID": "mock", "id": "scripted"}
                    st, body = self._request("POST", f"/session/{sid}/message", payload, timeout=180)
                    summary = self.mock.summary()
                    turn_logs[-1] = {"turn": turn_index, "status": st, "mock": summary, "body_tail": body[-300:]}
                if st != 200 or summary["consumed"] != summary["scripted_actions"] or summary["extra_requests"]:
                    raise RuntimeError(
                        f"v1 prompt failed {st} mock={summary['consumed']}/{summary['scripted_actions']}+{summary['extra_requests']} body={body[:300]}"
                    )
                stm, bm = self._request("GET", f"/session/{sid}/message")
                msgs = json.loads(bm) if stm == 200 else []
                users = [m["info"]["id"] for m in msgs if m.get("info", {}).get("role") == "user"]
                if not users:
                    raise RuntimeError("v1 no user message found")
                user_msg_ids.append(users[-1])
                between = scenario.get("between", [])
                if turn_index < len(between):
                    from .translate import apply_harness_ops

                    apply_harness_ops(repo, between[turn_index])
            if pre_undo is not None:
                pre_undo(repo)
            und = scenario.get("undo", {"type": "last_turn"})
            target = int(und.get("turn", len(scenario["turns"]) - 1))
            st, b = self._request("POST", f"/session/{sid}/revert", {"messageID": user_msg_ids[target]})
            undo_info = {
                "ok": st == 200,
                "kind": "opencode1_revert",
                "target_turn": target,
                "message_id": user_msg_ids[target],
                "status": st,
                "detail": b[:1000],
            }
        except Exception as e:  # noqa: BLE001
            error = f"{type(e).__name__}: {e}"
        finally:
            self.stop_server()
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
        self.stop_server()
