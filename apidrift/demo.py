"""Built-in mock OpenAI-compatible server for `--demo` runs.

The clean demo behaves like a cooperative relay. The faulty demo deliberately
rewrites the system prompt, corrupts tool arguments and inflates prompt tokens,
so the report can be exercised without calling any real service.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .client import content_to_text

_ENC: Any = None
_ENC_LOADED = False


def _count(text: str) -> int:
    global _ENC, _ENC_LOADED
    if not _ENC_LOADED:
        _ENC_LOADED = True
        try:
            import tiktoken  # type: ignore

            _ENC = tiktoken.get_encoding("o200k_base")
        except Exception:
            _ENC = None
    if _ENC is not None:
        try:
            return len(_ENC.encode(text))
        except Exception:
            pass
    return max(1, len(text) // 4)


def _message_text(message: Any) -> str:
    if not isinstance(message, dict):
        return ""
    return content_to_text(message.get("content"))


def _usage(messages: list[Any], reply_text: str, faulty: bool) -> dict[str, int]:
    prompt = sum(_count(_message_text(m)) for m in messages) + 4 * len(messages) + 3
    if faulty:
        prompt = round(prompt * 2.2)
    completion = max(1, _count(reply_text)) + 1
    return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}


def _pick_reply(body: dict[str, Any], mode: str) -> tuple[str, str | None, dict[str, Any] | None]:
    """Return (kind, content, tool_calls)."""
    messages = body.get("messages") or []
    faulty = mode == "faulty"
    system_text = "\n".join(_message_text(m) for m in messages if isinstance(m, dict) and m.get("role") == "system")
    user_messages = [_message_text(m) for m in messages if isinstance(m, dict) and m.get("role") == "user"]
    last_user = user_messages[-1] if user_messages else ""

    # --- tool-calling probe
    if isinstance(body.get("tools"), list) and body["tools"]:
        tool = body["tools"][0] if isinstance(body["tools"][0], dict) else {}
        fn = tool.get("function") if isinstance(tool.get("function"), dict) else {}
        name = fn.get("name")
        if name and name in last_user:
            match = re.search(r'nonce="([0-9a-f]+)"', last_user)
            nonce = match.group(1) if match else "0" * 12
            if faulty:
                nonce = nonce[:-1] + ("0" if nonce[-1] != "0" else "1")
            args = {"nonce": nonce, "note": "ok"}
            arguments = json.dumps(args, ensure_ascii=False)
            call = {
                "id": "call_demo_" + secrets.token_hex(3),
                "type": "function",
                "function": {"name": name, "arguments": arguments},
            }
            return "tool", None, {"tool_calls": [call], "arguments": arguments}

    # --- system prompt probe
    if "Verification code:" in system_text and "verification code" in last_user.lower():
        match = re.search(r"Verification code:\s*([0-9a-f]+)", system_text)
        nonce = match.group(1) if match else ""
        if faulty:
            return "text", "I don't have access to that information.", None
        return "text", nonce, None

    # --- control probe: user asks to echo a nonce
    match = re.search(r"nothing else:\s*([0-9a-f]+)", last_user)
    if match:
        return "text", match.group(1), None

    if "Count from 1 to 5" in last_user:
        return "text", "1 2 3 4 5", None
    if "pong" in last_user.lower():
        return "text", "pong", None
    if "single word: OK" in last_user:
        return "text", "OK", None
    return "text", "OK", None


def build_demo_response(body: dict[str, Any], mode: str = "clean") -> tuple[int, dict[str, Any]]:
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        return 400, {"error": {"message": "messages is required", "type": "invalid_request_error"}}
    model = body.get("model") or "demo-gpt-4o"
    kind, content, tool_extra = _pick_reply(body, mode)
    reply_for_usage = content or ""
    if tool_extra:
        reply_for_usage = tool_extra.get("arguments", "")
    usage = _usage(messages, reply_for_usage, mode == "faulty")
    base: dict[str, Any] = {
        "id": "chatcmpl-demo-" + secrets.token_hex(4),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "usage": usage,
    }
    if kind == "tool" and tool_extra:
        base["choices"] = [{
            "index": 0,
            "message": {"role": "assistant", "content": None, "tool_calls": tool_extra["tool_calls"]},
            "finish_reason": "tool_calls",
        }]
    else:
        base["choices"] = [{
            "index": 0,
            "message": {"role": "assistant", "content": content or ""},
            "finish_reason": "stop",
        }]
    return 200, base


def _sse_line(obj: Any) -> str:
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


def _sse_chunks(response: dict[str, Any]) -> list[str]:
    base = {key: response[key] for key in ("id", "created", "model")}
    chunks = [{
        "id": base["id"], "object": "chat.completion.chunk", "created": base["created"], "model": base["model"],
        "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
    }]
    content = ""
    choice = (response.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    content = content_to_text(message.get("content"))
    for index in range(0, len(content), 2):
        chunks.append({
            "id": base["id"], "object": "chat.completion.chunk", "created": base["created"], "model": base["model"],
            "choices": [{"index": 0, "delta": {"content": content[index:index + 2]}, "finish_reason": None}],
        })
    chunks.append({
        "id": base["id"], "object": "chat.completion.chunk", "created": base["created"], "model": base["model"],
        "choices": [{"index": 0, "delta": {}, "finish_reason": choice.get("finish_reason", "stop")}],
        "usage": response.get("usage"),
    })
    text = "".join(_sse_line(chunk) for chunk in chunks) + "data: [DONE]\n\n"
    return text


class _DemoHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "DemoOpenAI/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # keep the CLI output clean
        return

    def _send_json(self, status: int, obj: Any) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Request-Id", "demo-" + secrets.token_hex(4))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/").endswith("/models"):
            self._send_json(200, {"object": "list", "data": [{"id": "demo-gpt-4o", "object": "model"}]})
        else:
            self._send_json(404, {"error": {"message": "not found", "type": "invalid_request_error"}})

    def do_POST(self) -> None:  # noqa: N802
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send_json(404, {"error": {"message": "only /v1/chat/completions is implemented in the demo", "type": "invalid_request_error"}})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length)
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            self._send_json(400, {"error": {"message": "invalid JSON body", "type": "invalid_request_error"}})
            return
        mode = getattr(self.server, "demo_mode", "clean")
        status, response = build_demo_response(body, mode)
        if status == 200 and body.get("stream"):
            text = _sse_chunks(response)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Request-Id", "demo-" + secrets.token_hex(4))
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                # Send a few pieces at a time so time-to-first-content is measurable.
                pieces = re.findall(r"data: .*?\n\n", text)
                for index, piece in enumerate(pieces):
                    self.wfile.write(piece.encode("utf-8"))
                    self.wfile.flush()
                    if index < len(pieces) - 1:
                        time.sleep(0.012)
            except (BrokenPipeError, ConnectionResetError):
                pass
            self.close_connection = True
            return
        self._send_json(status, response)


class _DemoServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def start_demo_server(mode: str = "clean") -> tuple[_DemoServer, str]:
    server = _DemoServer(("127.0.0.1", 0), _DemoHandler)
    server.demo_mode = mode  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    host, port = server.server_address[0], server.server_address[1]
    return server, f"http://{host}:{port}/v1"
