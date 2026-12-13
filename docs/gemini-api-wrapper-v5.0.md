# Gemini API Wrapper（v5\.0）使用指南与参数说明

**一句话速览**：`gemini-api-wrapper` 是面向 Gemini 系列模型的 **OpenAI 兼容 Chat Completions 代理服务**（同时支持非流式与 `stream=true` 标准 SSE 兼容）。使用官方 `openai` SDK、`curl` 或 AbraNext / `pi-ai` 等现成 Agent 框架，只需替换 `base_url` 并传入你自己的 OneRouter / OpenRouter API Key，即可零改代码直接接入，并统一获取完整推理过程（`reasoning`）与最终回答（`content`）。

**可用线上地址（以下两个入口均可用，优先推荐工程 CLB 直连地址）**：
1\. **推荐优先（工程 CLB 直连，大超时更稳定）**：`http://lb-8t0ch8qv-eo8vnm9fq07h63wi.clb.bj-tencentclb.com:10018/ms-qgq84mtj`（同 IP：`http://101.42.128.133:10018/ms-qgq84mtj`）— 针对长思考与大上下文调大了连接和读写超时，实测单次 4 分钟\+ 稳定不断连。注：如框架调用 `GET /models` 在默认域名上偶发腾讯云 302 跳转，改用同 IP 地址即可 100% 规避。
2\. **备用公网 HTTPS 地址（同样可用）**：`https://ms-qgq84mtj-100050809724-sw.gw.ap-beijing.ti.tencentcs.com/ms-qgq84mtj`。
当前北京节点推荐优先拼接 `/onerouter/v2` 与 `/onerouter/v1`；服务端不存储、不打印任何用户 API Key。

# 快速接入

## Python OpenAI SDK（推荐）

无需安装私有 SDK，直接使用标准 `openai` 库即可接入：

```python
import os
from openai import OpenAI

client = OpenAI(
    # 推荐优先（工程 CLB 直连大超时，更稳定；如 GET /models 遇 302 可换同 IP http://101.42.128.133:10018/ms-qgq84mtj/onerouter/v2）
    # 备用 HTTPS 地址同样可用：https://ms-qgq84mtj-100050809724-sw.gw.ap-beijing.ti.tencentcs.com/ms-qgq84mtj/onerouter/v2
    base_url="http://lb-8t0ch8qv-eo8vnm9fq07h63wi.clb.bj-tencentclb.com:10018/ms-qgq84mtj/onerouter/v2",
    api_key=os.environ["ONEROUTER_API_KEY"],  # 传入你自己的 OneRouter / OpenRouter API Key
    timeout=1800.0,                           # 长推理建议放大客户端读超时（默认 SDK 为 600s）
    max_retries=0,                            # 重试由服务端统一负责，建议关闭客户端重复重试
)

resp = client.chat.completions.create(
    model="google/gemini-4-carbon",
    messages=[
        {"role": "system", "content": "你是一个严谨的分析助手。"},
        {"role": "user", "content": "推导快速排序的平均时间复杂度。"},
    ],
    extra_body={
        "reasoning": {"effort": "medium"},    # 可选：minimal / low / medium / high / xhigh
        "usage": {"include": True},           # OneRouter 返回费用与缓存统计建议开启
    },
)

msg = resp.choices[0].message
print("推理过程:", getattr(msg, "reasoning", None))
print("最终回答:", msg.content)
```

## HTTP curl 调用

```bash
curl -X POST "http://lb-8t0ch8qv-eo8vnm9fq07h63wi.clb.bj-tencentclb.com:10018/ms-qgq84mtj/onerouter/v2/chat/completions" \
  --max-time 1800 \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $ONEROUTER_API_KEY" \
  -d '{
    "model": "google/gemini-4-carbon",
    "messages": [
      {"role": "user", "content": "6 乘以 7 等于多少？"}
    ],
    "reasoning": {"effort": "low"}
  }'
```

# 路由路径与模式选择（base\_url）

通过 `base_url` 路径明确指定上游网关（`onerouter` / `openrouter`）与模式（`v1` / `v2`）。不提供无前缀的 `/v1` 或 `/v2` 路径（请求会返回 `404`）。

| **base\_url 路径后缀** | **上游网关** | **适用场景与能力边界**                                       | **当前北京节点建议**                      |
| ---------------------- | ------------ | ------------------------------------------------------------ | ----------------------------------------- |
| `/onerouter/v2`        | OneRouter    | **推荐默认**：通用问答、复杂推理、代码、多模态识图、多轮工具调用、`gemini-4-neon`；支持 5 档推理强度。**不支持** `response_format` 与 `n > 1` | 首选推荐                                  |
| `/onerouter/v1`        | OneRouter    | **结构化输出专用**：需要严格 `response_format`（`json_object` / `json_schema`）或多候选 `n > 1` 时使用 | 结构化场景推荐                            |
| `/openrouter/v2`       | OpenRouter   | 能力同 `/onerouter/v2`（需传 OpenRouter API Key）            | 北京出口受上游地区限制，本地/海外节点可用 |
| `/openrouter/v1`       | OpenRouter   | 能力同 `/onerouter/v1`（需传 OpenRouter API Key）            | 北京出口受上游地区限制，本地/海外节点可用 |

**常用模型 ID**（可通过 `GET {base_url}/models` 查看）：`google/gemini-4-carbon`（主力模型，v1/v2 均支持）、`google/gemini-4-neon`（推荐搭配 v2）、`~google/gemini-carbon-latest`（OpenRouter 别名）。

# 参数含义与使用约束

## 客户端初始化参数

| **参数**      | **必填** | **推荐值**                      | **含义与注意事项**                                           |
| ------------- | -------- | ------------------------------- | ------------------------------------------------------------ |
| `base_url`    | 是       | `<服务地址>/onerouter/v2`       | 必须以 `/{onerouter|openrouter}/{v1|v2}` 结尾，决定上游网关与协议模式 |
| `api_key`     | 是       | 你的 OneRouter / OpenRouter Key | 通过标准 `Authorization: Bearer` 透传至对应上游网关；须与 `base_url` 中的网关匹配，服务端不保存 |
| `timeout`     | 否       | `600.0` \~ `1800.0`（秒）       | 服务端单次请求总上限 1800s（30 分钟），内置首包黑洞快速止损（建连 10s \+ 自适应首包检测与抖动重试）、5 分钟帧间无真实输出空闲熔断及客户端断连即停机制；长思考任务（如 Math / Coding）建议设为 `1800.0`，多轮 Agent 任务可按需设为 `600.0`（客户端超时断连后服务端会立即中止，不会在后台空转） |
| `max_retries` | 否       | `0`                             | 异常重试与输出完整性校验由服务端统一处理，关闭客户端重试可避免重复计费与排队 |

## 请求体核心参数（chat\.completions\.create）

| **参数名**                                | **类型 / 取值**                                 | **含义与注意事项**                                           |
| ----------------------------------------- | ----------------------------------------------- | ------------------------------------------------------------ |
| `model`                                   | `string`（必填）                                | 目标模型 ID，如 `google/gemini-4-carbon`、`google/gemini-4-neon` |
| `messages`                                | `array`（必填）                                 | 标准 OpenAI 对话数组，支持 `system` / `user` / `assistant` / `tool` 及多模态 `image_url`（Base64 Data URL 或公网图片 URL，单请求体上限 **50 MB**） |
| `stream`                                  | `false` / `true`（默认 `false`）                | **支持 ****`stream=false`**** 与 ****`stream=true`**** 缓冲 SSE 兼容**：服务端内部始终完整执行非流式校验、自动重试与超长续写；传入 `stream=true` 时（适配 AbraNext / `pi-ai` 等默认流式 Agent 框架），结果就绪后按标准 OpenAI SSE 拆分为 `delta.reasoning` \+ `delta.reasoning_details`、`delta.content`（或带 `index` 的 `delta.tool_calls`）、`finish_reason` 与 `usage` chunk 并以 `data: [DONE]` 结束（支持 `stream_options.include_usage`，长思考期间自动发送 `: keep-alive` 心跳防断连） |
| `reasoning` / `reasoning_effort`          | `minimal` / `low` / `medium` / `high` / `xhigh` | 通过 `extra_body={"reasoning": {"effort": "high"}}` 或 `reasoning_effort` 调节思考深度；省略时使用默认深度。**不会压低最终输出 token 上限** |
| `max_tokens` / `max_completion_tokens`    | 正整数（可选）                                  | 限制最大输出 token 数。**省略时默认使用模型满额输出上限并自动支持超长续写**；两者互斥，不可同时传入（同时传返 `400`） |
| `tools` / `tool_choice`                   | 标准 OpenAI Schema                              | 函数/工具调用定义与策略，v1/v2 均支持；模型触发的工具调用原样返回在 `message.tool_calls` |
| `response_format`                         | `json_object` / `json_schema`                   | **仅 ****`v1`**** 支持**；在 `v2` 中传入会返回 HTTP `400`    |
| `n`                                       | 正整数（默认 `1`）                              | 生成候选条数；`n > 1` **仅 ****`v1`**** 支持**，在 `v2` 中传入会返回 HTTP `400` |
| `usage`                                   | `{"include": true}`                             | 通过 `extra_body` 传入；使用 OneRouter 时建议开启以返回详细费用与 `cached_tokens` 统计（OpenRouter 默认返回） |
| `temperature` / `top_p` / `stop` / `seed` | 标准采样参数                                    | 按 OpenAI 标准语义透传给上游模型                             |
| `provider`                                | 可选（通常不传）                                | 底层节点稳定性由服务端自动管理，用户无需感知或配置；仅在确有特殊需求时可通过 `extra_body` 显式覆盖 |

**可选标准请求头透传**：支持透传 `HTTP-Referer`、`X-Title`、`OpenAI-Organization`、`OpenAI-Project`、`X-Request-Id`，用于上游归因与链路排查。

# 返回结构与多轮对话建议

## 统一响应字段说明

无论调用 OneRouter 还是 OpenRouter、`v1` 还是 `v2`，响应结构均完全统一：

| **字段路径**                                | **含义与读取方式**                                           |
| ------------------------------------------- | ------------------------------------------------------------ |
| `choices[0].message.reasoning`              | 完整推理过程文本（`str`）；使用 Python `openai` SDK 时建议用 `getattr(msg, "reasoning", None)` 读取 |
| `choices[0].message.reasoning_details`      | 结构化推理明细数组，固定格式 `[{"type": "reasoning.text", "text": "...", "index": 0}]` |
| `choices[0].message.content`                | 干净的最终回答正文（与推理过程完全分离）                     |
| `choices[0].message.tool_calls`             | 外部工具调用列表（未触发工具调用时省略或为 `null`）          |
| `usage.prompt_tokens_details.cached_tokens` | 前缀缓存命中的 token 数，可用于衡量多轮 Agent 缓存命中率     |
| 响应头 `X-Request-ID`                       | 单次请求唯一追踪 ID；如遇服务端异常，请提供此 ID 方便工程同学定位日志 |

## 多轮对话与 Agent 高缓存命中 3 条习惯

1. **保持开头 ****`system`**** 提示词完全静态**：不要在 `system` 中写入当前时间戳、步数（如 `Step 3/20`）等每轮变化的内容，动态状态请放到最新一轮的 `user` 或 `tool` 消息中。

2. **历史消息只追加、不改写**：每轮结束后直接将 `resp.choices[0].message.model_dump(exclude_none=True)` 原样追加到 `messages`，同时保留 `content`、`reasoning`、`reasoning_details` 与 `tool_calls`。

3. **同一会话内保持参数稳定**：保持 `model`、`tools` 定义与 `reasoning` 档位不变，避免破坏上游前缀缓存。

# 常见错误码与快速排查

| **HTTP 状态**         | **常见 error\.code**                                         | **原因与处理方式**                                           |
| --------------------- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| `400`                 | `v2_unsupported_option` / `conflicting_token_limits` / `invalid_field` | 请检查：① 是否在 `v2` 传了 `response_format` 或 `n > 1`（应改走 `v1`）；② 是否同时传了 `max_tokens` 与 `max_completion_tokens`；③ `stream` 是否非布尔值或 `stream_options` 非对象 |
| `401`                 | `missing_api_key` / `upstream_unauthorized`                  | 未传 `api_key`，或 Key 与 `base_url` 网关不匹配（例如用 OpenRouter Key 调了 `/onerouter/*`） |
| `403`                 | `upstream_permission_denied`                                 | 常见原因：① API Key 额度/预算已达上限；② 北京节点调用 `/openrouter/*` 触发上游地区限制（请改用 `/onerouter/*`） |
| `404`                 | —                                                            | 路径错误；请确认 `base_url` 包含 `/onerouter/v1`、`/onerouter/v2`、`/openrouter/v1` 或 `/openrouter/v2` |
| `413`                 | `request_body_bytes`                                         | 单次请求体超过 50 MB（常见于多张未压缩的大体积 Base64 图片），请压缩图片或改传公网 URL |
| `429`                 | `upstream_rate_limited`                                      | 触发上游账号并发或速率限制，请降低并发或稍后重试             |
| `500` / `502` / `504` | `upstream_timeout` / `upstream_unhealthy_response`           | 上游超时或瞬时异常；请记录响应头 `X-Request-ID` 与请求时间反馈排查 |

## 近期修复说明与历史轨迹工具（2026\-12\-08 更新）

**近期上游与服务侧问题修复进展（2026\-12\-06 \~ 2026\-12\-08）**：① 此前 OneRouter（`llm.onerouter.pro`）Gemini 适配器对工具调用参数做二次 JSON 反转义的缺陷**已于 2026\-12\-06 晚由上游修复并完成全链路验收（11/11 PASS）**，新发起的 `/onerouter/v1` 与 `/onerouter/v2` 请求均已恢复 100% 无损；② **2026\-12\-08 Wrapper 服务侧已上线长会话末轮 ****`usage`**** 统计修复**，确保 `usage.prompt_tokens` 与 `usage.total_tokens` 严格反映当前真实上下文窗口占用，不再在长会话末轮触发异常 2× 跳变或 Agent 误压缩。若您手里仍有 2026\-12\-06 修复前采集的受损历史轨迹，可使用下方离线清洗工具抢救。

- **一键回归验证**：随时可运行仓库内 `tests/regression/escape_integrity_check.py --router onerouter` 验证上游与代理转义完整性。

- **备选网关**：若具备海外网络出口与 OpenRouter Key，亦可随时切至 `/openrouter/v2`，接口与返回结构完全一致。

- **历史轨迹离线抢救（分层清洗）**：针对已采集的 OneRouter 轨迹数据，仓库提供离线清洗工具 `tools/clean_onerouter_escapes.py`，默认执行 **Tier 1**（高置信度还原 `\x08`→`\b`、`\x0c`→`\f`、孤立 `\r`→`\r`、LaTeX `\t` 词根及反引号内孤立换行/Tab）\+ **Tier 2**（仅在 Python `ast.parse` / JSON `json.loads` 报错且修复后重新验证通过时，修复单行字符串内被劈断的换行），并对无法无损逆转的 Shell/正则反斜杠风险仅打标不盲改。

```bash
# 1. 先只读审计并输出报告（不修改原文件）
python3 tools/clean_onerouter_escapes.py trajectories.jsonl --dry-run --report report.json

# 2. 执行 Tier 1 + Tier 2（AST/JSON 校验闭环）输出清洗后文件
python3 tools/clean_onerouter_escapes.py trajectories.jsonl -o trajectories.clean.jsonl --report report.json

# 3. 仅执行最保守的 Tier 1（近无损控制字符与 LaTeX 还原）
python3 tools/clean_onerouter_escapes.py trajectories.jsonl -o trajectories.t1.jsonl --tier 1
```
