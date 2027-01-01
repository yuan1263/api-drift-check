"""Command line interface for api-drift-check v0.2."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import platform
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

from . import TOOL_NAME, __version__
from .checks import DEFAULT_ENCODING, run_checks
from .client import ClientConfig, chat_endpoint
from .demo import start_demo_server
from .report import render_html
from .utils import STATUS_LABELS, host_of, make_report_id, mask_key, now_iso, slugify

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def default_output_dir() -> Path:
    """Where reports go when --out is not given.

    A frozen one-file build may sit in a read-only or temporary location, so
    write next to the EXE the user actually ran. Running from source keeps the
    traditional project-level reports/ directory.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "reports"
    return PROJECT_ROOT / "reports"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="api-drift-check",
        description="给 OpenAI 兼容 API 做一份本地、可复现的体检报告。不证明模型身份，只给证据。",
    )
    parser.add_argument("--base-url", help="OpenAI 兼容接口的 Base URL，例如 https://xxx/v1")
    parser.add_argument("--key", help="API Key；不填则读环境变量 APIDRIFT_KEY / OPENAI_API_KEY，或交互输入")
    parser.add_argument("--model", help="模型名，例如 claude-sonnet-4-5、gpt-4o-mini")
    parser.add_argument("--name", default="", help="报告里显示的站点名（默认取 URL 的 host）")
    parser.add_argument("--group", default="", help="可选：分组名（计入报告，也会参与基线对比）")
    parser.add_argument("--price", default="", help="可选：价格或倍率说明，例如 0.5x（只记录，不用于判定）")
    parser.add_argument("--samples", type=int, default=3, help="重复请求次数，用于 prompt_tokens 稳定性（默认 3）")
    parser.add_argument("--timeout", type=float, default=60.0, help="单次请求超时秒数（默认 60）")
    parser.add_argument("--encoding", default=DEFAULT_ENCODING, help="本地 token 估算用的 tiktoken 编码（默认 o200k_base）")
    parser.add_argument(
        "--out",
        default="",
        help="报告输出目录（默认：EXE 同目录的 reports/；源码运行时是项目下的 reports/）",
    )
    parser.add_argument("--baseline", default="", help="指定一份旧报告 JSON 作为对比基线")
    parser.add_argument("--no-compare", action="store_true", help="不和之前的报告做对比")
    parser.add_argument("--open", dest="open_browser", action="store_true", help="生成后用默认浏览器打开 HTML 报告")
    parser.add_argument("--insecure", action="store_true", help="跳过 TLS 证书校验（仅在明确知道原因时使用）")
    parser.add_argument(
        "--demo",
        nargs="?",
        const="clean",
        choices=["clean", "faulty"],
        help="用内置模拟接口演示：clean（默认，未发现异常）或 faulty（故意掺假）",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _resolve_key(args: argparse.Namespace, parser: argparse.ArgumentParser) -> str:
    if args.key:
        return args.key
    for env_name in ("APIDRIFT_KEY", "OPENAI_API_KEY"):
        value = os.environ.get(env_name)
        if value:
            return value
    if sys.stdin is not None and sys.stdin.isatty():
        try:
            value = getpass.getpass("API Key（输入不回显）: ").strip()
        except (EOFError, KeyboardInterrupt):
            value = ""
        if value:
            return value
    parser.error("缺少 API Key：请传 --key，或设置 APIDRIFT_KEY / OPENAI_API_KEY 环境变量。")


def _dedupe_path(directory: Path, stem: str) -> Path:
    candidate = directory / f"{stem}.json"
    index = 2
    while candidate.exists():
        candidate = directory / f"{stem}-{index}.json"
        index += 1
    return candidate


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("schema") == "apidrift.report.v1":
            return data
    except Exception:
        return None
    return None


def find_previous(
    out_dir: Path,
    base_url: str,
    model: str,
    group: str,
    exclude_report_id: str,
) -> dict[str, Any] | None:
    candidates: list[tuple[str, dict[str, Any]]] = []
    for path in out_dir.glob("report-*.json"):
        data = _load_json(path)
        if not data:
            continue
        meta = data.get("meta") or {}
        if meta.get("demo"):
            continue
        if meta.get("report_id") == exclude_report_id:
            continue
        if meta.get("base_url") != base_url or meta.get("model") != model:
            continue
        if (meta.get("group") or "") != (group or ""):
            continue
        candidates.append((str(meta.get("generated_at") or ""), data))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[-1][1]


def build_comparison(previous: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    previous_checks = {c.get("id"): c for c in previous.get("checks") or [] if isinstance(c, dict)}
    current_checks = {c.get("id"): c for c in current.get("checks") or [] if isinstance(c, dict)}
    changes: list[dict[str, Any]] = []
    for check_id, before in previous_checks.items():
        after = current_checks.get(check_id)
        if after is None:
            continue
        before_status = before.get("status", "")
        after_status = after.get("status", "")
        if before_status == after_status:
            continue
        if before_status == "pass" and after_status == "anomaly":
            direction, direction_label = "regressed", "变差"
        elif before_status == "anomaly" and after_status == "pass":
            direction, direction_label = "improved", "变好"
        else:
            direction, direction_label = "changed", "变化"
        changes.append({
            "id": check_id,
            "title": after.get("title") or before.get("title") or check_id,
            "before": before_status,
            "after": after_status,
            "before_label": STATUS_LABELS.get(before_status, before_status),
            "after_label": STATUS_LABELS.get(after_status, after_status),
            "direction": direction,
            "direction_label": direction_label,
        })

    def latency_of(report: dict[str, Any]) -> float | None:
        for check in report.get("checks") or []:
            if check.get("id") == "latency":
                value = (check.get("metrics") or {}).get("basic_latency_ms")
                if isinstance(value, (int, float)):
                    return float(value)
        return None

    before_ms = latency_of(previous)
    after_ms = latency_of(current)
    latency = None
    if before_ms is not None and after_ms is not None:
        latency = {
            "before_ms": round(before_ms, 1),
            "after_ms": round(after_ms, 1),
            "delta_pct": round((after_ms - before_ms) / before_ms * 100, 1) if before_ms else None,
        }
    prev_meta = previous.get("meta") or {}
    prev_verdict = previous.get("verdict") or {}
    return {
        "baseline_report_id": prev_meta.get("report_id", ""),
        "baseline_generated_at": prev_meta.get("generated_at", ""),
        "changes": changes,
        "latency": latency,
        "verdict_before": prev_verdict.get("label", ""),
        "verdict_after": current.get("verdict", {}).get("label", ""),
    }


def _write_and_print(report: dict[str, Any], out_dir: Path, open_browser: bool) -> tuple[Path, Path]:
    meta = report["meta"]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    model_slug = slugify(str(meta.get("model", "model")), 32)
    prefix = "demo-" if meta.get("demo") and not model_slug.startswith("demo-") else ""
    stem = f"report-{stamp}-{prefix}{model_slug}"
    json_path = _dedupe_path(out_dir, stem)
    html_path = json_path.with_suffix(".html")

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    html_path.write_text(render_html(report), encoding="utf-8")

    print()
    print(f"{TOOL_NAME} v{__version__}  ·  {meta.get('relay_name')}  ·  {meta.get('model')}")
    print(f"接口：{meta.get('base_url')}")
    print("-" * 72)
    for check in report.get("checks") or []:
        label = STATUS_LABELS.get(check.get("status", ""), check.get("status", ""))
        print(f"[{label}] {check.get('title')} — {check.get('summary')}")
    print("-" * 72)
    verdict = report.get("verdict") or {}
    print(f"结论：{verdict.get('label')} — {verdict.get('text')}")
    comparison = report.get("comparison")
    if comparison:
        changes = comparison.get("changes") or []
        print(f"与上次对比：{len(changes)} 项状态变化（基线 {comparison.get('baseline_generated_at')}）")
    print(f"HTML 报告：{html_path}")
    print(f"JSON 数据：{json_path}")
    if meta.get("demo"):
        print("提示：这是演示数据，由内置模拟接口生成。")
    if open_browser:
        try:
            webbrowser.open(html_path.resolve().as_uri())
        except Exception:
            pass
    return html_path, json_path


def _menu_run(argv: list[str]) -> int:
    """Run one menu choice without letting argparse's SystemExit close the menu."""
    try:
        return main(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 1


def _pause() -> bool:
    try:
        input("按回车返回菜单（Ctrl+C 退出）...")
        return True
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def interactive_menu() -> int:
    """Double-click friendly menu used when the program starts without arguments."""
    print()
    print("=" * 64)
    print(f"  {TOOL_NAME} v{__version__}  ·  本地 API 体检")
    print("  不抓包、不登录后台；只给这次调用的证据，不鉴定模型真假。")
    print("=" * 64)
    while True:
        print()
        print("[1] 正常演示（不联网、不花钱）")
        print("[2] 掺假演示（看看异常信号长什么样）")
        print("[3] 检测真实接口（会产生少量调用费用）")
        print("[0] 退出")
        try:
            choice = input("输入数字后回车: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0

        if choice == "0":
            return 0
        if choice in ("1", "2"):
            mode = "clean" if choice == "1" else "faulty"
            code = _menu_run(["--demo", mode, "--open"])
        elif choice == "3":
            print()
            print("真实检测会按你的站点计费，先用便宜的小模型试。")
            try:
                base_url = input("接口 Base URL（例如 https://你的站点/v1）: ").strip()
                if not base_url:
                    print("Base URL 不能为空。")
                    continue
                model = input("模型名（例如 gpt-4o-mini）: ").strip()
                if not model:
                    print("模型名不能为空。")
                    continue
                samples_raw = input("重复次数（1-20，回车默认 3；越少越省）: ").strip() or "3"
                if not samples_raw.isdigit() or not 1 <= int(samples_raw) <= 20:
                    print("重复次数需要是 1 到 20 的整数。")
                    continue
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            code = _menu_run(
                ["--base-url", base_url, "--model", model, "--samples", samples_raw, "--open"]
            )
        else:
            print("没有这个选项，请输入 0-3。")
            continue

        print(f"\n本次运行结束（退出码 {code}）。报告已生成，可以把 HTML 报告直接发给别人。")
        if not _pause():
            return 0


def main(argv: list[str] | None = None) -> int:
    # Keep piped output UTF-8 (Windows otherwise falls back to a legacy code page).
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if not raw_argv and sys.stdin is not None and sys.stdin.isatty():
        return interactive_menu()
    parser = build_parser()
    args = parser.parse_args(raw_argv)
    if args.samples < 1 or args.samples > 20:
        parser.error("--samples 需要在 1 到 20 之间。")
    if args.timeout <= 0:
        parser.error("--timeout 需要大于 0。")

    demo_mode: str | None = args.demo
    demo_server = None
    if demo_mode:
        demo_server, base_url = start_demo_server(demo_mode)
        key = args.key or "sk-demo-local-only"
        model = args.model or "demo-gpt-4o"
        relay_name = args.name or ("内置模拟接口 · 掺假演示" if demo_mode == "faulty" else "内置模拟接口 · 正常演示")
    else:
        if not args.base_url:
            parser.error("缺少 --base-url（或者用 --demo 直接看演示报告）。")
        if not args.model:
            parser.error("缺少 --model。")
        base_url = args.base_url.strip()
        key = _resolve_key(args, parser)
        model = args.model.strip()
        relay_name = args.name or host_of(base_url)

    out_dir = Path(args.out).expanduser() if args.out else default_output_dir()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"无法创建输出目录 {out_dir}：{exc}", file=sys.stderr)
        if demo_server is not None:
            demo_server.shutdown()
        return 1

    started_at = now_iso()
    started = time.perf_counter()
    report: dict[str, Any] = {}
    try:
        cfg = ClientConfig(base_url=base_url, api_key=key, timeout=args.timeout, insecure=args.insecure)
        result = run_checks(cfg, model=model, samples=args.samples, encoding=args.encoding)
        report_id = make_report_id()
        meta = {
            "report_id": report_id,
            "tool": TOOL_NAME,
            "tool_version": __version__,
            "generated_at": now_iso(),
            "started_at": started_at,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "demo": bool(demo_mode),
            "demo_mode": demo_mode or "",
            "relay_name": relay_name,
            "host": host_of(base_url),
            "base_url": base_url,
            "chat_url": cfg.chat_url,
            "model": model,
            "group": args.group or "",
            "price": args.price or "",
            "api_key_masked": mask_key(key),
            "settings": {
                "samples": args.samples,
                "timeout_s": args.timeout,
                "encoding": args.encoding,
                "compare": not args.no_compare,
            },
            "client": {"python": platform.python_version(), "platform": platform.platform()},
        }
        report = {
            "schema": "apidrift.report.v1",
            "meta": meta,
            "verdict": result["verdict"],
            "checks": result["checks"],
            "samples": result["samples"],
            "comparison": None,
        }
        previous: dict[str, Any] | None = None
        if not args.no_compare:
            if args.baseline:
                baseline_path = Path(args.baseline).expanduser()
                if not baseline_path.is_absolute():
                    baseline_path = Path.cwd() / baseline_path
                previous = _load_json(baseline_path)
                if previous is None:
                    print(f"警告：无法读取基线文件 {baseline_path}，跳过对比。", file=sys.stderr)
            elif not demo_mode:
                previous = find_previous(out_dir, base_url, model, args.group or "", report_id)
        if previous is not None:
            report["comparison"] = build_comparison(previous, report)
        html_path, _ = _write_and_print(report, out_dir, args.open_browser)
        _ = html_path
    finally:
        if demo_server is not None:
            demo_server.shutdown()
            demo_server.server_close()

    level = (report.get("verdict") or {}).get("level", "")
    return 0 if level in ("clean", "inconclusive") else 2


if __name__ == "__main__":
    raise SystemExit(main())
