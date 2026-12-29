# CLI Guide

2026-12-29 按 `@spxix/abra-cli` **0.1.21** 核对。项目使用 [eval-pre 登录入口](abra-login.md)。首次使用见[快速开始](rollout-quick-start.md)，调整 CPU、内存或临时盘见[资源规格配置](resources-config.md)。

**npm 源**：`https://npm.simplexfoundry.com/`｜**运行要求**：Node\.js \>= 22\.9（推荐 22\.23\+）

原生 CLI 支持交互会话和批量 Rollout。本机选项以实际执行的 `abra <command> --help` 为准。0.1.18 起默认使用云沙箱 v2，0.1.21 仍接受显式 `--sandbox v2`。仓库名与沙箱版本是两个独立参数。

**专题与版本记录**：[图片](https://vcniqb0syx1g.feishu.cn/wiki/HdtEwp9qviYMjikizI1cal7Wnyd)｜[数据集挂载](https://vcniqb0syx1g.feishu.cn/wiki/LYMzwLiz8iDgKBk1V8bcWWDzn4g)｜[沙箱公网访问配置](https://vcniqb0syx1g.feishu.cn/wiki/NBC8wmkEiif77EkQO4QcQQXdnXZ)｜[CHANGELOG](https://vcniqb0syx1g.feishu.cn/wiki/SnhMwNx2KiQY4dkInmvczxOCn6f)：[v0\.1\.20](https://vcniqb0syx1g.feishu.cn/wiki/NdPfwTbGciJIASk1onwcaqahnDh)｜[v0\.1\.19](https://vcniqb0syx1g.feishu.cn/wiki/Txtxwn3R1iQe6ekJEqscSe5pn7g)｜[v0\.1\.18](https://vcniqb0syx1g.feishu.cn/wiki/XVEfwRQSgi4T81kYUtKc5ktynAe)｜[v0\.1\.17](https://vcniqb0syx1g.feishu.cn/wiki/GrMkwcpGFir8uBk0MclcmeBlnOb)｜[v0\.1\.16](https://vcniqb0syx1g.feishu.cn/wiki/VMNKw11swi5bb6k3Zlmce2ixnQg)｜[v0\.1\.15](https://vcniqb0syx1g.feishu.cn/wiki/CKoiw8AneiMIAbkoS6AcZNSsnKb)｜[v0\.1\.14](https://vcniqb0syx1g.feishu.cn/wiki/KazMwL9YViISRbksyHsc3bYjnCd)｜[v0\.1\.13](https://vcniqb0syx1g.feishu.cn/wiki/Ys5qwCSZhikygLkeZIJc9jrwnkg)

# 1\. 安装与升级（Installation \& Prerequisites）

## 1\.1 前置条件

- **Node\.js**：`>= 22.9`（推荐 `22.23.x`）。

- **网络访问**：需能访问私有 npm 仓库 `https://npm.simplexfoundry.com/`。

- **GitHub CLI（可选）**：无参数运行 `abra run` 进入交互向导选择提交时，需要本机已登录 `gh`；直接传入完整 40 位 commit SHA 时不需要。

## 1\.2 安装 / 升级 / 验证

```bash
# 1. 一次性配置 @spxix scope 私仓地址（公共依赖仍走原 npm 源）
npm config set @spxix:registry https://npm.simplexfoundry.com/

# 2. 安装本指南核对过的版本
npm install -g @spxix/abra-cli@0.1.21

# 3. 在提交机核实实际加载的 npm 包（Linux）
command -v abra
node -p 'require(require("path").resolve(process.argv[1], "../../package.json")).version' "$(readlink -f "$(command -v abra)")"
abra run --help
```

存在多个 Node.js 前缀时，`npm list -g` 只反映当前 npm 前缀。升级前检查在途调度器的命令路径，已启动的批次沿用原执行环境。

# 2\. 快速开始（Quick Start）

```bash
# 步骤 1：登录 BFF（交互输入密码；脚本自动化可用 --password-stdin）
abra login <bff-url> <email>

# 步骤 2：查看默认模板（模型、路由、资源与变量）
abra profile

# 步骤 3：准备用例文件 cases.json（支持 JSON5）
cat > cases.json <<'EOF'
[
  { "id": "case-1", "query": "Reply with ONLY the word OK." }
]
EOF

# 步骤 4：提交 Rollout 并等待结果（stdout 输出结果 JSON，stderr 输出进度）
abra run <40-char-commit-sha> \
  --repo abranext \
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

| **分类** | **命令语法**                                   | **说明**                                                     |
| -------- | ---------------------------------------------- | ------------------------------------------------------------ |
| 认证     | `abra login [options] <bff-url> [email]`       | 登录指定 BFF，缓存会话凭据到本地                             |
| 运行实验 | `abra run [options] [commit]`                  | 启动实验并等待完成（支持 `-f` TOML、`--no-wait`、`--dry-run`）；无参数进入交互引导 |
| 运行实验 | `abra start [options] <commit> [env-json]`     | 提交交互实验后立即返回，不阻塞等待                           |
| 运行实验 | `abra submit <run-id> <input-json>`            | 使用调用方指定的 UUID 幂等提交原始实验 JSON / JSON5          |
| 观测管理 | `abra profile [options] [template-name]`       | 查看环境默认模板、指定模板或某次 run 实际生效模板            |
| 观测管理 | `abra list [--all]`                            | 列出最近 50 条实验记录（含 `REPO` 列；`--all` 拉取全部保留记录） |
| 观测管理 | `abra status [--json] <run-id>`                | 查看实验当前进度（`--json` 输出原始结构）                    |
| 观测管理 | `abra result <run-id>`                         | 重连运行中的实验并等待打印最终 JSON 结果                     |
| 观测管理 | `abra cancel <run-id>`                         | 取消或关闭实验，并等待沙箱与资源清理完成                     |
| 交互会话 | `abra prompt <session-id> <text> [message-id]` | 向交互会话发送消息（可选 `message-id` 保障重试幂等）         |
| 交互会话 | `abra upload <session-id> <src> <dest>`        | 上传本地文件到沙箱 `/workspace/inputs`                       |
| 交互会话 | `abra task <task-id>`                          | 查看交互任务当前状态与最终输出                               |
| 交互会话 | `abra events <task-id> [after]`                | 读取任务 SSE 事件流，支持 `after` 游标续读                   |
| 沙箱文件 | `abra fs ls <session-id> [path]`               | 只读列出沙箱工作区或会话目录树（支持 `--depth` 与分页）      |
| 沙箱文件 | `abra fs cat <session-id> <path>`              | 只读输出沙箱内 UTF\-8 文本文件内容                           |
| 沙箱文件 | `abra fs get <session-id> <remote> [local]`    | 从沙箱下载文件到本地（传 `-` 输出到 `stdout`）               |

## 3\.2 abra login

```bash
abra login [--password-stdin] <bff-url> [email]
```

- 0.1.21 支持省略邮箱进入飞书设备登录。本项目按[登录说明](abra-login.md)指定 `eval-pre` 账号。传入邮箱后可用 `--password-stdin` 从标准输入读取密码。

- 登录成功后，Cookie 与 CSRF 令牌保存在 `$XDG_CONFIG_HOME/spx-lab-orchestrator/session.json`（未设 `XDG_CONFIG_HOME` 时默认 `~/.config/spx-lab-orchestrator/session.json`）。

## 3\.3 abra run

```bash
abra run [options] [commit]
```

通过 `--repo` 或 TOML 的 `repo` 选择仓库，传入该仓库完整的 40 位小写 commit SHA 启动实验；传入 `--cases` 进入 Rollout 模式，否则进入单会话 Interactive 模式。不带参数执行 `abra run` 进入交互引导。

| **选项**                 | **类型**         | **默认值** | **说明**                                                     |
| ------------------------ | ---------------- | ---------- | ------------------------------------------------------------ |
| `--repo <name>`          | 字符串           | **必填**   | 目标代码仓名称（如 `abranext`、`abralite`）；也可在 `-f` TOML 中写 `repo` |
| `-f, --file <file>`      | 文件路径         | 无         | TOML 运行配置文件（支持内联 JSON5 与 `${VAR}` 展开；覆盖优先级 `默认 < TOML < CLI`） |
| `--cases <file>`         | 文件路径         | 无         | Rollout 用例 JSON / JSON5 数组（每题支持 `files`、`env` 与 `mounts`）；提供此项即启用 Rollout 模式 |
| `--models <file>`        | 文件路径         | 无         | 单 provider、单模型的 `models.json`（支持 JSON5，序列化上限 4096 字节；自定义模型与采样参数主入口） |
| `--config <file>`        | 文件路径         | 无         | 按 RFC 7396 Merge Patch 合并到仓库基线模板（顶层仅允许 `agentConfig`、[`resources`](resources-config.md)、`dind`，上限 64 KiB），在 `--env` 之前生效 |
| `--env <file>`           | 文件路径         | `{}`       | Run 级默认运行时环境变量 JSON / JSON5 对象（值为字符串或 `null`；可由 `cases[].env` 按单题覆写或删除；不可与 `--models` 同时指定 `ABRA_MODELS_JSON`） |
| `--mount <uri[:target]>` | 字符串（可重复） | 无         | 只读挂载 OSS 数据目录至 `/workspace/work/data` 或 `/workspace/work/<target>`（`v0.1.20+`，可与 TOML `mounts` 及单题 `cases[].mounts` 合并生效，详见 [数据集挂载](https://vcniqb0syx1g.feishu.cn/wiki/LYMzwLiz8iDgKBk1V8bcWWDzn4g)） |
| `--load-service <name@env>` | 字符串（可重复） | 无 | 仅 Rollout，启用第 8 节的 FireWatcher 准入控流，整体覆盖 TOML 的 `rollout.services` |
| `--package <market/name@X.Y.Z>` | 字符串（可重复） | 无 | v2 动态 Pi 包，覆盖 `config.agentConfig.packages` |
| `--concurrency <n>`      | 正整数           | `2`        | 单个 Run 内最大并发 Episode 数（需配合 `--cases`）           |
| `--samples <n>`          | 正整数           | `1`        | 每条 case 独立运行的样本次数（需配合 `--cases`）             |
| `--episode-timeout <s>`  | 正整数（秒）     | `10800`    | 单个 Episode 超时。启用 FireWatcher 时从获得租约开始计算，服务准入排队计入整批 `--deadline` |
| `--deadline <s>`         | 正整数（秒）     | 无限制     | 整次 Rollout 的总截止时间，缺省表示不设整次超时              |
| `--build-flag <json>`    | JSON 对象        | `{}`       | 传递给构建流程的布尔构建开关（kebab\-case 键），如 `'{"disable-dag-filter":true}'` |
| `--no-wait`              | 布尔             | `false`    | 异步提交后立即打印 Run ID 返回，不阻塞等待（可用 `abra result <run-id>` 续查） |
| `--dry-run`              | 布尔             | `false`    | 本地解析校验并输出最终提交配置（存在单题 `env` 或 `mounts` 时附带 `casesWithEnv` / `caseMounts`），不向 BFF 发起提交 |

**本地预检与输出**

`--dry-run` 在上传与提交前返回。它会打印配置，可能包含 `env` 和 `ABRA_MODELS_JSON` 中的凭据。仅对无敏感信息的样例直接查看，真实配置在受限进程内按白名单提取摘要。本地解析通过后，平台仍会校验资源范围、后端和挂载权限。

- 默认等待时进度与告警写入 `stderr`，最终结果 JSON 数组写入 `stdout`。`--no-wait` 仅输出 Run ID，随后用 `abra result <run-id>` 续查。

- **Rollout 进度语义（v0\.1\.14 起）**：`abra run` / `abra status` / `abra result` 固定展示 `已完成 X/Y`，并对非零的活跃或异常状态按需追加 `运行中`、`启动中`（合并 `submitted` 与 `starting`）、`排队`、`失败`、`超时`、`取消`（例如：`已完成 50/61 · 运行中 11`）。同时，Worker 滚动发布恢复并持续产生心跳后，进度不再将上一次尝试的历史失败（如 `worker/worker_shutdown`）误报为当前正在“重试”。

## 3\.4 abra profile

```bash
abra profile [--run <run-id>] [--json] [template-name]
```

```bash
# 查看默认模板
abra profile

# 查看指定名称的模板（如 workbench）
abra profile workbench

# 查看某次实验实际合并并固定下来的运行模板（含 samplingParams / maxTokens / thinkingLevel）
abra profile --run <run-id>
```

说明：`abra profile` 仅展示密钥引用名称（不回显密文），可用于核对本次实验实际生效的模型、推理参数与 Run 级默认环境变量。单题 `cases[].env` 覆写在创建各题会话时按会话生效，不会出现在 `abra profile --run <run-id>` 展示的 Run 级共享模板中。

## 3\.5 abra submit（幂等提交）与 abra start

- `abra submit <run-id> <input-json>`：使用调用方生成的 UUID 作为 `run-id` 幂等提交（输入文件支持 JSON5）。在 `eval-pre` 的请求顶层写明 `repo` 与对应的 40 位小写 `commit`，按需在 `config.resources` 设置规格。客户端不会替原始请求补齐仓库名。相同 `run-id` 与相同请求体重复提交会复用已有 run（`mounts` 与 `env` 顺序不敏感）；相同 `run-id` 但请求体不同返回 `409`。

- `abra start --repo <name> [-f <file>] [--config <file>] [--mount <uri[:target]>] [--build-flag <json>] [--dry-run] <commit> [env-json]`：以非阻塞方式启动单会话交互实验并立即返回 `run-id`。

## 3\.6 abra fs（只读查看与下载沙箱文件）

```bash
# 列出沙箱 /workspace 目录树（默认 depth=2，可选 --root session）
abra fs ls <session-id> [path] [--root workspace|session] [--depth 1-4] [--after <cursor>] [--json]

# 读取沙箱内 UTF-8 文本文件
abra fs cat <session-id> <path> [--root workspace|session] [--json]

# 下载沙箱文件到本地（local-path 传 "-" 输出到 stdout，-f 覆盖已有文件）
abra fs get <session-id> <remote-path> [local-path] [--root workspace|session] [-f]
```

分页指定 `--after` 时深度为 1。`abra fs` 仅用于查看 `/workspace/work` 等工作目录与 `/session`。挂载在 `/workspace/work` 下的只读数据集不经 `abra fs` 展示（列 `/workspace/work` 自动隐藏挂载目录，直接访问返回 `403 path_forbidden`，写删返回 `403 read_only_path`），详见 [数据集挂载](https://vcniqb0syx1g.feishu.cn/wiki/LYMzwLiz8iDgKBk1V8bcWWDzn4g)。

# 4\. 模型与推理参数配置指南

Rollout 与交互实验支持以下典型模型与推理参数配置方式：

| **使用场景**                                  | **推荐入口**                                                 | **提交命令**                                                 |
| --------------------------------------------- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| 自定义模型地址、Key 与采样参数（推荐）        | `--models my-model.json`（在模型条目内直接写 `maxTokens` 与 `samplingParams`） | `abra run <sha> --repo abranext --cases cases.json --models my-model.json` |
| 需多档位切换或依赖思考历史回填（如 DeepSeek） | `--models` 声明 `thinkingLevelMap`（省略 `--config` 默认跑最高档，或加 `--config` 选定档位） | `abra run <sha> --repo abranext --cases cases.json --models ds.json [--config effort.json]` |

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
abra run <40-char-commit-sha> --repo abranext --cases cases.json --models my-model.json --concurrency 16
```

运行时会将 `maxTokens` 映射为 `max_completion_tokens`（或按 `compat.maxTokensField` 映射为 `max_tokens`），并将 `samplingParams` 中的键值对合并到 OpenAI Chat Completions 请求体顶层。

## 4\.2 模型与沙箱配置组合

`--models` 选择模型及采样参数，`--config` 可同时设置思考档位、[沙箱规格](resources-config.md)与 DinD 开关。二者合用时，按第 4.4 节的顺序核对合并结果。

## 4\.3 场景 C：声明 thinkingLevelMap 与思考档位控制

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

**关于 `thinkingLevelMap.off` 的说明**：默认 `openai` 格式会把 `off` 对应的字符串原样作为 `reasoning_effort` 发出，标准 OpenAI 端点建议映射为 `"none"` 而非 `"off"`；`qwen` / `deepseek` / `zai` / `together` 格式将 `off` 作为关闭开关处理。

## 4\.4 参数校验规则与注意事项

1. **17 项保留键禁止写入 `samplingParams`**：`model`、`messages`、`tools`、`tool_choice`、`parallel_tool_calls`、`tool_stream`、`stream`、`stream_options`、`max_tokens`、`max_completion_tokens`、`store`、`n`、`prompt_cache_key`、`prompt_cache_retention`、`provider`、`providerOptions`、`priority`。输出上限请使用模型条目 `maxTokens` 或 `agentConfig.harnessSettings.maxTokens`。

2. **思考控制键与 `thinkingLevelMap` 互斥**：当模型配置了非空 `thinkingLevelMap` 时，条目级与顶层 `samplingParams` 均禁止传入 `reasoning_effort`、`enable_thinking`、`thinking`、`reasoning`、`chat_template_kwargs`、`chat_template_args`、`thinking_token_budget` 及自定义 `compat.thinkingTokenBudgetField` 指定的字段，须统一通过 `agentConfig.model.thinkingLevel` 控制。

3. **合并与清除继承顺序**：默认模板 → 传入 `--models` 时先清除默认模板的 `model.thinkingLevel`、`harnessSettings.samplingParams`、`harnessSettings.maxTokens` → 合并 `--config` → 合并 `--env`。确保自定义模型不会意外继承默认模板的推理参数。

4. **全会话生效范围**：`samplingParams` 作用于该会话内的全部模型请求（含主对话与上下文压缩），请避免配置过于激进的 `stop` 序列。

5. **核对实际生效配置**：查看某次 Rollout 最终合并生效的 `model.thinkingLevel`、`samplingParams` 与 `maxTokens`，请执行 `abra profile --run <run-id>`。

## 4\.5 图片输入支持

> **功能概览**：通过 `cases[].files` 上传图片后，环境默认模型开箱即可在首轮直接看图作答，同时原图无损保留在 `/workspace/inputs/<dest>` 供脚本读取。完整用法、格式、限制与排错见专项文档：[图片](https://vcniqb0syx1g.feishu.cn/wiki/HdtEwp9qviYMjikizI1cal7Wnyd)。

- **启用方式**：环境默认模型开箱支持，无需额外配置（目标提交需 `abranext88f85b446+` 或 `abraliterelease-bio-kd/v5.3+`）；使用 `--models` 自定义模型时，须在模型条目中添加 `"input": ["text", "image"]`。

- **支持格式与缩放**：按文件头识别静态 PNG、JPEG、GIF、WebP、BMP；超过 `2000×2000` 或 `base64` 达到 `4.5 MiB` 时自动缩放后送模，磁盘原图不变；未声明 `"image"` 时不附图，纯文本模型不受影响。

- **基本限制**：单题 `files` 最多 10 个、单文件 ≤ 50 MiB、合计 ≤ 500 MiB；`input` 须为仅含 `"text"` 或 `"image"` 的非空数组，非法值在准备阶段失败并报 `worker/config_invalid`。

# 5\. 启用 Docker\-in\-Docker（DinD）

平台支持按 Run 在 ACS 微虚拟机沙箱内按需启用托管 Docker\-in\-Docker（DinD），供 Agent 在工具中通过 `docker run` 调用隔离镜像。

**适用环境与默认行为**

- 仅在 **Dev、Pre、Pre Eval** 环境对 `lab` 开放，Prod 与 Workbench 保持关闭。

- 所有默认模板默认关闭 DinD（`dind: false`），仅在 `--config` 中显式配置 `"dind": true` 时开启。

- 一期面向单轮 Rollout（`abra run --cases`）。交互式多轮会话取消 Turn 时不会自动清理内层容器。

## 5\.1 通过 \-\-config 开启 DinD

准备一个 JSON 配置文件，在顶层将 `dind` 设为布尔值 `true`（传字符串、数字或 `null` 会立即报 `config_invalid`）。最小配置如下：

```json
{
  "dind": true
}
```

内层容器与 Harness 共享资源。下面的 ACS 示例同时调整 CPU、内存和临时盘。各项按需填写，具体范围见[资源规格配置](resources-config.md)。

```json
{
  "dind": true,
  "resources": {
    "cpuMillis": 4000,
    "memoryMiB": 8192,
    "ephemeralStorageGiB": 100
  }
}
```

`--config` 可与 `agentConfig`、`--models`、`--env` 同时使用；若基线模板开启了 DinD，可在 `--config` 中显式写 `"dind": false` 关闭。

**Rollout 模式（推荐）。**直接附加 `--config`：

```bash
abra run <40-char-commit-sha> --repo abranext --cases cases.json --config config.json
```

**交互模式（不带 `--cases`）：**

```bash
abra run <40-char-commit-sha> --repo abranext --config config.json
abra start <40-char-commit-sha> --repo abranext --config config.json
```

## 5\.2 在沙箱（Harness）内调用 Docker

在 `dind: true` 的沙箱中，平台已自动完成以下注入，Agent 或工具脚本直接执行 `docker` 即可，无需启动 daemon，也无需配置认证：

- `DOCKER_HOST` 已设置为 `unix:///var/run/dind-service/dind-service.sock`。

- 静态 `docker` 客户端已挂载在只读目录 `/opt/spx-dind/bin/docker` 并追加到 `PATH`（仅包含 `docker` 本体，不含 `compose` 与 `buildx` 插件）。

- 拉取公司内网私有 ACR（`acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com/...`）自动复用 Pod 凭据，免 `docker login`，权限为只读（`docker push` 会被拒绝）。

**Shell / Bash 工具调用示例：**

```bash
IMAGE="acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com/spx-sandbox/debian:bookworm-slim"

docker run --rm \
  --memory=1g \
  --memory-swap=1g \
  --user "$(id -u):$(id -g)" \
  -v /workspace/work:/job \
  -w /job \
  "$IMAGE" \
  sh -c 'echo "hello from dind" > /job/out.txt'
```

若内层容器进程需要访问公网、内网服务或集群 DNS，请增加 `--network=host`：

```bash
docker run --rm \
  --network=host \
  --memory=1g \
  --memory-swap=1g \
  --user "$(id -u):$(id -g)" \
  -v /workspace/work:/job \
  -w /job \
  "$IMAGE" \
  sh -c 'curl -sS -o /dev/null -w "%{http_code}\n" https://search.rcsb.org/'
```

如果在 Harness 代码中封装自定义工具，直接以 `execFile('docker', args, { env: process.env })` 调用（保留 `PATH` 与 `DOCKER_HOST`），建议在启动前检查 `process.env.DOCKER_HOST`，并在超时或取消时按 `--name` 执行 `docker rm -f` 清理残留容器。

## 5\.3 关键约束与注意事项

| **项目**                  | **约束与建议**                                               |
| ------------------------- | ------------------------------------------------------------ |
| **内层容器内存上限**      | 内层容器与 Harness 共用微虚拟机内存。务必为 `docker run` 指定 `--memory=<上限> --memory-swap=<上限>`：加限制时超限仅容器自身退出 `137`，会话可继续；不加限制时内核会先 OOM 终止 Harness，导致整轮 Run 失败为 `failed(oom)`。 |
| **内层容器网络**          | 默认 `bridge` 网络下内层容器无法访问集群 DNS 与外部网络（宿主机侧的 `docker pull` 不受影响）。纯离线计算可保持默认 `bridge`；内层进程需要联网时传 `--network=host`。 |
| **镜像来源与并发**        | 支持拉取内网 ACR（免密只读）与外部公开仓库；私有外部仓库需自行 `docker login`。高并发 Rollout 建议先把工具镜像同步到内网 `acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com`，避免外部源超时或触发匿名拉取限流。 |
| **文件属主与磁盘**        | Harness 以 UID `1001` 运行，挂载 `/workspace/work` 写出文件时传 `--user "$(id -u):$(id -g)"` 以保持属主为 `1001:1001`。ACS DinD 默认共享临时盘 50 GiB，扣除实例镜像等开销后约可写 40 GiB。使用 `--rm`，交付物写入独立的 `/workspace/work`。详见 [DinD 手册](dind.md)。 |
| **冷启动与 Profile 查看** | 开启 DinD 后单 Pod 冷启动 P50 耗时约增加 `8.1s`，且与非 DinD 模板使用独立的实例池，不会影响默认模板的预热池。`eval-pre` 回读的 Run 模板未展示 `dind` 字段。资源按 [`resources`](resources-config.md) 核对。 |

# 6\. 沙箱出口域名白名单（Egress Allowlist）

> **功能概览**：云沙箱支持「环境总白名单 \+ 请求级收窄」两层公网出口管控，配合 BFF 入口即时预检（`v0.1.16` 起直接展示精确校验错误）。详细参数语法、取值矩阵与生效边界见专项文档：[沙箱公网访问配置](https://vcniqb0syx1g.feishu.cn/wiki/NBC8wmkEiif77EkQO4QcQQXdnXZ)。

- **默认沿用环境白名单**：不传 `egress.allow` 时，沙箱受环境外层云防火墙总白名单约束（Dev / Pre / Pre Eval 均已启用 `drop` 硬拦截），同时在沙箱内自动写入只读文件 `/etc/spx/egress-allowlist.conf`（环境变量 `SPX_EGRESS_ALLOWLIST_FILE`，`# scope: environment-default`，不含平台内部域名）。

- **请求级收窄（只收窄、不放宽）**：在 `--config`（或 TOML `-f` 的 `config` 字段）中配置 `agentConfig.features.egress.allow`（最多 `2,000` 条全小写域名或 `*.domain`），控制面将其与环境总白名单求交集并扣除禁用名单后下发给沙箱内 `agentd` 本机 DNS 转发器执行（`# scope: request-narrowed`）；传 `[]` 时仅放行模型/工具网关等平台常开域名。

- **提交即预检（`v0.1.16+`）**：BFF 在 `POST /api/lab/runs` 入口直接校验 `--config` 顶层字段与 `egress.allow` 条数及格式，错误配置秒级返回 `400 config_invalid` 与具体字段路径，无需等待镜像构建。

```json
{
  "agentConfig": {
    "features": {
      "egress": {
        "allow": ["search.rcsb.org", "*.uniprot.org"]
      }
    }
  }
}
```

```bash
# Rollout 模式
abra run <40-char-commit-sha> --repo abranext --cases cases.json --config egress.json

# 交互模式
abra start <40-char-commit-sha> --repo abranext --config egress.json
```

请求级收窄仅适用于 ACS 沙箱，FC 模板与远程子 Agent 不支持。通配符 `*.example.org` 只匹配子域名、不匹配裸主域 `example.org`；完整规则与排查见 [沙箱公网访问配置](https://vcniqb0syx1g.feishu.cn/wiki/NBC8wmkEiif77EkQO4QcQQXdnXZ)。

# 7\. 数据集只读挂载（OSS Mount，v0\.1\.20\+）

> **功能概览**：将 OSS 数据目录以只读方式按需挂载到沙箱工作目录 `/workspace/work` 下的子目录（默认 `/workspace/work/data`，即 `./data`） 或其子路径，不预拷贝到本地盘，适用于几十 MB 至数十 GB 的评测数据集。完整用法、路径规则、遍历注意点与排错见专项文档：[数据集挂载](https://vcniqb0syx1g.feishu.cn/wiki/LYMzwLiz8iDgKBk1V8bcWWDzn4g)。

- **命令行与 TOML（整批共享）**：通过 `--mount oss://<bucket>/<prefix>[:target]`（可重复）或 TOML `mounts = [...]` 挂载；省略 `:target` 默认挂到 `/workspace/work/data`（`./data`），指定 `:target` 挂到 `/workspace/work/<target>`（`./<target>`）（支持多段子路径如 `benchmarks/bench_a/task_01`）。

- **单题按需挂载（`cases[].mounts`）**：在 `cases.json` 中按题声明 `mounts`，支持与 Run 级 `--mount` 及小文件 `cases[].files` 混用；同一会话合并总数受环境上限约束（当前为 `4` 个）且路径不可重叠。

- **当前环境状态**：Dev 已开放（测试桶 `oss-spx-datasets-dev-cnsh`，支持桶内任意非空前缀）；Pre / Pre Eval 待确定业务桶后开放；Prod 未开放。

```bash
# 整批共享一份数据集（默认挂载到 /workspace/work/data，即 ./data）
abra run <40-char-commit-sha> --repo abranext --cases cases.json \
  --mount oss://<bucket>/<prefix>

# 共享参考集 + 单题独立数据（挂载到 /workspace/work/shared 与单题指定子路径）
abra run <40-char-commit-sha> --repo abranext --cases cases.json \
  --mount oss://<bucket>/<shared-prefix>:shared --dry-run
```

# 8\. GPU 服务准入控流（FireWatcher，v0\.1\.21\+）

> **功能概览**：当 Rollout 会密集调用共享 GPU / 计算服务（如 `boltz`、`unifold`）时，声明依赖服务即可接入 FireWatcher 全局并发上限、错峰放行与 VMP 高负载红灯刹车，避免把共享服务打超时。**仅 Rollout 模式生效；不传则不控流。**当前 Dev / Pre / Pre\-Eval 均已启用。

## 8\.1 快速用法

```bash
# 需要 @spxix/abra-cli >= 0.1.21，先按第 1 节核对运行版本

# CLI：可重复传多个（最多 16 个）
abra run <40-char-commit-sha> --repo abranext --cases cases.json \
  --concurrency 32 \
  --load-service boltz@internal \
  --load-service unifold@internal
```

```toml
# run.toml（推荐）：写在 [rollout] 下
[rollout]
concurrency = 32
samples = 3
services = ["boltz@internal", "unifold@internal"]
```

- **覆盖优先级**：CLI `--load-service` 会**整体覆盖** TOML 的 `rollout.services`（不是追加）。

- **并发与超时。** `--concurrency` 受实验上限约束，FireWatcher 根据服务负载控制实际并发。`--deadline` 包含准入排队时间，设置时预留整批排队预算。`--episode-timeout` 从获得租约开始计算，并决定租约有效期。

## 8\.2 可填服务速查（当前均为 `@internal`）

| **类别**       | **服务名（加 `@internal`）**                         | **默认全局上限 `cap`** |
| -------------- | ------------------------------------------------------------ | -------------------------- |
| 大规模折叠     | `unifold`                                                    | `100`                      |
| GPU 折叠       | `protenix-v2`、`insfold-v2`                                  | `16`                       |
| GPU 折叠       | `alphafast-fold`                                             | `14`                       |
| GPU 折叠       | `boltz`、`openfold3`、`esmfold2`、`opendde`、`insfold-v3`、`protenix-constraint-v050` | `12`                       |
| CPU / MSA 队列 | `interproscan`（`40`）、`msa`（`60`）、`alphafast-msa`（`8`）、`af3score-cif`（`4`） | 见括号                     |
| Direct 直连    | `af3score`（`10`）、`cavity-detection`（`32`）、`prolif`（`48`）、`ost`（`64`）、`analysis`（`64`） | 见括号                     |

## 8\.3 常见注意点

- **只填瓶颈服务**：填本批题目真正会密集调用的 1–3 个重服务即可；多个服务取**最严门控**（任一满额或红灯即整体等待），像 `msa@internal` 这类低占空比前置步骤不要顺手叠加在 `unifold@internal` 等重折叠服务上，以免被低 `cap` 木桶效应锁死。

- **格式规则**：小写 `name@env`、不可重复、最多 16 个；未在 FireWatcher 注册的服务名会自动放行不报错。

- **排队状态。** 启用控流时，`queued` 可能来自全局并发上限、错峰间隔或服务负载。等待中的任务仍占调度额度。取消已授权的任务后，按平台回读核对资源释放。

# 9\. 输入文件格式参考（Input Schemas）

## 9\.1 run\.toml（TOML 运行配置，推荐）

通过 `abra run -f run.toml` 使用，支持内联 JSON5 块与 `${VAR}` 宿主环境变量展开（CLI 命令行参数优先级高于 TOML）：

```toml
repo = "abranext"
commit = "<40-char-commit-sha>"
cases = "./cases.json"
mounts = ["oss://${DATASET_BUCKET}/datasets/shared:shared"]

config = '''
{
  agentConfig: {
    features: {
      egress: { allow: ['search.rcsb.org', '*.nih.gov'] },
    },
  },
}
'''

[env]
MY_CUSTOM_FLAG = "1"

[rollout]
concurrency = 16
samples = 1
episode_timeout = 10800
# services = ["boltz@internal"]  # 可选：启用 FireWatcher 准入控流
```

## 9\.2 cases\.json（Rollout 用例集，支持 JSON5）

```json
[
  {
    "id": "case_001",
    "query": "分析 ./task 与 /workspace/inputs/note.txt 并给出摘要。",
    "files": [{ "src": "./note.txt", "dest": "note.txt" }],
    "mounts": [{ "uri": "oss://<bucket>/datasets/task_001", "target": "task" }],
    "env": {
      "ABRA_LITERATURE_CUTOFF_DATE": "2020-01-01",
      "OPTIONAL_FLAG": null
    }
  },
  {
    "id": "case_002",
    "query": "沿用 Run 级默认配置执行分析。"
  }
]
```

- `id`：必填，唯一字符串，匹配正则 `^[a-zA-Z0-9_-]{1,128}$`。

- `query`：必填，纯文本提问内容。

- `files`：可选，单题输入文件数组（最多 10 个、单文件 ≤ 50 MiB、总计 ≤ 500 MiB，每项包含本地 `src` 与落盘到 `/workspace/inputs/` 下的相对路径 `dest`），可与 `env`、`mounts` 同时使用；环境默认模型或 `--models` 声明 `"input": ["text", "image"]` 的自定义模型会在首轮直接查看其中的图片文件，详见 [图片](https://vcniqb0syx1g.feishu.cn/wiki/HdtEwp9qviYMjikizI1cal7Wnyd)。

- `env`（`v0.1.17+`）：可选，单题环境变量覆写对象（`Record<string, string | null>`）。字符串值覆写或新增该题变量，`null` 删除模板或 Run 级 `--env` 继承的同名变量，空对象 `{}` 自动剥离。生效优先级由低到高为：基础模板 `agentConfig.env` \< Run 级 `--config` 与 `--env` \< 单题 `cases[].env` \< 平台保留变量。键名须匹配 `^[A-Z_][A-Z0-9_]*$` 且不得与模板 `startupEnv` 重名，单题禁止设置 Run 级变量 `ABRA_MODELS_JSON` 与 `ABRA_SUBAGENT_DEPTH`。

- `mounts`（`v0.1.19+`）：可选，单题只读 OSS 数据挂载数组，支持字符串 `"oss://<bucket>/<prefix>[:target]"`、对象 `{ "uri": "...", "target": "..." }` 或规范对象 `{ "source": { "type": "oss", "bucket": "...", "prefix": "..." }, "mountPath": "/workspace/work/..." }`。与 Run 级 `--mount` 合并生效，路径不可重叠，详见 [数据集挂载](https://vcniqb0syx1g.feishu.cn/wiki/LYMzwLiz8iDgKBk1V8bcWWDzn4g)。

## 9\.3 env\.json（运行时环境变量，支持 JSON5）

```json
{
  "MY_CUSTOM_FLAG": "1",
  "DEPRECATED_VAR": null
}
```

定义整次 Run 的默认环境变量，值只允许为字符串或 `null`（设为 `null` 用于移除模板中已有变量）；可配合 `cases[].env`（`v0.1.17+`）按单题局部覆写或删键。不可在传 `--models` 的同时在 `env.json` 中重复定义 `ABRA_MODELS_JSON`。

## 9\.4 submit 原始输入 JSON / JSON5

下例包含可选的 OSS 挂载，使用前确认环境已开放目标桶与前缀。无需挂载时去掉两层 `mounts`。原生 `--config` 文件的内容对应这里的 `config` 对象。

```json
{
  "mode": "rollout",
  "repo": "abranext",
  "commit": "<40-char-commit-sha>",
  "config": { "resources": { "cpuMillis": 4000, "memoryMiB": 8192 } },
  "mounts": ["oss://<bucket>/datasets/shared:shared"],
  "cases": [
    {
      "id": "case-1",
      "query": "Reply OK.",
      "env": { "ABRA_LITERATURE_CUTOFF_DATE": "2020-01-01" },
      "mounts": [{ "uri": "oss://<bucket>/datasets/task_1", "target": "task" }]
    }
  ],
  "concurrency": 32,
  "samplesPerCase": 1,
  "episodeTimeoutS": 10800,
  "buildFlags": { "disable-dag-filter": true }
}
```

# 10\. 环境变量、本地文件与排错指南

## 10\.1 环境变量与文件

| **名称 / 路径**                                      | **用途**                                                     |
| ---------------------------------------------------- | ------------------------------------------------------------ |
| `XDG_CONFIG_HOME`                                    | 覆盖本地配置根目录（可用于隔离多套登录态，避免覆盖默认凭据） |
| `$XDG_CONFIG_HOME/spx-lab-orchestrator/session.json` | `abra login` 保存的目标 BFF URL、Cookie 与 CSRF Token        |
| `ABRA_MODELS_JSON`                                   | `--models` 在传输层注入的环境变量键名，请通过 `--models` 传递而不要手写重复键 |

## 10\.2 常见错误与排查

| **现象 / 报错**                                              | **原因与处理**                                               |
| ------------------------------------------------------------ | ------------------------------------------------------------ |
| `repo is required (e.g. --repo abranext)`                    | `v0.1.15` 起 `abra run` 与 `abra start` 必须显式指定目标代码仓；请补充 `--repo abranext`（或在 `-f` TOML 中写 `repo = "abranext"`）。 |
| `400 config_invalid`（提交 `--config` 时秒拒）               | BFF 入口预检拒绝了非法配置：`--config` 顶层仅允许 `agentConfig` / `resources` / `dind`（总大小上限 64 KiB）。资源键、范围和 FC 限制见[资源规格配置](resources-config.md)。`agentConfig.features.egress.allow` 需为 `0–2,000` 条全小写纯域名或 `*.domain`（不含大写、协议、路径、端口或 IP）。详见 [沙箱公网访问配置](https://vcniqb0syx1g.feishu.cn/wiki/NBC8wmkEiif77EkQO4QcQQXdnXZ)。 |
| `invalid mount` / `conflicting mount paths` / `400 mounts_invalid` | 挂载格式不合法（须为 `oss://<bucket>/<prefix>[:target]`，ASCII 安全分段且非空）或同一会话内多个挂载路径相同/互为父子目录；请先用 `--dry-run` 核对合并结果，详见 [数据集挂载](https://vcniqb0syx1g.feishu.cn/wiki/LYMzwLiz8iDgKBk1V8bcWWDzn4g)。 |
| `mount bucket is not configured` / `mount prefix ... is not allowed` / `check that the bucket and prefix exist and are non-empty` | 目标桶未在当前环境白名单开放、前缀受限，或 OSS 中该前缀不存在/为空目录；请核对当前环境已开放的桶并确认该前缀存在且至少含 1 个对象，详见 [数据集挂载](https://vcniqb0syx1g.feishu.cn/wiki/LYMzwLiz8iDgKBk1V8bcWWDzn4g)。 |
| `worker/config_invalid: ... is reserved and cannot be overridden` | `samplingParams` 传入了 17 项保留键之一；若为 `max_tokens` / `max_completion_tokens`，请改用 `maxTokens`。 |
| `worker/config_invalid: ... conflicts with thinkingLevelMap` | 模型已配置 `thinkingLevelMap` 但又在 `samplingParams` 中传了思考控制键；请删除该透传键并改用 `agentConfig.model.thinkingLevel`。 |
| `Warning: --models entry (...) sets reasoning: true without thinkingLevelMap` | `v0.1.13` 起的配置告警：模型开启 `reasoning: true` 时需同时声明 `thinkingLevelMap`，或移除 `reasoning: true` 并改用 `samplingParams` 透传。 |
| `Model configuration exceeds 4096 bytes`                     | `--models` 序列化后超过 4 KiB 上限，请精简无关字段（仅保留单 provider、单 model）。 |
| `409`（使用 `abra submit` 时）                               | 同一 `run-id` 已存在但本次提交的请求体内容不同（含修改 `cases[].env` 或 `mounts` 内容）；先用原 UUID 查状态并核对冻结请求摘要。重试沿用原 UUID 和相同请求，确认原请求未受理后才为变更的请求另存回执。 |
| 结果 JSON 精简或 `result_too_large`                          | Rollout 结果总大小超过 1\.75 MiB 时会自动裁剪单条镜像/Profile/URL/挂载字段并截断错误至 64 字节（保留 Session/Task ID）；仍超限则报 `result_too_large`，建议拆批执行。 |
| `worker/config_invalid: a run's dind is a boolean`           | `--config` 中的 `dind` 只能为 JSON 布尔值 `true` 或 `false`，不能传字符串 `"true"`、数字或 `null`。 |
| DinD 内层容器无法联网或整轮 Run 报 `failed(oom)`             | 需要内层进程联网时在 `docker run` 中加 `--network=host`；避免整轮 OOM 请加 `--memory=<上限> --memory-swap=<上限>`，重型容器同时在 `--config` 调大 `resources.memoryMiB`。 |
| FC 沙箱传 `egress.allow` 报 `400 invalid_request`            | 请求级出网收窄仅支持 ACS 沙箱，不支持 FC 模板或远程子 Agent；请移除 `agentConfig.features.egress.allow` 或改用 ACS 模板。 |
| `case "<id>": env must be an object of string or null values` | `v0.1.17+` CLI 本地前置校验失败；`cases.json` 或 `abra submit` 输入中的 `cases[].env` 必须为纯对象，且所有值须为字符串或 `null`（不可传数组、数字或布尔值）。 |
| `worker/config_invalid: ABRA_MODELS_JSON is a run-level override` 或 `sandbox/invalid_request`（`agentConfig.env.<key>` 非法） | `ABRA_MODELS_JSON` 与 `ABRA_SUBAGENT_DEPTH` 仅允许在 Run 级通过 `--models` 或 `--env` 配置，不能写入单题 `cases[].env`；单题环境变量键名须匹配 `^[A-Z_][A-Z0-9_]*$` 且不得与模板 `startupEnv` 重名。 |

# 11\. 变更日志与发布历史（Changelog / Releases）

各版本的详细变更、兼容性与迁移说明维护在本页面子节点中（按版本倒序）：

| **版本**                                                     | **发布日期** | **核心变更摘要**                                             |
| ------------------------------------------------------------ | ------------ | ------------------------------------------------------------ |
| **v0.1.21** | 2026-12-21 | Rollout 可用 `--load-service` 或 TOML 的 `rollout.services` 声明依赖服务，见第 8 节。支持 `--package` 指定动态 Pi 包。 |
| [**v0\.1\.20**](https://vcniqb0syx1g.feishu.cn/wiki/NdPfwTbGciJIASk1onwcaqahnDh) | 2026\-12\-15 | 只读 OSS 数据集挂载迁至工作目录 `/workspace/work` 下，默认挂到 `/workspace/work/data`（`./data`），相对 `:target` 映射到 `/workspace/work/<target>`（Dev 已上线，详见 [数据集挂载](https://vcniqb0syx1g.feishu.cn/wiki/LYMzwLiz8iDgKBk1V8bcWWDzn4g)）。 |
| [v0\.1\.19](https://vcniqb0syx1g.feishu.cn/wiki/Txtxwn3R1iQe6ekJEqscSe5pn7g) | 2026\-12\-14 | 新增只读 OSS 数据集挂载：支持 `--mount <uri[:target]>`、TOML `mounts`、`cases[].mounts` 与 `abra submit`，支持单个与多个数据集直挂 `/workspace/data` 或子路径，并补齐 `--dry-run` `caseMounts` 与 `abra fs` 保护（Dev 已上线，详见 [数据集挂载](https://vcniqb0syx1g.feishu.cn/wiki/LYMzwLiz8iDgKBk1V8bcWWDzn4g)）。 |
| [v0\.1\.18](https://vcniqb0syx1g.feishu.cn/wiki/XVEfwRQSgi4T81kYUtKc5ktynAe) | 2026\-12\-13 | 统一默认运行模式：`abra run`、`abra start`、`abra submit` 与 `abra profile` 全部默认使用云沙箱，交互模式与 `abra submit` 不再需要手动指定沙箱参数。 |
| [v0\.1\.17](https://vcniqb0syx1g.feishu.cn/wiki/GrMkwcpGFir8uBk0MclcmeBlnOb) | 2026\-12\-13 | 支持 Rollout 单题环境变量覆写（`cases[].env`，字符串覆写或新增、`null` 删键），CLI 本地校验形状、剥离空对象 `{}` 并在 `--dry-run` 输出 `casesWithEnv`；配套服务端会话级增量配置补丁与 BFF 幂等哈希（已在 Dev、Pre 与 Pre Eval 上线）。 |
| [v0\.1\.16](https://vcniqb0syx1g.feishu.cn/wiki/VMNKw11swi5bb6k3Zlmce2ixnQg) | 2026\-12\-10 | 透出 BFF 入口预检返回的详细错误消息（`<status> <code>: <message>`）；配套上线沙箱出口域名白名单（请求级收窄 `agentConfig.features.egress.allow` 与只读 `/etc/spx/egress-allowlist.conf`），详见 [沙箱公网访问配置](https://vcniqb0syx1g.feishu.cn/wiki/NBC8wmkEiif77EkQO4QcQQXdnXZ)。 |
| [v0\.1\.15](https://vcniqb0syx1g.feishu.cn/wiki/CKoiw8AneiMIAbkoS6AcZNSsnKb) | 2026\-12\-09 | **Breaking**：新增并强制要求 `--repo <name>`（或 TOML `repo`）；新增 TOML 运行配置（`-f`）、JSON5 输入、`--dry-run`、`--no-wait` 与只读 `abra fs`（`ls` / `cat` / `get`）。 |
| [v0\.1\.14](https://vcniqb0syx1g.feishu.cn/wiki/KazMwL9YViISRbksyHsc3bYjnCd) | 2026\-11\-25 | Rollout 进度显式区分 `已完成 X/Y` 与活跃/异常计数；配套 BFF 消除 Worker 滚动发布恢复后的误报“重试”。 |
| [v0\.1\.13](https://vcniqb0syx1g.feishu.cn/wiki/Ys5qwCSZhikygLkeZIJc9jrwnkg) | 2026\-11\-25 | 支持 OpenAI 参数透传（`samplingParams` / `maxTokens`）、`thinkingLevelMap` 思考档位映射、前置参数校验与 `--models` 配置告警。 |
