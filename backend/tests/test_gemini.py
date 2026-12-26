"""The Gemini adapter against a local stand-in server. No key, no cost, no live model."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from qualiguard.agent.gemini import GeminiModel
from qualiguard.agent.model import Conversation, ModelError, ToolOutcome, ToolSpec
from qualiguard.domain.intent import Intent
from qualiguard.ops.check_model import list_models

SCHEMA = {"type": "object", "properties": {"record_numbers": {"type": "array",
                                                              "items": {"type": "string"}}}}


@pytest.fixture
def stand_in():
    """Returns (base_url, replies to send, requests received)."""
    replies, received = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, dict(self.headers), body))
            self._reply()

        def do_GET(self):
            received.append((self.path, dict(self.headers), None))
            self._reply()

        def _reply(self):
            status, payload = replies.pop(0)
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", replies, received
    server.shutdown()


def candidate(*parts, finish="STOP"):
    return 200, {
        "candidates": [{"content": {"role": "model", "parts": list(parts)},
                        "finishReason": finish}],
        "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20,
                          "thoughtsTokenCount": 5},
    }


def model(url):
    return GeminiModel("test-key", "example-model", timeout_seconds=5, max_output_tokens=512,
                       base_url=url)


def conversation():
    return Conversation("Rules", "Why is CA-1001 late?", Intent("read"),
                        [ToolSpec("get_record", "Read", SCHEMA)])


def test_tool_call_round_trip(stand_in):
    url, replies, received = stand_in
    replies += [
        candidate({"text": "private thinking", "thought": True},
                  {"functionCall": {"id": "abc", "name": "get_record",
                                    "args": {"record_numbers": ["CA-1001"]}},
                   "thoughtSignature": "c2lnbmF0dXJl"}),
        candidate({"text": '{"summary": "ok"}'}),
    ]
    talk = conversation()

    async def run():
        adapter = model(url)
        first = await adapter.generate(talk)
        talk.turns += [first, [ToolOutcome(first.calls[0], True, {"records": []})]]
        return first, await adapter.generate(talk)

    first, second = asyncio.run(run())
    assert first.calls[0].arguments == {"record_numbers": ["CA-1001"]}
    assert first.text == ""  # private reasoning is dropped
    assert first.input_tokens + first.output_tokens == 125
    assert second.text == '{"summary": "ok"}'

    path, headers, body = received[0]
    assert "example-model" in path and "test-key" not in path
    assert {k.lower(): v for k, v in headers.items()}["x-goog-api-key"] == "test-key"
    assert body["tools"][0]["functionDeclarations"][0]["parameters_json_schema"] == SCHEMA
    assert body["generationConfig"]["maxOutputTokens"] == 512
    history = received[1][2]["contents"]
    assert [c["role"] for c in history] == ["user", "model", "user"]
    assert "thoughtSignature" in json.dumps(history[1])  # returned unchanged
    assert history[2]["parts"][0]["functionResponse"]["id"] == "abc"


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [(429, "model_quota", False), (503, "model_unavailable", True), (400, "model_rejected", False)],
)
def test_errors_are_translated_once_without_provider_details(stand_in, status, code, retryable):
    url, replies, received = stand_in
    replies.append((status, {"error": {"code": status, "message": "project 12345 secret",
                                       "status": "X"}}))
    with pytest.raises(ModelError) as failure:
        asyncio.run(model(url).generate(conversation()))
    assert (failure.value.code, failure.value.retryable) == (code, retryable)
    assert "12345" not in failure.value.message
    assert len(received) == 1  # the SDK did not retry behind our back


def test_blocked_and_unreachable(stand_in):
    url, replies, _ = stand_in
    replies.append((200, {"candidates": [{"finishReason": "SAFETY"}]}))
    with pytest.raises(ModelError, match="SAFETY"):
        asyncio.run(model(url).generate(conversation()))
    with pytest.raises(ModelError) as failure:
        asyncio.run(model("http://127.0.0.1:9").generate(conversation()))
    assert failure.value.code == "model_unavailable"


def test_operator_can_list_usable_models(stand_in, monkeypatch, capsys):
    url, replies, _ = stand_in
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", url)
    replies.append((200, {"models": [
        {"name": "models/chat-model", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/embedding-model", "supportedGenerationMethods": ["embedContent"]},
    ]}))
    list_models("test-key")
    assert capsys.readouterr().out.split() == ["chat-model"]
