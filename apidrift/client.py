"""Minimal OpenAI-compatible HTTP client (stdlib only) and response normalisation."""

from __future__ import annotations

import json
import re
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from . import TOOL_NAME, __version__
from .utils import now_iso, truncate

RAW_LIMIT = 250_000


def chat_endpoint(base_url: str) -> str:
    """Turn a typical OpenAI base_url into a chat completions URL.

    Accepted shapes:
      https://host/v1                    -> https://host/v1/chat/completions
      https://host/v1/chat/completions   -> unchanged
      https://host                       -> https://host/v1/chat/completions
      https://host/api/v3                -> https://host/api/v3/chat/completions
      https://host/v1beta/openai         -> https://host/v1beta/openai/chat/completions

    A base URL whose path already contains a version segment (v1, v3, v4, v1beta, ...)
    is treated as an API root. Other prefixes without one fall back to <prefix>/v1.
    """
    url = (base_url or "").strip().rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    path = urlparse(url).path
    has_version_segment = any(
        re.fullmatch(r"v\d+[a-z0-9]*", segment, flags=re.IGNORECASE)
        for segment in path.split("/")
        if segment
    )
    if has_version_segment:
        return url + "/chat/completions"
    return url + "/v1/chat/completions"


@dataclass
class ClientConfig:
    base_url: str
    api_key: str
    timeout: float = 60.0
    insecure: bool = False

    def __post_init__(self) -> None:
        self.chat_url = chat_endpoint(self.base_url)
        self._ssl = (
            ssl._create_unverified_context()
            if self.insecure
            else ssl.create_default_context()
        )


def _pick_headers(headers: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    if headers is None:
        return out
    for key in ("content-type", "x-request-id", "server", "date"):
        try:
            value = headers.get(key)
        except Exception:
            value = None
        if value:
            out[key] = str(value)[:300]
    return out


def _pad_truncated(text: str) -> str:
    return text[:RAW_LIMIT] + "\n…[truncated]"


def _first_content_line(line: str) -> bool:
    """Used only to estimate time-to-first-token while reading an SSE stream."""
    stripped = line.strip()
    if not stripped.startswith("data:"):
        return False
    data = stripped[5:].strip()
    if not data or data == "[DONE]":
        return False
    try:
        obj = json.loads(data)
    except Exception:
        return False
    for choice in obj.get("choices") or []:
        if not isinstance(choice, dict):
            continue
        delta = choice.get("delta") or {}
        if not isinstance(delta, dict):
            continue
        content = delta.get("content")
        if isinstance(content, str) and content:
            return True
        if isinstance(content, list) and content:
            return True
        if delta.get("reasoning_content") or delta.get("reasoning"):
            return True
    return False


def post_chat(
    cfg: ClientConfig,
    payload: dict[str, Any],
    stream: bool = False,
) -> dict[str, Any]:
    """POST one chat completion request. Never raises for HTTP/network failures."""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream" if stream else "application/json",
        "User-Agent": f"{TOOL_NAME}/{__version__}",
    }
    request = urllib.request.Request(cfg.chat_url, data=data, headers=headers, method="POST")

    started_wall = now_iso()
    started = time.perf_counter()
    status: int | None = None
    raw = ""
    error: str | None = None
    ttft_ms: float | None = None
    resp_headers: dict[str, str] = {}
    truncated = False

    try:
        resp = urllib.request.urlopen(request, timeout=cfg.timeout, context=cfg._ssl)
        status = getattr(resp, "status", None) or resp.getcode()
        resp_headers = _pick_headers(resp.headers)
        if stream:
            parts: list[str] = []
            first_at: float | None = None
            while True:
                chunk = resp.readline()
                if not chunk:
                    break
                text = chunk.decode("utf-8", errors="replace")
                parts.append(text)
                if first_at is None and _first_content_line(text):
                    first_at = time.perf_counter()
            raw = "".join(parts)
            if first_at is not None:
                ttft_ms = round((first_at - started) * 1000, 1)
        else:
            raw = resp.read().decode("utf-8", errors="replace")
        resp.close()
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            raw = ""
        resp_headers = _pick_headers(exc.headers)
        error = f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001 - CLI must turn every failure into a report
        error = f"{type(exc).__name__}: {exc}"

    latency_ms = round((time.perf_counter() - started) * 1000, 1)
    if len(raw) > RAW_LIMIT:
        raw = _pad_truncated(raw)
        truncated = True

    return {
        "started_at": started_wall,
        "endpoint": cfg.chat_url,
        "request": payload,
        "http_status": status,
        "latency_ms": latency_ms,
        "ttft_ms": ttft_ms,
        "raw_text": raw,
        "raw_truncated": truncated,
        "headers": resp_headers,
        "error": error,
    }


def content_to_text(content: Any) -> str:
    """Flatten OpenAI message content (string or list of parts) into plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif isinstance(item.get("text"), dict):
                    value = item["text"].get("value")
                    if isinstance(value, str):
                        parts.append(value)
        return "".join(parts)
    return ""


def _collect_reasoning(container: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("reasoning_content", "reasoning", "thinking"):
        value = container.get(key)
        if isinstance(value, str) and value:
            parts.append(value)
        elif isinstance(value, list) and value:
            parts.append(content_to_text(value))
    return "".join(parts)


def parse_sse(raw: str) -> dict[str, Any]:
    info: dict[str, Any] = {
        "chunks": 0,
        "content": "",
        "reasoning": "",
        "finish_reasons": [],
        "usage": None,
        "done": False,
        "model": None,
        "tool_calls": [],
        "malformed_lines": 0,
        "error_detail": "",
    }
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data:
            continue
        if data == "[DONE]":
            info["done"] = True
            continue
        try:
            obj = json.loads(data)
        except Exception:
            info["malformed_lines"] += 1
            continue
        if not isinstance(obj, dict):
            continue
        info["chunks"] += 1
        if isinstance(obj.get("model"), str):
            info["model"] = obj["model"]
        usage = obj.get("usage")
        if isinstance(usage, dict) and usage:
            info["usage"] = usage
        err = obj.get("error")
        if err:
            if isinstance(err, dict):
                info["error_detail"] = str(err.get("message") or err)[:500]
            else:
                info["error_detail"] = str(err)[:500]
        for choice in obj.get("choices") or []:
            if not isinstance(choice, dict):
                continue
            delta = choice.get("delta") or choice.get("message") or {}
            if not isinstance(delta, dict):
                continue
            text = content_to_text(delta.get("content"))
            if text:
                info["content"] += text
            reasoning = _collect_reasoning(delta)
            if reasoning:
                info["reasoning"] += reasoning
            if choice.get("finish_reason") is not None:
                info["finish_reasons"].append(choice["finish_reason"])
            tool_calls = delta.get("tool_calls")
            if isinstance(tool_calls, list):
                info["tool_calls"].extend(tool_calls)
    return info


def _fill_from_json(out: dict[str, Any], obj: dict[str, Any]) -> None:
    if isinstance(obj.get("model"), str):
        out["returned_model"] = obj["model"]
    usage = obj.get("usage")
    if isinstance(usage, dict):
        out["usage"] = usage
    err = obj.get("error")
    if err:
        if isinstance(err, dict):
            message = err.get("message") or json.dumps(err, ensure_ascii=False)
        else:
            message = str(err)
        out["error_detail"] = str(message)[:500]
    choices = obj.get("choices")
    if isinstance(choices, list) and choices:
        choice = choices[0] if isinstance(choices[0], dict) else {}
        if choice.get("finish_reason") is not None:
            out["finish_reasons"].append(choice["finish_reason"])
        message = choice.get("message")
        if not isinstance(message, dict):
            message = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
        out["content"] = content_to_text(message.get("content"))
        out["reasoning"] = _collect_reasoning(message)
        tool_calls = message.get("tool_calls")
        if isinstance(tool_calls, list):
            out["tool_calls"] = tool_calls


def summarize_sample(sample: dict[str, Any]) -> dict[str, Any]:
    """Normalise a raw sample into content / reasoning / tool calls / usage."""
    raw = sample.get("raw_text") or ""
    out: dict[str, Any] = {
        "status_code": sample.get("http_status"),
        "content": "",
        "reasoning": "",
        "tool_calls": [],
        "finish_reasons": [],
        "usage": None,
        "returned_model": None,
        "error_detail": sample.get("error") or "",
        "is_stream": False,
        "stream": None,
    }
    if raw:
        text = raw.lstrip()
        obj: Any = None
        if text.startswith("{"):
            try:
                obj = json.loads(text)
            except Exception:
                obj = None
        if isinstance(obj, dict):
            _fill_from_json(out, obj)
        elif "data:" in raw:
            info = parse_sse(raw)
            out["is_stream"] = True
            out["stream"] = info
            out["content"] = info["content"]
            out["reasoning"] = info["reasoning"]
            out["finish_reasons"] = info["finish_reasons"]
            out["usage"] = info["usage"]
            out["returned_model"] = info["model"]
            out["tool_calls"] = info["tool_calls"]
            if info.get("error_detail"):
                out["error_detail"] = info["error_detail"]
    return out


def error_text(sample: dict[str, Any], info: dict[str, Any] | None = None) -> str:
    """A short, human-readable reason extracted from a failed sample."""
    if info is None:
        info = summarize_sample(sample)
    if info.get("error_detail"):
        return truncate(str(info["error_detail"]), 300)
    if sample.get("error"):
        return truncate(str(sample["error"]), 300)
    raw = (sample.get("raw_text") or "").strip()
    if raw:
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                msg = obj.get("message") or obj.get("detail")
                if msg:
                    return truncate(str(msg), 300)
        except Exception:
            pass
        return truncate(raw, 300)
    return "无响应内容"


def as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None
