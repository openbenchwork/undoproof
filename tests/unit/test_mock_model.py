import json
import urllib.request

from undoproof.mock_model import ScriptedMockServer


def _post(url, obj):
    req = urllib.request.Request(url, data=json.dumps(obj).encode(), method="POST")
    req.add_header("content-type", "application/json")
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, r.headers.get("content-type", ""), r.read().decode()


def test_mock_openai_sse_tool_call_and_title_skip():
    mock = ScriptedMockServer().start()
    try:
        mock.set_script(
            "s1",
            [
                {
                    "type": "tool_calls",
                    "tool_calls": [{"id": "c1", "name": "write", "arguments": {"path": "a.txt", "content": "hi"}}],
                },
                {"type": "text", "text": "done"},
            ],
        )
        base = mock.base_url
        # title request is skipped without consuming script
        st, ct, body = _post(
            base + "/v1/chat/completions",
            {"model": "scripted", "stream": True, "messages": [{"role": "system", "content": "You name conversations"}]},
        )
        assert st == 200 and "text/event-stream" in ct and "Test session" in body
        st, ct, body = _post(
            base + "/v1/chat/completions",
            {"model": "scripted", "stream": True, "tools": [{"type": "function", "function": {"name": "write"}}], "messages": []},
        )
        assert "tool_calls" in body and "write" in body and "data: [DONE]" in body
        st, ct, body = _post(
            base + "/v1/chat/completions",
            {"model": "scripted", "stream": False, "tools": [{"type": "function", "function": {"name": "write"}}], "messages": []},
        )
        assert json.loads(body)["choices"][0]["message"]["content"] == "done"
        summary = mock.summary()
        assert summary["consumed"] == 2 and summary["title_requests"] == 1 and summary["all_consumed"]
    finally:
        mock.stop()


def test_mock_gemini_function_call_and_extra_request_tracking():
    mock = ScriptedMockServer().start()
    try:
        mock.set_script(
            "s2",
            [
                {
                    "type": "tool_calls",
                    "tool_calls": [{"name": "write_file", "arguments": {"file_path": "x", "content": "y"}}],
                }
            ],
        )
        st, ct, body = _post(
            mock.base_url + "/v1beta/models/gemini-2.5-flash:streamGenerateContent?alt=sse",
            {"contents": [{"parts": [{"text": "hi"}]}]},
        )
        assert st == 200 and "functionCall" in body and "write_file" in body
        st, ct, body = _post(mock.base_url + "/v1beta/models/gemini-2.5-flash:generateContent", {"contents": []})
        assert "done" in body
        summary = mock.summary()
        assert summary["consumed"] == 1 and summary["extra_requests"] == 1 and not summary["all_consumed"]
    finally:
        mock.stop()


def test_mock_get_models_list():
    mock = ScriptedMockServer().start()
    try:
        with urllib.request.urlopen(mock.base_url + "/v1/models", timeout=10) as r:
            data = json.loads(r.read())
        assert any(m["id"] == "scripted" for m in data["data"])
    finally:
        mock.stop()
