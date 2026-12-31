"""Single-file HTML report renderer (no external assets, no telemetry)."""

from __future__ import annotations

import html
import json
from typing import Any

from .utils import STATUS_LABELS, STATUS_ORDER, VERDICT_LABELS

CSS = r"""
:root{
  --bg:#f3f6f4; --card:#ffffff; --ink:#13201c; --muted:#5f6f69; --line:#dde5e0;
  --accent:#0b7a66; --accent-soft:#e6f3ef; --deep:#0d3a34;
  --red:#b42318; --red-soft:#fdecea; --amber:#945800; --amber-soft:#fff3d4;
  --gray:#56626b; --gray-soft:#edf1f3; --blue:#24559c; --blue-soft:#e9f0fb;
  --mono:"Cascadia Code","SFMono-Regular",Consolas,"Liberation Mono",monospace;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font-family:ui-sans-serif,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;line-height:1.65;-webkit-font-smoothing:antialiased}
a{color:var(--accent)}
.wrap{max-width:1000px;margin:0 auto;padding:0 24px}
.topbar{background:var(--deep);color:#d9eee8;font-family:var(--mono);font-size:12.5px;letter-spacing:.02em}
.topbar .wrap{display:flex;justify-content:space-between;gap:16px;align-items:center;min-height:42px;flex-wrap:wrap;padding-top:6px;padding-bottom:6px}
.brand{display:flex;align-items:center;gap:9px;color:#fff;font-weight:600;text-decoration:none}
.brand .dot{width:7px;height:7px;border-radius:50%;background:#2ed3af;box-shadow:0 0 0 4px rgba(46,211,175,.16)}
.topbar .right{opacity:.72}
main{padding:38px 24px 28px}
.hero{background:linear-gradient(135deg,#ffffff 0%,#eef7f3 100%);border:1px solid var(--line);border-radius:20px;padding:34px 36px 30px;box-shadow:0 1px 0 rgba(16,40,34,.03)}
.eyebrow{font-family:var(--mono);font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--accent);display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.flag{display:inline-block;background:var(--amber-soft);color:var(--amber);border-radius:999px;padding:2px 10px;font-size:11.5px;letter-spacing:.03em}
.verdict{font-size:40px;line-height:1.22;margin:12px 0 8px;letter-spacing:-.02em;font-weight:760}
.level-clean .verdict{color:#086e5a}
.level-suspicious .verdict{color:var(--red)}
.level-inconclusive .verdict{color:var(--amber)}
.level-error .verdict{color:var(--red)}
.lede{margin:0;max-width:760px;color:#34443e;font-size:16px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:22px}
.chip{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--line);background:#fff;border-radius:999px;padding:5px 12px;font-size:13px;color:#33443e}
.chip b{font-family:var(--mono);font-size:14px}
.chip .swatch{width:8px;height:8px;border-radius:50%}
.swatch.pass{background:#0f9475}.swatch.anomaly{background:#d92d20}.swatch.unsupported{background:#88949c}.swatch.inconclusive{background:#e0a100}.swatch.info{background:#3b6fc4}
.meta-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:1px;background:var(--line);border:1px solid var(--line);border-radius:16px;overflow:hidden;margin-top:16px}
.meta-item{background:#fff;padding:14px 18px;min-width:0}
.meta-item .k{font-family:var(--mono);font-size:10.5px;letter-spacing:.09em;text-transform:uppercase;color:#7a8882;margin-bottom:4px}
.meta-item .v{font-size:14px;font-weight:600;overflow-wrap:anywhere;word-break:break-word}
.meta-item .v.mono{font-family:var(--mono);font-size:12.5px;font-weight:500}
section.block{margin-top:34px}
h2{font-size:21px;letter-spacing:-.01em;margin:0 0 4px}
.section-lede{color:var(--muted);font-size:13.5px;margin:0 0 14px}
.checks{display:flex;flex-direction:column;gap:10px}
.check{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--line);border-radius:14px;padding:16px 18px 14px}
.check.st-pass{border-left-color:#0f9475}
.check.st-anomaly{border-left-color:#d92d20}
.check.st-unsupported{border-left-color:#a3adb4}
.check.st-inconclusive{border-left-color:#e0a100}
.check.st-info{border-left-color:#4d7cc7}
.check-head{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:11.5px;color:var(--muted);margin-bottom:4px}
.tag{font-family:var(--mono);font-size:11px;background:#f0f4f2;border-radius:5px;padding:2px 7px;color:#4d5f58}
.badge{margin-left:auto;font-size:12px;font-weight:700;border-radius:999px;padding:2px 11px;white-space:nowrap}
.st-pass .badge{background:#e2f5ee;color:#086e5a}
.st-anomaly .badge{background:var(--red-soft);color:var(--red)}
.st-unsupported .badge{background:var(--gray-soft);color:var(--gray)}
.st-inconclusive .badge{background:var(--amber-soft);color:var(--amber)}
.st-info .badge{background:var(--blue-soft);color:var(--blue)}
.check h3{font-size:16px;margin:0 0 4px;line-height:1.4}
.check .summary{margin:0;font-size:14.5px;color:#22322d;font-weight:500}
.check details{margin-top:9px}
details>summary{cursor:pointer;font-size:12.5px;color:var(--accent);user-select:none}
details>summary:hover{text-decoration:underline}
.why-body{margin-top:8px;font-size:13px;color:#46554f;border-left:2px solid var(--line);padding-left:12px}
.why-body p{margin:0 0 6px}
.why-body .lbl{font-family:var(--mono);font-size:10.5px;color:#7a8882;letter-spacing:.06em;margin-right:6px}
.tools-row{display:flex;gap:8px;align-items:center;margin-left:auto}
.btn{font:inherit;font-size:12.5px;border:1px solid var(--line);background:#fff;color:#2c3d37;padding:5px 12px;border-radius:8px;cursor:pointer}
.btn:hover{background:#f0f5f2}
.section-head{display:flex;align-items:flex-end;gap:12px;flex-wrap:wrap;margin-bottom:10px}
.section-head h2{margin:0}
.section-head .section-lede{margin:0}
.section-head .tools-row{margin-left:auto}
.raw{background:#fff;border:1px solid var(--line);border-radius:12px;margin-bottom:8px;overflow:hidden}
.raw>summary{padding:11px 16px;font-size:13px;color:#263731;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;list-style:none;margin:0}
.raw>summary::-webkit-details-marker{display:none}
.raw>summary .tri{font-family:var(--mono);color:#8b9993;font-size:11px;width:12px;display:inline-block}
.raw[open]>summary .tri::before{content:"▾"}
.raw:not([open])>summary .tri::before{content:"▸"}
.raw-id{font-family:var(--mono);color:var(--accent);font-weight:600}
.raw-label{font-weight:600}
.raw-meta{margin-left:auto;color:var(--muted);font-family:var(--mono);font-size:11.5px}
.raw-body{padding:0 16px 14px;border-top:1px solid var(--line);background:#fbfcfb}
.raw-cols{display:grid;grid-template-columns:1fr;gap:12px;padding-top:12px}
.raw-cols h4{font-size:11.5px;font-family:var(--mono);letter-spacing:.07em;color:#7a8882;margin:0 0 4px;text-transform:uppercase;font-weight:600}
pre{margin:0;background:#0f1e1b;color:#dbe9e4;border-radius:9px;padding:12px 14px;font-family:var(--mono);font-size:11.8px;line-height:1.55;overflow:auto;max-height:300px;white-space:pre-wrap;word-break:break-word}
.howto{background:#fff;border:1px solid var(--line);border-radius:16px;padding:20px 24px}
.howto ul{margin:8px 0 0;padding-left:20px;font-size:14px;color:#34443e}
.howto li{margin-bottom:7px}
.howto li:last-child{margin-bottom:0}
.howto b{color:#14201c}
.compare{background:#fff;border:1px solid var(--line);border-radius:16px;padding:18px 22px}
.compare .change{display:flex;gap:10px;align-items:center;flex-wrap:wrap;font-size:13.5px;padding:6px 0;border-bottom:1px dashed var(--line)}
.compare .change:last-of-type{border-bottom:0}
.direction{font-family:var(--mono);font-size:11px;border-radius:5px;padding:1px 7px;white-space:nowrap}
.direction.regressed{background:var(--red-soft);color:var(--red)}
.direction.improved{background:#e2f5ee;color:#086e5a}
.direction.changed{background:var(--amber-soft);color:var(--amber)}
.mini{font-family:var(--mono);font-size:11.5px;color:var(--muted)}
.footer{margin-top:38px;padding:18px 0 30px;border-top:1px solid var(--line);color:#75847d;font-size:12.5px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
.footer .mono{font-family:var(--mono)}
@media (max-width:760px){
  .meta-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
  .hero{padding:26px 22px 24px}
  .verdict{font-size:31px}
  main{padding:24px 16px 20px}
  .wrap{padding:0 16px}
  .raw>summary .raw-meta{margin-left:0;width:100%}
}
@media print{
  body{background:#fff}
  .topbar .right,.tools-row,.btn{display:none!important}
  .hero,.check,.raw,.howto,.compare{break-inside:avoid;box-shadow:none}
  details{display:block}
  details>summary{display:none}
  pre{max-height:none}
}
"""


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _pretty(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, indent=2)
    except Exception:
        return str(value)


def _status_badge(status: str) -> str:
    return f'<span class="badge">{esc(STATUS_LABELS.get(status, status))}</span>'


def _render_check(check: dict[str, Any]) -> str:
    status = check.get("status", "inconclusive")
    parts: list[str] = []
    parts.append(f'<article class="check st-{esc(status)}" id="check-{esc(check.get("id", ""))}">')
    parts.append('<div class="check-head">')
    parts.append(f'<span class="tag">{esc(check.get("category", ""))}</span>')
    parts.append(f'<span class="tag">证据强度：{esc(check.get("strength", ""))}</span>')
    parts.append(_status_badge(status))
    parts.append("</div>")
    parts.append(f'<h3>{esc(check.get("title", ""))}</h3>')
    parts.append(f'<p class="summary">{esc(check.get("summary", ""))}</p>')
    detail = check.get("detail") or ""
    limitation = check.get("limitation") or ""
    if detail or limitation:
        parts.append('<details class="why"><summary>判定依据与局限</summary><div class="why-body">')
        if detail:
            parts.append(f'<p><span class="lbl">依据</span>{esc(detail)}</p>')
        if limitation:
            parts.append(f'<p><span class="lbl">局限</span>{esc(limitation)}</p>')
        parts.append("</div></details>")
    parts.append("</article>")
    return "".join(parts)


def _render_raw(sample: dict[str, Any]) -> str:
    sid = esc(sample.get("id", ""))
    label = esc(sample.get("label", ""))
    status = sample.get("http_status")
    status_text = f"HTTP {status}" if status is not None else "无响应"
    latency = sample.get("latency_ms")
    latency_text = f"{latency:.0f} ms" if isinstance(latency, (int, float)) else "—"
    ttft = sample.get("ttft_ms")
    ttft_text = f" · 首字 {ttft:.0f} ms" if isinstance(ttft, (int, float)) else ""
    request = _pretty(sample.get("request"))
    response = sample.get("raw_text") or ""
    if not response:
        response = "[无原始响应体]\n" + str(sample.get("error") or "")
    headers = sample.get("headers") or {}
    header_text = _pretty(headers) if headers else "（未记录）"
    return (
        f'<details class="raw" id="raw-{sid}">'
        f'<summary><span class="tri"></span><span class="raw-id">{sid}</span>'
        f'<span class="raw-label">{label}</span>'
        f'<span class="raw-meta">{esc(status_text)} · {esc(latency_text)}{esc(ttft_text)}</span></summary>'
        f'<div class="raw-body"><div class="raw-cols">'
        f'<div><h4>Request（敏感字段不入报告）</h4><pre>{esc(request)}</pre></div>'
        f'<div><h4>Response · 响应头</h4><pre>{esc(header_text)}</pre>'
        f'<h4 style="margin-top:10px">Response · 原始响应体</h4><pre>{esc(response)}</pre></div>'
        f'</div></div></details>'
    )


def _render_comparison(comparison: dict[str, Any] | None) -> str:
    if not comparison:
        return ""
    changes = comparison.get("changes") or []
    parts = ['<section class="block" id="comparison"><div class="section-head"><h2>与上一次检测对比</h2>'
             '<span class="section-lede">基线不是“真值”，只是你上一次的观测。</span></div><div class="compare">']
    parts.append(
        f'<p class="mini">基线：{esc(comparison.get("baseline_report_id", "—"))} · '
        f'{esc(comparison.get("baseline_generated_at", "—"))}</p>'
    )
    if not changes:
        parts.append('<p style="font-size:13.5px;margin:6px 0 0">所有检查项的状态与上次相同，没有出现新增或消失的异常信号。</p>')
    else:
        for item in changes:
            direction = item.get("direction", "changed")
            parts.append(
                f'<div class="change"><span class="direction {esc(direction)}">{esc(item.get("direction_label", ""))}</span>'
                f'<span>{esc(item.get("title", item.get("id", "")))}：'
                f'{esc(item.get("before_label", item.get("before", "")))} → '
                f'{esc(item.get("after_label", item.get("after", "")))}</span></div>'
            )
    latency = comparison.get("latency") or {}
    if latency.get("before_ms") is not None and latency.get("after_ms") is not None:
        delta = latency.get("delta_pct")
        delta_text = f"（{delta:+.0f}%）" if isinstance(delta, (int, float)) else ""
        parts.append(
            f'<p class="mini" style="margin-top:10px">基础调用耗时：{esc(latency["before_ms"])} ms → '
            f'{esc(latency["after_ms"])} ms{esc(delta_text)}</p>'
        )
    parts.append("</div></section>")
    return "".join(parts)


def render_html(report: dict[str, Any]) -> str:
    meta = report.get("meta") or {}
    verdict = report.get("verdict") or {}
    checks = report.get("checks") or []
    samples = report.get("samples") or []
    level = verdict.get("level", "inconclusive")
    counts = verdict.get("counts") or {}

    chips: list[str] = []
    for status in STATUS_ORDER:
        chips.append(
            f'<span class="chip"><span class="swatch {esc(status)}"></span>'
            f'{esc(STATUS_LABELS[status])} <b>{esc(counts.get(status, 0))}</b></span>'
        )
    chips_html = "".join(chips)

    meta_items = [
        ("站点 / 备注", meta.get("relay_name") or meta.get("host") or "—", False),
        ("模型", meta.get("model", "—"), True),
        ("分组", meta.get("group") or "未提供", False),
        ("价格 / 倍率", meta.get("price") or "未提供", False),
        ("接口 Base URL", meta.get("base_url", "—"), True),
        ("检测时间", meta.get("generated_at", "—"), True),
        ("检测耗时", f"{meta.get('duration_ms', 0)} ms", True),
        ("API Key", meta.get("api_key_masked", "—"), True),
    ]
    meta_html = "".join(
        f'<div class="meta-item"><div class="k">{esc(k)}</div>'
        f'<div class="v{" mono" if mono else ""}">{esc(v)}</div></div>'
        for k, v, mono in meta_items
    )

    demo_flag = '<span class="flag">演示数据 · 由内置模拟接口生成</span>' if meta.get("demo") else ""
    checks_html = "".join(_render_check(check) for check in checks)
    raw_html = "".join(_render_raw(sample) for sample in samples)
    comparison_html = _render_comparison(report.get("comparison"))

    tool_version = esc(meta.get("tool_version", ""))
    demo_badge = esc(" · DEMO" if meta.get("demo") else "")
    generated = esc(meta.get("generated_at", ""))
    report_id = esc(meta.get("report_id", ""))

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>API 体检报告 · {esc(meta.get('model', ''))} · {esc(meta.get('relay_name') or meta.get('host') or '')}</title>
<style>{CSS}</style>
</head>
<body>
<header class="topbar">
  <div class="wrap">
    <span class="brand"><span class="dot"></span>api-drift-check <span style="font-weight:400;opacity:.65">v{tool_version}{demo_badge}</span></span>
    <span class="right">本地生成 · 无遥测 · 可复现，不靠信任</span>
  </div>
</header>
<main class="wrap">
  <section class="hero level-{esc(level)}">
    <div class="eyebrow">API 体检报告 {demo_flag}</div>
    <h1 class="verdict">{esc(verdict.get('label', '—'))}</h1>
    <p class="lede">{esc(verdict.get('text', ''))}</p>
    <div class="chips">{chips_html}</div>
  </section>

  <section class="meta-grid" aria-label="检测信息">{meta_html}</section>

  <section class="block" id="checks">
    <div class="section-head">
      <h2>检查清单</h2>
      <span class="section-lede">「确定性」= 直接观测到的协议/账目事实；「启发式」= 可能有其他解释的信号。</span>
    </div>
    <div class="checks">{checks_html}</div>
  </section>

  {comparison_html}

  <section class="block" id="evidence">
    <div class="section-head">
      <h2>原始证据</h2>
      <span class="section-lede">每一条结论都能对上原始请求和响应。公开报告前，请先检查内容是否含敏感信息。</span>
      <div class="tools-row">
        <button type="button" class="btn" id="toggle-all">展开全部</button>
        <button type="button" class="btn" onclick="window.print()">打印 / 存为 PDF</button>
      </div>
    </div>
    {raw_html}
  </section>

  <section class="block">
    <div class="howto">
      <h2>怎么读这份报告</h2>
      <ul>
        <li><b>报的不是“真假”，是“像不像、对不对得上账”。</b>纯黑盒调用无法证明模型背后跑的是哪个权重、有没有量化。报告说“未发现异常”，只表示本次能执行的检查没有看到问题。</li>
        <li><b>异常信号 ≠ 对方故意注水。</b>默认参数、system prompt、上下文截断、路由到不同上游、模型版本更新，都可能造成差异。先看证据，再隔天或换时段复测。</li>
        <li><b>「未观测」不是异常。</b>很多中转站不返回 usage、logprobs 或工具调用，缺这些字段只说明无法核对，不代表有问题。</li>
        <li><b>同 model ID 不等于同一个模型。</b>报告中记录了分组和价格（如有填写）；对比时请确认这些条件一致。</li>
        <li><b>单次报告不是判决书。</b>带日期、带原始日志、能复现，才是这份报告的价值。</li>
      </ul>
    </div>
  </section>

  <footer class="footer">
    <span>api-drift-check v{tool_version} · 报告 ID <span class="mono">{report_id}</span> · 生成于 {generated}</span>
    <span>只给证据，不排名；不接推广，不收钱改结论。</span>
  </footer>
</main>
<script>
(function () {{
  var btn = document.getElementById('toggle-all');
  if (!btn) return;
  btn.addEventListener('click', function () {{
    var items = document.querySelectorAll('details');
    var anyClosed = Array.prototype.some.call(items, function (d) {{ return !d.open; }});
    Array.prototype.forEach.call(items, function (d) {{ d.open = anyClosed; }});
    btn.textContent = anyClosed ? '收起全部' : '展开全部';
  }});
}})();
</script>
</body>
</html>
"""
