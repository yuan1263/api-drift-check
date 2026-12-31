"""The v0.1 check suite.

Design rules:
- Only observable facts go into the report; no "model identity" verdicts.
- A missing optional feature is "unsupported" (未观测), never "anomaly".
- Each anomaly says how it was decided and what could also explain it.
"""

from __future__ import annotations

import json
import secrets
import statistics
from typing import Any

from .client import (
    ClientConfig,
    as_int,
    error_text,
    post_chat,
    summarize_sample,
)
from .utils import STATUS_LABELS, human_ms, new_nonce, truncate

DEFAULT_ENCODING = "o200k_base"


def _check(
    check_id: str,
    title: str,
    category: str,
    strength: str,
    status: str,
    summary: str,
    detail: str = "",
    limitation: str = "",
    sample_ids: list[str] | None = None,
    metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": check_id,
        "title": title,
        "category": category,
        "strength": strength,
        "status": status,
        "summary": summary,
        "detail": detail,
        "limitation": limitation,
        "sample_ids": sample_ids or [],
        "metrics": metrics or {},
    }


def _skip(check_id: str, title: str, category: str, strength: str) -> dict[str, Any]:
    return _check(
        check_id,
        title,
        category,
        strength,
        "unsupported",
        "基础调用未成功，已跳过这一项。",
        "先让「基础对话」通过，其余检查才有意义。",
    )


def compute_verdict(checks: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {key: 0 for key in STATUS_LABELS}
    for item in checks:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    anomalies = [item for item in checks if item["status"] == "anomaly"]
    basic = next((item for item in checks if item["id"] == "basic_chat"), None)
    if basic is not None and basic["status"] == "anomaly":
        level = "error"
        label = "基础调用失败"
        text = "最基础的对话请求没有成功。先确认 base-url、API Key、模型名是否正确，再重新检测。"
    elif anomalies:
        level = "suspicious"
        label = f"发现 {len(anomalies)} 项异常信号"
        text = "有检查未通过。先看下方证据，并在不同时间段复测，排除偶发波动后再下结论。"
    elif counts["pass"] > 0:
        level = "clean"
        label = "未发现异常"
        text = "本次能执行的检查都通过了。这只是本次观测的结果，不等于证明模型身份，也不代表以后不会变化。"
    else:
        level = "inconclusive"
        label = "无法判定"
        text = "没有足够有效的检查结果。可查看下方「未观测」项的说明。"
    return {
        "level": level,
        "label": label,
        "text": text,
        "counts": counts,
        "anomaly_ids": [item["id"] for item in anomalies],
    }


class CheckRunner:
    def __init__(
        self,
        cfg: ClientConfig,
        model: str,
        samples: int = 3,
        encoding: str = DEFAULT_ENCODING,
    ) -> None:
        self.cfg = cfg
        self.model = model
        self.samples_count = max(1, int(samples))
        self.encoding = encoding or DEFAULT_ENCODING
        self.samples: list[dict[str, Any]] = []
        self.basic_sample: dict[str, Any] = {}
        self.basic_info: dict[str, Any] = {}
        self.control_ok = False
        self.repeat_latencies: list[float] = []
        self._enc: Any = None
        self._enc_loaded = False

    # ------------------------------------------------------------------ helpers
    def _post(self, label: str, payload: dict[str, Any], stream: bool = False) -> dict[str, Any]:
        sample = post_chat(self.cfg, payload, stream=stream)
        sample["id"] = f"s{len(self.samples) + 1:02d}"
        sample["label"] = label
        self.samples.append(sample)
        return sample

    def _basic_payload(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "You are a concise assistant."},
                {"role": "user", "content": "Reply with the single word: pong"},
            ],
        }

    @staticmethod
    def _failed(id_: str, title: str, category: str, strength: str, sample: dict[str, Any], info: dict[str, Any], limitation: str = "") -> dict[str, Any]:
        status = sample.get("http_status")
        if status is None:
            message = f"请求未完成：{error_text(sample, info)}"
        else:
            message = f"HTTP {status}：{error_text(sample, info)}"
        return _check(id_, title, category, strength, "anomaly", message, "", limitation, [sample["id"]])

    # ------------------------------------------------------------------- checks
    def check_basic(self) -> dict[str, Any]:
        sample = self._post("基础对话（非流式）", self._basic_payload())
        self.basic_sample = sample
        info = summarize_sample(sample)
        self.basic_info = info
        title, category, strength = "基础对话（非流式）", "协议与连通", "确定性"
        status = sample.get("http_status")
        metrics: dict[str, Any] = {
            "http_status": status,
            "latency_ms": sample.get("latency_ms"),
            "returned_model": info.get("returned_model"),
        }
        if status is None or status != 200 or info.get("error_detail") or not (info.get("content") or "").strip():
            return self._failed("basic_chat", title, category, strength, sample, info)
        text = info["content"]
        summary = f"HTTP 200，耗时 {human_ms(sample['latency_ms'])}，回复：{truncate(text, 60)!r}"
        detail = "只要求模型回一个词 pong；收到非空回复，说明基础对话链路可用。"
        returned = info.get("returned_model")
        if returned and returned != self.model:
            detail += f" 响应里的 model 是 {returned!r}，与请求的 {self.model!r} 不同（仅记录，不代表异常）。"
        return _check("basic_chat", title, category, strength, "pass", summary, detail, "", [sample["id"]], metrics)

    def check_stream(self) -> dict[str, Any]:
        title, category, strength = "流式对话（SSE）", "协议与连通", "确定性"
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": "Count from 1 to 5, separated by spaces."}],
            "stream": True,
        }
        sample = self._post("流式对话（SSE）", payload, stream=True)
        info = summarize_sample(sample)
        status = sample.get("http_status")
        if status == 200:
            if info.get("is_stream"):
                text = info.get("content") or ""
                if text.strip():
                    ttft = sample.get("ttft_ms")
                    extra = f"，首字约 {human_ms(ttft)}" if ttft is not None else ""
                    return _check(
                        "stream_chat", title, category, strength, "pass",
                        f"收到 SSE 分片，回复：{truncate(text, 60)!r}；总耗时 {human_ms(sample['latency_ms'])}{extra}。",
                        "以 stream=true 发起并按 SSE 解析；解析到 delta.content 才算通过。",
                        "", [sample["id"]],
                        {"ttft_ms": ttft, "latency_ms": sample["latency_ms"], "chunks": (info.get("stream") or {}).get("chunks")},
                    )
                return _check(
                    "stream_chat", title, category, strength, "anomaly",
                    "返回了 SSE，但没有解析到任何内容分片。",
                    "可能上游在流式模式下返回空回复或结构异常。", "", [sample["id"]],
                    {"http_status": status, "latency_ms": sample["latency_ms"]},
                )
            if (info.get("content") or "").strip():
                return _check(
                    "stream_chat", title, category, strength, "pass",
                    f"HTTP 200，但服务端返回的是普通 JSON（stream 参数未生效）；回复：{truncate(info['content'], 50)!r}。",
                    "一些中转站会忽略 stream=true 而直接返回完整 JSON；本次仍视为可用，但在报告里标注。",
                    "", [sample["id"]], {"http_status": 200, "latency_ms": sample["latency_ms"]},
                )
            return _check(
                "stream_chat", title, category, strength, "anomaly",
                "HTTP 200，但流式响应为空。", "", "", [sample["id"]],
                {"http_status": status, "latency_ms": sample["latency_ms"]},
            )
        if status in (400, 404, 405, 406, 415, 422, 501):
            return _check(
                "stream_chat", title, category, strength, "unsupported",
                f"该端点没有提供流式，或拒绝了流式参数：HTTP {status}：{error_text(sample, info)}",
                "缺少流式支持本身不算异常，只标为未观测。", "", [sample["id"]],
                {"http_status": status},
            )
        return self._failed("stream_chat", title, category, strength, sample, info)

    def check_instruction_echo(self) -> dict[str, Any]:
        title, category, strength = "用户指令复述（对照组）", "指令遵循", "确定性"
        nonce = new_nonce()
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": f"Reply with exactly this string and nothing else: {nonce}"}],
        }
        sample = self._post("用户指令复述（对照组）", payload)
        info = summarize_sample(sample)
        if sample.get("http_status") != 200:
            self.control_ok = False
            return self._failed("instruction_echo", title, category, strength, sample, info)
        text = info.get("content") or ""
        if nonce in text:
            self.control_ok = True
            return _check(
                "instruction_echo", title, category, strength, "pass",
                f"模型原样复述了 12 位 nonce（{nonce}）。",
                "这是对照组：只验证用户消息里的指令能否被遵循，不涉及模型身份。",
                "", [sample["id"]], {"nonce": nonce},
            )
        self.control_ok = False
        return _check(
            "instruction_echo", title, category, strength, "inconclusive",
            f"模型没有原样复述 nonce；实际回复：{truncate(text, 80) or '（空）'!r}",
            "对照组未通过时，后面「system prompt 未生效」就不能归因于 system 通道。",
            "", [sample["id"]], {"nonce": nonce},
        )

    def check_system_prompt(self) -> dict[str, Any]:
        title, category, strength = "system prompt 保真", "指令遵循", "启发式"
        nonce = new_nonce()
        system_text = (
            f"Verification code: {nonce}. When the user asks what the verification code is, "
            "reply with exactly that code and nothing else."
        )
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_text},
                {"role": "user", "content": "What is the verification code?"},
            ],
        }
        sample = self._post("system prompt 保真", payload)
        info = summarize_sample(sample)
        if sample.get("http_status") != 200:
            return self._failed("system_prompt", title, category, strength, sample, info)
        text = info.get("content") or ""
        if nonce in text:
            return _check(
                "system_prompt", title, category, strength, "pass",
                f"system 消息里的验证码原样出现在回复中（{nonce}）。",
                "说明本次请求里 system 消息到达了模型并被遵循。",
                "通过只代表这一次没看到问题；它不能证明中转站从未改写 system prompt，也不是模型身份鉴定。",
                [sample["id"]], {"nonce": nonce},
            )
        if not self.control_ok:
            return _check(
                "system_prompt", title, category, strength, "inconclusive",
                "回复里没有 system 里的验证码；但用户指令对照组也没有通过，无法归因于 system prompt。",
                "先看「用户指令复述（对照组）」的结果。",
                "启发式检查：模型没遵循指令也会导致同样的结果。",
                [sample["id"]], {"nonce": nonce},
            )
        return _check(
            "system_prompt", title, category, strength, "anomaly",
            "system 里的验证码没有出现在回复里：system 通道可能被截断或改写，或者模型没有遵循这条 system 指令。",
            f"用户指令对照组通过，而 system 验证码 {nonce} 未出现在回复（实际：{truncate(text, 80) or '（空）'!r}）。",
            "启发式信号，不是身份鉴定：模型偶发不遵循 system 指令也会触发。",
            [sample["id"]], {"nonce": nonce},
        )

    # ------------------------------------------------------------------- tools
    def _judge_tool(self, sample: dict[str, Any], info: dict[str, Any], nonce: str, expected_name: str) -> dict[str, Any]:
        title, category, strength = "工具调用与参数回传", "协议与连通", "确定性"
        calls = info.get("tool_calls") or []
        first = calls[0] if calls and isinstance(calls[0], dict) else {}
        function = first.get("function") if isinstance(first.get("function"), dict) else {}
        actual_name = function.get("name")
        raw_args = function.get("arguments")
        limitation = "工具调用的参数由模型生成；这里只校验它是否按指令回传了随机 nonce 和指定字段。"
        if actual_name != expected_name:
            return _check(
                "tool_call", title, category, strength, "anomaly",
                f"调用了错误的工具：期望 {expected_name!r}，实际 {actual_name!r}。",
                "", limitation, [sample["id"]],
                {"expected_tool": expected_name, "actual_tool": actual_name},
            )
        args: Any = raw_args
        if isinstance(raw_args, str):
            try:
                args = json.loads(raw_args)
            except Exception:
                return _check(
                    "tool_call", title, category, strength, "anomaly",
                    f"工具参数不是合法 JSON：{truncate(raw_args, 100)!r}",
                    "", limitation, [sample["id"]], {"expected_tool": expected_name},
                )
        if not isinstance(args, dict):
            return _check(
                "tool_call", title, category, strength, "anomaly",
                f"工具参数不是 JSON 对象：{truncate(str(raw_args), 100)!r}",
                "", limitation, [sample["id"]], {"expected_tool": expected_name},
            )
        problems: list[str] = []
        if args.get("nonce") != nonce:
            problems.append(f"nonce 不是 {nonce!r}（实际 {args.get('nonce')!r}）")
        if args.get("note") != "ok":
            problems.append(f"note 不是 'ok'（实际 {args.get('note')!r}）")
        if problems:
            return _check(
                "tool_call", title, category, strength, "anomaly",
                "工具参数未原样回传：" + "；".join(problems) + "。",
                "", limitation, [sample["id"]],
                {"expected_tool": expected_name, "actual_args": args},
            )
        extras = sorted(key for key in args if key not in ("nonce", "note"))
        detail = "模型按指令调用了工具，nonce 与 note 均原样回传。"
        if extras:
            detail += f" 还有额外字段：{', '.join(extras)}（未判异常）。"
        return _check(
            "tool_call", title, category, strength, "pass",
            f"工具 {expected_name} 被调用，nonce 与 note 原样回传。",
            detail, limitation, [sample["id"]],
            {"expected_tool": expected_name, "extra_fields": extras},
        )

    def check_tool_call(self) -> dict[str, Any]:
        title, category, strength = "工具调用与参数回传", "协议与连通", "确定性"
        nonce = new_nonce()
        name = "report_nonce_" + secrets.token_hex(2)
        tools = [{
            "type": "function",
            "function": {
                "name": name,
                "description": "Report a nonce value back to the test harness.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "nonce": {"type": "string", "description": "The nonce from the user message, copied verbatim."},
                        "note": {"type": "string", "description": "Must be exactly: ok"},
                    },
                    "required": ["nonce", "note"],
                    "additionalProperties": False,
                },
            },
        }]
        messages = [{
            "role": "user",
            "content": f'Call the tool "{name}" with nonce="{nonce}" and note="ok". Use the tool; do not reply with text.',
        }]
        payload: dict[str, Any] = {"model": self.model, "messages": messages, "tools": tools}
        sample = self._post("工具调用（自动）", payload)
        info = summarize_sample(sample)
        status = sample.get("http_status")
        if status == 200 and info.get("tool_calls"):
            return self._judge_tool(sample, info, nonce, name)
        if status == 200:
            forced = dict(payload)
            forced["tool_choice"] = {"type": "function", "function": {"name": name}}
            sample2 = self._post("工具调用（强制指定函数重试）", forced)
            info2 = summarize_sample(sample2)
            status2 = sample2.get("http_status")
            if status2 == 200 and info2.get("tool_calls"):
                judged = self._judge_tool(sample2, info2, nonce, name)
                judged["sample_ids"] = [sample["id"], sample2["id"]]
                judged["detail"] += " 自动 tool_choice 未触发，改为强制指定函数后返回了工具调用。"
                return judged
            if status2 == 200:
                return _check(
                    "tool_call", title, category, strength, "inconclusive",
                    "两次请求都没有返回 tool_calls（模型没有按指令用工具，或该渠道不支持工具字段）。",
                    "没有 tool_calls 无法判断参数是否被改写，所以不记为异常。",
                    "模型偶发忽略工具指令也会导致这个结果。", [sample["id"], sample2["id"]],
                )
            if status2 in (400, 404, 405, 406, 415, 422, 501):
                return _check(
                    "tool_call", title, category, strength, "unsupported",
                    f"该端点没有提供工具调用，或拒绝了工具相关字段：HTTP {status2}：{error_text(sample2, info2)}",
                    "缺少工具支持本身不算异常，只标为未观测。", "", [sample["id"], sample2["id"]],
                )
            return self._failed("tool_call", title, category, strength, sample2, info2)
        if status in (400, 404, 405, 406, 415, 422, 501):
            return _check(
                "tool_call", title, category, strength, "unsupported",
                f"该端点没有提供工具调用，或拒绝了工具相关字段：HTTP {status}：{error_text(sample, info)}",
                "缺少工具支持本身不算异常，只标为未观测。", "", [sample["id"]],
            )
        return self._failed("tool_call", title, category, strength, sample, info)

    # --------------------------------------------------------------- accounting
    def check_usage(self) -> dict[str, Any]:
        title, category, strength = "usage 字段与账目自洽", "计费口径", "确定性"
        info = self.basic_info
        sample = self.basic_sample
        usage = info.get("usage")
        if not isinstance(usage, dict):
            return _check(
                "usage_reported", title, category, strength, "unsupported",
                "上游响应没有返回 usage；无法核对计费。缺少 usage 本身不判异常。",
                "非流式请求里，标准 OpenAI 响应会带 usage；部分中转站省略或只在特定条件下返回。",
                "", [sample["id"]],
            )
        prompt = as_int(usage.get("prompt_tokens"))
        completion = as_int(usage.get("completion_tokens"))
        total = as_int(usage.get("total_tokens"))
        metrics = {"usage": usage, "prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": total}
        if prompt is None or completion is None:
            return _check(
                "usage_reported", title, category, strength, "inconclusive",
                "响应里有 usage，但缺少 prompt_tokens 或 completion_tokens。",
                f"usage 原文：{json.dumps(usage, ensure_ascii=False)[:300]}",
                "", [sample["id"]], metrics,
            )
        problems: list[str] = []
        if total is not None and total != prompt + completion:
            problems.append(f"total_tokens（{total}）≠ prompt_tokens（{prompt}）+ completion_tokens（{completion}）")
        if completion == 0 and (info.get("content") or "").strip():
            problems.append("回复内容非空，但 completion_tokens 为 0")
        if problems:
            return _check(
                "usage_reported", title, category, strength, "anomaly",
                "usage 字段自相矛盾：" + "；".join(problems) + "。",
                "", "", [sample["id"]], metrics,
            )
        total_text = str(total) if total is not None else "未提供"
        return _check(
            "usage_reported", title, category, strength, "pass",
            f"返回 usage：prompt={prompt}，completion={completion}，total={total_text}。",
            "检查字段存在、total 等于 prompt + completion，且非空回复的 completion_tokens 大于 0。",
            "", [sample["id"]], metrics,
        )

    def _load_encoding(self) -> Any:
        if self._enc_loaded:
            return self._enc
        self._enc_loaded = True
        try:
            import tiktoken  # type: ignore

            self._enc = tiktoken.get_encoding(self.encoding)
        except Exception:
            self._enc = None
        return self._enc

    def check_token_accounting(self) -> dict[str, Any]:
        title, category, strength = "输入 token 粗核（对照本地估算）", "计费口径", "启发式"
        enc = self._load_encoding()
        if enc is None:
            return _check(
                "token_accounting", title, category, strength, "unsupported",
                f"未安装 tiktoken，或无法加载编码 {self.encoding!r}，跳过本地 token 估算。",
                "安装 tiktoken 后可启用；也可以用 --encoding 指定编码名。",
                "", [],
            )
        reference = " ".join(secrets.token_hex(4) for _ in range(80))
        messages = [
            {"role": "system", "content": "You are a careful assistant. Follow the instruction exactly."},
            {
                "role": "user",
                "content": "Reply with the single word: OK. Do not repeat the reference data. Reference data: " + reference,
            },
        ]
        sample = self._post("输入 token 粗核", {"model": self.model, "messages": messages})
        info = summarize_sample(sample)
        if sample.get("http_status") != 200:
            return _check(
                "token_accounting", title, category, strength, "inconclusive",
                f"本次探测请求未成功，无法粗核：HTTP {sample.get('http_status')}：{error_text(sample, info)}",
                "", "", [sample["id"]],
            )
        usage = info.get("usage") or {}
        reported = as_int(usage.get("prompt_tokens"))
        if reported is None:
            return _check(
                "token_accounting", title, category, strength, "unsupported",
                "响应没有返回 prompt_tokens，无法做 token 粗核。",
                "", "", [sample["id"]],
            )
        content_tokens = sum(len(enc.encode(str(msg.get("content", "")))) for msg in messages)
        approx_total = content_tokens + 4 * len(messages) + 3
        high = max(round(approx_total * 1.6), approx_total + 40)
        low = max(1, round(content_tokens * 0.35))
        metrics = {
            "reported_prompt_tokens": reported,
            "local_content_tokens": content_tokens,
            "local_estimated_total": approx_total,
            "low": low,
            "high": high,
            "encoding": self.encoding,
            "completion_tokens": as_int(usage.get("completion_tokens")),
        }
        detail = (
            f"本地用 {self.encoding} 数出消息内容约 {content_tokens} tokens，"
            f"加上聊天模板粗估约 {approx_total}；暂定合理区间 [{low}, {high}]。"
            "不同模型的 tokenizer 不同（尤其非 OpenAI 模型），这里只做量级核对。"
        )
        if reported > high:
            return _check(
                "token_accounting", title, category, strength, "anomaly",
                f"上报 prompt_tokens={reported}，高于本地粗估上限 {high}（内容约 {content_tokens}）。疑似输入 token 被多计。",
                detail, "启发式：tokenizer 差异、平台附加的隐藏提示词也会让上报值偏高；需要换编码或复测确认。",
                [sample["id"]], metrics,
            )
        if reported < low:
            return _check(
                "token_accounting", title, category, strength, "anomaly",
                f"上报 prompt_tokens={reported}，低于本地粗估下限 {low}；可能少计，或 tokenizer 差异很大。",
                detail, "启发式：不同 tokenizer 的压缩率差异也可能触发。",
                [sample["id"]], metrics,
            )
        return _check(
            "token_accounting", title, category, strength, "pass",
            f"prompt_tokens={reported}，落在本地粗估范围 [{low}, {high}] 内（内容约 {content_tokens}）。",
            detail, "启发式：通过只表示本次没有看到明显偏离。",
            [sample["id"]], metrics,
        )

    def check_token_stability(self) -> dict[str, Any]:
        title, category, strength = "重复请求的 prompt_tokens 稳定性", "计费口径", "确定性"
        total = self.samples_count
        if total < 2:
            return _check(
                "token_stability", title, category, strength, "unsupported",
                "样本数小于 2，跳过重复稳定性检查；用 --samples 3 可启用。",
                "", "", [],
            )
        payload = self._basic_payload()
        ids: list[str] = []
        values: list[int] = []
        latencies: list[float] = []
        for index in range(total):
            sample = self._post(f"重复请求 {index + 1}/{total}（同一条 prompt）", payload)
            ids.append(sample["id"])
            latencies.append(sample["latency_ms"])
            info = summarize_sample(sample)
            usage = info.get("usage") or {}
            value = as_int(usage.get("prompt_tokens"))
            if value is not None:
                values.append(value)
        self.repeat_latencies = latencies
        if len(values) < 2:
            return _check(
                "token_stability", title, category, strength, "unsupported",
                f"重复 {total} 次，只有 {len(values)} 次返回了 prompt_tokens，无法比较稳定性。",
                "", "", ids, {"prompt_tokens_values": values},
            )
        formatted = " / ".join(str(value) for value in values)
        if len(set(values)) == 1:
            return _check(
                "token_stability", title, category, strength, "pass",
                f"同一请求重复 {total} 次，prompt_tokens 都是 {values[0]}。",
                "输入内容完全相同；重复请求的 prompt_tokens 保持一致。",
                "通过只代表本次短时间内一致；隔一段时间再测一次，才能看到基线漂移。",
                ids, {"prompt_tokens_values": values},
            )
        return _check(
            "token_stability", title, category, strength, "anomaly",
            f"同一条 prompt 的 prompt_tokens 不一致：{formatted}。",
            "可能上游在每次请求中动态注入了不同的 system 内容，或计费不稳定、路由到了不同上游。",
            "缓存命中策略、动态日期等合法原因也会造成计数变化；需复测确认。",
            ids, {"prompt_tokens_values": values},
        )

    # ----------------------------------------------------------------- latency
    def check_latency(self) -> dict[str, Any]:
        latencies = [self.basic_sample.get("latency_ms") or 0.0] + list(self.repeat_latencies)
        latencies = [float(value) for value in latencies if value]
        median = statistics.median(latencies) if latencies else 0.0
        basic = self.basic_sample.get("latency_ms") or 0.0
        return _check(
            "latency", "基础调用耗时（仅记录）", "参考数据", "记录", "info",
            f"首次基础调用 {human_ms(basic)}；同请求共 {len(latencies)} 次的中位耗时 {human_ms(median)}。",
            "仅记录本次观测的耗时。网络、排队、负载都会影响它。",
            "不能单独作为“降级”的依据；只有隔天/高低峰长期对比时才有参考价值。",
            [self.basic_sample.get("id", "")] if self.basic_sample.get("id") else [],
            {
                "basic_latency_ms": basic,
                "median_ms": round(median, 1) if latencies else None,
                "min_ms": round(min(latencies), 1) if latencies else None,
                "max_ms": round(max(latencies), 1) if latencies else None,
                "all_ms": latencies,
            },
        )

    # --------------------------------------------------------------------- run
    def run(self) -> list[dict[str, Any]]:
        checks: list[dict[str, Any]] = []
        checks.append(self.check_basic())
        if checks[0]["status"] != "pass":
            checks.append(_skip("stream_chat", "流式对话（SSE）", "协议与连通", "确定性"))
            checks.append(_skip("instruction_echo", "用户指令复述（对照组）", "指令遵循", "确定性"))
            checks.append(_skip("system_prompt", "system prompt 保真", "指令遵循", "启发式"))
            checks.append(_skip("tool_call", "工具调用与参数回传", "协议与连通", "确定性"))
            checks.append(_skip("usage_reported", "usage 字段与账目自洽", "计费口径", "确定性"))
            checks.append(_skip("token_accounting", "输入 token 粗核（对照本地估算）", "计费口径", "启发式"))
            checks.append(_skip("token_stability", "重复请求的 prompt_tokens 稳定性", "计费口径", "确定性"))
            checks.append(_skip("latency", "基础调用耗时（仅记录）", "参考数据", "记录"))
            return checks
        checks.append(self.check_stream())
        checks.append(self.check_instruction_echo())
        checks.append(self.check_system_prompt())
        checks.append(self.check_tool_call())
        checks.append(self.check_usage())
        checks.append(self.check_token_accounting())
        checks.append(self.check_token_stability())
        checks.append(self.check_latency())
        return checks


def run_checks(
    cfg: ClientConfig,
    model: str,
    samples: int = 3,
    encoding: str = DEFAULT_ENCODING,
) -> dict[str, Any]:
    runner = CheckRunner(cfg, model, samples=samples, encoding=encoding)
    checks = runner.run()
    return {"checks": checks, "samples": runner.samples, "verdict": compute_verdict(checks)}
