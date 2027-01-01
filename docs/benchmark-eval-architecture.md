# Benchmark 评测系统实现说明

当前 benchmark 评测统一基于工作区内的 [general-rollout](../general-rollout/README.md) 框架实现（旧版 [general-eval](../general-eval/README.md) 已停止开发，仅保留用于历史复现）。整套系统采用**三层解耦架构**：开发机负责轻量编排、调度、判分与核销；Abra 平台（`eval-pre`）承载高并发微虚拟机和外层 Agent 运行时（`AbraNext` 通用模式）执行模型推理与隔离容器工具；分析机通过只读挂载的 AgenticFS 提供轨迹回源、符号判分与分词核验。

同一套管线同时支持**公开基准评测**（当前正式范围 11 项、2,679 题）与**训练轨迹采集**（12 个去重候选池、16 个分项、521,957 道候选池题目），差异仅在实验配置、并发策略和交付阶段的轨迹筛选，底层推理、归档、审计与判分完全共用。

```mermaid
flowchart TD
    subgraph T1["1. 开发机：准备与调度"]
        direction LR
        A1["冻结题单与输入"] --> A2["固定 UUID 派发"]
    end

    subgraph T2["2. Abra 沙盒：推理与容器执行"]
        direction LR
        B1["被测模型 API"] <--> B2["AbraNext / Pi"]
        B2 --> B3["local / DinD / FC"]
    end

    subgraph T3["3. 分析机与开发机：审计与判分"]
        direction LR
        C1["AgenticFS 回读审计"] --> C2["四类评分器"]
        C2 --> C3["离线复判与核销"]
    end

    T1 -->|"提交 Run"| T2
    T2 -->|"落盘轨迹与产物"| T3
```

---

## 一、核心概念与职责边界

以下为系统涉及的关键平台组件和术语：

| 概念 | 含义与作用 |
|---|---|
| **Abra / `eval-pre`** | 内部批量评测与 Rollout 调度平台，通过 `abra` CLI 提交任务、查询状态和管理 Sandbox v2 微虚拟机实例。 |
| **AbraNext（`general` 模式）** | 运行在沙盒外层容器（UID `1001`）中的 Agent 运行时。设置 `ABRA_HARNESS_MODE=general` 后剥离全部生物/科学工具和默认提示词，按随题挂载的 `task_spec.json` 控制执行环境、工具集与产物导出。 |
| **Pi / ACP / Puck** | `Pi` 是 `AbraNext` 内嵌的底层模型对话与工具循环引擎，负责请求发送、上下文压缩和会话日志（`state/*.jsonl`）；`ACP` 负责平台宿主与运行时进程通信；`Puck` 是 Sandbox v2 平台的任务事件流（`.puck/journal/*.jsonl`），记录运行终态与对外交付文本。 |
| **AgenticFS 与分析机** | `AgenticFS` 是平台挂载到每个会话的分布式持久化文件系统；分析机以只读方式挂载授权空间，开发机通过 SSH 复用在源端读取轨迹、执行离线数学符号判分与分词，不在开发机整包拷贝原始日志。 |
| **DinD / FC** | 两种内层隔离容器后端。**DinD**（Docker-in-Docker，默认）在 Sandbox v2 微虚拟机内部运行按摘要锁定的 Docker 镜像；**FC**（阿里云函数计算 E2B 沙盒，显式兼容）通过云端 API 启停禁网沙盒实例。 |

各节点的物理边界如下：

- **开发机**：只做轻编排、题面装配、提交、轻量确定性判分和 LLM 裁判 HTTP 调用；不在本地拉取或运行大批量题目镜像，不把明文密钥写入公开文件或命令行参数。
- **平台外层容器**：仅负责与被测模型交互、按协议转发工具调用、记录线缆审计事件、导出产物与回执，不持有参考答案或隐藏测试（原地验证模式除外，其隐藏测试在作答结束后由外层按哈希注入内层容器）。
- **内层作答容器**：与外层隔离执行代码、shell 或自定义工具；常规任务配置 `--network=none` 断网，外层模型 API 通道不受影响。
- **受限目录隔离**：私有凭据存放在工作区 `.private/`，受限明文题库、参考答案及导出轨迹存放在 `.data/`（目录权限 `0700`、文件 `0600`，均禁止入库）；公开实验目录只保存脱敏配置、哈希摘要、运行回执与评分结果。

---

## 二、单题端到端运行流程

以 `general-rollout/rollout` 为统一入口，单题评测分为以下六个阶段。预检通过后直接按可用并发派发，独立线程池并行处理不同样本的派发、归档和判分。

### 1. 数据版本锁定与材料准备

- **版本与防污染锁定**：[configs/pools.json](../general-rollout/configs/pools.json) 冻结全部 11 项公开评测的题集哈希（含 3 项分层抽样冻结子集，固定随机种子 `20261208`）、12 个训练池的二进制索引（`.idx` 每条 80 字节，含偏移、字节数、内容摘要与 ID 摘要）以及防污染黑名单摘要。跨批入口 `init` 在初始化时校验全部来源和逐题摘要。
- **随题材料装配**：[core/prepare.py](../general-rollout/core/prepare.py) 调用对应基准适配器，在受限目录为每道题生成 `inputs/`（随题挂载给沙盒）和 `reference.json`（仅宿主机或后置验证可见）。`validate_material` 强制拦截泄漏和越界：
  - `inputs/` 内禁止出现 `reference.json`（仅 DinD 原地 `post_verify` 声明的文件允许作为独立加密/校验附件在作答后注入）；
  - 校验 `instruction.md`、`system_prompt.md`、随题图片及验证附件的字节级 SHA-256；
  - `local` 后端禁止启用任何工具或子代理；`dind` 后端必须显式声明布尔值 `allow_internet` 与 `@sha256:` 锁定镜像。
- **清单与源码冻结**：[core/ledger.py](../general-rollout/core/ledger.py) 生成 `manifest.json` 和 `manifest.sha256`，锁定本批所有 `(dataset, case, sample)` 列表（固定计分分母）以及编排/后端/适配器的全部源码文件哈希；后续任何状态写入通过 `temp -> fsync -> os.link/os.replace -> fsync(dir)` 原子落盘。

### 2. 外层构建对照与逐题镜像同步

- **外层构建校验（`build`）**：[core/build.py](../general-rollout/core/build.py) 检查 `AbraNext` 仓库工作区干净且提交与配置中的 40 位 `commit` SHA 完全一致，然后向 `eval-pre` 提交一道真实算术对照题（`17 + 25`）。结束后核对返回答案包含 `42`、镜像为 `linux/amd64`、OCI 标签 `org.opencontainers.image.revision == commit`、且默认模板环境变量已全部清空，将镜像摘要冻结到 `build.json`。
- **内网镜像同步（`sync-images`）**：对于 `SWE-rebench`、`TMax` 这类每题独立镜像的任务，[backends/mirror.py](../general-rollout/backends/mirror.py) 按内容寻址标签（基础标签 `sha-<manifest24>`，包装层标签 `task-<case24>-<base12>`）将镜像同步到内网私有 ACR 仓库，避免高并发时触发 Docker Hub 限流。
  - 新仓统一按[数据集与实际子集命名](aliyun-fc-e2b-sandbox.md#31-建仓与镜像命名规则)，不带任务、批次或日期。订阅中转仓单独复用，正式仓只接收核实过完整摘要的固定标签。
  - 已在目标仓库存在的可信标签只记引用（`reused.json`），新推送标签记录独立归属回执（`receipt.json` + 批前快照），保证后续核销不会误删存量镜像。
  - Docker Hub 原版优先按[导入手册](aliyun-fc-e2b-sandbox.md#32-批量导入原版镜像)在批次外预同步，通过 ACR 加速订阅和实例内挂载发布，再由框架核验绑定。`sync-images` 本身未集成订阅。走分析机传输时，4 MiB 以上且内网已存在的层可经 VPC 通过 `crane blob` 复用。

### 3. 模型装配与幂等提交

- **模型与服务加载**：[configs/service.py](../general-rollout/configs/service.py) 将公开模型档案 [configs/models.json](../general-rollout/configs/models.json) 与受限服务文件 `.private/llm/<service>.env`（提供 `url`、`token` 及可选 `sandbox_url`）合成单 provider 单 model 配置。沙盒作答优先使用 `sandbox_url`（如内网私网网关），开发机裁判始终使用 `url`，请求失败时不自动切换地址。
- **源码和资源。** [提交器](../general-rollout/backends/abra.py)按 Harness 在请求顶层固定 `repo` 和 `commit`，在 `config` 中设置 DinD 开关和外层资源。内层容器限制取自题目协议。原生 [CLI 参数](cli-guide.md)和[资源规格](resources-config.md)与[框架配置](../general-rollout/README.md#沙箱资源与提交参数)分别核对。
- **模板净化与凭据传递。** [backends/abra.py](../general-rollout/backends/abra.py) 在提交前先通过 `abra profile --json` 校验平台共享模板 `revision` 并将模板内置的所有 `agentConfig.env` 与 `agentConfig.secretEnv` 显式置 `null`（清空默认生物服务地址与密钥）。完整提交体通过 `/dev/shm` 匿名临时文件描述符（`/proc/self/fd/<fd>`）交给 `abra submit <uuid> <input-json>`，不落盘明文凭据。
- **先留痕再提交**：每次提交前先生成固定 UUIDv4 并落盘脱敏的 `runs/<uuid>/receipt.json`（含 `payload_sha256`、`endpoint_sha256`、样本映射）。若提交过程网络中断状态不明，后续只按原 UUID 调用 `abra status` 对账或执行 `resume-unconfirmed`，严禁生成新 UUID 盲目重提。
- **微批合并**：控制器将同数据集、同后端的就绪样本按 `min_batch`（默认 4）、`max_batch`（默认 32）与 `merge_seconds`（默认 10 秒）合批为一个 Run 提交，减少平台调度开销与碎片化。

### 4. 沙盒内推理执行

外层 `AbraNext` 启动后，`packages/pi/abra-core/general/` 下的 `session.ts` 与 `sandbox.ts` 执行以下固定序列：

1. **输入硬校验**：校验 `/workspace/inputs/task_spec.json` 与所有挂载文件的 SHA-256 及图片 MIME；任一不合法在零模型调用、零容器创建前直接报错退出。
2. **替换题面与工具装配**：忽略平台占位 query（`"Use the attached instruction.md."`），直接注入校验通过的 `instruction.md` 原文与随题图片；按 `task_spec.json` 仅激活允许的工具集合。
3. **启动内层环境（容器题）**：拉取锁定的 `@sha256:` 镜像，启动隔离容器并核对 `NetworkMode`、`NanoCpus`、`Memory`/`MemorySwap` 及 cgroup 实际内存上限；必要时执行 `setup_command`、`pre_solve` 或 `precondition` 检查；代码补丁题记录基线 `base_sha` 并确认工作区无 `/tests`、`/solution` 且初始 diff 干净。
4. **运行模型推理循环**：开启 Pi 自动上下文压缩（`reserveTokens = 16384`）并禁用图片自动缩放（`autoResize = false`）；逐轮调用模型 API，执行工具调用并回传结果，同时实时记录每轮请求/响应指纹和 HTTP 尝试元数据。
5. **终止条件拦截**：当模型返回 `stopReason == "length"`、达到 `max_steps` 轮数上限或整题 `timeout_sec`（默认 10,800 秒）耗尽时，立刻中止后续工具调用并进入收尾阶段。
6. **产物导出、原地验证与清理**：
   - `git_patch` 模式导出 `/workspace/work/outputs/model.patch`（`committed` 模式取 `git diff base_sha HEAD`，`worktree` 模式使用无侵入临时索引脚本，上限 32 MiB）；自定义工具模式导出声明的终态文件（如 `world_state.json`、`actions.json`）。
   - 所有导出均经过“大小检查 → 读取 → 远端/本地 SHA-256 比对 → 原子落盘回读”的 `ExportJournal` 校验，最多重试 2 次。
   - 若声明了 `post_verify`（如 `SWE-rebench`、`TMax`、`Workplace`），在确认作答产物落盘后，于同一内层容器注入隐藏测试并运行验证，导出奖励与测试日志。
   - 销毁内层容器（DinD 执行 `docker rm -f`，FC 执行销毁）并原子写出 `sandbox_receipt.json`（含 `status: "finished"`、`stop_reason`、`steps`、`kill_ok`、磁盘与内存采样、各阶段毫秒时间戳）。

### 5. 在线观测、归档采集与协议审计

- **运行中观测（`activity.py`）**：控制器每 60 秒通过 SSH 增量扫描活跃会话的 `state/*.jsonl`（保存字节偏移，不重复读取）和 `sandbox_receipt.json`，实时统计吞吐（tokens/s）、等待首响应头超过 60 秒的请求数、HTTP 429/504 限流、401 鉴权失败以及服务端额度耗尽信号。
- **终态采集（`collect.py`）**：Run 进入终态后，控制器通过批合并器（`Batch(6)`，每 6 题合并一次 SSH 调用，gzip 压缩流回传）在分析机直接解析会话：
  - 按 `id`/`parentId` 严格拼接轮转的 Pi 日志（拒绝存在非法分支的日志）；
  - 提取每轮模型参数摘要、思考指纹、工具调用/返回配对、逐次 HTTP 尝试（`abra.http.start`/`headers`）与请求等待耗时；
  - 默认 `trajectory_storage="agenticfs"` 模式下，完整轨迹保留在 AgenticFS 原路径，分析机原地完成树结构、上下文哈希和工具配对校验，仅向开发机返回紧凑的 `source` 索引与答案摘要。
- **硬性协议审计（`audit.py`）**：归档写入 `answer.json` 前必须全部通过以下核验，任一不通过即触发隔离或数据集挂起：
  1. **环境与配置一致**：Run 实际 `baseUrl`、镜像摘要、模板修订、默认模板预置环境变量（`agentConfig.env` 与 `secretEnv`）清空状态、外层 VM 资源规格、内层容器 CPU/内存/网络模式、输出文件属主 UID/GID `[1001, 1001]` 与冻结配置完全一致。
  2. **题面与工具一致**：首条用户消息哈希与随题图片哈希匹配 `task_spec.json`；实际激活工具集合等于声明集合；闭卷题必须零工具调用、零工具事件、零多轮助手消息；被拒绝的未知工具调用必须有配对错误返回且无执行事件。
  3. **线缆参数指纹一致**：校验每次 `abra.request` 的 `model`、`stream`、`max_tokens`/`max_completion_tokens`、思考字段（`reasoning_effort` / `reasoning.effort` / `thinking`）、`samplingParams` 及 `extra_body` 的 SHA-256 指纹，不允许出现多余或冲突字段。
  4. **思考回传与关闭档一致**：对要求多轮思考回传的模型（如 DeepSeek、Kimi、Gemini 4 Carbon），逐轮核对 `abra.request.replay` 等于前序有效助手回复的思考指纹链（兼容上下文压缩后的保留后缀，并跳过 Pi 自动丢弃的空传输失败回合）；当配置思考档位为 `off` 时，任何非空思考均判定协议异常。
  5. **离线验证零调用**：`mode="verify"` 的 Run 必须指向离线地址 `http://127.0.0.1:1/v1`，允许至多一条静态 `abra.transport` 配置记录，严禁存在任何 HTTP 尝试、模型回复或工具调用。

### 6. 判分、离线复判与资源核销

- 审计通过后，样本进入对应判分队列（确定性快判池、LLM 裁判池、或独立验证车道），评分结果与 `answer.json` 哈希绑定写入 `score.json`。
- 整批完成后，跨批实验执行 `certify`（[core/decisions.py](../general-rollout/core/decisions.py)）：**不重新采样、不重新请求外部裁判**，重新核验每题原件、回执、线缆日志并离线回放评分，生成不可篡改的 `decisions.json`。
- 最终由 `report` 输出分项得分、固定分母、失败分类、耗时分位数及诊断指标，由 `retire` / `settle` 核销所有 Run 终态、DinD 容器退出状态与云端临时资源。

---

## 三、推理实现细节

### 1. 模型参数与思考预算规则

下表采用 [general_eval_v2](../eval-recipes/general_eval_v2/README.md) 的 AbraNext 公开评测预算。[模型装配](../general-rollout/backends/abra.py#L138)按工具授权区分单轮与多轮。单轮输出在配置中显式指定为 256K。未指定时 AbraNext 沿用 128K，原始 1214 网关配置按模型登记的上限执行。使用 [AbraLite](../general-rollout/README.md#abralite-运行配置) 时，未覆盖的预算由对应构建给出。

| 推理形态 | 上下文窗口 | 单次最大输出 | 整题作答时限 | 系统提示词策略 | 工具集 |
|---|---:|---:|---:|---|---|
| **单轮闭卷**（无工具） | 400,000 | 262,144（256K） | 10,800 秒（单次回复） | 跳过 Pi 默认提示，使用随题 `system_prompt.md`，未提供则为空串 | `[]`（外发请求不含 `tools` 字段） |
| **自定义工具容器** | 320,000 | 65,536 | 10,800 秒（按题设 `max_steps`） | 跳过 Pi 默认提示；使用随题 `system_prompt.md`（部分数据集显式为空） | 仅注册题面 JSON 声明的函数，顺序执行，经 `guest.ts` 桥接容器内服务 |
| **文件与 Shell 容器** | 320,000 | 65,536 | 10,800 秒（默认不另设轮限） | 保留 Pi 原生编码助手系统提示，自动加载工作目录 `AGENTS.md`/`CLAUDE.md` | 默认 `read`、`bash`、`edit`、`write`（可选扩充 `ls`/`find`/`grep`） |

- **上下文管理**：Pi 开启自动压缩（`reserveTokens = 16384`）与单次输出动态下调，不额外限制整题累计输出 tokens。
- **思考档位映射**：优先级为 `schedule.thinking_by_dataset[dataset]` → `config.thinking_level` → 默认 `"max"`。支持三种线缆协议格式：原生 `reasoning_effort`、OpenRouter 风格 `reasoning: {"effort": ...}`、以及 DeepSeek 显式开关 `thinking: {"type": "enabled"|"disabled"}`。
- **采样参数防冲突**：按 `models.json` → `config.sampling_params` → `schedule.sampling_by_dataset` 依次合并，并硬性禁止在 `samplingParams` 中覆盖协议保留键（`model`、`messages`、`tools`、`stream`、`max_tokens`、`max_completion_tokens`、`reasoning_effort`、`reasoning`）。需要传厂商扩展字段（如路由 `provider`、`usage.include`）时统一通过 `extra_body` 注入并做冲突校验。
- **长请求传输策略**：`AbraNext` 支持按模型配置长耗时传输（例如 Gemini 4 Carbon 配置单次请求与 HTTP 空闲超时 7,200 秒、客户端零自动重试），外层平台 `episodeTimeoutS` 自动在整题作答与原地验证时限之和的基础上额外加 1,200 秒余量。

### 2. 三种执行后端对比

| 维度 | `local` | `dind`（工具题与验证默认） | `fc`（显式兼容后端） |
|---|---|---|---|
| **隔离层级** | 仅外层单容器（UID `1001`） | Sandbox v2 微虚拟机内嵌独立 Docker 容器 | 阿里云上海 FC/E2B 独立云沙盒 |
| **适用任务** | 全部单轮闭卷与图文单轮题 | OfficeQA、Automation、BrowseComp、DeepSWE、SWE-rebench、TMax、DeepCoder 验证、Science Python、Workplace、DR Tulu 2 | 按数据集显式切换时兼容代码/工具任务 |
| **默认资源** | 平台默认微虚拟机 | 外层 `4000m CPU / 12288 MiB`；内层默认 `2 CPU / 8192 MiB`（DeepCoder 验证 `2 CPU / 2048 MiB`），禁用 swap 防止拖死外层 | 模板构建 `2 CPU / 8192 MiB` |
| **内层网络** | 无内层容器 | 按题控开关：默认 `--network=none` 断网；仅 TMax 设 `allow_internet=true`（`--network=host`） | 禁网（`allow_internet_access=False`） |
| **生命周期与清理** | 随 Run 结束自动释放 | 会话结束自动 `docker rm -f`，`sandbox_receipt.json` 记录 `kill_ok`；支持 `SIGTERM` 清理钩子 | 外层每 300s 续租（900s 租期），结束销毁并回读 `404`；导出失败时暂留 900s 供宿主机恢复 |

### 3. 高并发多维调度与跨项补位

控制器（[core/controller.py](../general-rollout/core/controller.py)）与跨分片调度器（[core/scheduler.py](../general-rollout/core/scheduler.py)）围绕六个资源维度做精确配额控制：

1. **六维保守容量账本（[core/allocation.py](../general-rollout/core/allocation.py)）**：统一追踪 `slots`（作答槽）、`service_slots`（模型服务总槽）、`verification_slots`（独立验证槽）、`judge_workers`（LLM 裁判并发）、`sandbox_slots`（物理沙盒总量）和 `tool_slots`（DinD 容器总量）。每项记录 `target`（目标）、`applied`（控制器已生效）与 `retained`（实际在途占用），按 `max(target, applied, retained)` 保守扣减，防止缩容或控制器崩溃重启期间发生超发。
2. **双车道防饿死仲裁（[core/dispatch.py](../general-rollout/core/dispatch.py)）**：作答与独立验证共享物理沙盒与工具槽总量。当有验证待派且当前在途验证为 0 时，调度器强制预留 1 个槽位给验证车道避免积压饿死，其余槽位优先补满作答，空闲余量再分配给验证。
3. **同服务作答与裁判联控**：若作答服务与裁判服务共用 `service` 或 `quota`，两者并发之和受 `service_slots` 共同限制，裁判已占用的并发会实时从可派发作答余量中扣除；当出现裁判失败、60 秒以上长等待或限流时，裁判并发自动退避降至 1 并维持 90 秒。两者分属不同额度时完全解耦，互不压低并发。
4. **直接使用可用并发。** 按[工作区派发规则](../AGENTS.md#提交预检与并发派发)，正式 rollout 禁止定标、首题验收、小批试跑和逐级放量。接入验证由用户另开任务。扣除已占用和待确认的槽位后，直接按任务上限与平台余量分配容量。运行中根据限流、异常和实测吞吐调整并发。
   - [调度器说明](../general-rollout/README.md#跨批采集入口)中的 `calibrate`、`pilot` 和 `scale` 档位描述了已配置这些机制的作业如何运行。保留历史凭证与容量账本，禁止把这些步骤套用到正式 rollout。
5. **跨项自动补位。** 派发器按配置顺序扫描待派队列。前项受镜像、工具槽上限或熔断挂起约束时，立即扫描后续就绪分项填满空闲作答槽，约束解除后自动恢复原优先级。

---

## 四、打分与验证实现细节

### 1. 前置完整性判分与核心计分原则

所有样本在进入具体评分器前，先由 [core/grade.py](../general-rollout/core/grade.py) 按回执、线缆 `finish_reason` 和末条助手 `stopReason` 判定终止合法性：

- **作答完整性前置规则（`require_complete`）**：输出长度截断（`length` / `max_tokens`）、达到工具轮数上限且末步未提交答案/产物（`step_limit`）、整题作答预算耗尽仍未完成提交（`timeout`），一律直接计 `0` 分（且标记 `training_eligible=False`）。动态下调输出上限后正常完成、或在最后一步正常提交的样本照常判分。
- **内容过滤（`content_filter`）**：若线缆末次响应为 `content_filter` 且无有效回答文本，按协议单列或依规记 `0` 分。
- **固定分母与重跑边界**：
  - **模型失分绝不重采**：答错、拒答、提取失败、长度截断、轮数超限、空补丁、补丁应用失败、测试超时（退出码 `124`）均保留首次有效结果如实计 `0` 分。
  - **仅基建故障受控补跑**：只有经核实属于平台驱逐、OOM、拉镜失败、守护进程故障或验证环境异常的样本，经 `release-infra` 绑定脱敏证据后才允许补跑（每阶段总尝试上限 2 次）。若作答产物已完整归档且哈希无误、仅判分阶段遇环境故障，直接重放同一份归档产物判分，不重跑模型。
  - **未决保留分母**：服务中断导致无交付（`no_delivery`）、验证证据不足（`InconclusiveVerifier`）或裁判耗尽重试的样本标记为未决，保留在固定分母中单列汇报，不静默补 0。

### 2. 四类评分路径

通过完整性检查的样本按基准适配器分流至四类评分器，结果均绑定 `answer.json` 摘要冻结到 `score.json`：

| 评分路径 | 执行位置 | 核心机制 | 适用基准 |
|---|---|---|---|
| **路径 A：确定性规则与符号** | 开发机隔离进程 / 分析机 | MathArena 符号等价、官方指令/视觉指标检查器 | ArXivMath、Apex、IFBench、MMMU-Pro、OfficeQA、GPQA、DeepMath、Nemotron-IF、IFEvalG、VQA、Arena |
| **路径 B：独立离线容器验证** | 独立 `mode="verify"` 断网容器 | 模型路由指黑洞（零调用），干净容器应用补丁/代码跑隐藏测试 | DeepSWE、DeepCoder、SWE-Gym |
| **路径 C：原地验证与终态导出** | 同作答容器 `post_verify` / 宿主机 | 作答后同容器注入隐藏测试，或导出终态文件在宿主机跑断言 | SWE-rebench、TMax、Workplace、AutomationBench |
| **路径 D：统一 LLM 裁判** | 开发机直连裁判 API | 固定 `temp=0`、`minimal`、`32k`，幂等账本 + SSE 流式恢复 | HLE-Diamond、AA、AA-LCR、BrowseComp-Plus、Science Open/Python、DR Tulu 2 |

#### 结构化回答提取与判分恢复

新实验默认通过[适配器注册入口](../general-rollout/benchmarks/__init__.py)加载本节的共享解析器和下文的 SWE-Gym 验证协议。[默认路由回归](../general-rollout/tests/test_grading_defaults.py)检查实际加载的函数和随作业冻结的依赖。历史作业按原提交复现，协议修复使用独立重判记录。

适用于 `eval-pre` 的 JSON 最终回答协议。优先核对冻结的官方评分器或权威公开实现，单独注明因任务改造而引入的实质条件。定位大量格式失分时，按原件摘要核对最后一个有效回答、解析结果与裁判请求摘要。只记录聚合计数、指纹和脱敏标签。

1. 使用 `general-rollout/benchmarks/_answer_json.py` 的共享解析器并在适配器中声明依赖。直接解析普通 JSON。若首尾为匹配的 Markdown 围栏且包住整个回复，取块内的唯一 JSON 值。保持原件不变，禁止补字段、转单位猜值、从多块中挑有利答案或把说明中的片段当作最终提交。
2. HotpotQA 核对答案及支持句，TAT-QA 调用冻结官方函数，力学保留数值和量纲，Geometry3K 保留几何证书。ORBIT 必须保留答案、逐项声明、引用与对应原页。校验原空载荷的摘要后才重放已恢复的输入，按原协议检查每一项事实、引用及答案。相同载荷直接复用有效回执。
3. 独立版本重放归档作答。用 `tests/test_answer_json.py` 和原评分测试核对等价包装、错误内容和不完整包装，验证输入恢复与判分变化分别可追溯。锁定版本自 `9f924cf54ada38653e7b678704fdbc1bcb47b708` 起包含本修复。新任务从包含修复的框架版本冻结清单，运行中的旧作业保持原版本。
4. 保留首次得分、修复提交、重放摘要和原分母。新满分仍需通过原资格与整轨筛选，已完成且有效的筛选不重跑。按[重新交付流程](trajectory-delivery.md#判分变更后的重新交付)发布数据。[已验证的归档重放](../abra-experiments/task-29-general-rollout/json-replay/json_scores.py)

#### 路径 A：确定性规则与符号判分

- **MathArena 数学符号判分（`ArXivMath`、`Apex 2025`）**：[benchmarks/_matharena.py](../general-rollout/benchmarks/_matharena.py) 每 8 题合并一次 SSH 发送到分析机独立 Python 3.12 环境，限制单进程虚存 12 GiB（`ulimit -v`），每题独立 `fork()` 子进程加 180 秒 `SIGALRM` 超时，调用锁定的 `eth-sri/matharena`（`d98156fa`）提取末答并做 SymPy/LaTeX 符号等价比较。
- **隔离进程官方检查器（`DeepMath`、`MMMU-Pro`、`IFBench`、`IFEvalG`）**：[benchmarks/_validators.py](../general-rollout/benchmarks/_validators.py) 以 `python -I -B` 启动隔离进程（2 GiB 内存上限、50 秒 CPU 限额、75 秒墙钟闹钟），校验 82 个锁定依赖版本和上游源码 SHA-256，使用 AST 仅提取目标函数避免导入副作用：
  - `IFBench`、`IFEvalG` 固定 `DetectorFactory.seed = 0`；`IFBench` 同时产出宽松主分和严格次分；`IFEvalG` 产出逐约束比例并在训练选样时二值化为满分 1 / 其余 0。
  - `MMMU-Pro` 将上游源码的 `random.choice` 替换为返回 `None`，提取失败如实计 `0`（`extraction_failed`），消除随机猜对噪声。
- **NeMo Gym 检查器（`Nemotron-IF`）**：[benchmarks/_gym.py](../general-rollout/benchmarks/_gym.py) 在独立虚拟环境中调用锁定版 `InstructionFollowingResourcesServer`。针对上游 `nth_paragraph_first_word` 在越界段落序号时触发 `random.randint` 的非确定性缺陷，复判时自动枚举全部随机取值，一旦正分结果随随机种子变化则抛出 `AmbiguousGymVerdict` 留痕审计。
- **文本与视觉官方指标（`OfficeQA Pro`、`VQA`、`GPQA Diamond`、`Arena`）**：`OfficeQA Pro` 调用锁定的 `office/reward.py` 同时计算 1% 相对容差主分和零容差精确分；四项 `VQA` 直接 AST 加载官方 `Pix2Struct`（ANLS / Relaxed Correctness）与 `MMF`（10 票留一 TextVQA 精度）源码在本地计算；`GPQA Diamond` 使用 `simple-evals` 正则提取选项字母；`Arena` 仅核验非空完成率（训练模式追加中英文显式整句拒答正则检测）。

#### 路径 B：独立容器离线验证（`mode="verify"`）

适用于需要“干净环境 + 独立重放测试”的代码题（**`DeepSWE`**、**`DeepCoder`**、**`SWE-Gym`**）：

- 作答归档后，`grade.verification` 为样本构建一份 `mode="verify"` 的离线输入包，将 `ABRA_MODELS_JSON` 指向离线黑洞 `http://127.0.0.1:1/v1`、工具集设为 `[]`，写入 `verify-ready.json` 交给控制器排入验证车道（或对 FC 后端同步创建离线云沙盒）。
- **DeepSWE**：在同版干净断网容器内校验 `base_sha`，挂载只读 `model.patch` 与隐藏的 `/tests/{test.sh, test.patch, grader.py, config.json}`，以 1,800 秒超时运行 `test.sh`。退出码 `124` 计 `0`（`tests_timeout`）；解析 `reward.json` 作为最终分数（若明细与奖励存在冲突记录诊断标记 `reward_conflict`，不篡改官方奖励）。
- **DeepCoder**：单轮生成代码后提取最后完整 Python 围栏块，送入 2 核 / 2 GiB 断网 `rLLM` 容器（1,800 秒，大输入自动 gzip 压缩并校验 SHA-256），跑完 LCBv5 / TACO / PrimeIntellect 全部测例（取消部分源最多抽测 15 点限制），宿主机二次核对测试数组与容器结果一致，全部通过才得 1 分。

##### SWE-Gym 独立验证

以下适用于 `eval-pre` 的 SWE-Gym-Verified，发布方实现锁定 `ecb39c8a`，协议为 `swe-gym-verified-ecb39c8a-grouped-1`。[独立版本](../abra-experiments/task-29-general-rollout/swe-gym-replay/version.json)记录实现提交、发布方源码包、沙盒运行器与宿主适配器的摘要。使用该版本前，核对 `general-rollout/benchmarks/swe_gym` 和 `general-rollout/tests/test_swe_gym_protocol.py` 来自同一提交。在该提交的 `general-rollout/` 目录运行 `python -B -m unittest discover -s tests -p test_swe_gym_protocol.py -v`。对照[离线回归记录](../abra-experiments/task-29-general-rollout/swe-gym-replay/checks/regression.json)，确认发布方源码包参与测试，未跳过路径解析与配置保护检查。

1. **绑定原作答。** 从已验证归档取提交的 `model.patch`，复核样本、原作答身份、文件哈希、基线提交和镜像摘要。独立验证保持原版镜像、网络禁用、工具为空、模型调用为零。教师不可见官方解答和测试材料，模型补丁组的验证输入也不带官方解答。空补丁和模型补丁无法应用按原协议记零。
2. **恢复测试边界。** 用发布方 `test_patch_paths` 解析官方补丁和追加反例的读写路径，包括修改、创建、删除、重命名和复制。结合套件文件与 `test_reset_paths` 恢复测试基线及受影响的配置。先隔离阻挡父路径的文件或符号链接，再处理新建目标的占位内容，防止沿链接写出工作树。保留模型的业务修改，完整应用原测试补丁及追加测试。测试配置在运行期间发生变化、基线恢复失败、官方测试补丁应用失败或测试收集异常时保留未决。
3. **逐个核验参数实例。** 同时保留 pytest 完整节点名和发布方按空白切分后的键。完整名精确匹配，短名匹配该键下全部完整节点，不按任意前缀扩展。相同节点的重复报告去重。发布方内置解析器对重复键保留末项，本协议要求组内每个成员均为 PASSED 或 XFAIL，不能让同组通过项覆盖失败。目标测试（FAIL_TO_PASS，含追加反例）与回归测试（PASS_TO_PASS）均按原清单逐项核对。有效失败计零，缺测、同一节点判词冲突或无法可靠匹配时未决。
4. **批量异常的归因和重放。** 对同一题分别在三个干净容器运行原版、官方修复、归档模型补丁。对比执行阶段、同组完整名称集合哈希、测试总数、失败数和缺失数。三组缺失一致优先核对解析，只有模型组卡在官方补丁时核查恢复范围。确认共性偏差后，独立冻结修复，运行自动回归并用原补丁复判同源已判和未决样本。保留两版运行身份及判定，筛选时绑定原件和新验证凭证。[对照证据](../abra-experiments/task-29-general-rollout/swe-gym-diagnosis/comparison.json)仅作诊断，禁止据此直接赋分。

#### 路径 C：原地后置验证（`post_verify`）与终态导出断言

适用于环境状态复杂、在原容器终态直接验证或导出终态评估的任务：

- **SWE-rebench**：作答结束后在同断网容器内注入 Harbor 隐藏测试运行 `bash /tests/test.sh`（验证限 2,400 秒），收集 `reward.txt`、`report.json`、`test_results.json` 与日志。判分器严格区分模型有效 0 分与验证环境故障：测试正常失败计 0；零测试执行时仅当日志明确证实 Go 缺少被测符号或 Cargo 被测代码编译失败才计有效 0 分，测试补丁冲突或缺失官方文件则抛 `InconclusiveVerifier` 归入未决。
- **TMax**：作答（允许联网）结束后在同容器恢复测试脚本可执行位、通过普通文件名安全传输点号开头隐藏文件并还原，运行 `bash /tests/test.sh`（300 秒）收二值 `reward.txt`。遇到 `ImportError`/`ModuleNotFoundError` 时自动隔离或通过 `tmax/replay.py` 溯源轨迹文件编辑记录，区分测试框架环境故障与模型改坏代码。
- **Workplace**：容器内通过回环 HTTP 服务（`127.0.0.1:18543`）模拟 26~27 个办公工具并记录 `actions.json`；作答结束后在同容器内 POST 隐藏 `reference.json` 触发 `WorkbenchResourcesServer.verify`（180 秒），从相同初态对比模型动作与参考动作后的 5 张业务表，完全一致得 1 分。缺失在线奖励或发生工具参数校验拒单时，支持通过 `workplace/replay.py` 在宿主机校验每步返回摘要后离线重放判分。
- **AutomationBench**：容器内 `bridge.py` 仅暴露 `api_search`、`api_fetch`、`base64_encode` 三个自定义工具，作答结束时将变更后的 `world_state.json` 导出（上限 32 MiB）；宿主机在独立 Python 3.13 环境中以 `AUTOMATIONBENCH_STRICT_ASSERTIONS=1` 运行隐藏断言，全部断言通过才得 1 分（部分分仅作内部记录）。

#### 路径 D：统一 LLM 裁判（`_llm_judge.py`）

[benchmarks/_llm_judge.py](../general-rollout/benchmarks/_llm_judge.py) 为所有需要模型裁决的基准提供统一、幂等、可审计的裁判引擎：

- **固定请求参数**：所有阶段统一锁定 `temperature = 0`、`reasoning_effort = "minimal"`、`max_completion_tokens = 32768`，开发机直接请求裁判服务的 `/chat/completions`（不走代理，单次超时 960 秒）。
- **幂等账本与流式恢复**：每个样本裁判目录加独占锁，请求发出前先落盘 `<i>.request`（请求体 SHA-256）和 `<i>.<event>.http`（时间戳、HTTP 状态、`X-Request-ID`）。若首次请求遇传输故障且开启 `stream_recovery`，后续重试自动切为 SSE 流式接收，并严格丢弃 `delta.reasoning_content` / `delta.reasoning`，避免思考文本混入裁决解析。
- **双轨重试上限**：
  - 传输及可恢复 HTTP 故障（`401/408/425/429/500/502/503/504`、读超时、非法响应）：最多允许 3 次失败，耗尽抛 `TransportExhausted`；
  - 有效模型返回但格式解析失败（或工具多 rubric 未评完）：每阶段最多接受 3 次有效回复，首个有效裁决立即锁定，耗尽抛 `JudgeExhausted`；
  - 命中配额耗尽时不消耗重试次数，将本次 `.request` 改名隔离并触发全局配额暂停。
- **多形态裁判支持**：
  - 单阶段 JSON/文本裁决：`HLE-Diamond`、`AA-OmniScience`、`AA-LCR`、`BrowseComp-Plus`、`Science Open / Python`；
  - 两阶段串行裁决（`next_judgment`）：`DR Tulu 2`（Web / Finance）先用提取模板抽答案（提取为空即计 0），再用判等模板判 0/1；
  - 函数调用多 Rubric 裁决（`tool_verdict`）：支持按未完成 rubric 增量补评（如 DR Science 备用协议）。

---

## 五、全量基准配置与评分速查

### 1. 公开评测基准（正式 11 项，合计 2,679 题，另含保留适配的 GPQA Diamond）

| 基准 | 框架标识 | 正式题数 | 推理形态与环境 | 轮数 / 网络 | 评分方式与指标 | 与外部公开榜的主要差异 |
|---|---|---:|---|---|---|---|
| **ArXivMath** | `arxivmath` | 151 | `local` 单轮闭卷 | 1 轮 / — | 分析机 MathArena 符号等价（0/1） | 共用单轮预算，单采 |
| **Apex 2025** | `apex` | 12 | `local` 单轮闭卷 | 1 轮 / — | 分析机 MathArena 符号等价（0/1） | 共用单轮预算，单采 |
| **HLE-Diamond** | `hle_diamond` | 1,000 | `local` 单轮图文（272 题附图） | 1 轮 / — | 统一 LLM 裁判（结构化 JSON，0/1） | 独立 DeepSeek 裁判替换上游 o3-mini，裁判不看图 |
| **AA-OmniScience** | `aa` | 300 | `local` 单轮闭卷 | 1 轮 / — | 统一 LLM 裁判四分类（A +1 / B −1 / C,D 0 净分） | 替换上游裁判模型，保留净分规则 |
| **IFBench** | `ifbench` | 300 | `local` 单轮闭卷 | 1 轮 / — | 隔离 `_validators.py`（宽松主分 + 严格次分，0/1） | 固定语言检测种子 0 |
| **AA-LCR** | `aa_lcr` | 100 | `local` 单轮长文全文拼接 | 1 轮 / — | 统一 LLM 裁判（JSON `CORRECT`/`INCORRECT`，0/1） | 独立 DeepSeek 裁判，不检索、不摘要 |
| **MMMU-Pro** | `mmmu_pro` | 300 / 1,730 | `local` 单轮纯视觉（30 学科×10） | 1 轮 / — | 隔离 `_validators.py`（选项字母提取匹配，0/1） | 冻结抽样子集；禁用上游提取失败随机猜测，改计 0 |
| **OfficeQA Pro** | `office` | 133 | `dind` 文件+Shell，挂 697 份只读公报 | 不限 / 断网 | 宿主机官方 `reward.py`（主分 1% 容差 + 精确零容差） | 移除网页搜索工具，仅检索本地语料 |
| **AutomationBench** | `automation` | 120 / 600 | `dind` 自定义工具（`api_search`/`api_fetch`/`base64_encode`） | 50 轮 / 断网 | 导出 `world_state.json` + 宿主机 Python 3.13 严格断言（0/1） | 6 域各 20 题冻结子集；超 50 轮未提交直接计 0 |
| **DeepSWE** | `deepswe` | 113 | `dind` 文件+Shell，逐题独立镜像 | 不限 / 断网 | 独立干净容器离线验证（仅取已提交补丁，跑隐藏测试 1,800s，0/1） | 整题时限 10,800s，不收未提交改动 |
| **BrowseComp-Plus** | `browsecomp` | 150 / 830 | `dind` 自定义工具（本地 Lucene/BM25 `search`，Top-5×512 tokens） | 100 轮 / 断网 | 统一 LLM 裁判（0/1，记录置信度，不算引用分） | 冻结子集；离线索引、100 轮上限、替换 GPT-4.1 裁判 |
| *GPQA Diamond（保留）* | `gpqa_diamond` | *198* | `local` 单轮闭卷（种子 0 固定打乱选项） | 1 轮 / — | 宿主机 `simple-evals` 正则提取字母（0/1） | 历史对比与离线复算保留 |

### 2. 训练候选池（12 个活跃题池 / 16 个分项，共 521,957 候选）

| 类别 | 框架标识与分项 | 候选池规模 | 推理形态与容器 | 评分与训练二值化口径 |
|---|---|---:|---|---|
| **算法编程** | `deepcoder`（LCBv5 / PrimeIntellect / TACO） | 23,894 | `local` 单轮 | 独立断网 rLLM 容器（2C/2G，1,800s）全量测例通过得 1 |
| **仓库修复** | `swe_rebench` | 18,187 | `dind` 文件+Shell，逐题镜像，断网 | 原地 `post_verify` 离线测试（2,400s），全过得 1，补丁冲突记未决 |
| **终端操作** | `tmax` | 6,851 | `dind` 文件+Shell，逐题镜像，**联网** | 原地 `post_verify`（300s）二值 `reward.txt` |
| **数学推理** | `deepmath`（难度 ≥ 7） | 31,179 | `local` 单轮（要求 `\boxed{}`） | 隔离 `math-verify` 符号判等（0/1） |
| **科学问答** | `science_open` / `science_python` | 59,805 / 90,116 | `local` 单轮 / `dind` 有状态 `stateful_python_code_exec`（断网，单次 60s） | NeMo Gym 正则提取 + 统一 LLM 等价裁判（0/1） |
| **办公模拟** | `workplace` | 1,800 | `dind` 自定义 26~27 个业务函数，断网 | 原地 `post_verify`（180s）比对 5 张业务表（缺奖励支持离线重放） |
| **深度检索** | `dr_tulu2`（Web / Finance 两分项） | 1,121 | `dind` 自定义 `search` + `webterminal`（151 轮，断网离线语料） | 统一 LLM 裁判两阶段（先提取、再判等，0/1）；Science 暂缓 |
| **指令遵循** | `nemotron_if` / `ifevalg` | 43,805 / 79,454 | `local` 单轮 | NeMo Gym / `open-instruct` 检查器；`ifevalg` 按满分=1 二值化 |
| **通用对话** | `arena`（A 侧首问） | 111,122 | `local` 单轮 | 非空完成率（训练模式排除显式整句拒答） |
| **视觉问答** | `vqa`（DocVQA / InfographicVQA / ChartQA / TextVQA 四分项） | 54,623 | `local` 单轮原图（短边 ≥ 256px，按图去重） | 官方 ANLS / MMF 满分 1.0 二值化；ChartQA 保留原 5% 宽松匹配 |

> 另有 4 个历史适配器（`swe_smith`、`ultraterminal`、`finevision`、`structured`）留在代码中供历史实验复现，新批次不再派发。

---

## 六、容错隔离、审计复判与资源安全

### 1. 双容错模式与数据集熔断

实验配置的 `isolation_mode` 在不改变评测口径的前提下控制异常处置策略，支持在原目录暂停重启后双向切换：

- **`strict` 模式（默认，适合接入新模型/新基准）**：启动、后台（每 90 秒）及核销时全量扫描账号在途 Run，发现未知外部 Run 或连续 3 次巡检失败立即暂停新增派发；任何样本发生协议或连续 3 次判分异常都会挂起整个数据集（`holds/<dataset>`）。
- **`sample` 模式（适合稳定后大规模无人值守采集）**：只追踪本实验回执，单样本连续异常时将其隔离至 `quarantine/<sample>/incident.json`（仍占固定分母），不阻断其余样本。
- **滑窗熔断**：两种模式均启用按数据集结算顺序统计的滑窗熔断（默认最近 20 个结算中非验证器故障隔离数达到 5，即写 `answer-holds/<dataset>` 暂停该项新增作答，同项回收/判分及其他项补位继续，需人工核查后才能解除）。

### 2. 跨实验配额暂停与恢复

[core/quota.py](../general-rollout/core/quota.py) 在受限共享目录 `.private/evaluation-quota/` 维护按账号哈希命名的暂停标记。只要提交 stderr、Run 状态、在线 `activity.py`、终态 `collect.py` 或裁判 HTTP/SSE 任一处匹配到明确额度耗尽信息（如 `quota_exceeded`、`insufficient_quota`、`insufficient balance`），或连续出现 3 次不同样本的 HTTP `401`，即持久暂停共享同一 `quota` 的所有实验新增提交，同时继续安全完成在途样本的回收和判分。补足额度后运行 `rollout recover-quota` 发送 `2 + 3` 探针验证恢复，方可解除暂停。

### 3. 实验目录账本、诊断与核销

每个实验目录独立保存完整可复现账本：

```text
<experiment-root>/
├── config.json / schedule.json      冻结运行参数、模型与日程
├── manifest.json / manifest.sha256  固定分母样本清单与框架源码哈希快照
├── runs/<uuid>/
│   ├── receipt.json                 提交前预留回执（含 payload/endpoint 摘要）
│   ├── submit-*.json                提交结果与脱敏诊断
│   └── <cid>.{archive,validated,released}.json
├── <dataset>/<case>/sample_<n>/
│   ├── answer.json                  绑定归档哈希、Run/Session/Task ID 与终止原因
│   ├── verification.json            独立验证回执（仅独立容器验证题）
│   └── score.json                   绑定 answer.json 哈希的评分结果
├── quarantine/ · holds/ · answer-holds/  隔离记录与数据集挂起门禁
├── events.jsonl · status.json · activity.json  并发时间线与在线观测
├── decisions.json                   certify 离线复判生效结论
├── report.json / report-samples.json 汇总指标、异常诊断与配对基线输入
└── retirement.json                  终态与云资源核销证明
```

- **诊断与配对回归**：[core/diagnostics.py](../general-rollout/core/diagnostics.py) 统计作答/模型/首包等待/裁判/验证各段耗时的 P50/P95/最大值，标记 60 秒以上长等待、截断、超步、裁判故障等非互斥诊断标签；传入 `--baseline <old/report-samples.json>` 时按 `(dataset, case, sample)` 精确配对输出分差与异常率变化（百分点）。多采样（`samples_per_case > 1`）实验另由 [core/groups.py](../general-rollout/core/groups.py) 计算组内均值、总体方差与无偏 Pass@k（k ∈ {1, 2, 4, 8}）。
- **零误删资源核销**：`retire` 与 `settle` 核查全部 Run 终态、DinD `kill_ok == True` 与 FC 沙盒 `404` 回读；涉及删除云端 FC 模板或派生 ACR 标签时，[backends/fc/retire.py](../general-rollout/backends/fc/retire.py) 先跨当前和兄弟实验做整批先验校验（核对受保护模板列表、批前快照、归属账号和零在途引用），任一项不符则**零删除直接中止**，删除后再次全量回读确认核销。

---

## 七、延伸：训练轨迹筛选与交付

**先按固定分母结清判分，再从合格原轨制作训练资产。** 入选、质量淘汰和格式排除都保留原答与原分。正式步骤见[训练数据交付手册](trajectory-delivery.md)。

1. **基础资格。** `rollout certify` 在分析机通过[冻结读取器](../general-rollout/training/reader.py)回放。按[训练计量与基础资格](trajectory-delivery.md#训练计量与基础资格)核对六项条件，确认使用 DeepSeek 1214 计量分段前的完整原轨。
2. **整轨筛选。** `rollout deliver` 先执行[源端检查](../general-rollout/training/post_scan.py)，排除凭据泄漏及符合规则的无来源 URL 盲猜。命中评测元词表阈值的候选进入[投机行为审阅](../general-rollout/training/post_rollout.py)，最多三个独立视角。通过后导出训练索引并回读，结果绑定 `training.json`。
3. **原轨审计和 OCC 交付。** `occ deliver` 按原轨合并上游风险，复用有效审阅。质量首轮综合判断，疑似淘汰或无法有效判断才独立复核一次，分歧单列未决。两类审阅合计最多五次有效判断，独立答案判分和服务重试另计。逐段执行上游校验，按[正式计量口径](trajectory-delivery.md#监督范围与全量回读)核对目标范围。
4. **交付验收。** `occ verify` 全量回读基础资产。需要通用合版数据时用 `occ mix` 实际生成，再带同一配方执行 `verify`。按[报告与 HTML 规范](trajectory-report.md)分别列出判分及入选变化、最终训练数据分布。

---

## 八、关键源码与文档导航

| 阅读目标 | 入口路径 |
|---|---|
| 命令行入口与操作手册 | [general-rollout/rollout](../general-rollout/rollout) · [general-rollout/README.md](../general-rollout/README.md) |
| 编排主循环、调度与多维配额 | [core/controller.py](../general-rollout/core/controller.py) · [core/dispatch.py](../general-rollout/core/dispatch.py) · [core/scheduler.py](../general-rollout/core/scheduler.py) · [core/allocation.py](../general-rollout/core/allocation.py) |
| 提交、采集与协议审计 | [backends/abra.py](../general-rollout/backends/abra.py) · [backends/collect.py](../general-rollout/backends/collect.py) · [backends/audit.py](../general-rollout/backends/audit.py) |
| 判分路由、LLM 裁判与离线复判 | [core/grade.py](../general-rollout/core/grade.py) · [benchmarks/_llm_judge.py](../general-rollout/benchmarks/_llm_judge.py) · [core/replay.py](../general-rollout/core/replay.py) · [core/decisions.py](../general-rollout/core/decisions.py) |
| 公开评测与训练池详细协议 | [Task-13 数据集与评分协议](../abra-tasks/task-13-omni/datasets.md) · [configs/pools.json](../general-rollout/configs/pools.json) |
| 外层通用模式与 DinD 平台说明 | [general-eval-mode.md](general-eval-mode.md) · [dind.md](dind.md) · [view-rollout-trajectory.md](view-rollout-trajectory.md) |
| 近期实跑示例（11 项 2,679 题双服务评测） | [Task-17 执行计划](../abra-tasks/task-17-deepseek-1214/plan.md) · [Task-17 对比报告](../abra-tasks/task-17-deepseek-1214/report.md) |
