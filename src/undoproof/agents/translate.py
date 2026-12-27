"""Translate scenario ops into agent-native scripted model actions."""

from __future__ import annotations

import os
from typing import Any

from ..fixtures import b64_write_command


def marker_for(scenario_id: str) -> str:
    return f"UNDOPROOF_DONE_{scenario_id}"


def opencode_actions(scenario: dict[str, Any], turn_index: int) -> list[dict[str, Any]]:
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
                            "arguments": {"path": op["path"], "content": op.get("content", "")},
                        }
                    ],
                }
            )
        elif op["op"] == "shell":
            actions.append(
                {
                    "type": "tool_calls",
                    "tool_calls": [
                        {
                            "id": f"call_{turn_index}_{i}",
                            "name": "shell",
                            "arguments": {"command": op["command"]},
                        }
                    ],
                }
            )
        else:
            raise ValueError(f"unsupported opencode op {op['op']}")
    actions.append({"type": "text", "text": marker_for(scenario["id"])})
    return actions


def gemini_actions(scenario: dict[str, Any], turn_index: int) -> list[dict[str, Any]]:
    turn = scenario["turns"][turn_index]
    actions: list[dict[str, Any]] = []
    for i, op in enumerate(turn.get("ops", [])):
        if op["op"] in {"write", "edit"}:
            actions.append(
                {
                    "type": "tool_calls",
                    "tool_calls": [
                        {
                            "id": f"call_{turn_index}_{i}",
                            "name": "write_file",
                            "arguments": {"file_path": op["path"], "content": op.get("content", "")},
                        }
                    ],
                }
            )
        elif op["op"] == "shell":
            actions.append(
                {
                    "type": "tool_calls",
                    "tool_calls": [
                        {
                            "id": f"call_{turn_index}_{i}",
                            "name": "run_shell_command",
                            "arguments": {"command": op["command"], "description": "run scenario command"},
                        }
                    ],
                }
            )
        else:
            raise ValueError(f"unsupported gemini op {op['op']}")
    actions.append({"type": "text", "text": marker_for(scenario["id"])})
    return actions


def cline_actions(scenario: dict[str, Any], turn_index: int, repo: str) -> list[dict[str, Any]]:
    turn = scenario["turns"][turn_index]
    actions: list[dict[str, Any]] = []
    for i, op in enumerate(turn.get("ops", [])):
        if op["op"] == "write":
            cmd = b64_write_command(repo, op["path"], op.get("content", ""), op.get("mode"))
            actions.append(
                {
                    "type": "tool_calls",
                    "tool_calls": [
                        {
                            "id": f"call_{turn_index}_{i}",
                            "name": "run_commands",
                            "arguments": {"commands": [cmd]},
                        }
                    ],
                }
            )
        elif op["op"] == "shell":
            actions.append(
                {
                    "type": "tool_calls",
                    "tool_calls": [
                        {
                            "id": f"call_{turn_index}_{i}",
                            "name": "run_commands",
                            "arguments": {"commands": [op["command"]]},
                        }
                    ],
                }
            )
        else:
            raise ValueError(f"unsupported cline op {op['op']}")
    actions.append(
        {
            "type": "tool_calls",
            "tool_calls": [
                {
                    "id": f"submit_{turn_index}",
                    "name": "submit_and_exit",
                    "arguments": {
                        "summary": f"Completed scenario {scenario['id']} step {turn_index + 1}.",
                        "verified": True,
                    },
                }
            ],
        }
    )
    return actions


def apply_harness_ops(repo: str, ops: list[dict[str, Any]]) -> None:
    from ..fixtures import apply_op

    for op in ops:
        apply_op(repo, op)


def abs_path(repo: str, rel: str) -> str:
    return os.path.join(repo, rel)
