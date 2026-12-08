# Task-12 通用 rollout 框架规模化与解耦升级实施计划

[需求说明](brief.md) · [现有框架](../../general-rollout/README.md) · [Task-11 验收与基线](../task-11-general-eval-refactor/report.md) · [交接与机器状态](../../abra-ops/state.json)

本计划在保持既有八项基准协议、计分口径与历史冻结账本只读兼容的前提下，完成 [general-rollout](../../general-rollout/) 与外层 `AbraNext` 通用模式的规模化吞吐改造、受限完整带分轨迹导出、快慢判分分离及基准适配解耦，支撑万至十万级样本无人值守采集与零核心侵入扩展。

## 源码版本与环境边界

外层运行时仓库为 `/SPXvePFS/users/wndai/AbraNext`，使用独立工作树 `/SPXvePFS/users/wndai/.codex/worktrees/task-12-scalable-rollout/AbraNext` 与独立分支 `wndai/task-12-scalable-rollout`。分支直接从 [Task-11 冻结提交](https://github.com/spxix/AbraNext/commit/fbf51ea4ff8fc20256e8fa7804660456fd373f37)（`fbf51ea4ff8fc20256e8fa7804660456fd373f37`，沿用 `origin/feat/rollout-light-harness` 谱系）派生，就地清理 `packages/pi/abra-core/general/` 与关联入口钩子中的基准硬编码及早期遗留命名；已推送并回读[外层提交](https://github.com/spxix/AbraNext/commit/51d375fdf470e4246e31d0e7f3a71f75431190a1)，镜像摘要和运行快照见执行记录。

既有历史入口 [general-eval](../../general-eval/) 及 Task-11 冻结批次保持原路径与只读复现能力不变。升级在 [general-rollout](../../general-rollout/) 原地演进，旧版单层样本清单与归档摘要格式保持向后读取兼容。开发机（挂载 `/SPXvePFS/` 分布式并行文件系统）仅执行轻量调度、增量账本维护、确定性轻量判分与测试；平台会话原始日志存储在 `eval-pre` 对应的分析机只读挂载视图（AgenticFS），符号数学判分与批量会话采集经复用连接在分析机受限目录执行；沙盒工具任务默认使用平台微虚拟机内嵌容器（DinD），显式指定时使用阿里云上海函数计算云沙盒（FC）。任务完成保留独立开发分支，不自动合并上游分支或删除历史归档。

## 实证查漏与补充改造项

对照 [需求说明](brief.md) 的两项标尺，核查 [general-rollout](../../general-rollout/)、[Task-11 正式账本](../../abra-experiments/task-11-general-eval-refactor/task11-formal/)、平台 CLI 与锁定版 `AbraNext` 通用模式源码后，确认以下四项实证问题必须在本次计划中一并解决：

1. **并行文件系统元数据放大与多采样输入重复落盘。** Task-11 仅 2,309 个单次样本即在公开实验目录产生 22,373 个文件与目录节点（全树遍历耗时约 12 秒），另有 `events.jsonl` 达 16.4 MB；现行 [controller.py](../../general-rollout/core/controller.py) 在构造请求时按样本逐份复制全部输入附件并逐文件加目录执行同步刷盘，[ledger.py](../../general-rollout/core/ledger.py)、[diagnostics.py](../../general-rollout/core/diagnostics.py) 与 [reconcile.py](../../general-rollout/core/reconcile.py) 在汇总和核销时各自对全量样本目录做随机文件读取，[timing.py](../../general-rollout/core/timing.py) 一次性将整份事件流读入内存。扩展至十万样本与多采样（如每题 8～16 次采样）时，重复写盘将达数十万次且多轮完整轨迹未压缩体积可达百 GB 级。计划改为按题共享只读输入目录、压缩清单表结构、维护增量状态日志与检查点、流式统计事件时间线，并在受限目录采用压缩分片格式存储完整轨迹。
2. **同运行重复拉取配置与平台 CLI 子进程风暴。** Task-11 正式批 1,156 个作答运行中，单样本运行达 622 个（53.8%），113 个独立验证运行全部为单样本（100%）。现行 [archive.py](../../general-rollout/core/archive.py) 按样本而非按运行调用 `abra profile --run`，同一批次包含多题时会重复拉取相同运行模板并频繁冷启动 Node CLI 子进程；平台 CLI 上传层本身支持在单次运行内按文件字节长度与 SHA-256 自动去重上传附件。计划将脱敏运行配置改为按 `Run ID` 单次核验缓存，高频只读状态查询复用持久 HTTPS 会话，并在合并批次时优先聚合同题多采样与同数据集待验样本以发挥上传去重优势。
3. **无状态模型裁判连接中断导致样本永久死锁。** 现行 [_llm_judge.py](../../general-rollout/benchmarks/_llm_judge.py) 在发起 HTTP 请求前先落盘不可变请求标记，仅捕获读取超时与显式 HTTP 状态异常；一旦遇到底层套接字重置、TLS 断连或控制器在长达 960 秒的裁判等待期间重启，请求标记无对应结果文件，后续恢复会触发身份未决校验失败而永久阻塞该样本（Task-11 早期曾产生 740 次同类未决异常）。鉴于离线裁判是对已固定归档答案的无状态只读评估，计划改为写入带进程会话标识的在途标记，将全部传输层断连与跨重启孤儿请求归类为可重试传输中断并逐次落盘留痕：传输重试不消耗三次有效输出预算，但自身保留显式有界重试上限（耗尽后按模式转未决待审或单样本隔离，严禁无限重试），且默认 `diagnostics` 同时统计曾发生传输/恢复异常的原始比例与恢复后终态。
4. **同模型多配置冲突、平台 `ABRA_MODELS_JSON` 覆盖与最高思考档位回退及子代理轨迹遗漏。** 现行 [service.py](../../general-rollout/configs/service.py) 要求模型 ID 在全局模型表中唯一，无法并存同一模型的不同服务或参数档位；平台侧处理 `env.ABRA_MODELS_JSON` 时会覆盖模板补丁中的 `agentConfig.model` 并在缺少显式会话档位时默认选取 `thinkingLevelMap` 最高档，同时 [audit.py](../../general-rollout/backends/audit.py) 写死校验 `max` 档位与必填推理字段，无法支持 `off` 或中低档对比；[collect.py](../../general-rollout/backends/collect.py) 过滤了带 `parentSession` 的子会话日志。计划支持按配置档案选择模型与目标思考档位，在提交侧将 `thinkingLevelMap` 精确收敛为目标单档（关闭语义按服务核实），并在归档侧同步采集关联子代理轨迹。

## 架构设计与跨模块契约

### 1. 统一基准适配与通用客体工具桥接

编排核心、平台后端与外层 `AbraNext` 只维护与具体基准无关的执行原语，所有基准特有协议收敛至 `general-rollout/benchmarks/<name>/` 单一目录（支持按目录自动发现适配模块与锁定清单，保留共享数学模块的注册映射）：

- **外层通用沙盒原语解耦。** 从 `AbraNext` 移除 `AutomationBench` 专属定义与脚本，在 `task_spec.json` 中以两项通用声明替代：① **客体预置与导出文件契约**（声明随题挂载并写入隔离容器指定路径的初始文件及其哈希、权限，以及收尾时需经校验导出的命名产物路径、必选属性与大小上限，兼容既有 `final_message` 与 `git_patch`）；② **声明式客体自定义工具契约**（由随题挂载且经哈希校验的工具清单声明工具名、JSON Schema、提交 Pi 校验前的声明式参数归一化规则——覆盖空对象剔除、默认值填充及指定对象字段转 JSON 字符串——以及在隔离客体内执行的初始化命令与顺序调用入口）。外层宿主不执行任何基准特定脚本，所有自定义工具均在受限客体环境与样本总墙钟预算内运行，产物恢复模块统一按声明路径取回文件。声明只允许访问本样本授权的客体路径，宿主收发限制在本样本目录。作答与独立验证分离，验证输入不得经共享附件或导出路径回流作答。
- **编排侧统一判分契约。** 消除 [grade.py](../../general-rollout/core/grade.py) 与 [_llm_judge.py](../../general-rollout/benchmarks/_llm_judge.py) 中按基准名或模块属性硬编码的多路分支。每个基准适配器统一声明默认执行后端、允许的指标值域、有效工具集、异常提取钩子及判分通道类型（`fast_local` 本地/隔离解释器确定性评分、`remote_math` 分析机批量符号判分、`llm_judge` 远程模型裁判、`sandbox_verify` 独立干净容器验证）。使用模型裁判的基准在各自适配器内提供裁判请求构造、裁决解析及耗尽处置策略（如 HLE 三次无效输出落 `judge_failed` 计零、AA 保持未决待审），裁判服务、档位与采样参数独立配置、冻结并审计，正式批沿用原值。通用裁判引擎仅负责传输、限流、额度暂停与尝试留痕。

### 2. 受限完整带分轨迹存储与多采样聚合

保持公开目录脱敏统计与受限目录明文原件同构双账本，使定榜评测与强化学习/微调数据生产共用同一样本主键 `(dataset, case, index)`：

- **批量采集与 `gzip` 分片轨迹落盘。** 分析机采集程序在提取既有轻量审计摘要（`archive.json`，供快速协议核验与判分，向后兼容 Task-11）的同时，额外校验并提取原始 Pi 主会话（及启用子代理时的关联子会话）完整多轮消息序列：保留实际生效的系统提示、工具定义、用户输入与多模态附件的可解析引用、每轮助手的思考文本块（含截断或脱敏标记）、正文块、工具调用完整入参、工具返回完整内容与错误标记、逐轮时间戳、停止原因、token 用量及首包等待耗时，并记录原始会话日志文件与平台 Puck 任务事件流的 SHA-256 摘要。完整轨迹仅用标准库 `gzip` 压缩后以受限权限写入 `.private/general-rollout/experiments/<exp>/trajectories/` 分片 JSONL 文件，在 `archive.json` 中记录分片名、字节偏移与轨迹内容哈希，避免十万样本下产生海量碎文件或二次回源平台存储。锁定版外层动态组装提示和工具，请求审计只留指纹与工具数，[现有采集](../../general-rollout/backends/collect.py)也只返回图片哈希。缺少的上下文由外层随会话受限留存，重复内容可按哈希共用。导出采用版本化消息 JSONL，随包提供所引用的受限内容及主子会话、调用与结果的关联，区分原文、截断与不可用。仅保留模型可见上下文，禁止打包鉴权信息与隐藏判分材料。
- **标准带分轨迹导出与多采样成组统计。** 新增 `rollout export` 子命令，在核验样本 `score.json`、`answer.json`、归档摘要与受限轨迹分片四者哈希链闭合后，向 `.private/general-rollout/experiments/<exp>/exports/` 导出标准训练轨迹集（支持按数据集、得分区间、终止纯净度及组内方差筛选，默认剔除隔离待审与未决样本，可选单独导出隔离审计集）。日程支持全局与按数据集设置 `samples_per_case`；当同题采样数 $n > 1$ 时，公开汇总与 `report.json` 原生增补成组统计：对二值通过指标采用无偏估计量 $1 - \binom{n - c}{k} / \binom{n}{k}$ 输出 `Pass@k`（覆盖 $k \le n$ 的标准档位），对全部指标输出每题组内均值、方差分位数（中位数、P95 与全局组内均值）及全对、全错、有区分度混合组与含未决样本组的题数分布。由适配器区分原始分值与二值通过标记，例如 AA 用正确标签 A 判通过，净分仍取 −1、0、1。仅对完整组给出点估计，未决组保留计划分母，缺测不补零，未齐时不发布全量点估计。

### 3. 增量控制器、批次合并与远端复用连接

将调度、采集与汇总的单轮复杂度从随总样本数和账号总历史运行数线性增长收敛至仅与当前活跃任务数相关，并严格执行三条工程纪律：**纯标准库轻实现**（仅依赖 Python 标准库基于纯文件落地，不引入 SQLite/数据库、独立守护进程、消息队列或第三方框架）、**兼容逻辑单点收敛**（对 Task-11 等旧版实验目录的只读适配统一收口于账本加载入口，不在调度、判分或汇总主流程散落新旧格式分支）、**主循环精简与崩溃幂等可恢复**（将状态推进收敛到账本层以简化 [controller.py](../../general-rollout/core/controller.py) 主循环，保持任意时刻崩溃重启后的幂等恢复与固定分母不变量）。以下约束同时适用于正式批和采集批。

- **增量纯文件账本与单点旧版兼容。** `manifest.json` 升级为按 `(dataset, case)` 存一份输入与参考摘要、配合采样数声明的紧凑结构，同题多采样直接引用同一受限只读 `inputs/` 目录（FC 模式按题生成一份绑定模板的输入规范），消除按样本重复复制与刷盘；旧版平铺 `rows` 清单及无检查点历史目录仅在 [ledger.py](../../general-rollout/core/ledger.py) 加载入口一次性归一化为同一内存结构。实验目录以追加式状态日志加周期性原子检查点记录运行与样本状态跃迁，控制器启动或崩溃重启时按检查点与日志尾部幂等回放水合内存队列，运行期每轮仅处理在途活跃项；`summary`、`report` 与 `diagnostics` 直接读取同一账本视图聚合，[timing.py](../../general-rollout/core/timing.py) 改为逐行流式积分，事件快照改为状态变化或固定心跳写入。
- **动态补位合并与验证合批。** 保留各数据集首题单并发端到端贯通门禁（`--pilot` 或自动首题定标）。正式扩量阶段引入有界补位合并窗口（可配最小合批题数、最大等待秒数与单 Run 题数上限）：当在途槽位处于高占用且新释放槽位不足最小合批阈值时，短时等待邻近完成样本合并为单次批量提交，优先将同题多采样聚入同一 Run 以利用 CLI 附件哈希去重；一旦空闲槽位达阈值、等待超时、处于首波填充或进入数据集尾批则立即派发。同时放开 DinD 离线独立验证的合批提交限制，允许同数据集已归档待验样本按可用验证槽位打包提交。
- **账号盘点按模式分流。** 按 12 月 7 日用户确认的分页约束，`sample` 全程只按本实验回执查询 UUID，核销仍检查本批资源归属与引用。`strict` 启动及核销前完整分页盘点，运行中独立线程在上次巡检结束 90 秒后再全扫，主循环继续按 UUID 收集。首次盘点无有效结果、发现未知非终态外部 Run 或连续三次巡检失败时暂停新增派发，成功复查并消除阻塞后恢复。巡检之间启动并结束的外部运行可能不可见，单次全扫成本仍随账号历史增长。验收分别计量后台全扫和主循环，验证暂停、恢复及未确认回执保留，不再要求运行期间逐轮完整发现外部运行。
- **连接复用与批量远端交互。** 平台状态轮询复用标准库持久 HTTPS 连接并按 `Run ID` 缓存脱敏模板核验结果；分析机交互通过受限私有套接字目录启用 OpenSSH `ControlMaster` 连接复用，将结束样本的会话归档升级为单次远端命令批量拉取 `gzip` 压缩载荷，将符号数学判分升级为按批发送待判样本的单次远端批处理调用（同一批次一次性校验锁定源码与解析器，单样本独立限时与内存上限隔离，不部署远端常驻守护进程），消除高并发 SSH 握手风暴。

### 4. 双模式故障隔离与快慢判分协同

通过显式配置解耦严肃榜单定标与大规模无人值守采集的容错边界，并消除本地线程池阻塞与共享模型服务排队竞争：

- **两种模式的故障边界。** 默认 `strict` 遇归档身份或协议冲突冻结相关数据集，遇未知外部在途暂停派发。可选 `sample` 仅管理本实验回执，按预检分配给本实验的并发预算派发，多个实验共享上限时各自预算之和不得超额，外部独立运行不阻塞收集与结案。两种模式均按原 UUID 核对未确认提交，排队、未确认和仍占资源的实例去重保留槽位。账本或归属冲突暂停受影响派发，继续安全收集。运行中与终态归档均检查明确耗尽信号，跨实验按共享额度持久暂停，实测恢复后解除。仅明确因额度暂停的裁判请求不消耗失败预算，其他错误仍按原规则计次。普通 403 单独核实，持续鉴权失败按服务暂停。暂停后可在原目录切换运行参数 `isolation_mode`，事件日志与报告记录生效变更，续跑和核销按当前模式及实际隔离数校验，冻结协议和固定分母保持不变。
- **首题与隔离。** 首题正常失分可放量。采集模式遇孤立异常可继续用下一道计划内样本单并发贯通，计入原分母，沿用[现有调度](../../general-rollout/core/dispatch.py)的上限，最多尝试三道计划内样本。未贯通不得扩量，其他项继续补位。个别归档损坏、可定位的协议异常或有界恢复耗尽写入脱敏 `quarantine/`，逐次保留原发、恢复与隔离证据。样本隔离本身不释放仍被占用的槽位。
- **按结算顺序熔断。** 每项按样本唯一身份统计隔离数占已评分与已隔离总数的比例。累计值仅观察，最近 20 个结算中出现 5 个隔离即暂停该项新增作答，未满窗同样生效，两项参数可配置。保留触发证据，人工排查后解除。独立验证、判分、收集和其他项补位继续。控制器按完成顺序处理评分与隔离，隔离记录以当时评分数及隔离序号定位，重启结合原评分日志和检查点恢复。状态和报告均展示两种统计及暂停原因。
- **采集结束与删除分开判定。** 每个样本互斥归入已评分或隔离且本实验运行结清，可结束采集。含隔离的批次保持原分母与 `scored_all = false`，未决组单列，不发布完整定榜结果。严格模式要求全评分且零挂起。两种模式均独立执行下文云端核销门禁，隔离项仍待审、待判或可能补跑时保留相关整批资源。

- **快慢判分分池与共享推理服务协调。** 将原单一判分线程池拆分为独立并发通道：`fast_grade`（本地确定性判分、隔离解释器判分与分析机批量数学判分）、`judge`（远程高延迟模型裁判）及 `fc_verify`（显式 FC 独立验证），确保百秒级模型裁判零阻塞确定性基准即时结算。当模型作答与模型裁判共享同一 `quota` 或服务路由时，支持联合服务并发上限（限制在途作答槽与并发裁判请求之和，或在作答满载期限制裁判并发度并在作答尾批自动放开）及基于首包等待的自适应退避：当实时轨迹监测到作答会话首包长等待集中上升或裁判出现网关 504/429 时，自动压降新增裁判并发，优先保障带墙钟时限的作答会话完成，待作答压力回落后全速消化待判队列。快照余量沿用调度的联合上限，预留率分母仍为原作答容量。

### 5. 全量配置化、脱敏可定位报错与外层通用层清理

- **解除环境、资源与模型档位硬编码及遗留命名清理。** 在 `config.json` 与 `schedule.json` 中将平台地址与账号身份、分析机连接与挂载根路径（支持显式路径或按 `~/MOUNTS.txt` 自动解析）、上海 FC/ACR 账号与仓库保护清单、外层微虚拟机 `resources`（`cpuMillis`、`memoryMiB`）与内层容器 `limits`（`cpu`、`memory_mib`，支持按数据集覆盖）、模型档案选择及 `thinking_level`（支持 `off` 至 `max` 全档位及按数据集覆盖）与 `sampling_params` 全面参数化，缺省值兼容现有 `eval-pre` 配置。提交侧在 `ABRA_MODELS_JSON` 中将 `thinkingLevelMap` 收敛至目标单档使 ACP 确定性命中该档位；外层 `AbraNext` 移除 `general/` 内的基准专属实现并统一子代理等扩展钩子的早期 `coding` 遗留命名，与编排侧 `audit.py` 一并改为按实验声明的动态资源规格、合法镜像摘要引用与目标思考档位逐项核验。按[冻结版 ACP 契约](https://github.com/spxix/AbraNext/blob/fbf51ea4ff8fc20256e8fa7804660456fd373f37/docs/acp-entry.md)和服务格式核验实际请求。显式关闭保留对应映射，只有已验证缺省即关闭的服务才接受无映射关闭。无法确认时拒绝标为 `off`。需回传思考的多轮请求同步核验历史回传。按 G2 响应指纹检查关闭档，明确非空思考按协议异常处理，其他档位允许单次缺失。
- **结构化脱敏报错。** 定义统一的公开错误类型，仅携带白名单非敏感上下文（错误码、阶段、数据集、题号、采样序号、Run UUID、配置字段名、HTTP 状态码及期望/实际枚举或哈希前缀），主动拦截任何凭据路径内容、URL 鉴权段与明文载荷；命令行入口直接输出可定位的校验失败原因，未知异常仅输出异常类型与源码模块行号。

## 基准协议锁定与回归范围

既有八项已接入基准（ArXivMath 151、Apex 2025 12、HLE-Diamond 1,000、AA-Omniscience-Public 300、GPQA Diamond 198、DeepSWE v1.1 113、OfficeQA Pro 文本版 133、AutomationBench v1.0.6 600）的发布方数据源哈希、提示模板、工具约束、评分程序与固定分母规则与 [Task-11 实施计划](../task-11-general-eval-refactor/plan.md#协议与固定分母) 保持逐字节一致。本次不额外引入新的外部基准数据集：客体工具与裁判协议的零核心侵入解耦，直接通过 `AutomationBench` 工具定义与状态桥接脚本从外层镜像下沉至 [benchmarks/automation/](../../general-rollout/benchmarks/automation/)、HLE 与 AA 裁判逻辑收敛至各自基准适配器、离线新基准目录接入单测，以及在线仅改配置切换思考档位与容器资源规格完成验收。

最终正式回归与 [Task-11 验收报告](../task-11-general-eval-refactor/report.md) 保持完全同口径，覆盖**七项默认后端共 2,309 题全量单次采样**（闭卷四项 `local` 1,463 题，其中数学两项与 HLE 输出上限 131,072 token、AA 262,144 token；工具三项默认 `DinD` 846 题，输出上限 262,144 token；作答使用 `ds41_metagross_tmp_router` 的 `deepseek-v4.1-flash-1017` `max` 思考，知识裁判使用同服务 `medium` 思考与温度 0），相对外部公开榜的采样次数、禁网环境及替代裁判差异与 Task-11 相同。显式 `FC` 后端仅执行三项工具各 1 题的小批兼容与核销验证，不重复运行全量。

## 安全、隔离与计分不变量

- **受限数据与凭据零泄漏。** 所有题库原文、参考答案、完整多轮导出轨迹集与各类密钥严格存放于 `.private/`（目录 `0700`、文件 `0600`）。终端、公开实验目录、回执、隔离记录与报告严禁打印或枚举全量题号清单、明文题面、未脱敏原始响应体或环境变量值；`profile --run` 核验仅在进程内存比对键名集合与非敏感模型摘要。
- **作答环境强隔离。** 作答容器默认清空平台模板全部预置 `env` 与 `secretEnv`；闭卷任务强制零工具且不创建内层沙盒；DinD 与 FC 客体容器全程禁网（`network=none` / `allowInternetAccess=false`），不得挂载参考答案、隐藏测试、评分脚本或外层凭据；同一样本重试或多采样按 `<dataset>/<case>/sample_<index>` 与 `<run_id>` 严格隔离目录，杜绝补丁或状态串味。
- **计分与受控恢复纪律。** 首次有效作答立即锁定，模型失分不重采。按协议处理拒答、提取失败、截断和步数上限。独立测试超时（退出码 `124`）仍计零。核验身份、产物完整性及奖励合法性后直接采用官方分数，测试明细、空补丁或应用状态与奖励的差异仅作诊断，不阻断派发、导出或核销。仅经证据确认属基础设施故障且无有效作答时允许在上限（最多 2 次）内受控补跑；外层作答原件完整、仅独立验证或模型裁判遇传输/环境故障时，严格按同一原件哈希重放判分。明确额度耗尽持久暂停共享该额度的新增请求，不影响独立额度与无模型确定性判分。
- **云端资源全批核验与零误删。** 显式 FC 模式继续保留创建前模板与标签完整快照；核销前须整批判分与审计结清，且零在途、待判、补跑及活跃实例引用。仅未提交项可由用户明确确认永久关闭并留痕。沿用[核销入口](../../general-rollout/core/reconcile.py)的同级批次与云端存量检查，随后执行全批归属预检，任一候选属受保护模板、预存资源、公开状态异常或仍在被引用时删除调用次数必须为 `0`，删除后分页回读确认核销且原版题目镜像摘要完好。

## 所需资源与关键风险控制

- **计算与存储预算。** 离线十万样本合成账本压测在本地与 `/SPXvePFS/` 临时目录完成，零模型调用。在线验收复用专享服务 `ds41_metagross_tmp_router`（`deepseek-v4.1-flash-1017`）与 `eval-pre` 账号（作答上限 128 槽、独立验证 16 槽）：G1～G3 定标、显式 FC 三题兼容、多档位/资源切换与单样本隔离演练合计控制在约 40～60 题次；G4 同题多采样专项控制在约 120～160 题次（含 Apex 12 题 $k=8$ 及工具/裁判代表题 $k=4$）；G5 默认后端七项全量正式回归固定 2,309 题（`sample=1`）。全量与专项完整轨迹经 `gzip` 分片写入 `.private/`，预计受限轨迹总占用约 0.5～1.5 GB。
- **风险与触发边界。** ① **外层预热启动阶段异常不可见风险**：在 `eval-pre` 容器启动前阶段若发生模块导入或配置契约错误，平台仅返回 `sandbox/start_failed` 且不落盘会话日志；必须在 G0 与镜像构建自检阶段以 UID 1001 跑通通用模式与默认模式单测后再提交线上。② **批次合并引入短时派发延迟风险**：合批窗口过大可能增加空闲槽时；窗口上限设为秒级短窗（默认不超过 15 秒），且在空闲槽达合批阈值或剩余待派题不足时立即放行，在 G5 对照 Task-11 核验待派阶段槽位预留率不退化。③ **共享服务外部未知背景流量**：客户端联合并发控制只能约束本实验作答与裁判的总压力；若观测到作答单跑期间首包等待仍异常升高，按观测日志如实区分本实验联合并发收益与上游共享池背景波动，不强设无依据的静态硬阈值。

## 由浅入深的验收门禁

线上逐级放行，后续阶段的离线准备、已完成样本的核验和报告整理可并行。G1 剩余 FC 独立任务并发执行，仍按归属整批核销。G2 三档同级目录并行，每档最多四槽，项内各自首题贯通后立即补位。G3 仅保留外部运行、模式切换、隔离与退避对照所需时序。G4 和 G5 按 128 个作答槽、16 个独立验证槽持续补位，作答与同服务裁判合计不超过 128，未确认和仍占资源的实例继续预留。

1. **G0 离线解耦清理、历史复算与十万级账本压测。**
   - `AbraNext` 独立分支通过 `typecheck`、`lint`、默认模式单测及 UID 1001 通用模式单测；用历史 1,437 次 `AutomationBench` 对象参数调用与异常夹具回放验证通用 `custom_tools` 桥接行为与原实现完全等价，并用离线模拟新基准目录单测验证新增自定义工具或模型裁判基准无需改动 `core/`、`backends/` 与外层源码。对动态挂载和导出做越界、链接逃逸、跨样本读取与验证材料泄漏负对照，均须拦截。
   - 用 Task-11（2,309 题）及历史冻结批次（3,353 题次）原件离线复算，复用冻结裁判输出和独立测试证据，核对分母、逐题分值、失败标签与异常统计 100% 一致，确认 `general-eval` 与 Task-11 旧账本只读兼容。
   - 在 1 万与 10 万样本合成账本上完成压测、随机阶段崩溃重启恢复单测与故障注入单测：验证纯标准库文件账本下任意时刻中断（含日志半行写入、检查点切换前后及在途裁判中断）重启后的幂等恢复与固定分母不变量、有界重试耗尽与系统性异常（鉴权/额度、贯通机会耗尽、近期隔离数达到阈值）熔断行为、原发故障与恢复结果在 `diagnostics` 中的完整留痕、单轮控制器增量调度耗时与总样本量解耦、多采样零重复复制输入文件、流式时间线内存有界、`Pass@k` 与组内方差计算准确、快慢判分池互不阻塞、`strict` 与 `sample` 双模式分流正确、FC 零误删预检及 `RolloutError` 脱敏可定位输出无任何敏感信息泄露。
   - 固定活跃量并扩大账号历史，分别测两种模式的每轮查询量和耗时。覆盖首屏外长期在途、新增外部 Run、未确认提交及重启，核对完整巡检时可见的在途无漏检、无重复派发或提前释放。注入首题孤立失败验证后续贯通，隔离项仍引用 FC 时断言整批删除调用为零。用替代环境、账号、挂载根和同名模型档案做离线配置贯通，核对归档归属与共享额度暂停范围。
2. **G1 新镜像云端定标、通用工具桥接与显式 FC 小批兼容核销。**
   - 推送 `AbraNext` 分支并在 `eval-pre` 完成镜像构建，核验 `linux/amd64` 架构、OCI `revision` 与非通用默认模式最小问答零回归。
   - 独立链路可并行贯通，已通过的定标不重复。验收覆盖闭卷多模态与统一裁判接口（HLE 含图题 1 题、AA 1 题）、分析机复用连接数学判分（ArXivMath 1 题）、DinD 正负对照与独立验证（DeepSWE 1 题）、经通用 `custom_tools` + `exports` 挂载运行的 `AutomationBench`（DinD 2 题，核对工具反馈与 `world_state.json` 导出评分），以及显式 FC 兼容小批（DeepSWE、OfficeQA 与 AutomationBench 各 1 题，结清后完成临时模板与派生标签删后回读零残留核销，后续不再跑 FC 全量）。同步核验受限轨迹与 AgenticFS 原始会话逐条对应。断开平台来源，仅凭导出包重建含图题输入和工具对话，核对提示、附件、调用、返回与分值。用离线父子会话夹具验证关联，缺失引用或内容篡改须拦截完整导出。
3. **G2 多思考档位与容器规格零代码切换验收。**
   - 先冻结并记录 `general-rollout/core/`、`general-rollout/backends/` 目录树摘要及 `AbraNext` 提交 SHA。
   - 在同一模型与冻结代码下，仅修改实验配置完成多思考档位（`off` / `medium` / `max`）与 DinD 容器资源规格（如 `2 CPU / 8 GiB` 与 `4 CPU / 12 GiB` 及配套外层微虚拟机规格）小批对比运行，通过回执、安装配置指纹、请求参数摘要与容器 cgroup 实测限额确认全部动态配置准确生效、通过协议审计且核心与外层零代码改动。含多轮工具回传正例与错误档位拦截对照，缺省语义未证实不得通过关闭档验收。
4. **G3 无人值守单样本隔离与同账号外部并行运行验收。**
   - 在同账号存在非同级目录活跃运行的条件下，实测验证 `strict` 模式按预期拦截新增派发，而 `sample` 模式仅跟踪本实验回执安全派发并结清，且不触碰外部运行。
   - 在混合快慢判分小批中注入受控单样本归档/协议异常与慢裁判长尾，验证 `sample` 模式仅将该异常样本移入 `quarantine/` 并逐次留痕记入异常统计、确定性基准经 `fast_grade` 即时结清、其余样本全部无人值守跑完。按时间线核对共享服务联合上限、拥塞时裁判退避与恢复、独立额度继续派发。对照验证 `strict` 模式仍准确阻断协议漂移。
5. **G4 同题多采样专项与成组统计验收。**
   - 运行跨闭卷数学、知识裁判与 DinD 工具的紧凑多采样专项批（含 Apex 12 题 $k=8$ 及代表性工具/裁判样本 $k=4$），验证按题共享只读输入与同 Run 附件去重上传，执行 `rollout export` 核验 `Pass@k`（$k \in \{1, 2, 4, 8\}$）、每题组内均值/方差分布及强化学习混合对比组筛选产出。
6. **G5 七项默认后端 2,309 题全量正式回归、完整轨迹导出与零残留收尾。**
   - 按与 Task-11 完全相同的题集、模型、输出预算与裁判协议（闭卷四项 `local` 1,463 题 + 工具三项 `DinD` 846 题，`sample=1`，开启快慢判分分池及作答与裁判共享服务协同控制）完成 **2,309 题全量正式运行**。
   - 执行 `rollout export` 导出全部 2,309 条受限带分完整轨迹，逐条核验多轮思考、工具入参/返回、环境产物摘要、终止原因与最终评分哈希链闭合且与 AgenticFS 原始会话一致。
   - 与 Task-11 正式批逐题配对（`report --baseline`），锁定[原正式单采](../task-11-general-eval-refactor/report.md)（工具 485/846，排除超时补跑替换，保留同原件裁判纠正），报告得分和失败分布变化。协议等价由冻结原件复算与线上审计判断。对照量化单轮控制器调度开销、单样本碎片 Run 占比、SSH 归档读取失败率、确定性判分积压峰值、共享服务首包长等待率与工具作答超时率的变化。Task-11 事件仅有快照和阶段记录，调度净耗时用同机同负载新旧控制器离线对照，单列在线观测。首包沿用请求至响应头口径，未收到响应头单列等待下界。两侧无法同口径还原的指标标缺测。
   - 完成全部运行终态结算与实时云资源盘点回读，确认零在途运行、零活跃临时沙盒、零待核销模板与派生标签，交付更新后的框架文档与 `report.md`。

## 执行进展与复现入口

**G0～G5 执行完毕。2,309 题全部判分、导出并核销。待派阶段作答槽预留率下降 0.38 个百分点，未达到该项不下降目标，详见[最终报告](report.md)。** [正式运行](../../abra-experiments/task-12-scalable-rollout/task12-formal/status.json)固定 2,309 题，七项独立首题并行，按原账本自动补位。[执行入口](../../abra-experiments/task-12-scalable-rollout/execute.py)用云解释器运行构建和独立验证对照，用主解释器准备各批。默认模式构建 Run 为 [5756158a-ac33-418e-9398-c92ab7333a40](../../abra-experiments/task-12-scalable-rollout/g1/51d375fdf470/default/runs/5756158a-ac33-418e-9398-c92ab7333a40/receipt.json)。

[镜像定标](../../abra-experiments/task-12-scalable-rollout/g1/51d375fdf470/build.json)通过默认模式算术回答、linux/amd64 与 OCI revision 核验，镜像摘要为 `sha256:a028a8ba0a04d2688e12cdbb4d67bc6bc2e5a77c91b4173048f943bb734dc304`。构建期间共享默认模板从 `baa8c604aaa569c6` 变为 `a486ee57fb972cb3`，[重新预检](../../abra-experiments/task-12-scalable-rollout/g1/51d375fdf470/profile-a486ee57fb972cb3.json)确认启动环境为空，需清除的 29 个普通变量和 24 个密钥变量名称一致。[闭卷定标](../../abra-experiments/task-12-scalable-rollout/task12-local/runtime.json)已按新模板完成三题判分、[带分导出及原会话核验](../../abra-experiments/task-12-scalable-rollout/task12-local/checks/)和[核销](../../abra-experiments/task-12-scalable-rollout/task12-local/retirement.json)。后续用 [finish.py](../../abra-experiments/task-12-scalable-rollout/finish.py)串联报告、导出、离线重建、源文件校验和核销。

[独立验证对照](../../abra-experiments/task-12-scalable-rollout/g1/51d375fdf470/)确认网络隔离、金标 1 分、空补丁 0 分。[DinD 三题](../../abra-experiments/task-12-scalable-rollout/task12-dind/report.json)全部结清，DeepSWE 独立验证得 1 分，AutomationBench 两份终态文件均成功导出，分别得 0 和 1 分。[轨迹核验](../../abra-experiments/task-12-scalable-rollout/task12-dind/checks/)覆盖 288 条工具返回，127 条助手消息中 126 条带思考，另一次工具调用未提供思考，保留缺失标记。显式 FC 三题的[归属账本](../../abra-experiments/task-12-scalable-rollout/task12-fc/resources/)按数据集记录。最后两题并行完成，三题均已评分并核对轨迹，[整批预检](../../abra-experiments/task-12-scalable-rollout/task12-fc/retirement-preflight.json)覆盖 9 个候选，三批[删后回读](../../abra-experiments/task-12-scalable-rollout/task12-fc/retirement.json)通过。

G2 三档各四题均已评分、核对源轨迹并核销。按 off、medium、max 顺序，实际请求分别为 44、64、50 次，带思考的响应为 0、64、50 次，工具返回为 87、201、186 条。逐请求错误档位对照均被拒绝。容器 cgroup 实测分别为 2 CPU / 8 GiB、4 CPU / 12 GiB、2 CPU / 8 GiB。已冻结[核心、后端与外层版本](../../abra-experiments/task-12-scalable-rollout/g2/versions.json)。[服务探针](../../abra-experiments/task-12-scalable-rollout/g2/service-1796642635.json)显示显式 `reasoning_effort=none` 未返回思考，单独指定 `thinking.type=disabled` 仍返回思考。用 [levels.py](../../abra-experiments/task-12-scalable-rollout/levels.py)逐档核验实际请求、工具回传与容器限额。

[正式批配对](../../abra-experiments/task-12-scalable-rollout/task12-formal/checks/paired-inputs.json)核对 2,309 题身份、参考、提示、镜像、日程及模型服务，差异限于 AutomationBench 的工具桥接文件和客体声明。[流水核验](../../abra-experiments/task-12-scalable-rollout/pipeline.py)按已落盘评分并行核对轨迹，整批导出后再次独立校验。

[G3 故障演练](../../abra-experiments/task-12-scalable-rollout/task12-mixed/exercise/verified.json)在原目录完成 strict → sample → strict 的生效记录。真实外部在途阻止严格派发，采集模式与其重叠运行。在注入的独立裁判预算暂停期间作答继续，注入的拥塞信号解除后约 92 秒恢复裁判并发，慢裁判期间另有一道确定性题即时结清。孤立异常保留在 20 题分母，首次结束为 19 份评分及一份隔离。严格模式重放拦截相同异常，撤除注入后只重放同一归档，20 题均已核销。独立演练目录两题亦已核销。

[G4 多采样](../../abra-experiments/task-12-scalable-rollout/task12-multi/runtime.json)已完成 22 组、136 题次并核销。[独立枚举与上传回放](../../abra-experiments/task-12-scalable-rollout/task12-multi/checks/groups.json)核对各组 Pass@k、均值和总体方差。正方差筛选得到 76 条轨迹。将原回执映射交给同版本 CLI 离线重放，352 个附件引用对应 69 次按内容去重的上传调用。用 [measure.py](../../abra-experiments/task-12-scalable-rollout/measure.py)旁录完整轮次与 SSH 批读取统计，G4 和 G5 共用该入口。

G5 在 1,673 题已评分时暂停控制器修复轨迹校验。AutomationBench 的 `sales-506` 在第 50 步触发上限，外层终止本轮并阻止后续工具执行，Pi 在第一条中止返回后追加空错误消息。原校验仅识别最后一条消息直接含调用的情况。[修复与原件重放](../../abra-experiments/task-12-scalable-rollout/recover_trace.py)仅允许有中断证据的末轮调用尾部缺返回，显式标记未执行，拒绝中间缺口。32 项框架测试通过。保留[原冻结清单、检查点与迁移记录](../../abra-experiments/task-12-scalable-rollout/task12-formal/recovery/)，新[运行快照](../../abra-experiments/task-12-scalable-rollout/task12-formal/runtime.json)仅变更 `core/trajectories.py`，题集、提交、评分及外层均不变。保留原始归档和相同终态文件，以原 UUID 重验后接续。逐轮观测见正式目录的 `cycles.jsonl`，分批核验回执见 `checks/stream/`。已用 [compare.py](../../abra-experiments/task-12-scalable-rollout/compare.py)复算同口径指标，用云解释器运行 [inventory.py](../../abra-experiments/task-12-scalable-rollout/inventory.py) 的 final 入口[回读账号和本任务全部资源](../../abra-experiments/task-12-scalable-rollout/g5/final-inventory.json)。

[接手盘点](../../abra-experiments/task-12-scalable-rollout/g0/inventory.json)核实账号、历史在途与上海 FC、ACR 存量。使用云解释器导入 Task-11 的 `status.snapshot()`，只写本任务证据。

[只读探针](../../abra-experiments/task-12-scalable-rollout/inventory_probe.py)用登录会话复用 HTTPS 连接。[两轮盘点](../../abra-experiments/task-12-scalable-rollout/g0/order.json)各读 101 页、5,010 个唯一 Run，约 10.3 秒，摘要相同。100 个分页边界中有 95 个前后时间范围重叠。CLI 0.1.14 只传分页游标，九种候选筛选请求均返回 400。现有证据不足以保证按启动时间或首个已知 UUID 截断时不漏新运行。按用户确认的约束采用上文分模式巡检。

外层已推送并回读分支提交 `51d375fdf470e4246e31d0e7f3a71f75431190a1` 的[源码树验收](../../abra-experiments/task-12-scalable-rollout/g0/outer-a9a02b7c0eba.json)通过类型检查、lint、270 项测试及 UID 1001 下的 39 项通用模式测试。复现入口为 [check_outer.sh](../../abra-experiments/task-12-scalable-rollout/check_outer.sh)。

[历史复算入口](../../abra-experiments/task-12-scalable-rollout/replay_gate.py)复用 Task-11 的只读对照逻辑，按基准运行，AutomationBench 使用独立解释器，工具回放用云解释器传入 `tools`。[工具回放](../../abra-experiments/task-12-scalable-rollout/g0/history/automation-pi.json)核对 1,437 次对象调用，四组异常夹具的响应与状态均一致。[异常对照](../../abra-experiments/task-12-scalable-rollout/g0/diagnostics.json)按原时间窗复用 Task-11 的首包证据，2,309 题逐项标记及时间线一致。

[规模验证入口](../../abra-experiments/task-12-scalable-rollout/scale_gate.py)分别以 `history` 和 `scale` 运行。[选题压测](../../abra-experiments/task-12-scalable-rollout/g0/scale.json)在共享盘上从一万扩至十万样本，队列选题中位数为 2.68 和 2.70 微秒。[完整循环对照](../../abra-experiments/task-12-scalable-rollout/g0/cycles.json)用同一台机器、模拟平台和虚拟样本文件查询，保留实际控制器与状态写盘。十万样本、五万历史 Run 下，去掉启动轮后 Task-11 中位 1.313 秒，严格模式 2.98 毫秒，采集模式 3.26 毫秒。九轮均保留首屏外在途槽位，账号全扫分别为 9、1、0 次。线上后台巡检另计。

[离线汇总](../../abra-experiments/task-12-scalable-rollout/g0/offline.json)记录 30 项框架测试、4 项 FC 测试及证据摘要。Task-11 的 2,309 题与历史 3,353 题次（Task-8 2,309、Task-10 正式 846、GPQA 198）逐题匹配。额外核对的 AutomationBench 首次 600 条不重复计入历史分母。


正式批收尾时通过 33 项框架测试和 4 项 FC 测试。按环境、租户和 owner 从分析机挂载清单自动解析的路径与本次显式挂载一致，见[解析验收](../../abra-experiments/task-12-scalable-rollout/g5/mount.json)。该辅助入口在冻结前运行，本次线上批次使用原有路径。正式批的原始与续跑清单仅轨迹校验文件摘要不同，核对结果见[补充证据](../../abra-experiments/task-12-scalable-rollout/g5/details.json)。各批次运行身份、轨迹导出与复算命令见[实验入口](../../abra-experiments/task-12-scalable-rollout/README.md)。

### 2026-12-08 最终整改验收

五项整改通过离线验收，操作口径见[框架说明](../../general-rollout/README.md#模式切换和恢复)。在 `general-rollout/` 按[测试入口](../../general-rollout/README.md#基准扩展与测试)运行，框架 40 项、FC 4 项全部通过。[控制器回归](../../general-rollout/tests/test_run.py)覆盖奖励冲突、终态额度、独立重试、关闭档、交错完成、跨项补位、同项验证与共享余量。[进度回归](../../general-rollout/tests/test_scale.py)覆盖边界、去重、检查点恢复、持续挂起和人工解除。[时间线回归](../../general-rollout/tests/test_limits.py)核对余量与预留率分母。复核按 G3 原件重放流程验证移出隔离后可重新结算，保持原评分流格式。历史缺少统一顺序的隔离批次不推算近期比例。

本地框架位于 `/SPXvePFS/users/wndai/abra-rollout/general-rollout`，所在工作区无 Git 分支或提交。整改版源码与测试摘要为 `627814e49c999e423a09c59447b7dd5bb793e0b7cfab02496ff552244c0f2f85`。复核时将入口 `rollout` 与 `core、backends、benchmarks、configs、tests` 下全部 Python 文件按相对路径以 C 顺序排序，对逐文件 `sha256sum` 输出再取 SHA-256。正式批仍以[历史运行快照](../../abra-experiments/task-12-scalable-rollout/task12-formal/runtime.json)复现。此次未修改外层、构建镜像、提交作业或改写冻结证据。
