# Abra 通用评测模式重构与四项基准全量重跑实施计划

按[任务 brief](brief.md) 将外层 `AbraNext` 的 `coding` 模式重构为统一的通用评测模式（`ABRA_HARNESS_MODE=general`），正式废弃并硬性拒单旧别名 `coding`，未开启通用模式时 100% 保持默认生物/科学 rollout 零回归。通用评测模式在去生物化的干净基线上由两项正交开关驱动——**执行环境**（单容器外层本地 `local` / 双容器阿里云上海 FC `fc`）与**收尾产物**（直接收取最终回复 `final_message` / 无侵入导出代码补丁 `git_patch`），并支持按配置精确裁剪工具集与子代理开关（含纯闭卷 `tools=[]`、`enable_subagent=false`）。实验侧同步将模型凭据改造为按服务解耦维护的 `.private/llm/<service>.env` 可扩展机制（支持多网关切换及后续接入 Kimi 等其他模型），优先选用大容量专享 `deepseek-v4.1-flash-1017` 服务提高批跑并发，在 `eval-pre` 完成现有 4 项基准共 **312 题**（`samples=1`）全量重跑：**AIME 2026（30 题）、HMMT Feb 2026（33 题）、GPQA Diamond（198 题）** 走纯闭卷无工具单容器加直接收回复；**SWE-bench Pro V2 HARD-51（51 题）** 走双容器逐题专属镜像加补丁导出，直接复用上海 ACR 已按原题名 `<instance_id>` 保留的 51 张原版镜像并在收尾按“先保后清”核销。本轮不额外构建共享基础 Python FC 模板。[数学与知识基线报告](../task-2-math-knowledge/report.md) · [编码评测基线报告](../task-3-coding/report.md) · [上海云沙盒手册](../../docs/aliyun-fc-e2b-sandbox.md)

## 锁定版本、源码基线与候选模型服务

| 类别 | 固定标识 / 路径 | 已核实状态与本轮边界 |
|---|---|---|
| 外层 Harness 仓库与分支 | `/SPXvePFS/users/wndai/AbraNext`<br>分支 `wndai/general-eval-mode` | 由 Task-3 已交付分支 `wndai/general-agent-sandbox` 的冻结提交 `d13ba80a2e2a413796f485efb563efb633b74e23` 独立派生新分支（保留原分支指针不动，上游公共祖先为 `origin/feat/rollout-light-harness` 基线 `4e183c5cc5bae33559d452db7af6c596007ab0c6`），在其上完成 `general` 重构；保持 `Dockerfile` Agent image contract v1、前置重型编译层缓存与 ACP v2（`UID 1001`，`cwd="/workspace/work"`）。冻结提交 `c5d487e09b55a568a82e8203ba45fe0554d763a4` 已推送并回读，经云效 448 成品与正式 Run 核验 |
| 评测模型参数与可扩展服务目录 | 模型：`deepseek-v4.1-flash-1017`<br>凭据目录：`.private/llm/*.env`（`0700`/`0600`）<br>参数基线：[examples/deepseek/models.json](../../examples/deepseek/models.json) | 统一启用 `reasoning=true`、`thinkingLevelMap={"max": "max"}`、`compat.requiresReasoningContentOnAssistantMessages=true`、`maxTokens=65536`、`contextWindow=262144`、`samplesPerCase=1`；工具模式单次 `bash` 缺省超时为 `300s`。已彻底清理旧单例 `.private/suwen.key`，改为按服务文件维护 `url`（统一规范至 `/v1` 根路径，只读 `/v1/models` 探针均已实测返回 `HTTP 200` 且包含 `deepseek-v4.1-flash-1017`）与 `token`（实施阶段同步将公共样例 `examples/deepseek/run.py` 与操作手册迁至 `.private/llm/`，保留 `task-1～3` 已冻结校验和的历史脚本不改动），优先选用高容量专享服务提速批跑（见下表） |
| 闭卷数学与科学知识集（261 题） | AIME 2026（30 题，`d61f486805306e6e6b5913504c07763a99e1b112`）<br>HMMT Feb 2026（33 题，`589a53fe152febc0f4f99f3e561007bf8da8e664`）<br>GPQA Diamond（198 题，`56686c06f5e19865c153de0fdb11be3890014df7`） | 直接校验复用 [Task-2 冻结清单](../../abra-experiments/task-2-math-knowledge/manifest.json)与缓存虚拟环境 `${XDG_CACHE_HOME:-$HOME/.cache}/abra-leaderboard-official/venv`：数学两列锁定 MathArena `d98156fa67822629b7554faabeeea5682f4ad0ca`（`.format(problem=...)` 转义 `\boxed{}`，`extract_and_grade` 保持 `strict_parsing: false`）；GPQA 锁定原 CSV 哈希 `41d1213cd7a4998605a26c2798500652572007161b3a92817ba46b35befcd305` 与 OpenAI `simple-evals` `652c89d0ca9df547706735883097e9537d40dc47`（`random.Random(0)` 固定选项排列与 `ANSWER_PATTERN_MULTICHOICE`）。GPQA 明文题面、选项映射与原始回答严格隔离于 `.private/`（`0700`/`0600`） |
| 双容器软件工程集（51 题） | SWE-bench Pro V2 `v2.0.0`（`66f92766bba642462d4bbe5479e83f91f9211862`）<br>`HARD-51`（`/root/.cache/abra-coding-eval/swe-bench-pro-v2`） | 51 题共 510 个本地任务文件经发布方 `v2/SHA256SUMS` 校验；逐题 `linux/amd64` 原版镜像摘要以 Task-3 锁定回执 [acr-image-retention.json](../../abra-experiments/task-3-coding/batches/acr-image-retention.json) 中的 `instance_id -> source_digest` 映射为准，直接复用上海企业版私有不可变仓 `spx-sandbox/swe-bench-pro-v2` 已按 `<instance_id>` 保留的 51 张原版镜像。判分侧沿用 `/root/.cache/abra-coding-eval/venv` 锁定的 `harbor==0.27.0` 与 `e2b==2.31.0`、[fc_environment.py](../../abra-experiments/task-3-coding/fc_environment.py) 兼容后端及 [Task-3 定标证据](../../abra-experiments/task-3-coding/controls/calibration.json) |
| 平台环境、云凭据与资源白名单 | `eval-pre`（`rollout-01@pre.internal.simplex.co`）<br>私密目录 `.private/` | 登录与轨迹定位遵循[登录说明](../../docs/abra-login.md)和[轨迹查看手册](../../docs/view-rollout-trajectory.md)；上海 FC 公共内置模板 `code-interpreter-v1`（`o38uplumsgfnfxn7i33g`）与 `base`（`tl5tej2fd6hhdz0xiwsb`）固定列入保护白名单。261 题单容器批次完全不注入 `E2B_SANDBOX_API_KEY`；51 题双容器批次使用评测专用隔离 Team Key 并在整轮结项后再次轮换核验 |

### 已整理的 `deepseek-v4.1-flash-1017` 可选服务端点与调度优先级

四份服务配置已脱敏核验并标准化归档至 `.private/llm/<service>.env`（均已验证 `/v1/models` 可达且提供 `deepseek-v4.1-flash-1017`）：

| 服务标识（`.private/llm/` 文件名） | 承载平台与 OpenAI `baseUrl` | 设计容量与特性 | 本轮推荐优先级 |
|---|---|---|---|
| `ds41_metagross_tmp_router` | 阿里云乌兰察布 PAI-EAS<br>`https://gw-tdtf2fvl21mou2on03.cn-wulanchabu.pai-eas.aliyuncs.com/api/predict/ds41_metagross_tmp.ds41_metagross_tmp_router/v1` | **670 并发任务**（按平均 200k/任务计），默认最大思考强度 `max` | **首选主力（P1）**：容量最大，适合高并发全量批跑 |
| `deepseek-v41-flash-v6-four` | 腾讯云北京 TI-ONE<br>`https://ms-tvxxmh2t-100050809724-sw.gw.ap-beijing.ti.tencentcs.com/ms-tvxxmh2t/v1` | **480 并发任务**（按平均 200k/任务计） | **高容量备选（P2）**：仅当首选服务在 `eval-pre` 出口不通或故障时，通过 `--service` 显式切换 |
| `deepseek-v41-flash-v6-six` | 火山引擎北京 API Gateway<br>`https://s0081jt25l635450p8b5e.apigateway-cn-beijing.volceapi.com/v1` | **360 并发任务**（按平均 200k/任务计） | **高容量备选（P3）**：第二专享备选服务，按需显式指定 |
| `deepseek-v41-flash-1017-public` | Suwen 公用网关（合并原 `suwen.key`）<br>`https://suwen.chatfold.pro/suwen/v1` | 总容量 120 并发，个人建议 `<= 20`（同时暴露 `kimi-k3`） | **不推荐主力批跑（仅兜底）**：公用池容量较小，不再作为批量重跑默认入口 |

## 架构选择与跨模块契约

### 1. 模式入口重构、旧别名硬拒单与默认主线零回归

- **默认模式零回归与模块重命名**：`ABRA_HARNESS_MODE` 未设置或为空时，`setup.sh`、`acp/main.ts`、`run.ts` 与 `subagent` 100% 保持 `feat/rollout-light-harness` 原有生物/科学 rollout 行为、扩展包（`abra-core` 生物工具与技能、`agentic-bind`、`pi-final-answer`）、提示词及全部单测。通用模式源码统一收敛至 `packages/pi/abra-core/general/`（移除 `coding/` 目录及旧命名导出），启用 `ABRA_HARNESS_MODE=general` 时跳过挂载全部生物包、生物提示词、`pi-final-answer` 分叉与 `lanturn-proxy`。
- **废弃 `coding` 与未知模式前置硬拒单**：新提交不保留 `coding` 兼容别名（Task-3 历史结果由冻结提交 `d13ba80a2e2a413796f485efb563efb633b74e23` 独立锁定）。凡 `ABRA_HARNESS_MODE` 非空且不等于 `general`（含 `coding` 或拼写错误），`setup.sh`、`acp/main.ts` 与 `run.ts` 在会话创建前直接报错退出，杜绝因名称失效而静默回退至默认生物沙盒。

### 2. 正交双轴控制、精确工具集与原生提示词对齐

通用模式以随题挂载的 `task_spec.json` 与 `instruction.md` 作为统一输入契约，通过两项正交配置与工具列表覆盖全部评测形态：
- **轴一：执行环境（`local` 单容器本地 / `fc` 双容器上海 FC）**：
  - `local` 模式直接使用外层 `AbraNext` 容器（`UID 1001`，默认工作目录为样本隔离目录 `/workspace/work`），免传 `E2B_SANDBOX_API_KEY`，云端沙盒创建数为 `0`；启用本地工具时（适用于无需跨容器强隔离的轻量本地验算），结构化文件类工具对 `/workspace/work` 执行路径边界拦截，`bash` 固定工作目录、剥离敏感环境变量并注入样本进程标记，收尾先强杀标记子进程再原子覆写最终回执（单容器同 `UID 1001` 不承诺对任意 shell 命令的跨进程文件系统强隔离；防泄漏或禁网任务统一走 `fc` 双容器），全程受样本作答限时约束。
  - `fc` 模式在扩展启动时将 `E2B_SANDBOX_API_KEY` 转入进程级非可枚举私有注册表并立即从 `process.env` 删除；仅根会话按 `template_id` 创建禁网上海 FC 实例（支持多题共享基础模板或逐题专属模板，另保留免密钥 `connectivity_probe` 搭配 `final_message` 与 `tools=[]` 探测 `GET /templates` 返回 `HTTP 401`），恢复 `/var/lib/harbor/image-{env,user,workdir}` 与登录态 `PATH`，记录内核 `vm.overcommit_memory`，以 `3000s` 共享预算定时续期并在到期时中止主子代理、阻断后续写入；所有工具强制绑定内层目录，异常直接返回工具错误，绝不回退读写外层容器。
- **轴二：收尾产物（`final_message` 直接收回复 / `git_patch` 无侵入导出补丁）**：
  - `final_message` 模式由平台按 `acp/harness.json` 的 `"answer": "last-message"` 直接收取模型最终回复，不要求目标目录存在 Git 仓库，收尾仅回收样本标记进程（`fc` 模式下销毁沙盒）并落盘样本回执。
  - `git_patch` 模式在首次模型调用前强制校验目标工作目录存在合法 Git `HEAD`（记录 `base_sha`）；在 `agent_settled`、预算到期冻结或会话关闭时先清理样本标记进程，再通过独立临时 Git 索引生成 `model.patch`（不触碰原仓库 `.git/index`，排除未跟踪 `.venv*`/`__pycache__` 与新增未跟踪 ELF/Mach-O 编译二进制，保留已跟踪改动与合法大体积测试 fixture），校验字节上限（`<= 32 MiB`）与跨边界 SHA-256 一致后原子写入外层 `/workspace/work/outputs/model.patch`。两类产物模式均统一在 `/workspace/work/outputs/sandbox_receipt.json` 原子写出运行回执（含执行环境、产物模式、`prompt_sha256`、`active_tools`、`stop_reason`、超时冻结标记，以及按需记录的 `sandbox_id`、`base_sha`、`export_ok`、`patch_sha256`、`kill_ok`）。
- **精确工具集、子代理与零自编提示词契约**：
  - `tools` 支持 `read`、`bash`、`edit`、`write`、`ls`、`find`、`grep` 的任意无重复子集（**显式支持空数组 `[]`**），`enable_subagent` 显式控制是否挂载 `subagent` 三件套（默认 `false`）。
  - **纯闭卷无工具形态**（`tools=[]` 且 `enable_subagent=false`）：激活工具集严格为空，外发请求完全省略 `tools` 字段，并通过 `forceSystemPrompt=""` 省略 Pi 编码助手默认系统提示词与文档段落，使模型仅接收纯 `user` 题面消息，与上游 `MathArena`（`PureModelSolver`）和 OpenAI `simple-evals`（`GPQAEval`）裸模型闭卷协议一致。
  - **带工具代理形态**（任一工具启用或 `enable_subagent=true`）：零自编提示词，保留 `@earendil-works/pi-coding-agent@1.0.0` 原生默认 System Prompt（对齐 `harbor==0.27.0` 内置 `pi` 适配器），按 Pi 候选顺序加载目标目录首个 `AGENTS.override.md` / `AGENTS.md` / `CLAUDE.md` 并映射 `<cwd>`。
- **前置硬门禁、根/子会话输入分流与中断防串味**：
  - 在 `acp/main.ts`、`run.ts` 与子代理首次调用 `prompt()` 前执行统一硬门禁：校验扩展零错误/零警告/零诊断、`task_spec.json` 正交组合合法（拦截 `tools=[]` 配 `git_patch`、`fc` 作答缺 `template_id` 或凭据、路径非法等配置错误）、实际激活工具集与配置逐项一致、`instruction.md` 非空且匹配 `prompt_sha256`——任一不满足立即抛错退出，确保异常样本模型调用数为 `0`、沙盒创建数为 `0`、工具执行数为 `0`。
  - 根会话用校验通过的 `instruction.md` 替换平台 `query` 占位符（绕开平台追加尾缀）；子代理原样接收父会话委派的非空 `task` 文本，共享父会话执行环境与剩余时间预算，退出时不触发产物导出或沙盒销毁。运行中途若外层 Runner 异常重启，未收尾样本直接判为错误交归档对账，禁止自动注入重启提示续跑。

### 3. 可扩展多服务/多模型编排、提交净化与先保后清云资源契约

首次执行时创建 `abra-experiments/task-4-general-eval/`，按轨道参数化复用统一提交、归档与判分脚本，全程共用实验级文件锁：
- **模型规格与服务凭据解耦（按 `--service` / `--model` 显式直连，不建多服务路由层）**：将公开的**模型能力配置**（按模型声明 `id`、`reasoning`、`thinkingLevelMap`、`compat`、`maxTokens`、`contextWindow` 及可选 `samplingParams`，后续新增 `kimi-k3` 等模型仅需追加一条公开规格）与私密的**服务端点凭据**（`.private/llm/<service>.env`，最小仅需 `url` 与 `token` 两行，可选附带 `models` 与 `capacity_concurrency`）解耦。提交脚本通过 `--service`（默认 `ds41_metagross_tmp_router`）与 `--model`（默认 `deepseek-v4.1-flash-1017`）显式指定本次 Run 直连的单一服务与模型，不引入中间转发代理或自动切流逻辑；加载器自动校验权限、规范 `/v1` 路径并在内存合成单 provider 单 model 的 `ABRA_MODELS_JSON`，脱敏落盘器自动遍历 `.private/` 与 `.private/llm/*.env` 全量密钥阻断泄漏，公开 `receipt.json` 记录非敏感 `service_id`、`base_url`、`model_id` 与配置哈希。
- **默认环境净化、私密题面隔离与幂等提交**：提交前核对 `eval-pre` 登录身份、当前在途 Run 与所选服务端点的并发预算，读取 `abra profile --json` 生成 Merge Patch 将默认模板预置的 29 项 `agentConfig.env` 与 24 项 `agentConfig.secretEnv` 全部置 `null`；顶层锁定 40 位小写 `commit` SHA。所有用例统一以中性占位符作为 `cases[].query`，通过绝对路径挂载 `task_spec.json` 与 `instruction.md`（GPQA 的明文 `instruction.md` 与原始回答仅存放在 `.private/task-4-general-eval/`），提交前落盘脱敏 `receipt.json` 后经 `/dev/shm` 匿名描述符配合固定 UUID 幂等提交。
- **上海 ACR 存量原版镜像直连派生与先保后清**：`HARD-51` 执行前先按发布方 `v2/SHA256SUMS` 校验 510 个本地任务文件，再对照 Task-3 [镜像保留回执](../../abra-experiments/task-3-coding/batches/acr-image-retention.json)逐题调用 `cr:GetRepoTag` 校验 `spx-sandbox/swe-bench-pro-v2:<instance_id>` 全部 51 张原版镜像存在且摘要等于已锁定的 `source_digest`（一致则零公网拉取，直接跳过 GHCR 传输）；评测期经上海分析机在内网从 `<acr_repo>@<source_digest>` 流式追加 `10 KiB` Harbor 环境捕获层生成批次临时派生标签，构建零 `steps` FC 模板后立即将可见性 `PATCH` 为 `public=False` 并同时回读列表与详情接口确认私有，完整记录 `batch_id`、`pre_existing_tids`、`template_id`、`build_id`、临时派生摘要，以及 FC 自动回写的 `latest-fce2b-<build_id[:8]>-<build_id[9:12]>` 标签及其就绪时 `GetRepoTag` 摘要。整批判分完结后按 [上海云沙盒手册第 3.4 节](../../docs/aliyun-fc-e2b-sandbox.md#34-先保后清收尾验收)执行**先保后清**：发出任何删除请求前先完成整批先验核验——确认 `eval-pre` 零在途 Run、FC 零在途沙盒、全部 `<instance_id>` 原版标签 `GetRepoTag` 完好未变，且本批全部候选模板、临时派生标签与 `latest-fce2b-*` 回写标签的归属及当前摘要均与账本一致（任一候选哪怕末尾项不满足，整批模板 `DELETE` 与标签 `DeleteRepoTag` 调用次数同时严格为 `0`），再核销本批临时 FC 模板、临时派生标签与 `latest-fce2b-*` 回写标签，回读确认临时标签全部返回 `IMAGE_NOT_EXIST` 且存量白名单模板与原版镜像完好。

## 与既有基线及公开标准的对齐与差异

- **闭卷三列（AIME 2026 / HMMT Feb 2026 / GPQA Diamond）相对 Task-2 与公开榜**：题集快照、选项排列（`seed=0`）、提示词模板、评分器版本、模型标识 `deepseek-v4.1-flash-1017`、`maxTokens=65536` 与 `samples=1` 均与 [Task-2 实施计划](../task-2-math-knowledge/plan.md)完全一致；正式批跑优先固定在门禁 2 验证通过的单一高容量专享服务（仅在 `eval-pre` 出口不通或批次级网关故障补跑时按 P1→P3 显式切换，并在回执与报告逐批记录实际承载 `service_id`）。核心评测协议变动在于运行环境由 Task-2 的 `eval-pre` 默认生物沙盒（注入约 6k token 生物/Pi 系统提示词并暴露本地 `bash` 与 `subagent`，致 59 题调用本地工具、8 题误触 `subagent` 或 `pip install` 扣分）切换为 `general` 纯闭卷无工具单容器（无系统提示词、无工具声明）。新配置直接对齐 `MathArena`（`PureModelSolver`）与 OpenAI `simple-evals`（`GPQAEval`）裸模型闭卷标准；相对外部公开榜（如 DeepInfer 参考评测对 AIME 采 32 次、GPQA 采 8 次均值，且采用自有题面选项排版与默认 LLM judge 判分），本轮保持单次采样（`samples=1`）并固定采用确定性规则判分（MathArena 符号判等与 `simple-evals` 正则提取），报告中显式说明采样次数、提示格式与判分器三项差异，并与 Task-2 的闭卷防污染分（30/30、32/33、175/198）及沙盒原分（30/30、33/33、181/198）并列对照。
- **编码列（SWE-bench Pro V2 `HARD-51`）相对 Task-3 与官方基线**：数据集版本、Pi `@1.0.0` 原生提示词、默认 4 工具（`read`、`bash`、`edit`、`write`）、关闭子代理、内层禁网 `3000s` 作答限时及 Harbor 干净实例回放协议均与 [Task-3 实施计划](../task-3-coding/plan.md)完全一致，直接复用 Task-3 已验证的 FC 禁网/零泄漏探针、`oracle=1` / `nop=0` 定标基线与 `fc_environment.py` 删沙盒 `503` 退避重试及长测试超时透传修复。核心变动为外层切入 `ABRA_HARNESS_MODE=general`（`fc` + `git_patch`）、切换高容量专享 `deepseek-v4.1-flash-1017` 服务放大外层作答并发，且省去跨洋冷同步直接由上海 ACR 存量 `<instance_id>` 原版镜像内网建模板；相对发布方 Scale AI 基线（Modal + Harbor 0.22）的环境差异保持不变（上海 FC + Harbor `0.27.0`、实配磁盘 15 GiB 高于声明的 10 GiB、内核只读 `vm.overcommit_memory=0`，以及对 `proxy.golang.org` 连接超时的 Go 题目仅在干净判分实例预置经官方校验和核验的模块缓存后重放原补丁）。`report.md` 将对照 Task-3 基线（45/51 通过、整场 8 小时 23 分 52 秒）汇报成绩一致性与热镜像 + 高并发耗时降幅。

## 计分口径与异常分流规范

四列固定参评总题数分母分别为：AIME 2026 **30**、HMMT Feb 2026 **33**、GPQA Diamond **198**、SWE-bench Pro V2 `HARD-51` **51**。

1. **闭卷数学与科学知识（261 题）**：
   - **轨迹零工具不变量核验**：对全部 261 个归档样本核对 `sandbox_receipt.json`、Puck 事件与 Pi `state/*.jsonl`，强制断言 `active_tools == []`、模型与平台工具调用次数均为 `0`、题面匹配 `prompt_sha256`、实际模型为 `deepseek-v4.1-flash-1017` 且思考档位为 `max`（若出现任何工具调用视为底座缺陷阻断排查）。
   - **模型计分与失分保留**：主会话非长度截断结束且产出非空 `ready` 回答时，送入锁定版 MathArena 或 `simple-evals` 评分器计 `1` 或 `0` 分；答错、拒答、提取失败（`no_extraction`）以及触发模型长度截断（Pi `stopReason == "length"` / ACP `max_tokens`）的样本，一律保留首次有效记录计 `0` 分，严禁重采。
   - **基础设施异常**：仅当核实属平台或网关故障导致无有效归档回答时，在核对原 UUID 终态后允许最多 `2` 次受控补跑（必要时按优先级切至同模型备选专享服务）；补跑后仍异常的样本单列汇报，不混作模型 `0` 分。
2. **双容器软件工程（`HARD-51`，51 题）**：
   - 沿用 Task-3 三态分流口径（金标对照与各样本按 `<run_id>/<attempt>/sample_<s>/<instance_id>/` 严格分目录隔离回放）：① **有效回放判分（计 `1` 或 `0` 分，不重采）**：根会话非 `length` 截断结束（含 `3000s` 到期冻结的非空补丁），`apply_rc === 0`、Harbor `exception_info` 为空且 `verifier/output.json` 含非空测试记录产出明确 `reward.txt`；② **模型失分（计 `0` 分，保留首次记录不重采）**：根会话 `length` / `max_tokens` 长度截断、校验通过的零字节空补丁（`patch: null` 且 `patch_bytes == 0`）、非零整数 `apply_rc` 补丁应用失败，或经 verifier 日志核实由模型补丁导致语法/导入/编译错误引起的测试收集为空；③ **基础设施 / 传输 / 判分环境异常（最多 `2` 次受控重试，仍失败单列）**：外层无有效归档补丁、`export_ok != true` 或哈希不符、超 `32 MiB` 上限、Harbor 异常或判分环境网络/执行器故障——**凡外层补丁已完整归档且哈希核验无误、仅判分阶段遇环境故障，直接重放同一份归档补丁，绝不重跑外层模型**。

## 分步验收门禁与全量执行顺序

五步离线 CI 与实验单测通过后，先推送候选提交并以门禁 2 的弃用模式负例触发门禁 1 成品镜像构建。该负例不传模型与 FC 密钥；UID 1001 自检、OCI 摘要和负例拒单核验通过后再进入门禁 2 的带模型探针。后续各批须逐道通过验收。

1. **门禁 1：`AbraNext` 通用模式 CI、多服务加载器与正交双轴单测及 `UID 1001` 容器验收**
   跑通 `.flow/scripts/check.sh` 全部五步检查、实验侧离线单测及成品镜像 `UID 1001` 构建期自检：
   - 默认模式原有全量生物单测、发布策略测试与交付测试 100% 零回归；
   - 模式入口负向单测：`ABRA_HARNESS_MODE=coding` 及其他未知非空值在 `setup.sh`、`acp/main.ts` 与 `run.ts` 均立即报错退出，模型请求数与工具执行数为 `0`；
   - `prompt()` 前置门禁负向单测（扩展加载报错、缺或非法 `task_spec.json`、`tools=[]` 搭配 `git_patch`、缺 `instruction.md` 或哈希不符、`fc` 作答缺 `template_id` 或凭据）均断言模型请求数、沙盒创建数与工具执行数为 `0`；
   - 正交 2×2 矩阵与工具/子代理单测全覆盖：① `local + final_message + tools=[] + enable_subagent=false`（核对外发请求既无 `system` 消息也无 `tools` 字段，云沙盒创建数为 `0`，回执完整）；② `local + git_patch + 本地工具`（验证文件类工具工作目录越界拦截、`bash` 子进程敏感环境变量剥离、在本地临时 Git 仓库修改后无侵入导出非空 `model.patch`，以及零修改时正常导出 `0` 字节空补丁）；③ `fc + final_message`（在无 `.git` 模拟内层沙盒正常执行内层工具、不跑 `git rev-parse`、收尾正常销毁沙盒）；④ `fc + git_patch` 默认 4 工具单代理与 7 工具 + `subagent` 双配置（核对原生提示词与仓库上下文加载、子代理接收委派 `task` 而非原题 `instruction.md`、共享内层沙盒与 `3000s` 到期冻结导出，以及 `budget_exhausted` 与 `length` 截断的判分区分）；
   - 多服务凭据加载与先保后清 `cleanup` 单测：验证 `.private/llm/*.env` 解析（含最小两行 `url`/`token` 新服务接入、异构模型规格合成、非 `0600` 权限拒单及全量动态密钥脱敏拦截），以及 `cleanup` 负向单测（缺或不匹配 `batch_id`、混入保护白名单/存量/`public=True` 模板、任一 `<instance_id>` 原版镜像缺失或摘要变化、末尾候选临时派生标签或 `latest-fce2b-*` 回写标签摘要不符、存在在途 Run 或待补跑引用）均断言整批模板 `DELETE` 与 ACR `DeleteRepoTag` 调用次数同时为 `0`。
2. **门禁 2：`eval-pre` 镜像溯源、专享模型路由连通与无密钥双路径探针**
   推送 `wndai/general-eval-mode` 提交并锁定 40 位小写 SHA，在 `eval-pre` 以 `concurrency=1, samples=1` 验证：① 提交 1 条 `ABRA_HARNESS_MODE=coding` 负例探针，确认会话前置拒单、模型调用数为 `0`；② 使用首选高容量服务 `ds41_metagross_tmp_router`（若 `eval-pre` 容器出口策略不通则按 P2/P3 切至 `deepseek-v41-flash-v6-four` 或 `v6-six`）免传 FC Key 提交 `ABRA_HARNESS_MODE=general` 无密钥探针（覆盖 `local + final_message + tools=[]` 与 `fc` `connectivity_probe`），核对运行镜像 OCI `revision` 等于 40 位提交 SHA、匹配 `linux/amd64` 镜像摘要、53 项默认模板环境变量已清空、专享服务端点在 `eval-pre` 容器内正常返回带思考块的回复、`fc` 探针请求上海 FC `GET /templates` 精确返回 `HTTP 401`，且 AgenticFS 轨迹与回执完整、无 `final-answer-forks`。
3. **门禁 3：四项基准并发 `1` 小批端到端贯通验收（共 4 题，计入正式分母）**
   - **3A 闭卷单容器首题贯通（3 题）**：在选定专享服务上取 `aime_2026-001`、`hmmt_feb_2026-001`、`gpqa_diamond-001`（`local + final_message`，`tools=[]`，`enable_subagent=false`，`concurrency=1`，不传 FC Key），核对 `maxTokens=65536` 生效、实际输入 token 已剔除约 6k 生物/Pi 系统提示词开销、含非空思考块、工具调用数为 `0`、三套评分器提取与判分正确，且 GPQA 明文仅存于 `.private/`。
   - **3B 双容器编码首题贯通与单题先保后清（1 题）**：先校验发布方 `v2/SHA256SUMS` 510 个本地任务文件，再对照 Task-3 镜像保留回执通过 `cr:GetRepoTag` 全量确认上海 ACR `spx-sandbox/swe-bench-pro-v2` 内 51 张 `HARD-51` 原版 `<instance_id>` 镜像均在且摘要等于锁定 `source_digest`；取 `HARD-51` 第 1 题以 `concurrency=1` 完成内网 `10 KiB` 捕获层派生、私有零 `steps` 模板构建（同步记录 `latest-fce2b-*` 回写标签摘要）、`general`（`fc + git_patch`，默认 4 工具）多轮工具思考历史回传与作答、补丁归档，核对外层 `/workspace/work` 除 `outputs/` 外零新增或修改文件、回执 `base_sha` 匹配内层仓库、FC 作答实例已结束，并在同一临时模板核销前经本轮判分入口完成该题归档补丁回放与隔离目录官方 `gold_patch.diff` 阳性对照回放（确认 `apply_rc == 0 && reward == 1`；负向空补丁计 `0` 由门禁 1 覆盖，平台禁网与 `oracle=1` / `nop=0` 复用 Task-3 定标证据），随后按批次号执行单题先保后清，回读确认临时模板与临时/`latest-fce2b-*` 标签清空、原版 `<instance_id>` 完好。
4. **门禁 4：高并发余量 308 题扩跑、全量核销与报告交付**
   摆脱旧公用网关 16～20 并发瓶颈，在门禁 2/3 验证通过的同一显式指定专享服务（默认全程固定 `ds41_metagross_tmp_router` 670 并发池）与上海 FC 300～500 实例池上放大批跑并发：
   - **闭卷余量高并发扩跑（余 258 题）**：61 道数学题（29 AIME + 32 HMMT）沿用已提交的并发 48；余下 197 道 GPQA 题中主批 196 题放入同一个 Run（外层配置并发 128），第 075 题以相同冻结提交与服务配置单独单题补跑，单题超时 `10,800s`；逐题核验零工具不变量、完成离线评分与 `checksums.sha256` 固化。
   - **编码余量高并发扩跑与结项收尾（余 50 题）**：将余下 50 道 `HARD-51` 合为一个批次与一个 Run。模板构建并发 `4～8`，外层配置并发 128；50 道题均可同时作答。Harbor 本地判分编排并发 25，单题外层超时 `4200s`。整批完成内网模板派生、作答归档、干净实例回放判分与按批先保后清（全程记录端到端准备与评测总耗时）；整轮收尾回读确认 `eval-pre` 零在途 Run、上海 FC 零在途沙盒、零残留临时模板与临时标签、52 张存量 `<instance_id>` 原版镜像与 2 个内置白名单模板完好，轮换 `.private/direct-e2b.key` 并核验旧值 `401` / 新值 `200`，最终交付 `report.md` 与交接状态更新。

## 执行记录

2026-12-02，启动前实查同一 owner 的 43 个 Run 全部终结、上海 FC 零在途沙盒且仅有两个白名单模板、上海 ACR 52 个原版标签全部匹配冻结摘要。五步 CI 通过 246 项 Harness、151 项发布策略与 54 项交付测试，独立 UID 1001 主机测试 17/17 通过，实验侧模型结束、凭据加载和整批核销负例均通过。候选 SHA 与旧分支基线均已在远端回读。[离线验收](../../abra-experiments/task-4-general-eval/gate-1.json)

**门禁 1 已通过。** 同一个无密钥负例在云效 445、446、447 的 `ci-check` 获取 yum 仓库元数据时达到 20 分钟限时。按用户追加授权，以同一提交、同一负载重试一次。云效 448 完成镜像构建；从上海 ACR 回读成品 `linux/amd64`、OCI revision 和镜像构建历史，确认冻结提交匹配，成品构建包含 UID 1001 执行 `tests/general.test.ts` 的自检步骤。镜像摘要为 `sha256:24a2127bff9624bf5c5757b4d8e6742b0b9daeeace03b73556ecfc2878125f1a`。[448 镜像](../../abra-experiments/task-4-general-eval/runs/gate-negative-ci-retry-3/image.json) · [UID 1001 自检](../../abra-experiments/task-4-general-eval/runs/gate-negative-ci-retry-3/uid-1001.json) · [追加重试回执](../../abra-experiments/task-4-general-eval/runs/gate-negative-ci-retry-3/receipt.json)

**门禁 2① 由用户放行。** 原无密钥负例 Run `9f96cc51-53d2-4e47-b3f3-afd72029b99c` 在启动阶段返回 `sandbox/start_failed`，平台清理完成。原会话未归档日志或调用计数，线上精确原因仍未核实。以该 Run 的模型标识与 harnessSettings、UID 1001 及本地计数端点重放同一预热进程的绑定：`coding` 返回 ACP `-32602`，零 Pi 会话、零模型请求；切回 `general` 成功绑定。用户明确要求复用冻结提交与 448 镜像进入门禁 2②。[线上终态](../../abra-experiments/task-4-general-eval/runs/gate-negative-ci-retry-3/platform.json) · [本地绑定对照](../../abra-experiments/task-4-general-eval/runs/gate-negative-ci-retry-3/local-bind-replay.json) · [放行记录](../../abra-experiments/task-4-general-eval/runs/gate-negative-ci-retry-3/gate-decision.json)

**门禁 2② 通过。** P1 专享服务 `ds41_metagross_tmp_router` 的双路径探针 Run `620ccd24-843e-4cc5-ad90-b39c4ccc0a31` 复用 448 镜像。local、fc 各产生 1 次模型调用、1 个非空思考块、0 次工具调用，回答均为 703。FC 匿名访问返回 401，两个样本均正常收尾，无答案分叉。[探针验收](../../abra-experiments/task-4-general-eval/runs/gate-dual-probe/verified.json)

**门禁 3A 通过。** Run `0c2a6149-9a1a-4ed3-ba1f-5e6a49c9a163` 的 AIME、HMMT、GPQA 首题均得 1 分，每题有非空思考块、零工具调用，输入分别为 199、101、165 tokens，均比 Task-2 同题减少 6,046 tokens。[逐题验收](../../abra-experiments/task-4-general-eval/runs/gate-3a/acceptance.json) · [判分与身份](../../abra-experiments/task-4-general-eval/runs/gate-3a/grades.json)

**门禁 3B 通过并核销。** NodeBB 首题 Run `32bebea3-1aa6-4a00-8827-7d4f3311320b` 有 47 次模型调用及 67 次工具调用，外层工作目录仅含 `outputs/`。模型补丁 11,157 字节，经 SHA-256 核验。原作答、正式回放及 gold 回放使用三个不同沙盒，模板一致。两次回放均 `apply_rc=0`、311 条测试、奖励 1。按批号 `g4-first` 完成先保后清，读回两个白名单模板、52 个原版标签与摘要、零额外标签及零在途引用。[正式回放](../../abra-experiments/task-4-general-eval/runs/gate-3b/grades.json) · [gold 对照](../../abra-experiments/task-4-general-eval/runs/gate-3b/gold.json) · [核销账本](../../abra-experiments/task-4-general-eval/batches/g4-first/templates.manifest.json)

**门禁 4 闭卷扩跑。** 数学 61 题 Run `35c8b008-4a8f-422d-bdeb-0e1c35f44a22` 已以原并发 48 完结，61 题得 57 分，4 题均因长度截断计零，未重采。计入首题，AIME 29/30、HMMT 30/33。[数学逐题判分](../../abra-experiments/task-4-general-eval/runs/closed-math/grades.json)

GPQA 主批 Run `511d1c11-7fc4-4eb8-877a-32696ca0c2b8` 按外层并发 128 单次提交 196 题，全部完成；随后以相同冻结镜像与服务配置单独补跑第 075 题（Run `54e8ce83-d27a-4559-a328-9ae7da5a6961`，Session `ses_01M8VTN084TPVVWZM1R58D0Z8B`，Task `run_01M8VTN4N85YZC01GSSAT1G56T`，零工具调用、得 1 分）。计入 3A 首题，GPQA 198 题全部实跑，185 题正确、9 题选错、4 题长度截断。[主批评分](../../abra-experiments/task-4-general-eval/runs/closed-gpqa/grades.json) · [075 补跑评分](../../abra-experiments/task-4-general-eval/runs/closed-gpqa-075/grades.json) · [并发观测](../../abra-experiments/task-4-general-eval/runs/closed-gpqa/concurrency.json)

HARD-51 余下 50 题使用同批 `g4-hard50` 的 50 个上海私有模板，单个主 Run `fe9f511f-8387-480e-a273-5c01a0ddba3d` 配置外层并发 128，Puck 记录的同时运行峰值为 49。主 Run 归档 49 份补丁，另 1 题在 FC 初始化失败，零模型调用且无补丁；该题经原 UUID 终态与 Pi 回执核验后在同一模板定向补跑一次（`648c8c14-c9ea-44f8-a642-7ba227ebd839`），取得正式补丁。Harbor 编排实测达到 25 路。[重试回执](../../abra-experiments/task-4-general-eval/runs/hard50-infra-retry/receipt.json) · [提交回执](../../abra-experiments/task-4-general-eval/runs/hard50/receipt.json) · [模板账本](../../abra-experiments/task-4-general-eval/batches/g4-hard50/templates.manifest.json)

GPQA 与 HARD-51 的主批次均使用 `abra submit`。冻结版 `evaluate.py` 的便捷入口限制为 64；提交时复用门禁 3 已验证的请求模板，重新校验账户、远端 SHA、服务配置、题序及 53 个清空项，写入固定 UUID 回执，再经内存文件描述符注入凭据。回执的 `submission` 保留脱敏参数及逐题文件路径。

**门禁 4 已完成。** 2026-12-03 上海时间，51 道 HARD-51 全部取得确定判分，43 题通过；GPQA 第 075 题单题补跑完成并通过零工具核验。51 个作答沙盒逐个回读 HTTP 404，两个编码批次共核销 51 个临时模板、102 个临时标签。终检保留 52 张摘要匹配的原版镜像及 2 个白名单模板，在途 Run 和 FC 沙盒均为零。FC 密钥轮换后旧值 401、新值 200。四列全部 312 个固定题位均已取得正式结果与确定评分。[报告](report.md) · [逐题表](../../abra-experiments/task-4-general-eval/results/cases.csv) · [云端终检](../../abra-experiments/task-4-general-eval/batches/final-inventory.json) · [轮换回执](../../abra-experiments/task-4-general-eval/batches/key-rotation.json)

样例启动脚本及服务操作说明已迁至受限目录，原启动路径保留兼容入口，两处运行 `--help` 均通过。Task-2 清单中包含的历史脚本和数据再次通过 SHA-256 校验。[受限操作说明](../../.private/llm/README.md) · [历史校验和](../../abra-experiments/task-2-math-knowledge/results/checksums.sha256)
