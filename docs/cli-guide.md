# CLI Guide

**包名**：`@spxix/abra-cli`（命令：`abra`）｜**当前最新版本**：`v0.1.14`｜**更新日期**：2026\-11\-25

**npm 源**：`https://npm.simplexfoundry.com/`｜**运行要求**：Node\.js \>= 22\.9（推荐 22\.23\+）

**说明**：`abra` 是命令行实验客户端，用于提交、监控和排查 Agent 实验（交互会话与 Rollout 批量评测）。本文档始终维护**最新版本**的使用说明，本机已安装版本的精确参数请以 `abra <command> --help` 为准。

**版本变更记录**：见文末「变更日志与发布历史」或直接查看子文档：[v0\.1\.14](https://vcniqb0syx1g.feishu.cn/wiki/KazMwL9YViISRbksyHsc3bYjnCd)｜[v0\.1\.13](https://vcniqb0syx1g.feishu.cn/wiki/Ys5qwCSZhikygLkeZIJc9jrwnkg)

# 1\. 安装与升级（Installation \& Prerequisites）

## 1\.1 前置条件

- **Node\.js**：`>= 22.9`（推荐 `22.23.x`）。

- **网络访问**：需能访问私有 npm 仓库 `https://npm.simplexfoundry.com/`。

- **GitHub CLI（可选）**：无参数运行 `abra run` 进入交互向导选择提交时，需要本机已登录 `gh`；直接传入完整 40 位 commit SHA 时不需要。

## 1\.2 安装 / 升级 / 验证

```bash
# 1. 一次性配置 @spxix scope 私仓地址（公共依赖仍走原 npm 源）
npm config set @spxix:registry https://npm.simplexfoundry.com/

# 2. 安装或升级到最新版本（当前 v0.1.14）
npm install -g @spxix/abra-cli@latest
# 如需固定版本，可显式指定版本号：
# npm install -g @spxix/abra-cli@0.1.14

# 3. 验证已安装版本与帮助信息
npm list -g @spxix/abra-cli --depth=0
abra --help
```

# 2\. 快速开始（Quick Start）

```bash
# 步骤 1：登录 BFF（交互输入密码；脚本自动化可用 --password-stdin）
abra login <bff-url> <email>

# 步骤 2：查看默认的 Sandbox v2 rollout 模板（模型、路由、资源与变量）
abra profile

# 步骤 3：准备用例文件 cases.json
cat > cases.json <<'EOF'
[
  { "id": "case-1", "query": "Reply with ONLY the word OK." }
]
EOF

# 步骤 4：提交 Rollout 并等待结果（默认 --sandbox v2；stdout 输出结果 JSON，stderr 输出进度）
abra run <40-char-commit-sha> \
  --cases cases.json \
  --concurrency 4 \
  --samples 1 \
  > results.json

# 可选：核对本次 run 实际生效的完整模板与参数
abra profile --run <run-id>
```

提示：运行中按 `Ctrl-C` 只会退出本地客户端，远端实验会继续执行；可用打印出的 `run-id` 随时通过 `abra result <run-id>` 重连等待结果。

# 3\. 命令参考（Command Reference）

## 3\.1 命令总览

|**分类**|**命令语法**|**说明**|
|---|---|---|
|认证|`abra login [options] <bff-url> <email>`|登录指定 BFF，缓存会话凭据到本地|
|运行实验|`abra run [options] [commit]`|启动实验并等待完成；无参数时进入交互引导|
|运行实验|`abra start [options] <commit> [env-json]`|提交交互实验后立即返回，不阻塞等待|
|运行实验|`abra submit <run-id> <input-json>`|使用调用方指定的 UUID 幂等提交原始实验 JSON|
|观测管理|`abra profile [options] [template-name]`|查看默认模板、指定模板、某次 v2 run 模板或 v1 profile|
|观测管理|`abra list [--all]`|列出最近 50 条实验记录（`--all` 拉取全部保留记录）|
|观测管理|`abra status [--json] <run-id>`|查看实验当前进度（`--json` 输出原始结构）|
|观测管理|`abra result <run-id>`|重连运行中的实验并等待打印最终 JSON 结果|
|观测管理|`abra cancel <run-id>`|取消或关闭实验，并等待沙箱与资源清理完成|
|交互会话|`abra prompt <session-id> <text> [message-id]`|向交互会话发送消息（可选 `message-id` 保障重试幂等）|
|交互会话|`abra upload <session-id> <src> <dest>`|上传本地文件到沙箱 `/workspace/inputs`|
|交互会话|`abra task <task-id>`|查看 Sandbox v1 任务状态与输出（不适用于 Sandbox v2）|
|交互会话|`abra events <task-id> [after]`|读取 Sandbox v1 任务 SSE 事件流，支持 `after` 游标续读|

## 3\.2 abra login

```bash
abra login [--password-stdin] <bff-url> <email>
```

- `--password-stdin`：从标准输入读取密码，便于脚本或无交互终端使用（避免密码出现在命令行历史）。

- 登录成功后，Cookie 与 CSRF 令牌保存在 `$XDG_CONFIG_HOME/spx-lab-orchestrator/session.json`（未设 `XDG_CONFIG_HOME` 时默认 `~/.config/spx-lab-orchestrator/session.json`）。

## 3\.3 abra run

```bash
abra run [options] [commit]
```

传入完整 40 位 commit SHA 启动实验；传入 `--cases` 进入 Rollout 模式，否则进入单会话 Interactive 模式。不带参数执行 `abra run` 进入交互引导。

|**选项**|**类型**|**默认值**|**说明**|
|---|---|---|---|
|`--cases <file>`|文件路径|无|Rollout 用例 JSON 数组；提供此项即启用 Rollout 模式|
|`--models <file>`|文件路径|无|单 provider、单模型的 `models.json`（序列化上限 4096 字节；自定义模型与采样参数主入口）|
|`--config <file>`|文件路径|无|仅 v2 Rollout：按 JSON Merge Patch 合并到默认模板（支持 `agentConfig`、`resources`），在 `--env` 之前生效|
|`--env <file>`|文件路径|`{}`|运行时环境变量 JSON 对象（值为字符串或 `null`；不可与 `--models` 同时指定 `ABRA_MODELS_JSON`）|
|`--sandbox <v1|v2>`|枚举|`v2`|Rollout 沙箱后端：`v2`（默认）或 `v1`|
|`--concurrency <n>`|正整数|`2`|单个 Run 内最大并发 Episode 数（需配合 `--cases`）|
|`--samples <n>`|正整数|`1`|每条 case 独立运行的样本次数（需配合 `--cases`）|
|`--episode-timeout <s>`|正整数（秒）|`10800`|单个 Episode 观测总超时（含排队、执行与重试；超时标记 `timed_out`）|
|`--deadline <s>`|正整数（秒）|无限制|整次 Rollout 的总截止时间，缺省表示不设整次超时|
|`--build-flag <json>`|JSON 对象|`{}`|传递给构建流程的布尔构建开关（kebab\-case 键），如 `'{"disable-dag-filter":true}'`|

**输出流与进度显示约定**：

- 实时进度、耗时统计与告警统一输出至 `stderr`，最终结果 JSON 数组输出至 `stdout`，便于直接重定向或接入 `jq` 处理。

- **Rollout 进度语义（v0\.1\.14 起）**：`abra run` / `abra status` / `abra result` 固定展示 `已完成 X/Y`，并对非零的活跃或异常状态按需追加 `运行中`、`启动中`（合并 `submitted` 与 `starting`）、`排队`、`失败`、`超时`、`取消`（例如：`已完成 50/61 · 运行中 11`）。同时，Worker 滚动发布恢复并持续产生心跳后，进度不再将上一次尝试的历史失败（如 `worker/worker_shutdown`）误报为当前正在“重试”。

## 3\.4 abra profile

```bash
abra profile [--sandbox v1|v2] [--run <run-id>] [--json] [template-name]
```

```bash
# 查看 v2 rollout 默认模板
abra profile

# 查看指定名称的默认模板（如 workbench）
abra profile workbench

# 查看某次 v2 rollout 实际合并并固定下来的运行模板（含 samplingParams / maxTokens / thinkingLevel）
abra profile --run <run-id>

# 查看 v1 默认 profile
abra profile --sandbox v1
```

说明：`abra profile` 在 v2 下仅展示密钥引用名称（不回显密文），可用于核对本次实验实际生效的模型与推理参数。

## 3\.5 abra submit（幂等提交）与 abra start

- `abra submit <run-id> <input-json>`：使用调用方生成的 UUID 作为 `run-id` 幂等提交。相同 `run-id` 与相同请求体重复提交会复用已有 run；相同 `run-id` 但请求体不同返回 `409`。**注意**：原始 `submit` JSON 省略 `"sandbox"` 字段时默认 `v1`，提交 Sandbox v2 需显式写 `"sandbox": "v2"`。

- `abra start [--build-flag <json>] <commit> [env-json]`：以非阻塞方式启动单会话交互实验并立即返回 `run-id`。

# 4\. Sandbox v2 模型与推理参数配置指南

在 Sandbox v2 下，Rollout 支持以下典型配置方式：

|**使用场景**|**推荐入口**|**提交命令**|
|---|---|---|
|自定义模型地址、Key 与采样参数（推荐）|`--models my-model.json`（在模型条目内直接写 `maxTokens` 与 `samplingParams`）|`abra run <sha> --cases cases.json --models my-model.json`|
|复用默认模板并覆写采样参数或输出上限|`--config override.json`（写 `agentConfig.harnessSettings.samplingParams` / `maxTokens`）|`abra run <sha> --cases cases.json --config override.json`|
|需多档位切换或依赖思考历史回填（如 DeepSeek）|`--models` 声明 `thinkingLevelMap`（省略 `--config` 默认跑最高档，或加 `--config` 选定档位）|`abra run <sha> --cases cases.json --models ds.json [--config effort.json]`|

## 4\.1 场景 A：自定义模型 \+ OpenAI 参数透传（仅需 \-\-models）

采用标准 `models.json` 结构（单 provider、单 model），无需额外的 `--config` 文件：

```json
{
  "providers": {
    "custom": {
      "baseUrl": "https://your-openai-endpoint/v1",
      "apiKey": "sk-your-api-key",
      "api": "openai-completions",
      "models": [
        {
          "id": "gpt-5.4",
          "contextWindow": 262144,
          "maxTokens": 16384,
          "samplingParams": {
            "reasoning_effort": "high",
            "temperature": 0.6,
            "top_p": 0.95,
            "seed": 42
          }
        }
      ]
    }
  }
}
```

```bash
abra run <40-char-commit-sha> --cases cases.json --models my-model.json --concurrency 16
```

运行时会将 `maxTokens` 映射为 `max_completion_tokens`（或按 `compat.maxTokensField` 映射为 `max_tokens`），并将 `samplingParams` 中的键值对合并到 OpenAI Chat Completions 请求体顶层。

## 4\.3 场景 C：声明 thinkingLevelMap 与思考档位控制

本项目的 DeepSeek 样例从 `.private/llm/<service>.env` 读取服务地址及令牌，在公开模型规格的 provider 级 `compat` 启用 `supportsReasoningEffort`，模型条目启用 `reasoning`，并以唯一的 `thinkingLevelMap={"max":"max"}` 默认选档。另在该模型条目的 `compat` 设置 `requiresReasoningContentOnAssistantMessages=true`。后者用于构造带历史 assistant 消息的后续请求。单次生成 thinking 只能验收第一轮；工具返回、下一轮对返回值的实际使用和 ready 回答提供多轮证据。[共用模型文件](../examples/deepseek/models.json) · [可复现的多轮验收](rollout-quick-start.md#deepseek-benchmark)

若模型需要按标准档位切换思考强度，或需启用 `compat.requiresReasoningContentOnAssistantMessages: true`（例如 DeepSeek 思考模式），须在模型条目中声明 `thinkingLevelMap`：

```json
{
  "providers": {
    "custom": {
      "baseUrl": "https://your-model-endpoint/v1",
      "apiKey": "sk-your-api-key",
      "api": "openai-completions",
      "models": [
        {
          "id": "deepseek-reasoner",
          "contextWindow": 262144,
          "maxTokens": 65536,
          "compat": {
            "supportsStore": false,
            "requiresReasoningContentOnAssistantMessages": true
          },
          "thinkingLevelMap": {
            "low": "low",
            "medium": "medium",
            "high": "high"
          }
        }
      ]
    }
  }
}
```

- **默认最高档**：仅传 `--models ds.json`（不传 `--config`，或 `agentConfig.model.thinkingLevel` 为 `null`）时，自动以 `thinkingLevelMap` 中支持的最高档位运行（上例为 `high`）。

- **单条目固定档位**：在 `--models` 中只写一档（例如 `{"low": "low"}`），无需 `--config` 即可固定运行在该档位。

- **显式指定档位**：配合 `--config effort.json` 选择某一档（仅允许 `thinkingLevelMap` 中存在的键，不支持 `"default"`）：

```json
{
  "agentConfig": {
    "model": {
      "thinkingLevel": "low"
    }
  }
}
```

**关于 ****`thinkingLevelMap.off`**** 的说明**：默认 `openai` 格式会把 `off` 对应的字符串原样作为 `reasoning_effort` 发出，标准 OpenAI 端点建议映射为 `"none"` 而非 `"off"`；`qwen` / `deepseek` / `zai` / `together` 格式将 `off` 作为关闭开关处理。

## 4\.4 参数校验规则与注意事项

1. **17 项保留键禁止写入 ****`samplingParams`**：`model`、`messages`、`tools`、`tool_choice`、`parallel_tool_calls`、`tool_stream`、`stream`、`stream_options`、`max_tokens`、`max_completion_tokens`、`store`、`n`、`prompt_cache_key`、`prompt_cache_retention`、`provider`、`providerOptions`、`priority`。输出上限请使用模型条目 `maxTokens` 或 `agentConfig.harnessSettings.maxTokens`。

2. **思考控制键与 ****`thinkingLevelMap`**** 互斥**：当模型配置了非空 `thinkingLevelMap` 时，条目级与顶层 `samplingParams` 均禁止传入 `reasoning_effort`、`enable_thinking`、`thinking`、`reasoning`、`chat_template_kwargs`、`chat_template_args`、`thinking_token_budget` 及自定义 `compat.thinkingTokenBudgetField` 指定的字段，须统一通过 `agentConfig.model.thinkingLevel` 控制。

3. **合并与清除继承顺序**：默认模板 → 传入 `--models` 时先清除默认模板的 `model.thinkingLevel`、`harnessSettings.samplingParams`、`harnessSettings.maxTokens` → 合并 `--config` → 合并 `--env`。确保自定义模型不会意外继承默认模板的推理参数。

4. **全会话生效范围**：`samplingParams` 作用于该会话内的全部模型请求（含主对话与上下文压缩），请避免配置过于激进的 `stop` 序列。

5. **核对实际生效配置**：查看某次 Rollout 最终合并生效的 `model.thinkingLevel`、`samplingParams` 与 `maxTokens`，请执行 `abra profile --run <run-id>`。

# 5\. 输入文件格式参考（Input Schemas）

## 5\.1 cases\.json（Rollout 用例集）

```json
[
  {
    "id": "case_001",
    "query": "请分析 /workspace/inputs/sample.pdb 的链结构并给出摘要。"
  }
]
```

- `id`：必填，唯一字符串，匹配正则 `^[a-zA-Z0-9_-]{1,128}$`。

- `query`：必填，纯文本提问内容。

## 5\.2 env\.json（运行时环境变量）

```json
{
  "MY_CUSTOM_FLAG": "1",
  "DEPRECATED_VAR": null
}
```

值只允许为字符串或 `null`（设为 `null` 用于移除模板中已有变量）；不可在传 `--models` 的同时在 `env.json` 中重复定义 `ABRA_MODELS_JSON`。

## 5\.3 submit 原始输入 JSON

```json
{
  "mode": "rollout",
  "sandbox": "v2",
  "commit": "<40-char-commit-sha>",
  "cases": [{ "id": "case-1", "query": "Reply OK." }],
  "concurrency": 32,
  "samplesPerCase": 1,
  "episodeTimeoutS": 10800,
  "buildFlags": { "disable-dag-filter": true }
}
```

# 6\. 环境变量、本地文件与排错指南

## 6\.1 环境变量与文件

|**名称 / 路径**|**用途**|
|---|---|
|`XDG_CONFIG_HOME`|覆盖本地配置根目录（可用于隔离多套登录态，避免覆盖默认凭据）|
|`$XDG_CONFIG_HOME/spx-lab-orchestrator/session.json`|`abra login` 保存的目标 BFF URL、Cookie 与 CSRF Token|
|`ABRA_MODELS_JSON`|`--models` 在传输层注入的环境变量键名，请通过 `--models` 传递而不要手写重复键|

## 6\.2 常见错误与排查

|**现象 / 报错**|**原因与处理**|
|---|---|
|`worker/config_invalid: ... is reserved and cannot be overridden`|`samplingParams` 传入了 17 项保留键之一；若为 `max_tokens` / `max_completion_tokens`，请改用 `maxTokens`。|
|`worker/config_invalid: ... conflicts with thinkingLevelMap`|模型已配置 `thinkingLevelMap` 但又在 `samplingParams` 中传了思考控制键；请删除该透传键并改用 `agentConfig.model.thinkingLevel`。|
|`Warning: --models entry (...) sets reasoning: true without thinkingLevelMap`|`v0.1.13` 起的配置告警：模型开启 `reasoning: true` 时需同时声明 `thinkingLevelMap`，或移除 `reasoning: true` 并改用 `samplingParams` 透传。|
|`Model configuration exceeds 4096 bytes`|`--models` 序列化后超过 4 KiB 上限，请精简无关字段（仅保留单 provider、单 model）。|
|`409`（使用 `abra submit` 时）|同一 `run-id` 已存在但本次提交的请求体内容不同；请更换新 UUID 或使用原始请求体复查。|
|结果 JSON 精简或 `result_too_large`|Rollout 结果总大小超过 1\.75 MiB 时会自动裁剪单条镜像/Profile/URL 字段并截断错误至 64 字节（保留 Session/Task ID）；仍超限则报 `result_too_large`，建议拆批执行。|

# 7\. 变更日志与发布历史（Changelog / Releases）

各版本的详细变更、兼容性与迁移说明维护在本页面子节点中（按版本倒序）：

|**版本**|**发布日期**|**变更摘要**|
|---|---|---|
|[v0\.1\.14](https://vcniqb0syx1g.feishu.cn/wiki/KazMwL9YViISRbksyHsc3bYjnCd)（最新）|2026\-11\-25|Rollout 进度显式区分 `已完成 X/Y` 与 `运行中 / 启动中 / 排队 / 失败 / 超时 / 取消` 计数；配套 BFF 修复 Worker 滚动发布恢复并持续心跳后误报“重试”的问题。|
|[v0\.1\.13](https://vcniqb0syx1g.feishu.cn/wiki/Ys5qwCSZhikygLkeZIJc9jrwnkg)|2026\-11\-25|支持 Sandbox v2 OpenAI 参数透传（`samplingParams` / `maxTokens`）、`thinkingLevelMap` 思考档位映射与前置参数校验，以及 `--models` 配置告警。|

