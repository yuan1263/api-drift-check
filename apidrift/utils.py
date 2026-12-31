"""Shared helpers for api-drift-check."""

from __future__ import annotations

import re
import secrets
from datetime import datetime
from urllib.parse import urlparse

STATUS_LABELS = {
    "pass": "通过",
    "anomaly": "异常信号",
    "unsupported": "未观测",
    "inconclusive": "无法判定",
    "info": "仅记录",
}

# Print order and HTML filter order.
STATUS_ORDER = ["anomaly", "inconclusive", "unsupported", "pass", "info"]

VERDICT_LABELS = {
    "clean": "未发现异常",
    "suspicious": "发现异常信号",
    "inconclusive": "无法判定",
    "error": "基础调用失败",
}


def now_iso() -> str:
    """Local time with UTC offset, second precision."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def make_report_id() -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"adc-{stamp}-{secrets.token_hex(2)}"


def new_nonce(nbytes: int = 6) -> str:
    """Short, unambiguous lowercase hex nonce (12 chars by default)."""
    return secrets.token_hex(nbytes)


def mask_key(key: str | None) -> str:
    if not key:
        return "（未提供）"
    if len(key) <= 8:
        return "•" * len(key)
    return f"{key[:3]}…{key[-4:]}"


def host_of(url: str) -> str:
    try:
        parsed = urlparse(url)
        return parsed.netloc or url
    except Exception:
        return url


def slugify(text: str, limit: int = 48) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "-", text or "").strip("-.")
    value = value[:limit].rstrip("-.")
    return value or "report"


def human_ms(value: float | int | None) -> str:
    if value is None:
        return "—"
    if value >= 1000:
        return f"{value / 1000:.2f} s"
    return f"{value:.0f} ms"


def truncate(text: str, limit: int = 120) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"
