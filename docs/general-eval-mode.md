# Abra 通用评测模式使用指南（`general`）

通用评测模式（`ABRA_HARNESS_MODE=general`）是外层 `AbraNext` 上剥离全部生物/科学工具与默认系统提示词的干净评测基线，适用于纯闭卷问答、轻量本地带工具评测及双容器隔离代码评测。未设置 `ABRA_HARNESS_MODE` 时，运行时 100% 保持原有生物/科学 rollout 行为；传入已废弃的 `coding` 或任意非空未知值时，程序会在会话创建前直接报错退出，不会静默回退。

> **适用环境与已验证基线**：本指南基于 `eval-pre` 环境、仓库 `/SPXvePFS/users/wndai/AbraNext` 分支 `wndai/general-eval-mode` 冻结提交 `c5d487e09b55a568a82e8203ba45fe0554d763a4`（云效 448 成品 `linux/amd64` 镜像）整理，已在 AIME 2026、HMMT Feb 2026、GPQA Diamond 与 SWE-bench Pro V2 HARD-51 共 312 题上端到端验证。[Task-4 评测报告](../abra-tasks/task-4-general-eval/report.md) · [参考编排脚本](../abra-experiments/task-4-general-eval/evaluate.py)

## 七项基准入口

新实验使用 [general-rollout](../general-rollout/README.md)。[旧版框架](../general-eval/README.md)、[验收范围](../abra-tasks/task-8-general-eval-framework/report.md)与下节命令用于历史批次复现。

## 历史连续调度入口

在本工作区的 `eval-pre` 环境使用[连续调度入口](../abra-experiments/general-eval/evaluate)。它复用 Task-5 的题集、提交骨架、评分器和资源核销检查。新模型使用独立验收的运行时。Task-4 的单批入口仍用于上文所述的模式验收。

从工作区根目录设置 `E=abra-experiments/general-eval/evaluate`，`OUT` 指向实验目录，新实验用 Bash 数组 `MODEL_ARGS=(--models "$SPEC" --service "$SERVICE" --model "$MODEL")` 选择公开配置、私有服务名和模型 ID。旧实验沿用 `MODEL_ARGS=(--env "$ENV_FILE")`。

| 操作 | 命令 |
|---|---|
| 查看调度状态和分项进度 | `"$E" status --output "$OUT"` |
| 查看最近事件 | `"$E" events --output "$OUT" --last 20` |
| 定位待审计样本、阶段和证据 | `"$E" audit --output "$OUT"` |
| 只读核查已有实验身份和在途归属 | `"$E" check --output "$OUT" "${MODEL_ARGS[@]}"` |
| 退出后按同一账本恢复 | `"$E" resume --output "$OUT" "${MODEL_ARGS[@]}"` |
| 核实原证据后重放指定审计项 | `"$E" resume --output "$OUT" "${MODEL_ARGS[@]}" --replay "$TOKEN"` |

**切换与恢复。** 先核对 `operations/workflow.json`、进程身份和原 UUID。连续调度进程可接收 `SIGUSR1`，停止新增派发并等待已启动的本地工作退出，平台 Run 继续执行。确认进程退出和锁释放后接续。首次迁移旧实验时给 `resume` 追加 `--adopt` 和原 `experiment.json` 的 SHA-256。后续切换使用上次调度版本摘要。每次切换记录在 `operations/decisions/scheduler-*.json`，同时校验原实验身份。恢复前优先处理临近租期的 FC 导出。

**进度口径。** `progress.json` 按项记录待派发、预留、排队、待判、已判与审计数。`operations/current.json` 记录观察时间、窗口和空闲原因。接管时 `reconciled=false` 表示仍在核对旧 UUID，暂时预留的历史记录可能超过上限。完成核对后，已分配会话仍可能排队，实际运行数不可观测时为 `null`。用[时间加权统计](../abra-experiments/general-eval/utilization.py)读取事件，参数依次为输出目录、带时区的起止时间和 `--max-gap` 秒数。超过所选间隔的时段计入缺测。

**异常处理。** 按 `operations/audit/` 的记录核对原会话和产物。未知终止保持待审计，已确认的闭卷内容过滤且无有效答案时按约定单列。共用服务停用时保留派发暂停记录，继续收集。正式交付前核验逐项固定分母、审计、资源核销和 `checksums.sha256`。

重放参数取自审计记录的 `token`。先核对作用域。单题重放沿用原会话，已有完整归档时直接判分。全局服务暂停项会阻止新增提交，只有核实服务恢复并获准接续后才解除。恢复进程可以继续派发符合条件的其他样本。查看 `operations/events.jsonl` 中的审计事件核对处置历史。

**额度阻塞。** 按服务端明确的额度耗尽信息判断，例如 `quota_exceeded` 或 `insufficient_quota`。普通 403 和短期限流单独核查。每个实验共用一个被测服务，额度用尽时整个实验暂停派发，继续处理已提交样本。独立额度可单独验证。入口通过受限索引识别同一凭据的跨目录暂停，启动时复核来源记录。不同凭据共用账户额度时需逐一核对受影响实验。补足额度或更换凭据并实测恢复后，核对所有相关暂停项，再按原身份接续。

**独立小批验证。** 选择空输出目录，按[选题示例](../abra-experiments/task-7-kimi-k31-pro/validation/cases.json)列出闭卷基准及按原顺序排列的题号。使用 `"$E" run "${MODEL_ARGS[@]}" --model-proof "$PROOF" --output "$OUT" --validation-cases "$CASES" --concurrency 4`。选题随实验身份冻结。完成标记为 `validation_completed`，`formal_complete=false`。核验跨项补位时对照首题分数落账、后项提交和平台排队时间。[实测记录](../abra-experiments/task-7-kimi-k31-pro/validation/verification.json)

**主动取消后的恢复。** 以原 UUID 回读终态，逐题核对已完成结果。闭卷取消回执记录同批全部题的状态和 Session、Task 身份。恢复前核对 `runs/<批号>/cancellation.json` 与审计记录。取消题单列待处理，同批已判结果保留。[实测对账](../abra-experiments/task-7-kimi-k31-pro/operations/decisions/paused.json)

## 模型扩展参数与服务验收

在 `eval-pre` 沙盒 V2 上已验证 AbraNext 提交 `b84dfed3254fc444173d61b16fb891ede82e0b03`。模型条目可声明可选 JSON 对象 `extra_body`。每个键加入 HTTP 请求体顶层，嵌套对象、数组、布尔和空值保留。配置只放非敏感参数，凭据沿用受限服务文件。[模型示例](../abra-experiments/task-7-kimi-k31-pro/infron/models.json) · [共享配置构造](../examples/deepseek/service.py)

平台的模型字段有固定范围。使用共享构造器时，提交端自动将对象装入模型的 `samplingParams.extra_body`。自行组织 `ABRA_MODELS_JSON` 时可调用 `transport_model` 做同样转换。ACP 展开一次并复用 Pi 的顶层参数合并。直接传 ACP 配置时可用模型的 `extra_body`。两种声明互斥。宿主管理的模型、消息、工具、流式和预算字段、已有同名采样字段及启用的推理映射均有冲突检查。普通 `samplingParams` 保留字段约束继续生效。使用前核对运行时提交，旧镜像缺少展开逻辑。

原生档位由 `thinkingLevelMap` 映射为 `reasoning_effort`。若另行验证统一档位，可用 `compat.thinkingFormat="openrouter"` 配合档位映射生成 `reasoning.effort`，两种请求形状已经离线核对。每次切换单独核实上游语义。需要逐轮审计时在合成样例启用 `ABRA_GENERAL_REQUEST_AUDIT=1`，检查 Pi 日志的 `abra.request` 与 `abra.response`。按实际 profile 键序核对摘要，并比较思考流、归档和工具后回传。[沙盒核验程序](../abra-experiments/task-7-kimi-k31-pro/infron/harness.py)

**新评测使用完整的 Pi 模型条目。** 参见 [Suwen 公用样例](../examples/deepseek/models.json) 和 [Infron、Task-5 正式参数](../abra-experiments/task-7-kimi-k31-pro/infron-xhigh/models.json)。共享加载器按唯一模型 ID 选择条目，从 `.private/llm/<服务名>.env` 注入地址和凭据。服务名与公开配置中的提供方别名可以不同。同一 ID 对应不同预算时分文件保存。保留 DeepSeek 的多轮思考回传设置。固定裁判继续按原协议独立选择模型、档位和温度。

小批与正式运行使用同一加载器和参数。验收逐层核对平台 profile、沙盒安装文件、请求字段、响应路由、思考回传和用量。JSON 数字 1.0 经平台回读可表示为 1，布尔值仍单独校验。运行身份包含公开文件摘要、有效配置、服务和端点摘要、运行时、验收证据与评测协议。变更身份须另建输出。原六字段文件用于核查和恢复历史批次。

**新身份先做只读检查。** 对闭卷链路提供同配置的 `--model-proof`。包含 FC 时另给 `--fc-proof`，核验同镜像的真实导出、故障恢复、归档和终止证据。存在其他保留批次时，`--protect-output` 指向其账本根目录。核对模板身份，将存量模板和标签排除在新批次删除范围外。身份已冻结后按清单找回证据位置。

在 `eval-pre` 已用独立空输出路径验证以下检查。它读取平台和账本，不提交样本。变量指向新任务自己的配置与证据。Task-7 已结束，其文件仅供查阅。

```sh
"$E" check --output "$OUT" "${MODEL_ARGS[@]}" --concurrency 128 \
  --model-proof "$MODEL_PROOF" --fc-proof "$FC_PROOF" --protect-output "$PRIOR"
```

**观测范围。** 真实小批已验证沙盒配置回读、请求与响应摘要，以及按轨迹增量统计用量。HTTP 状态仅覆盖 Pi 可见响应。连续入口的 `operations/usage.json` 记录最近 60 秒返回的 token、可见 429、错误后再次请求和缺测会话。结合 `operations/current.json` 的判分吞吐与外层重试查看。未实测高并发下的持续限流。历史依赖和可复用证据见 [Task-7 结项报告](../abra-tasks/task-7-kimi-k31-pro/report.md)。

## 核心模式：双轴开关与工具裁剪

通用模式由两项相互正交的开关（**执行环境** × **收尾产物**）加上**精确工具集**控制，按题面附带的 `task_spec.json` 生效。

| 维度 | 配置字段 | 可选值与含义 |
|---|---|---|
| 执行环境 | `execution_env` | `local`：直接在外层 `AbraNext` 单容器（UID 1001）运行，不创建云沙盒，免传 FC Key，默认限时 `10,800s`。<br>`fc`：由根会话按 `template_id` 创建阿里云上海 FC 禁网内层沙盒，所有工具绑定内层目录且绝不回退外层，共享限时 `3,000s`（到期冻结导出并回收沙盒）。 |
| 收尾产物 | `artifact_mode` | `final_message`：由平台按 `last-message` 直接收取模型最终文本回复，不要求目录为 Git 仓库。<br>`git_patch`：先校验合法 Git `HEAD`，收尾时用独立临时索引导出无侵入补丁 `/workspace/work/outputs/model.patch`（上限 `32 MiB`，自动排除未跟踪 `.venv*`、`__pycache__` 及新增未跟踪编译二进制）。 |
| 工具集合 | `tools` | 可选 7 项工具的任意无重复子集：`read`、`bash`、`edit`、`write`、`ls`、`find`、`grep`。省略时默认前 4 项（`read`/`bash`/`edit`/`write`）；显式传 `[]` 表示纯闭卷无工具。 |
| 子代理 | `enable_subagent` | 布尔值，默认 `false`。设为 `true` 时额外挂载 `subagent`、`subagent_wait`、`subagent_get`，子代理共享父会话执行环境与剩余预算，退出时不触发补丁导出或沙盒销毁。 |

### 系统提示词规则

- **纯闭卷形态**（`tools: []` 且 `enable_subagent: false`）：外发模型请求完全省略 `tools` 字段，并通过 `forceSystemPrompt=""` 跳过 Pi 默认编码助手系统提示词，使模型仅接收纯 `user` 题面消息，与上游 `MathArena`、OpenAI `simple-evals` 等裸模型闭卷协议对齐。
- **带工具形态**（启用任一工具或 `enable_subagent: true`）：保留 Pi 原生默认 System Prompt，并按顺序自动加载工作目录首个 `AGENTS.override.md`、`AGENTS.md` 或 `CLAUDE.md`。

### 常见场景组合速查

| 评测场景 | `mode` | `execution_env` | `artifact_mode` | `cwd` | `tools` | 是否需要 FC Key |
|---|---|---|---|---|---|---|
| 纯闭卷数学 / 知识问答 | `solve` | `local` | `final_message` | `/workspace/work` | `[]` | 否 |
| 轻量本地带工具验算 | `solve` | `local` | `final_message` 或 `git_patch` | `/workspace/work` | 按需子集 | 否 |
| 双容器隔离软件工程评测 | `solve` | `fc` | `git_patch` | `/app` 或 `/testbed` | `["read","bash","edit","write"]` | 是 |
| 双容器 FC 匿名连通探针 | `connectivity_probe` | `fc` | `final_message` | `/app` 或 `/testbed` | `[]` | 否（断言 `HTTP 401`） |

## 随题输入契约

每个样本在提交时需挂载两份输入文件到 `/workspace/inputs/`，并在 `cases[].query` 中使用固定中性占位符（如 `"Use the attached instruction.md."`）。根会话启动时会自动用校验通过的 `instruction.md` 原文替换 `query`，避免平台自动追加尾缀。

- **`instruction.md`**：UTF-8 非空题面原文，其 SHA-256 必须与 `task_spec.json` 中的 `prompt_sha256` 严格一致。
- **`task_spec.json`**：JSON 配置文件，首次调用模型前执行前置硬校验；任一字段不合法立即报错退出（模型调用数为 0、沙盒创建数为 0）。

### 字段约束明细

| 字段 | 必填 | 约束说明 |
|---|---|---|
| `mode` | 是 | `"solve"` 或 `"connectivity_probe"`。设为 `"connectivity_probe"` 时必须同时满足 `execution_env="fc"`、`artifact_mode="final_message"`、`tools=[]`、`enable_subagent=false` 且不传 `template_id`。 |
| `execution_env` | 是 | `"local"` 或 `"fc"`。 |
| `artifact_mode` | 是 | `"final_message"` 或 `"git_patch"`。设为 `"git_patch"` 时不允许 `tools: []`。 |
| `instance_id` | 是 | 匹配 `^[\w.-]+$`，用于回执与结果关联。 |
| `prompt_sha256` | 是 | 64 位小写十六进制 SHA-256，与 `instruction.md` 字节内容一致。 |
| `cwd` | 是 | `local` 必须为 `"/workspace/work"`；`fc` 必须为 `"/app"` 或 `"/testbed"`。 |
| `template_id` | 条件必填 | `fc` + `solve` 时必填，20 位小写字母数字（`^[a-z0-9]{20}$`）；`local` 或 `connectivity_probe` 时不得提供。 |
| `tools` | 否 | 字符串数组，元素无重复且属于允许的 7 个工具名；省略默认前 4 项，传 `[]` 为纯闭卷。 |
| `enable_subagent` | 否 | 布尔值，默认 `false`。 |

### 实测配置示例

**1. 纯闭卷问答（`local + final_message + tools=[]`）**

```json
{
  "mode": "solve",
  "execution_env": "local",
  "artifact_mode": "final_message",
  "instance_id": "aime_2026-001",
  "prompt_sha256": "<64-char-sha256-of-instruction.md>",
  "cwd": "/workspace/work",
  "tools": [],
  "enable_subagent": false
}
```

**2. 双容器隔离代码评测（`fc + git_patch`）**

```json
{
  "mode": "solve",
  "execution_env": "fc",
  "artifact_mode": "git_patch",
  "instance_id": "instance_nodebb__nodebb-...",
  "prompt_sha256": "<64-char-sha256-of-instruction.md>",
  "template_id": "<20-char-fc-template-id>",
  "cwd": "/app",
  "tools": ["read", "bash", "edit", "write"],
  "enable_subagent": false
}
```

## `eval-pre` 提交规范与环境净化

向 `eval-pre` 提交 `general` 模式 rollout 时（推荐使用 `abra submit <uuid> <payload>` 固定 UUID 幂等提交），需满足以下要求：

1. **锁定源码仓库和提交。** 在请求顶层显式写入 `repo` 和对应仓库验证过的 40 位小写 `commit`。本页 AbraNext 基线使用 `abranext`，Lite 使用 `abralite`。原生 CLI 与固定 UUID 提交格式见 [CLI Guide](cli-guide.md)。
2. **开启通用模式。** 设置 `env.ABRA_HARNESS_MODE="general"`。AbraNext 另传 `buildFlags={"disable-dag-filter": true}`，Lite 省略该构建开关。
3. **清空默认模板环境变量。** 从 `abra profile --json` 读取当前 `agentConfig.env` 和 `agentConfig.secretEnv` 的键，在提交体的 `config.agentConfig` 中逐键设为 `null`。若使用原生 `cases[].env`，还需核对单题覆盖，避免恢复已清除的变量。单题覆盖不会出现在 `abra profile --run` 的共享模板中。
4. **注入模型配置（`ABRA_MODELS_JSON`）**：
   - 模型服务端点与密钥按服务文件维护在 `.private/llm/<service>.env`（权限 `0600`，最小包含 `url` 与 `token`），加载后在内存合成单 provider 单 model 的 `ABRA_MODELS_JSON`，通过 `/dev/shm` 匿名文件描述符交给 `abra submit`，不落盘明文密钥。
   - `general-rollout` 和 DeepSeek 示例启动器支持按服务选填 `sandbox_url`。沙盒作答优先使用该 HTTPS 地址，未配置时使用 `url`。开发机分类、裁判和本地探测继续使用 `url`。两条路径共用 `token`，请求失败时不自动切换。只为已核实的服务填写覆盖地址。
   - `general-rollout` 在首次作答提交前冻结该批地址摘要，按 Run 回执核对平台实际地址。切换地址时另开新批。历史冻结快照沿用各自的加载逻辑。
   - `ds41_metagross_tmp_router` 在 `eval-pre` 沙盒使用乌兰察布 EAS 私网地址，开发机使用公网地址。历史设计容量为 670 并发，曾完成 128 并发闭卷批次。新批按实测余量放量。
5. **FC 凭据最小化注入**：
   - `local` 模式严禁传入 `E2B_SANDBOX_API_KEY`；
   - `fc` 模式仅传入评测专用隔离 Team Key（`.private/direct-e2b.key`），扩展启动后会立即将其移入进程私有槽位并从 `process.env` 删除；整轮任务结项后在云端轮换密钥并验证旧值 `HTTP 401` / 新值 `HTTP 200`（详见 [阿里云上海 FC/E2B 云沙盒手册](aliyun-fc-e2b-sandbox.md)）。
6. **核对资源和输入边界。** 原生 CLI 通过 [`config.resources`](resources-config.md) 调整外层规格，框架配置见[沙箱资源与提交参数](../general-rollout/README.md#沙箱资源与提交参数)。DinD 内层容器另设限额。使用附件或只读挂载时，仅暴露相应题目协议允许的输入，保持参考答案和独立验证材料隔离。

## 输出产物与验收核对

每个样本运行结束后，会在外层 `/workspace/work/outputs/` 原子写出产物（分析机上对应授权 Space 的 `sessions/<session_id>/work/outputs/`，查看方法见 [回答与轨迹查看手册](view-rollout-trajectory.md)）：

- **`sandbox_receipt.json`（所有模式必出）**：记录运行身份与终态，关键字段包括 `execution_env`、`artifact_mode`、`instance_id`、`prompt_sha256`、`active_tools`、`session_id`、`uid`（应为 `1001`）、`status`（正常完成为 `"finished"`）、`stop_reason`、`budget_exhausted`、`export_ok`；`fc` 模式额外记录 `template_id`、`sandbox_id`、`base_sha`、`kill_ok`；`git_patch` 模式额外记录 `patch_sha256`、`patch_bytes`。
- **`model.patch`（仅 `git_patch` 模式）**：模型生成的代码补丁；空改动时为 0 字节文件。

### 自动化验收核对清单

归档与评分阶段建议逐题校验以下不变量（可参考 [archive_run.py](../abra-experiments/task-4-general-eval/archive_run.py)）：

1. **镜像与配置一致**：运行镜像 OCI `revision` 等于锁定 SHA、`linux/amd64`、53 项默认模板环境变量已清空、实际模型与推理档位匹配。
2. **题面与输出一致**：`sandbox_receipt.json` 的 `prompt_sha256`、Pi 轨迹首条用户消息哈希与冻结输入一致；无 `final-answer-forks`。
3. **闭卷零工具不变量**：当 `tools: []` 时，`active_tools` 为空、Pi/Puck 与平台 `stats.tools.calls` 均为 `0`，且未生成 `sandbox_id`。
4. **计分与重跑边界**：答错、拒答、提取失败、长度截断（`stopReason == "length"` / `max_tokens`）或空补丁/补丁应用失败均保留首次有效记录计 `0` 分，不重采；仅经核实属平台/网关/判分环境故障的样本允许受控重试。

## 已知边界与注意事项

- **单容器隔离边界**：`local` 模式与外层 Runner 共享 UID 1001，结构化文件工具会拦截 `/workspace/work` 越界访问且 `bash` 会剥离敏感环境变量，但不承诺对任意 shell 命令的强隔离。涉及代码执行、防泄漏或禁网要求的任务必须使用 `fc` 双容器模式。
- **启动前报错排障**：在 `eval-pre` 上，若 `ABRA_HARNESS_MODE` 非法等错误发生在容器启动/预热阶段，平台仅返回 `sandbox/start_failed` 且不会在 AgenticFS 留下会话日志（普通 rollout 账号无法直接拉取平台侧 `supervisor`/`agentd` 日志）。遇到此类问题应先在本地 UID 1001 环境复现并跑通单测，再提交线上。
- **受限题库防泄漏**：对于防训练抓取题库（如 GPQA Diamond），随题挂载的 `instruction.md` 与归档的原始模型回答必须全程存放在受限目录 `.private/`（目录 `0700`、文件 `0600`），公开实验目录仅保留脱敏回执、哈希与评分结果。
