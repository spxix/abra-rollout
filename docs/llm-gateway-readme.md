# LLM 网关使用方法

> 本文档实时更新，请放心阅读，了解即时信息
> 
> 

# LLM 网关介绍

所有自部署的 LLM 服务（包括开源模型和内部训练模型）统一通过该网关调用，兼容 OpenAI 接口：

- `base_url`：`https://llm-gw-pre.simplexfoundry.com/v1`（公网与阿里云内网统一使用该地址，无需区分 `-vpc`）

- `api_key`：个人专属密钥（已通过飞书邮件发放，与个人账号绑定，请勿外传或提交至代码库）

- `X-Digest-Session-ID`：必传请求头。同一会话复用同一 ID 以命中 KV Cache；新会话换用新 ID

- `model`：可通过 `client.models.list()`（或 `GET /v1/models`）查询当前可用模型名及说明

## OpenAI Python SDK 示例

```python
import os
import sys
import uuid
from openai import OpenAI, Timeout

BASE_URL = "https://llm-gw-pre.simplexfoundry.com/v1"
KEY = os.environ["SPX_LLM_API_KEY"]  # 填邮件发放的个人专属 Key
MODEL = "deepseek-v4.1-flash-1214"   # 按需替换为目标自部署模型名

TASK_ID = str(uuid.uuid4())  # 同一任务的续轮复用此 ID
client = OpenAI(
    base_url=BASE_URL, api_key=KEY, max_retries=0,
    timeout=Timeout(connect=10, read=3600, write=60, pool=60),
)
messages = [{"role": "user", "content": "用一句话介绍你自己。"}]
answer, finish = [], None
with client.chat.completions.create(
    model=MODEL, messages=messages,
    reasoning_effort="high", temperature=1.0, top_p=1.0,
    max_tokens=256 * 1024, stream=True,
    extra_headers={"X-Digest-Session-ID": TASK_ID},
) as stream:
    for chunk in stream:
        if not chunk.choices:
            continue
        choice = chunk.choices[0]
        thinking = getattr(choice.delta, "reasoning_content", None) or ""
        text = choice.delta.content or ""
        print(thinking, end="", file=sys.stderr, flush=True)
        print(text, end="", flush=True)
        answer.append(text)
        finish = choice.finish_reason or finish
print()
if finish != "stop" or not "".join(answer).strip():
    raise RuntimeError(f"回答未完整结束：{finish}")
```

# DeepSeek\-V4\.1\-Flash\-1214 使用要点

模型名：`deepseek-v4.1-flash-1214`

## 活跃任务并发

单用户建议最多同时推进 **60 个活跃任务**。一个任务是一次完整 agent loop，整个任务结束后再补入新任务。

例如，20 个任务正在生成、40 个任务正在执行工具，合计仍是 60 个活跃任务。同一任务的所有请求复用同一个 `X-Digest-Session-ID`。

## 超时

请开启流式。服务侧连续无流式输出的超时为 **900 s**，整轮上限 **6 小时**。若 decoding 仍超时，检查 harness 的读取超时和整轮总时限。

## 1214 推荐参数

`temperature=1.0`、`top_p=1.0`、`max_tokens >= 256K`（思考与正文合计）；输入加输出不超过 **1M token**。

思考强度用 `low / high / max`，示例使用 `high`，通过 `reasoning_effort` 设置。

## 保留历史 thinking

**带 tools 时，原样回传所有历史 assistant 消息，包括思考、回答和工具调用，即使某轮没有调用工具。**OpenAI 保留 `reasoning_content`。不带 tools 的普通聊天，无需回传旧轮次思考。

1214 支持单轮并行调用多个工具；若单轮返回多条工具调用，执行完后将该轮全部工具结果一并回传即可。

## 图片输入

用下面的 `messages` 替换主示例中的同名变量：

```python
import base64
from pathlib import Path
image = base64.b64encode(Path("image.png").read_bytes()).decode()
messages = [{"role": "user", "content": [
    {"type": "text", "text": "图中有什么？"},
    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image}},
]}]
```

参考：[1214 model card](https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1214) · [官方 thinking 说明](https://api-docs.deepseek.com/guides/thinking_mode/)

