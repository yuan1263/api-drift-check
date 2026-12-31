"""Unit and integration tests for api-drift-check v0.1 (standard library unittest)."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apidrift.checks import run_checks  # noqa: E402
from apidrift.cli import build_comparison, main  # noqa: E402
from apidrift.client import ClientConfig, chat_endpoint, parse_sse  # noqa: E402
from apidrift.demo import start_demo_server  # noqa: E402
from apidrift.report import render_html  # noqa: E402


def _run_demo(mode: str, samples: int = 2) -> dict:
    server, base_url = start_demo_server(mode)
    try:
        cfg = ClientConfig(base_url=base_url, api_key="sk-demo-local-only", timeout=20)
        return run_checks(cfg, model="demo-gpt-4o", samples=samples)
    finally:
        server.shutdown()
        server.server_close()


class ChecksWithMockServer(unittest.TestCase):
    def test_clean_demo_has_no_anomalies(self) -> None:
        result = _run_demo("clean")
        self.assertEqual(result["verdict"]["level"], "clean")
        statuses = {c["id"]: c["status"] for c in result["checks"]}
        for check_id in (
            "basic_chat",
            "stream_chat",
            "instruction_echo",
            "system_prompt",
            "tool_call",
            "usage_reported",
            "token_accounting",
            "token_stability",
        ):
            self.assertEqual(statuses[check_id], "pass", check_id)
        self.assertEqual(statuses["latency"], "info")

    def test_faulty_demo_is_caught_in_three_places(self) -> None:
        result = _run_demo("faulty")
        self.assertEqual(result["verdict"]["level"], "suspicious")
        anomalies = sorted(c["id"] for c in result["checks"] if c["status"] == "anomaly")
        self.assertEqual(anomalies, ["system_prompt", "token_accounting", "tool_call"])
        system = next(c for c in result["checks"] if c["id"] == "system_prompt")
        self.assertIn("没有出现在回复里", system["summary"])
        self.assertTrue(system["metrics"]["nonce"])
        token = next(c for c in result["checks"] if c["id"] == "token_accounting")
        self.assertGreater(token["metrics"]["reported_prompt_tokens"], token["metrics"]["high"])


class ClientHelpers(unittest.TestCase):
    def test_chat_endpoint_accepts_both_forms(self) -> None:
        self.assertEqual(chat_endpoint("https://x.test/v1"), "https://x.test/v1/chat/completions")
        self.assertEqual(chat_endpoint("https://x.test/v1/"), "https://x.test/v1/chat/completions")
        self.assertEqual(
            chat_endpoint("https://x.test/v1/chat/completions"),
            "https://x.test/v1/chat/completions",
        )
        self.assertEqual(chat_endpoint("https://x.test"), "https://x.test/v1/chat/completions")
        self.assertEqual(chat_endpoint("https://x.test/api/v3"), "https://x.test/api/v3/chat/completions")
        self.assertEqual(chat_endpoint("https://x.test/v1beta/openai"), "https://x.test/v1beta/openai/chat/completions")
        self.assertEqual(chat_endpoint("https://x.test/proxy"), "https://x.test/proxy/v1/chat/completions")

    def test_parse_sse_collects_content_usage_and_done(self) -> None:
        raw = "\n".join([
            'data: {"model":"demo","choices":[{"delta":{"content":"po"}}]}',
            'data: {"choices":[{"delta":{"content":"ng"},"finish_reason":"stop"}],"usage":{"prompt_tokens":5,"completion_tokens":1,"total_tokens":6}}',
            "data: [DONE]",
            "data: {not-json}",
            ": keep-alive",
            "",
        ])
        info = parse_sse(raw)
        self.assertEqual(info["content"], "pong")
        self.assertEqual(info["usage"]["total_tokens"], 6)
        self.assertTrue(info["done"])
        self.assertEqual(info["chunks"], 2)
        self.assertEqual(info["finish_reasons"], ["stop"])
        self.assertEqual(info["malformed_lines"], 1)


class ReportAndComparison(unittest.TestCase):
    def _sample_report(self, statuses: list[str], latency_ms: float) -> dict:
        ids = ["basic_chat", "stream_chat", "latency"]
        checks = []
        for check_id, status in zip(ids, statuses):
            checks.append({
                "id": check_id,
                "title": check_id,
                "category": "test",
                "strength": "确定性",
                "status": status,
                "summary": "summary",
                "detail": "",
                "limitation": "",
                "sample_ids": [],
                "metrics": {"basic_latency_ms": latency_ms} if check_id == "latency" else {},
            })
        return {
            "schema": "apidrift.report.v1",
            "meta": {"report_id": "r-test"},
            "verdict": {"level": "clean", "label": "未发现异常", "text": "ok"},
            "checks": checks,
            "samples": [],
            "comparison": None,
        }

    def test_comparison_marks_regressions_and_improvements(self) -> None:
        previous = self._sample_report(["pass", "anomaly", "info"], 100.0)
        current = self._sample_report(["anomaly", "pass", "info"], 130.0)
        comparison = build_comparison(previous, current)
        changes = {c["id"]: c for c in comparison["changes"]}
        self.assertEqual(set(changes), {"basic_chat", "stream_chat"})
        self.assertEqual(changes["basic_chat"]["direction"], "regressed")
        self.assertEqual(changes["basic_chat"]["direction_label"], "变差")
        self.assertEqual(changes["stream_chat"]["direction"], "improved")
        self.assertEqual(changes["stream_chat"]["direction_label"], "变好")
        self.assertEqual(comparison["latency"]["delta_pct"], 30.0)

    def test_report_escapes_untrusted_text(self) -> None:
        report = {
            "schema": "apidrift.report.v1",
            "meta": {
                "tool": "api-drift-check",
                "tool_version": "0.1.0",
                "report_id": "r-xss",
                "generated_at": "2026-01-01T00:00:00+00:00",
                "relay_name": "<script>alert('x')</script>",
                "host": "x.test",
                "base_url": "https://x.test/v1",
                "model": "<b>m</b>",
                "api_key_masked": "sk-***",
                "demo": True,
                "demo_mode": "clean",
                "group": "",
                "price": "",
                "settings": {},
                "client": {},
            },
            "verdict": {"level": "clean", "label": "未发现异常", "text": "ok"},
            "checks": [],
            "samples": [],
            "comparison": None,
        }
        html = render_html(report)
        self.assertNotIn("<script>alert('x')</script>", html)
        self.assertIn("&lt;script&gt;alert(&#x27;x&#x27;)&lt;/script&gt;", html)
        self.assertNotIn("<b>m</b>", html)
        self.assertIn("&lt;b&gt;m&lt;/b&gt;", html)


class CommandLineEndToEnd(unittest.TestCase):
    def test_cli_clean_and_faulty_exit_codes_and_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = main(["--demo", "clean", "--samples", "1", "--out", str(out_dir)])
            self.assertEqual(code, 0)
            self.assertIn("未发现异常", buffer.getvalue())
            html_files = list(out_dir.glob("*.html"))
            json_files = list(out_dir.glob("*.json"))
            self.assertEqual(len(html_files), 1)
            self.assertEqual(len(json_files), 1)
            data = json.loads(json_files[0].read_text(encoding="utf-8"))
            self.assertEqual(data["schema"], "apidrift.report.v1")
            self.assertEqual(data["meta"]["demo_mode"], "clean")
            self.assertTrue(data["meta"]["demo"])
            self.assertIn("<!doctype html>", html_files[0].read_text(encoding="utf-8").lower())

            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = main(["--demo", "faulty", "--samples", "1", "--out", str(out_dir), "--no-compare"])
            self.assertEqual(code, 2)
            self.assertIn("发现 3 项异常信号", buffer.getvalue())
            self.assertIn("演示数据", buffer.getvalue())
            self.assertEqual(len(list(out_dir.glob("*.html"))), 2)

    def test_missing_base_url_is_a_usage_error(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stderr(buffer):
            with self.assertRaises(SystemExit) as raised:
                main(["--model", "x", "--key", "sk-test"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("--base-url", buffer.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
