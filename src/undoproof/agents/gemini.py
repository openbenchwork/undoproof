"""Gemini CLI driver using real interactive terminal automation (PTY).

Drives the real Gemini CLI TUI with a scripted local mock model. Edit tools
await approval, which creates the real shadow-git checkpoint JSON files; undo
is performed with the real `/restore <checkpoint>` slash command.
"""

from __future__ import annotations

import fcntl
import glob
import json
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import termios
import time
from typing import Any

from ..mock_model import ScriptedMockServer
from ..runtime import (
    GEMINI_062_BIN,
    GEMINI_062_VERSION,
    GEMINI_074_BIN,
    GEMINI_074_VERSION,
    NODE_BIN_DIR,
)
from .translate import gemini_actions, marker_for


def clean_terminal(data: bytes) -> str:
    text = data.decode("utf-8", errors="replace")
    text = re.sub(r"\x1b\[[0-9;?<>=]*[a-zA-Z]", "", text)
    text = re.sub(r"\x1b[()][A-Z0-9]", "", text)
    text = re.sub(r"\x1b\][^\x07\x1b]*(\x07|\x1b\\)", "", text)
    text = re.sub(r"\x1b[=>]", "", text)
    return text


class PtyGemini:
    def __init__(self, argv: list[str], repo: str, env: dict[str, str], log_path: str | None = None) -> None:
        self.master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 55, 200, 0, 0))
        self.proc = subprocess.Popen(
            argv,
            cwd=repo,
            env=env,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            close_fds=True,
            start_new_session=True,
        )
        os.close(slave)
        self.raw = bytearray()
        self.closed = False
        self.log_path = log_path
        self._log = open(log_path, "wb") if log_path else None

    def pump(self, timeout: float = 0.05) -> bool:
        if self.closed:
            return False
        r, _, _ = select.select([self.master], [], [], timeout)
        if not r:
            return True
        try:
            data = os.read(self.master, 65536)
        except OSError:
            self.closed = True
            return False
        if not data:
            self.closed = True
            return False
        self.raw.extend(data)
        if self._log:
            self._log.write(data)
            self._log.flush()
        return True

    def send(self, text: str) -> None:
        os.write(self.master, text.encode())

    def wait_pattern(self, pattern: str, timeout: float, offset: int = 0, compact: bool = False) -> re.Match[str] | None:
        rx = re.compile(pattern)
        start = time.time()
        while time.time() - start < timeout:
            txt = clean_terminal(bytes(self.raw[offset:]))
            if compact:
                txt = re.sub(r"\s+", "", txt)
            m = rx.search(txt)
            if m:
                return m
            if not self.pump(0.05):
                # process may have exited; check one last time
                txt = clean_terminal(bytes(self.raw[offset:]))
                if compact:
                    txt = re.sub(r"\s+", "", txt)
                return rx.search(txt)
        return None

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    self.proc.kill()
                except ProcessLookupError:
                    pass
        if not self.closed:
            try:
                os.close(self.master)
            except OSError:
                pass
            self.closed = True
        if self._log:
            self._log.close()
            self._log = None


class GeminiDriver:
    def __init__(
        self,
        mock: ScriptedMockServer,
        worker_root: str,
        *,
        version: str = "0.74.1",
    ) -> None:
        self.mock = mock
        self.worker_root = os.path.abspath(worker_root)
        self.version = version
        if version == "0.62.0":
            self.bin = GEMINI_062_BIN
            self.version = GEMINI_062_VERSION
        else:
            self.bin = GEMINI_074_BIN
            self.version = GEMINI_074_VERSION
        self.home = os.path.join(self.worker_root, "home")
        self._initialized = False
        self._startup_done = False

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        for k in list(env):
            if k.startswith("GEMINI_") or k.startswith("GOOGLE_GEMINI"):
                env.pop(k, None)
        env.update(
            {
                "HOME": self.home,
                "PATH": f"{NODE_BIN_DIR}:{self.bin.parent}:{os.environ.get('PATH', '')}",
                "GEMINI_API_KEY": "dummy",
                "GOOGLE_GEMINI_BASE_URL": self.mock.base_url,
                "GEMINI_CLI_NO_UPDATE": "1",
                "TERM": "xterm-256color",
                "COLORTERM": "truecolor",
                "NO_COLOR": "0",
                "GIT_TERMINAL_PROMPT": "0",
            }
        )
        return env

    def setup(self) -> None:
        if self._initialized:
            return
        shutil.rmtree(self.home, ignore_errors=True)
        gemini_dir = os.path.join(self.home, ".gemini")
        os.makedirs(gemini_dir, exist_ok=True)
        settings = {
            "general": {"checkpointing": {"enabled": True}, "disableUpdateNag": True},
            "privacy": {"usageStatisticsEnabled": False},
            "security": {"auth": {"selectedType": "gemini-api-key"}},
        }
        with open(os.path.join(gemini_dir, "settings.json"), "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
        self._initialized = True

    def _checkpoint_files(self) -> set[str]:
        pattern = os.path.join(self.home, ".gemini", "tmp", "*", "checkpoints", "*.json")
        return set(glob.glob(pattern))

    def _spawn(self, repo: str, log_path: str) -> PtyGemini:
        argv = [str(self.bin), "--skip-trust", "-m", "gemini-2.5-flash"]
        return PtyGemini(argv, repo, self._env(), log_path=log_path)

    def run_scenario(self, scenario: dict[str, Any], repo: str, pre_undo: Any = None) -> dict[str, Any]:
        self.setup()
        os.makedirs(os.path.join(self.home, ".gemini", "tmp"), exist_ok=True)
        scn_log_dir = os.path.join(self.worker_root, "logs")
        os.makedirs(scn_log_dir, exist_ok=True)
        log_path = os.path.join(scn_log_dir, f"{scenario['id']}.raw")
        ses = self._spawn(repo, log_path)
        turn_logs: list[dict[str, Any]] = []
        turn_checkpoints: list[list[str]] = []
        error: str | None = None
        undo_info: dict[str, Any] = {"ok": False, "kind": "gemini_restore"}
        try:
            if not self._startup_done:
                # First TUI launch in a fresh HOME renders the welcome tips;
                # later launches in the same HOME go straight to the prompt.
                if not ses.wait_pattern(r"Tips for getting started", 120, compact=False):
                    if not ses.wait_pattern(r"Type your message", 30, compact=False):
                        tail = clean_terminal(bytes(ses.raw[-3000:]))
                        raise RuntimeError(f"gemini TUI did not reach prompt: {tail[-800:]}")
                self._startup_done = True
            else:
                if not ses.wait_pattern(r"Type your message", 30, compact=False):
                    tail = clean_terminal(bytes(ses.raw[-3000:]))
                    raise RuntimeError(f"gemini TUI did not reach prompt: {tail[-800:]}")
            time.sleep(0.4)
            for turn_index, turn in enumerate(scenario["turns"]):
                actions = gemini_actions(scenario, turn_index)
                self.mock.set_script(f"{scenario['id']}#t{turn_index}", actions)
                ops = [op for op in turn.get("ops", []) if op["op"] in {"write", "edit"}]
                existing_cp = self._checkpoint_files()
                turn_offset = len(ses.raw)
                offset = turn_offset
                consumed_before = self.mock.summary()["consumed"]
                ses.send(turn["prompt"])
                time.sleep(0.45)
                ses.send("\r")
                # Under CPU load the TUI can take a moment after startup to accept
                # input; retry Enter (and re-type once if needed) only if the mock
                # model never received the request.
                requested = False
                t0 = time.time()
                while time.time() - t0 < 20:
                    if self.mock.summary()["consumed"] > consumed_before:
                        requested = True
                        break
                    if not ses.pump(0.05) and ses.proc.poll() is not None:
                        break
                if not requested:
                    ses.send("\r")
                    t0 = time.time()
                    while time.time() - t0 < 8:
                        if self.mock.summary()["consumed"] > consumed_before:
                            requested = True
                            break
                        ses.pump(0.05)
                if not requested:
                    ses.send("\x15")
                    time.sleep(0.15)
                    ses.send(turn["prompt"])
                    time.sleep(0.45)
                    ses.send("\r")
                    t0 = time.time()
                    while time.time() - t0 < 20:
                        if self.mock.summary()["consumed"] > consumed_before:
                            requested = True
                            break
                        ses.pump(0.05)
                if not requested:
                    raise RuntimeError("gemini prompt was not submitted (mock saw no request)")
                # Approve one edit tool (and its checkpoint) per op.
                for op_i, _op in enumerate(ops):
                    start = time.time()
                    new_cps: list[str] = []
                    while time.time() - start < 150:
                        new_cps = sorted(self._checkpoint_files() - existing_cp)
                        if len(new_cps) > op_i:
                            break
                        if not ses.pump(0.05) and ses.proc.poll() is not None:
                            break
                    if len(new_cps) <= op_i:
                        raise RuntimeError(
                            f"gemini checkpoint {op_i} not created; tail={clean_terminal(bytes(ses.raw[-2000:]))[-500:]}"
                        )
                    dialog = ses.wait_pattern(r"Apply this change\?|Allow once|Allow execution", 60, offset=offset)
                    if dialog is None:
                        raise RuntimeError(
                            f"gemini approval dialog not seen for op {op_i}; tail={clean_terminal(bytes(ses.raw[-2000:]))[-500:]}"
                        )
                    offset = len(ses.raw)
                    ses.send("\r")
                    time.sleep(0.15)
                    # wait for the approval dialog to clear/tool to execute a little
                    end = time.time() + 0.35
                    while time.time() < end:
                        ses.pump(0.05)
                    offset = len(ses.raw)
                marker = marker_for(scenario["id"])
                # marker is rendered in the TUI; search compact text to survive wrapping
                start = time.time()
                found = False
                while time.time() - start < 90:
                    txt = clean_terminal(bytes(ses.raw[turn_offset:]))
                    if marker in txt or marker in re.sub(r"\s+", "", txt):
                        found = True
                        break
                    if not ses.pump(0.05) and ses.proc.poll() is not None:
                        break
                if not found:
                    raise RuntimeError(
                        f"gemini final marker not seen; tail={clean_terminal(bytes(ses.raw[-2000:]))[-500:]}"
                    )
                # wait for output to go quiet after the final marker
                last_len = len(ses.raw)
                quiet_start = time.time()
                end = time.time() + 4.0
                while time.time() < end:
                    ses.pump(0.05)
                    if len(ses.raw) != last_len:
                        last_len = len(ses.raw)
                        quiet_start = time.time()
                    if time.time() - quiet_start > 0.45:
                        break
                summary = self.mock.summary()
                new_all = sorted(self._checkpoint_files() - existing_cp)
                turn_checkpoints.append(new_all)
                turn_logs.append(
                    {
                        "turn": turn_index,
                        "mock": summary,
                        "checkpoints": [os.path.basename(p) for p in new_all],
                    }
                )
                if summary["consumed"] != summary["scripted_actions"]:
                    raise RuntimeError(
                        f"gemini script not fully consumed: {summary['consumed']}/{summary['scripted_actions']}"
                    )
                between = scenario.get("between", [])
                if turn_index < len(between):
                    from .translate import apply_harness_ops

                    apply_harness_ops(repo, between[turn_index])
            if pre_undo is not None:
                pre_undo(repo)
            und = scenario.get("undo", {"type": "last_turn"})
            target_turn = int(und.get("turn", len(scenario["turns"]) - 1))
            cps = turn_checkpoints[target_turn]
            if not cps:
                raise RuntimeError(f"no checkpoint captured for turn {target_turn}")
            cp = cps[0]
            stem = os.path.splitext(os.path.basename(cp))[0]
            # let the TUI settle before injecting the slash command
            last_len = len(ses.raw)
            quiet_start = time.time()
            end = time.time() + 3.0
            while time.time() < end:
                ses.pump(0.05)
                if len(ses.raw) != last_len:
                    last_len = len(ses.raw)
                    quiet_start = time.time()
                if quiet_start and time.time() - quiet_start > 0.4:
                    break
            offset = len(ses.raw)
            ses.send(f"/restore {stem}")
            time.sleep(0.45)
            ses.send("\r")
            rx = (
                r"Restored project to the state before the tool call\."
                r"|File not found:[^\n]*"
                r"|Checkpointing is not enabled[^\n]*"
                r"|Git service is not available[^\n]*"
                r"|could not be found[^\n]*"
                r"|Checkpoint file is invalid[^\n]*"
                r"|No restorable tool calls[^\n]*"
            )
            match = ses.wait_pattern(rx, 45, offset=offset)
            if match is None:
                ses.send("\r")
                match = ses.wait_pattern(rx, 30, offset=offset)
            detail = match.group(0)[:300] if match else "no restore response observed"
            undo_info = {
                "ok": bool(match and detail.startswith("Restored project")),
                "kind": "gemini_restore",
                "checkpoint": os.path.basename(cp),
                "target_turn": target_turn,
                "detail": detail,
            }
            if not undo_info["ok"]:
                # CLI-reported restore error is an observed result, not driver failure.
                pass
            else:
                # Gemini CLI re-schedules the restored edit tool call after
                # /restore (source: restoreCommand returns type 'tool' ->
                # schedule_tool). Let that deterministic follow-up settle before
                # snapshotting so repeated runs observe the same final tree.
                end = time.time() + 1.2
                while time.time() < end:
                    ses.pump(0.05)
        except Exception as e:  # noqa: BLE001
            error = f"{type(e).__name__}: {e}"
        finally:
            ses.close()
        return {
            "completed": error is None,
            "error": error,
            "undo_ok": bool(undo_info.get("ok")),
            "undo": undo_info,
            "turns": turn_logs,
            "agent_version": self.version,
        }

    def close(self) -> None:
        return None
