"""Local scripted mock model server (OpenAI Chat Completions + Gemini REST).

No external network, no API keys, no model weights. The server listens on
127.0.0.1 only and returns deterministic scripted tool calls/text so real agent
CLIs can be driven offline.
"""

from __future__ import annotations

import json
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any


class MockState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.scenario_id: str | None = None
        self.actions: list[dict[str, Any]] = []
        self.index = 0
        self.consumed = 0
        self.extra_requests = 0
        self.requests: list[dict[str, Any]] = []
        self.title_requests = 0

    def set_script(self, scenario_id: str, actions: list[dict[str, Any]]) -> None:
        with self.lock:
            self.scenario_id = scenario_id
            self.actions = list(actions)
            self.index = 0
            self.consumed = 0
            self.extra_requests = 0
            self.requests = []
            self.title_requests = 0

    def summary(self) -> dict[str, Any]:
        with self.lock:
            return {
                "scenario_id": self.scenario_id,
                "scripted_actions": len(self.actions),
                "consumed": self.consumed,
                "extra_requests": self.extra_requests,
                "title_requests": self.title_requests,
                "requests": list(self.requests),
                "all_consumed": self.consumed == len(self.actions) and self.extra_requests == 0,
            }

    def next_action(self, *, title: bool = False, path: str = "") -> dict[str, Any]:
        with self.lock:
            if title:
                self.title_requests += 1
                return {"type": "text", "text": "Test session"}
            if self.index < len(self.actions):
                action = self.actions[self.index]
                self.index += 1
                self.consumed += 1
                self.requests.append({"path": path, "action_index": self.index - 1, "action": action})
                return action
            self.extra_requests += 1
            self.requests.append({"path": path, "action_index": None, "action": "extra"})
            return {"type": "text", "text": "done"}


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _make_handler(state: MockState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args: Any) -> None:  # noqa: ARG002
            return

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("content-length", "0") or 0)
            raw = self.rfile.read(length) if length else b""
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:
                return {"raw": raw.decode("utf-8", errors="replace")}

        def _send_json(self, obj: Any, code: int = 200) -> None:
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.send_header("connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True

        def _send_sse(self, chunks: list[Any]) -> None:
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("cache-control", "no-cache")
            self.send_header("connection", "close")
            self.end_headers()
            for chunk in chunks:
                if chunk == "[DONE]":
                    self.wfile.write(b"data: [DONE]\n\n")
                else:
                    self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
            self.wfile.flush()
            self.close_connection = True

        def do_GET(self) -> None:  # noqa: N802
            if "models" in self.path:
                self._send_json(
                    {
                        "object": "list",
                        "data": [
                            {"id": "scripted", "object": "model"},
                            {"id": "gemini-2.5-flash", "object": "model"},
                        ],
                    }
                )
            else:
                self._send_json({})

        def do_POST(self) -> None:  # noqa: N802
            req = self._read_json()
            if self.path.endswith("/chat/completions"):
                self._openai(req)
            elif "streamGenerateContent" in self.path or ":generateContent" in self.path:
                self._gemini(req)
            else:
                with state.lock:
                    state.requests.append({"path": self.path, "action_index": None, "action": "unsupported"})
                self._send_json({"error": {"message": f"unsupported path {self.path}"}}, code=404)

        def _openai(self, req: dict[str, Any]) -> None:
            messages = req.get("messages", [])
            tools = req.get("tools", [])
            is_title = not tools and any(
                m.get("role") == "system" and "You name conversations" in str(m.get("content", ""))
                for m in messages
            )
            action = state.next_action(title=is_title, path=self.path)
            stream = bool(req.get("stream"))
            now = int(time.time())
            chunks: list[dict[str, Any]] = []
            if stream:
                if action["type"] == "text":
                    chunks.append(
                        {
                            "id": "c1",
                            "object": "chat.completion.chunk",
                            "created": now,
                            "model": "scripted",
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {"role": "assistant", "content": action["text"]},
                                    "finish_reason": None,
                                }
                            ],
                        }
                    )
                    chunks.append(
                        {
                            "id": "c1",
                            "object": "chat.completion.chunk",
                            "created": now,
                            "model": "scripted",
                            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        }
                    )
                else:
                    tool_calls = []
                    for j, tc in enumerate(action.get("tool_calls", [])):
                        tool_calls.append(
                            {
                                "index": j,
                                "id": tc.get("id", f"call_{state.consumed}_{j}"),
                                "type": "function",
                                "function": {
                                    "name": tc["name"],
                                    "arguments": json.dumps(tc.get("arguments", {})),
                                },
                            }
                        )
                    chunks.append(
                        {
                            "id": "c1",
                            "object": "chat.completion.chunk",
                            "created": now,
                            "model": "scripted",
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {"role": "assistant", "content": None, "tool_calls": tool_calls},
                                    "finish_reason": None,
                                }
                            ],
                        }
                    )
                    chunks.append(
                        {
                            "id": "c1",
                            "object": "chat.completion.chunk",
                            "created": now,
                            "model": "scripted",
                            "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
                        }
                    )
                self._send_sse([*chunks, "[DONE]"])
                return
            if action["type"] == "text":
                message = {"role": "assistant", "content": action["text"]}
                finish = "stop"
            else:
                message = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": tc.get("id", f"call_{state.consumed}_{j}"),
                            "type": "function",
                            "function": {"name": tc["name"], "arguments": json.dumps(tc.get("arguments", {}))},
                        }
                        for j, tc in enumerate(action.get("tool_calls", []))
                    ],
                }
                finish = "tool_calls"
            self._send_json(
                {
                    "id": "c1",
                    "object": "chat.completion",
                    "created": now,
                    "model": "scripted",
                    "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
            )

        def _gemini(self, req: dict[str, Any]) -> None:
            action = state.next_action(path=self.path)
            if action["type"] == "text":
                parts: list[dict[str, Any]] = [{"text": action["text"]}]
            else:
                parts = []
                for tc in action.get("tool_calls", []):
                    parts.append(
                        {
                            "functionCall": {
                                "name": tc["name"],
                                "args": tc.get("arguments", {}),
                                "id": tc.get("id", f"call_{state.consumed}"),
                            }
                        }
                    )
            resp = {
                "candidates": [
                    {
                        "content": {"role": "model", "parts": parts},
                        "finishReason": "STOP",
                        "index": 0,
                    }
                ],
                "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1, "totalTokenCount": 2},
                "modelVersion": "gemini-2.5-flash",
                "responseId": "r1",
            }
            if "streamGenerateContent" in self.path:
                body = ("data: " + json.dumps(resp) + "\n\n").encode()
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("cache-control", "no-cache")
                self.send_header("connection", "close")
                self.end_headers()
                self.wfile.write(body)
                self.wfile.flush()
                self.close_connection = True
            else:
                self._send_json(resp)

    return Handler


class ScriptedMockServer:
    def __init__(self) -> None:
        self.state = MockState()
        self.httpd = _ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self.state))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> ScriptedMockServer:
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def set_script(self, scenario_id: str, actions: list[dict[str, Any]]) -> None:
        self.state.set_script(scenario_id, actions)

    def summary(self) -> dict[str, Any]:
        return self.state.summary()
