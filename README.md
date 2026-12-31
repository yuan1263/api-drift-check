# api-drift-check

**给中转站做一次「体检」。** 用你自己的 API Key，对 OpenAI 兼容接口发一组很小的对话请求，生成一份单文件、可复现的中文 HTML 报告。

它不抓包、不逆向、不登录你的中转站后台；也**不声称能鉴定模型真假**。它只把一次调用里能实测的东西摆出来：通不通、流式正不正常、system prompt 和工具参数有没有被动过、usage 是否自洽、输入 token 有没有明显多计、重复请求是否稳定。

> 当前版本：**v0.1.0**（初代，Windows 实测）。示例报告由内置模拟接口生成，报告内都有「演示数据」标记，不是对真实站点的评价。
>
> - [正常演示报告](examples/demo-clean.html) · [掺假演示报告](examples/demo-faulty.html)
> - 下方截图来自掺假演示（页面底部含原始证据和阅读须知；截图只截了上半部分）

![掺假演示报告截图](docs/screenshot-faulty.png)

---

## 一、先看演示（不花钱、不联网）

### 方式 A：双击

双击 `start.bat`，输入数字后回车：

```
[1] 看正常演示（模拟一个配合的站点，应无异常）
[2] 看掺假演示（模拟一个作弊的站点，应发现 3 项异常）
[3] 检测真实接口（会产生少量真实调用费用）
[0] 退出
```

选 `1` 或 `2` 会用本机回环地址上的模拟接口跑完全部检查，并自动用默认浏览器打开报告。没有 API Key 也可以看。

### 方式 B：命令行

```powershell
cd "F:\api jian ce v1"

# 正常演示：应「未发现异常」
.\.venv\Scripts\python.exe check.py --demo --open

# 掺假演示：应「发现 3 项异常信号」
.\.venv\Scripts\python.exe check.py --demo faulty --open

# 不用 venv 的话（需先装依赖，见第三节）
py -3 check.py --demo
```

演示结论（实测）：

| 演示 | 退出码 | 结论 | 异常项 |
|---|---|---|---|
| 正常演示 | `0` | 未发现异常（8 通过 + 1 仅记录） | 无 |
| 掺假演示 | `2` | 发现 3 项异常信号 | system prompt 保真、工具参数回传、输入 token 粗核 |

掺假演示里，模拟站点**故意**做了三件事：不回 system 里的验证码、改掉工具参数里的一个字符、把 `prompt_tokens` 乘以约 2.2 倍。报告会把每条证据和它的局限分别写出来。

---

## 二、检测真实接口

### 命令行（推荐）

```powershell
# 交互输入 API Key（不回显）。适合第一次使用。
.\.venv\Scripts\python.exe check.py `
  --base-url "https://你的站点/v1" `
  --model "gpt-4o-mini" `
  --name "某中转站" `
  --group "默认分组" `
  --price "0.5x" `
  --open
```

也可以在 PowerShell 里这样给 Key（**不要**在共享屏幕/录屏时用 `--key`，它会进入 shell 历史）：

```powershell
$env:APIDRIFT_KEY = "sk-你的key"
.\.venv\Scripts\python.exe check.py --base-url "https://你的站点/v1" --model "gpt-4o-mini"
Remove-Item Env:APIDRIFT_KEY
```

`check.py --help` 有完整参数说明。常用参数：

| 参数 | 说明 |
|---|---|
| `--base-url` | 接口根地址。`https://host/v1`、`https://host`、`https://host/v1/chat/completions`、`https://host/api/v3`、`https://host/v1beta/openai` 均可识别 |
| `--key` | API Key；不传则读 `APIDRIFT_KEY` / `OPENAI_API_KEY`，再没有就交互输入 |
| `--model` | 模型名（必填）。**先用便宜的小模型试** |
| `--name` / `--group` / `--price` | 可选，只写入报告的备注字段，**不参与判定** |
| `--samples` | 同一 prompt 重复次数，默认 `3`；`1` 可减少一次调用，但稳定性项会变成「未观测」 |
| `--timeout` | 单次请求超时秒数，默认 `60` |
| `--out` | 报告目录，默认 `reports/` |
| `--baseline` / `--no-compare` | 指定旧报告 JSON 作对比 / 关闭自动对比 |
| `--open` | 生成后用默认浏览器打开 HTML |
| `--encoding` | 本地 token 估算用的 tiktoken 编码，默认 `o200k_base` |
| `--insecure` | 跳过 TLS 证书校验。只在明确知道原因时用，日常不要用 |
| `--demo [clean\|faulty]` | 内置模拟接口演示，不访问网络、不消耗真实额度 |

**一次真实检测发多少请求？** 默认 `--samples 3` 时，正常路径约 **9～10 次**很小的对话请求（若自动工具调用没有被触发，会强制重试一次，增加 1 次）。请求会计入你站点账户的真实用量，费用取决于该站单价与所用模型；先用小模型试。演示模式只连 `127.0.0.1` 的模拟服务器，不花钱。

**退出码**：`0` = 未发现异常或无法判定；`2` = 至少一项异常信号，或基础调用失败；`1` = 输出目录无法创建。适合放进 CI 或定时脚本。

### 双击 `start.bat` 的真实检测

选 `[3]`，按提示填 Base URL、模型名、重复次数（回车默认 3）。随后 `check.py` 会提示输入 API Key（不显示、不落盘）。跑完自动打开报告。

### 只看「价格」

v0.1 的 `--price` / `--group` **只是备注字段，不做判定**。一份报告只针对「这个 URL + 这个模型 + 这个分组」这一次观测；换模型或分组请分别测，对比报告也会按这三项自动区分基线。

---

## 三、安装与运行环境

- 需要 **Python 3.10+**。本机已在项目下创建 `.venv`（Python 3.12.14）并安装好 `tiktoken`，双击 `start.bat` 会优先使用它，不用再装。
- 换机器或没有 `.venv` 时：`py -3 -m pip install -r requirements.txt`。
- `tiktoken` 只用于「输入 token 粗核」。**不装也能跑**，该项自动记为「未观测」，不算异常也不阻塞其他检查。
- HTTP、HTML、测试全部用 Python 标准库，没有其他运行依赖。
- 本机系统里另有一个 `py -3` 是 Python 3.15.2，未装 `tiktoken`；项目 `.venv` 与本机默认 `py` 互不影响。

---

## 四、它检查什么（以及不检查什么）

一共 9 项，状态分五档：`通过` / `异常信号` / `无法判定` / `未观测` / `仅记录`。

| # | 检查项 | 实际做法 | 强度 | 什么时候会「异常」 | 主要局限 |
|---|---|---|---|---|---|
| 1 | 基础对话（非流式） | 发一句 `Reply with exactly: pong` | 确定性 | HTTP 非 200、无回复、内容不含 pong | 只证明这一次链路可用；响应里 `model` 字段只记录、不判异常 |
| 2 | 流式对话（SSE） | `stream=true`，要求 1～5 | 确定性 | SSE 200 但解析不到任何内容分片 | 不支持流式（400/404/405/…）记「未观测」；忽略 stream 而返回普通 JSON 且有内容时记「通过」，并在摘要里注明 |
| 3 | 用户指令复述（对照组） | 要求原样复述 12 位随机 hex | 确定性 | 不判异常；没复述成功记「无法判定」 | 作为对照：对照组没过，就不把 system 不回验证码归因于 system 被改 |
| 4 | system prompt 保真 | system 里藏随机验证码，用户问「是什么」 | 启发式 | 对照组通过，而回复里没有该验证码 | 模型偶发不遵循也会触发；通过也不证明从没被改过 |
| 5 | 工具调用与参数回传 | 给一个随机命名的函数，要求带随机 nonce 和 `note="ok"` 调用；自动没触发会用 `tool_choice` 强制重试一次 | 确定性 | 工具名/参数不是原样（含 nonce 被改、缺 `note`、参数非法 JSON） | 端点不支持 tools 或两次都 200 却没返回 tool_calls →「未观测」/「无法判定」，不算异常；没测非工具场景下的参数 |
| 6 | usage 字段与账目自洽 | 看基础对话响应里的 usage | 确定性 | `total_tokens ≠ prompt + completion`，或回复非空但 `completion_tokens=0` | 只查字段自洽，**不查单价，也不证明计费正确**；上游不返回 usage →「未观测」，不算异常 |
| 7 | 输入 token 粗核（对照本地估算） | 发一条带约 640 字符随机参考文本的 prompt，用 `tiktoken` 数内容 tokens，粗估合理区间后和上报的 `prompt_tokens` 比 | 启发式 | 上报值高于上限或低于下限 | tokenizer 不同（尤其 Claude/Gemini 等非 OpenAI 模型）、平台附加隐藏提示词都可能让值偏高；通过 ≠ 没多计费 |
| 8 | 重复请求 prompt_tokens 稳定性 | 同一条 prompt 连发 N 次（默认 3），比较 `prompt_tokens` | 确定性 | 返回值不一致 | 动态 system 内容、缓存命中、路由到不同上游都可能造成差异；只代表短时间内 |
| 9 | 基础调用耗时 | 记录首次及重复请求的延迟，算中位数/最小/最大 | 仅记录 | 永不判异常 | 受网络、排队、负载影响；不能单独当「降级」依据 |

**token 粗核的区间怎么来的**：`content_tokens` 是本地数出的消息内容 tokens；`approx = content_tokens + 4×消息数 + 3`；上限 `high = max(round(1.6×approx), approx+40)`，下限 `low = max(1, round(0.35×content_tokens))`。只在区间外才报异常，所以它是「量级核对」，不是账单复算。

**结论怎么算**：

- `未发现异常`：没有「异常信号」，且至少一项「通过」。报告同时会写：这只代表本次可执行的检查没看到问题。
- `发现 N 项异常信号`：至少一项「异常信号」。
- `无法判定`：没有异常，但也没有任何「通过」。
- `基础调用失败`：第 1 项没通过，其余项标「未观测」并跳过。

**它抓不了什么**：无法证明模型身份、权重、是否蒸馏；无法看到后台日志；单次检测抓不到“偶尔换模型”；没有账号后台、账单、历史用量就无法核对结算金额。报告每一张卡片都可以展开「判定依据与局限」，原始请求/回复也保留在页面下方（JSON 同时保存，便于复测对比）。

---

## 五、复测与对比

- **自动对比**：同一输出目录里，如果已有同 `base_url + model + group` 的非演示报告，新报告会自动和最近一份比，并在结论区多一段「与上次对比」：列出状态变化（变差 / 变好 / 变化）以及基础调用耗时变化百分比。
- **指定基线**：`--baseline "F:\path\to\old-report.json"`。
- **关闭对比**：`--no-compare`。
- 对比只显示“这次和上次哪里不一样”，**不解释原因**；状态变化本身也是线索，不是结论。建议在不同时间段各测一次，再看漂移。

---

## 六、隐私、安全与风险

1. **只在本机运行**。报告是单个 HTML 文件，不引用外部 CSS/JS/图片，不会自动回传数据；`--demo` 只连本机回环地址。
2. **Key 只发给你给的地址**：请求只会发到 `--base-url` 对应的接口。没有遥测、没有云端账号、没有第三方服务。Key 不会写进 JSON/HTML（报告里只显示如 `sk-…only` 的掩码）；但请勿在共享屏幕/录屏时把 Key 当命令参数。
3. **报告会保存接口地址、模型名、请求与回复内容**（最多各保留 250,000 字符），以及响应头里的 `content-type` / `x-request-id` / `server` / `date` 等少量字段。原始数据用于给你看证据；**发到群里或网上前先自己翻一遍**，确认没有不想公开的 Base URL、备注或模型回复。
4. **会产生少量真实费用**：真实检测会按你的站点账户计费；默认约 9～10 次小请求。可以先跑 `--demo` 熟悉，再用便宜模型测一次。
5. **只测 OpenAI 兼容的 `/chat/completions`**（及流式 SSE）。Claude 原生协议、Gemini 原生协议、Anthropic 原生接口等不适用；请填站点提供的 OpenAI 兼容入口。
6. **不要拿它当打假判决书**：异常信号可能是模型偶发不听话、tokenizer 差异、支持字段不完整等造成。先看证据，隔段时间复测，再结合你自己的实际调用体验；本工具不替你向任何商家维权或背书。
7. 测试时如遇证书错误，默认会如实报错；**不要轻易加 `--insecure`**。`--insecure` 会跳过 TLS 校验，只应在你完全清楚风险时用于调试。

---

## 七、项目结构

```
F:\api jian ce v1\
├─ check.py                 CLI 入口（python check.py --help）
├─ start.bat                Windows 双击菜单：演示 / 真实检测
├─ apidrift\
│  ├─ __init__.py           版本号与工具名
│  ├─ client.py             标准库 HTTP、SSE 解析、响应归一化
│  ├─ checks.py             9 项检查、token 粗核、结论计算
│  ├─ report.py             单文件中文 HTML 报告（自动转义，内嵌数据）
│  ├─ demo.py               内置模拟接口（clean / faulty）
│  ├─ cli.py                参数、报告落盘、基线对比
│  └─ utils.py              掩码、时间、文件名等小工具
├─ examples\
│  ├─ demo-clean.html / .json  正常演示
│  └─ demo-faulty.html / .json 掺假演示
├─ docs\screenshot-clean.png、screenshot-faulty.png
├─ tests\test_v1.py         标准库 unittest（8 个用例）
├─ requirements.txt         tiktoken（可选）
├─ .venv\                   本机已装好依赖的 Python 3.12 环境（不提交、可重建）
├─ reports\                 真实检测/演示的默认输出目录（运行时自动创建）
├─ LICENSE                  MIT
└─ .gitignore
```

### 跑测试

```powershell
cd "F:\api jian ce v1"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

本机 2026-12-31 实测：**8/8 通过**。测试含正常/掺假模拟接口、SSE 解析、URL 推断、报告转义、基线对比、CLI 退出码与文件落盘、缺参报错。

---

## 八、下一步可以往哪走

v0.1 先把「本地、诚实、能复现」做扎实。后续候选（还没有做）：

- 多站点并排对比（同一模型，各站报告放一张表）；
- 定时复测 + 历史趋势（现在只有和上一份基线的两两对比）；
- 用户上传自己的账单/后台导出，做「单价与 token 计费对账」；
- 打包成免 Python 的 Windows 单文件 exe（当前是 `start.bat` + Python；请只从可信来源获取本工具，不要用来路不明的已打包 exe）。

---

*api-drift-check v0.1.0 · 生成与检测都在本地 · License: MIT*
