# Task-25　实验协议与执行记录

[需求](brief.md)　[实验目录](../../abra-experiments/task-25-genv1-harness/)　[历史基线](../task-20-deepseek-1214-genv1/report.md)　[失分归因](../task-21-genv1-regression/report.md)　[时机对照](../task-22-genv1-compact/report.md)

## 旧配置已停止

**旧配置不再派发。** 原版 1214 + AGY 首轮得分 **45/76（59.21%）**，另 37 题的补测全部取消，未计分。[补测核销](#旧配置补测核销)单列取消证据。原 GenV1 和新模型 GenV1-GenBioV1 的结果须分开统计。

## GenV1-GenBioV1 横评

**本轮已按用户指示停止，禁止恢复派发。** 2026-12-20 09:04 UTC 接手，14:06 UTC 取消原定 12 小时目标与全量补齐要求。七列各 113 题，原版 Pi 复用 92/113。保留 149 份有效作答，642 题缺测。[停测报告](aligned.md)与[交互页面](aligned.html)独立记录本轮结果，Task-23 首轮、补测与原 GenV1 只作历史对照。

### 计划阻断项

旧方案以同一窗口参数代替实际阈值，调度又允许单个服务借满总额度。另查到 DSH 提示里出现外层临时目录，AGY 暴露了超出单代理离线条件的工具且摘要预算被改写。新方案先校准四个实际决策边界，再按路由核查首题的交付和判分。每列放量前核对完整审查结果。后续一旦出现接入异常，隔离相应链路，其他已验收列继续。

[AbraNext PR #565](https://github.com/spxix/AbraNext/pull/565) 的合并提交为 `e99e7dbb99dc950f61cc5abe6d7c08535f2264da`。400K 是训练序列上限。320,000 与单轮 65,536 合计 385,536，余 14,464 给跨词表膨胀。Pi 的 16,384 是窗口内压缩预留。统一目标是各程序估计当前上下文超过 303,616 时触发，最近的工具观测也会占用上下文。每套程序继续使用自己的估算、可切分范围、摘要提示和保留段。按临界值前后是否发出摘要请求、摘要是否进入下一次请求验收，真实轨迹另报触发前后 token 和超出幅度。

| 程序 | 旧边界 | 本轮对齐方式 | 保留的原生行为 |
|---|---:|---|---|
| Pi 1.0.0 | 303,616 | 沿用 320,000，严格大于窗口减预留 | 近期保留 20,000，分段和更新摘要分别限 8,192 和 13,107 |
| DSH SDK 0.3.0rc2 | 188,928 | 总容量 385,536，扣输出 65,536 和预留 16,383，首次触发整数 303,617 | 保留输入预算的 16%，保护工具对，SDK 按余量收窄单次请求，上限 65,536，持久 Bash |
| mini 3.1.0 | 288,000 | 320,000 输入窗口内调高比例，整数估算从 303,617 起触发 | 保留系统和任务，摘要上限 65,536，独立子 shell，默认 30 秒命令时限与结束标记 |
| AGY 1.6.1 | 约 254,000 | 含回复的窗口 369,152，按两种工具输出长度实测相邻边界 | 黑盒计量，延续摘要上限 16,384，保留本地命令、文件与计划工具 |

### 编码实现备忘（不改 plan）

[合成测试](../../abra-experiments/task-25-genv1-harness/aligned/calibrate.py)和[评测入口](../../abra-experiments/task-25-genv1-harness/aligned/study.py)负责检查目录提示、思考回传、工具往返、压缩续答和独立验证。AGY 的计量增量通过黑盒测量，真实任务不按固定常数校正。外层与脚本测试保留实际版本和哈希。

### 对照及验收

题池沿用 [Task-22](../task-22-genv1-compact/plan.md) DeepSWE v1.1 子集，SHA-256 为 `ad3cf72f0229d794c172f1071408c2ff3e7fd1c94e05dba63473de9f05d77b19`。逐题核对清单、任务指纹、镜像、基线提交、工作用户及禁网设置。作答只给任务及允许材料，向模型的请求固定 max、默认采样、65,536 输出上限和所选模型。DSH 工作目录绑定到题容器，mini 沿用原生通用任务模板，AGY 限于单代理离线环境，保留六个本地工具。私有服务、一次采样、原生工具和提交约束不同于公开榜。

每列首题并发 1 验收，按需用同列下一题验证非空交付。复用已定标独立评分，作答 10,800 秒，只导出已提交改动，干净同版 DinD 容器独立验证 1,800 秒。核对测试转绿与回归保持、归档哈希、原判复算和清理。未知终止和证据冲突待审。保留首次作答，错误、拒答、截断、空补丁、应用失败及严格作答超时计 0。确证基础设施异常每阶段至多补两次，完整补丁只重放验证。分母固定 113，缺测与审计未决单列。

按服务最近五分钟的响应头等待、长请求每秒输出、总吞吐、未返回请求和错误调节新增作答。由低并发起步，用扩量前后可比窗口判断收益，拥塞先停补位，回落后再评价。用量不全时保留缺测。共享 128 作答、8 验证上限，账号上限 256 作答和 272 沙盒。作答在各服务内按 Pi、DSH、mini、AGY 及题序补位，验证独立派发。摘要研究也计入服务负载，优先让位给作答。按时间加权核算保留、排队、可见运行、可用和空闲原因。明确额度耗尽持久暂停相同额度，继续收集与判分。

按题配对比较原版减新模型的分差与 Pi 分差，拆开原版和新模型的绝对变化。按题整组重抽给出区间。分解超时、漏交和有补丁但实现失败，核对两者均交付的同题与反例。原版 Pi 来自不同时段，结合服务等待与超时敏感性解释。旧 GenV1 仅在同协议 Pi 上直接比较，其他历史分数同时受阈值和接入变化影响。

复用[冻结的 50 个压缩状态](../../abra-experiments/task-25-genv1-harness/states.json)，以历史请求内容、输入量、摘要模板和预算哈希锁定两份已有候选，新模型每状态只生成一次。匿名交换顺序，以合成对照验收事实、下一步和提交判断，区分裁判偏好、截断及未判。对新 Pi 全部真实压缩核验前后修改、测试、提交、可见信息和重复探索。其他程序将原生摘要调用和后继历史变化同得分关联，区分模型行为与接入限制。按压缩发生分层只作描述。

### 版本与执行

编排仓库 `/SPXvePFS/users/wndai/abra-rollout` 使用 main，接手基线 `6e2e6bf06243557701ccf0616738607b74d55e5c`，调度入口 `3bee7ee94a34e433801422073e0041345cdd9097`。Pi 使用 Task-23 已验收提交 `257a67623ee1cbf0bb98f15806075146bbacda28`。外层 `/SPXvePFS/users/wndai/.codex/worktrees/task-25-genv1-harness/AbraNext` 复用 `codex/task-25-genv1-harness`，原分支派生自 Pi 版本，本轮从 `5def5dddaad989773d5c386b687edc50d1369c4d` 修改，运行代码为 `a34e711f7be187fe3d2202b48d4140223d1c3ffc`，调整镜像依赖后推送并回读 `5b4a920c6a0bffe0b62b6dcd7cebb8c12a836e7a`。

09:10 UTC 两个开发入口实答、eval-pre 身份、模板净化和[账户存量](../../abra-experiments/task-25-genv1-harness/aligned/checks/inventory-2026-12-20T091000.json)通过。[新 Pi 首题](../../abra-experiments/task-25-genv1-harness/aligned/t25-aligned-pi/checks/bio/launch.json)启动，已观察到工具调用与服务返回。新旧配置的镜像、清单和 Run 分开保留。

09:16 UTC 外层 280 项测试、类型检查和 lint 通过。[临界实测](../../abra-experiments/task-25-genv1-harness/aligned/checks/calibration.json)直接调用 Pi 决策函数，另用固定动作、模拟服务用量和真实 SDK 或 CLI 检查两模型的工具往返、思考回传、摘要预算及写入后的下一轮。DSH 工具增量为 18，mini 为 26。AGY 10 字符和 128 字符回执对应的推断增量为 24 和 63。把该步增量计入后，四套程序在 303,616 继续，在 303,617 压缩。AGY 的增量是窗口差额与边界观测之差，不能独立读出其内部计数器。DSH 需有可移出的早期内容，且新摘要比移出内容短才能安装。[首个构建](../../abra-experiments/task-25-genv1-harness/aligned/build-failures/0a161ad5-ad5e-4ffb-9093-980e6559720d/checks/terminal.json)三次下载 AGY 均在 300 秒超时，已核销。仅改 Dockerfile，从历史镜像 `sha256:c0944630441bce95f093943291cfc8a1cf7661ac68db9d4eb2240cf1fb2f2ae6` 拷贝 AGY 可执行文件，校验版本和二进制 SHA-256。[两种模型的边界复测](../../abra-experiments/task-25-genv1-harness/aligned/checks/revalidation.json)与首轮逐项相同。09:47 UTC 以 `c9138d57-92f0-402c-84bf-df78bf8ecd62` [重新构建](../../abra-experiments/task-25-genv1-harness/aligned/native-build/)。

[新 Pi 首题](../../abra-experiments/task-25-genv1-harness/aligned/t25-aligned-pi/checks/bio/pilot.json)于 09:32 UTC 完成长链路验收，原先失败的测试通过 20/20，回归通过 3/3。首请求与 Task-23 同题一致，完成 71 轮、119 次工具调用，核验 2,485 处历史思考回传。作答 1,096 秒，普通模型请求共 653 秒。作答及独立验证的身份、归档、判分复算和清理均已核对。

[摘要对照](../../abra-experiments/task-25-genv1-harness/aligned/pairs/)按原 50 题、原事件和实际压缩输入匹配，模型请求输入为 40,326～303,947 token。触发时的上下文长度另取压缩条目的计数，上一轮回包没有包括随后的工具返回。摘要正常结束分别为新模型 50/50、原版 48/50、原 GenV1 46/50，其余为长度截断。评审只接收原摘要程序看到的历史及匿名候选，截断按无可用摘要处理。原版在[正序](../../abra-experiments/task-25-genv1-harness/aligned/checks/kd-judge-0.json)、[逆序](../../abra-experiments/task-25-genv1-harness/aligned/checks/kd-judge-1.json)和[单份对照](../../abra-experiments/task-25-genv1-harness/aligned/checks/kd-single.json)均识别出完整、空白及矛盾摘要。新模型将完整和空白候选的评分对调，单份判读也有一项解析失败，故不用作裁判。原版兼作参评模型，需同时检查机械指标、顺序敏感性和真实行为。

[逐题核查程序](../../abra-experiments/task-25-genv1-harness/aligned/baselines.py)和[调度器](../../abra-experiments/task-25-genv1-harness/aligned/pace.py)版本为 `b3f62ae254d7dc2c8508fba15b90d3d9ee946e16`。复核 339 份 Pi 归档，同题材料、初始状态、执行配额、压缩设置和首请求去掉模型名后逐项相同。按每题至少输出 500 token 的请求先取速度中位数，再对有记录的题取中位数。Task-23 首轮 43/113，37 题超时，27.76 token/s，原版为 62.09，原 GenV1 为 94.41。报告中区分首轮与补测口径。

### 真实请求与放量

[原生程序镜像](../../abra-experiments/task-25-genv1-harness/aligned/native-build/build.json)通过构建、算术实答和回读，Docker 镜像摘要为 `sha256:2aeb071b4a2d3e3ad88c48e8c40e7dd690a60fe306f8cc2724262a6398971c09`，主仓配置基线为 `6a71c5936d455dcad6c3d4e3ac02f05af075f82e`。10:08 UTC 六列均以首题并发 1 启动。七列材料及顺序各自只有一种摘要，独立清单包含批次身份，哈希各异。历史原版 Pi 的 113 份作答分布于 71 个 Run，各自 Session 和 Task 唯一。本轮作答和验证按一次一题隔离。

[首请求和思考回传](../../abra-experiments/task-25-genv1-harness/aligned/inspect_wire.py)已从会话读取并核对。原版与新模型在 [DSH](../../abra-experiments/task-25-genv1-harness/aligned/checks/dsh-wire.json) 首轮均为 1,021 token，在 [mini](../../abra-experiments/task-25-genv1-harness/aligned/checks/mini-wire.json) 均为 1,549，同程序正文和工具一致。[AGY](../../abra-experiments/task-25-genv1-harness/aligned/checks/agy-wire.json) 为 8,923 和 8,893，工具一致，运行标识、日期和路径归一后正文相同。各组首轮均回传思考，输出限额 65,536，未改写采样温度。首轮输入跨程序保留原生差异。

10:14 UTC 七列首请求检查齐全。新模型先以总并发 10 补入已验收的 Pi。原版三列首请求从发出至收到响应头分别为 179、302、203 秒，先停止追加。每列必须分别完成[作答及判分验收](../../abra-experiments/task-25-genv1-harness/aligned/verify.py)，无需等待对侧同题计分。每次调速保留旧额度直至控制器确认释放。压缩评审与作答共享原版服务，另留两个名额。

### 长历史校验与 DSH 故障分流

首轮验收只检验了服务上报 token 跨界时的压缩分支。DSH 使用的 Pi AI 1.10.0 在发请求前还会用重放消息字符数估算占用。DSH 的重放对象不带历史用量，估算器按每条消息 3.5 个 UTF-16 单元折合 1 token，向上取整。它先保留 15% 余量，估算量到 278,261 时，分给输出的额度首次小于 65,536。该计算独立于 SDK 的压缩决策。外层把上限误作常数，拒绝了尚未发往服务的请求，不能把这类中断当作模型主动放弃。

12:14 UTC 暂停两列 DSH 新增派发，其他列继续。外层修复提交 `14c28a266074dabef3fd5c58a472c77c9f3cb434` 已推送并回读，保留 SDK 原生下调行为，未改提示、工具、压缩预留和交付协议。以 `3b9f08f3-3026-4cd9-a94e-decd2d448580` 构建独立镜像。[长历史复现](../../abra-experiments/task-25-genv1-harness/aligned/pressure.py)对两个模型标识分别跑 56、57 次请求，消息序列化大小均超过 1 MB。两侧最低额度分别为 46,257 和 46,280。计入工具增量后，303,616 不压缩，303,617 确认摘要已进入下一轮。其余程序及原邻界矩阵与修复前一致。[测试数据](../../abra-experiments/task-25-genv1-harness/aligned/checks/pressure.json)保留逐次预算及源码哈希。

主仓 `1b4a5533b12da354c42412ed80872aad857f6590` 固定[中断复核](../../abra-experiments/task-25-genv1-harness/aligned/pressure_faults.py)、[续跑](../../abra-experiments/task-25-genv1-harness/aligned/continuation.py)、[核销](../../abra-experiments/task-25-genv1-harness/aligned/resume_checks.py)与[并发调节](../../abra-experiments/task-25-genv1-harness/aligned/coordinate.py)。逐笔核对回包为工具调用、请求与响应配平、HTTP 200、外层断言异常、无截断或超时、制品哈希与平台清理。缺失末次工具输出时，单列可见历史已跨下调边界和需结合工具类型、既往长度及同批一致错误判断的记录。后者标明不能反算精确额度。最先出现的一笔曾按空补丁复算，保留初判及修订依据。已提交补丁直接送验。仅在接入层中断且未形成有效交付时，按原题序并入未派发清单。原账本归零并回读后切换，修复批先放一题。每个模型两批有效作答的交集须为空，并集须与 113 题逐一相同。

原版 mini 与 AGY 首题均独立判为 1 分，用时 134.8 和 135.9 分钟，响应头等待中位数达 40.7 和 54.6 秒。新模型同题分别用时 12.0 和 12.4 分钟。已核对[备用服务探针](../../abra-experiments/task-25-genv1-harness/aligned/checks/suwen/result.json)，返回模型标识与原版不符，保持 Task-20 原版路由。12:29 UTC 新模型在总并发 50 下多个五分钟窗口的等待中位数低于一秒，试探上限 60。低并发导致样本不足时，只有观察到成功长流、低等待且无错误后才试增一个名额。

### 服务中断与续跑

新模型 12:58 UTC 起多路断流，12:59 UTC 暂停新增，保留 146 份有效作答。[独立探测](../../abra-experiments/task-25-genv1-harness/aligned/checks/outage/)和沙盒均观测到 HTTP 503，未确认服务是否释放。原版 DSH 首题用时 176.3 分钟，修复测试 20/20、回归 3/3。三列原版首题均已核验。

| 新模型 | 首批派发 | 保留 | 接入中断 | 服务中断 | 尚未派发 | 缺测 |
|---|---:|---:|---:|---:|---:|---:|
| [Pi](../../abra-experiments/task-25-genv1-harness/aligned/t25-aligned-pi/checks/bio/readback.json) | 113 | 107 | 0 | 6 | 0 | 6 |
| [DSH](../../abra-experiments/task-25-genv1-harness/aligned/t25-aligned-dsh/checks/bio/readback.json) | 40 | 16 | 22 | 2 | 73 | 97 |
| [mini](../../abra-experiments/task-25-genv1-harness/aligned/t25-aligned-mini/checks/bio/readback.json) | 97 | 22 | 0 | 75 | 16 | 91 |
| [AGY](../../abra-experiments/task-25-genv1-harness/aligned/t25-aligned-agy/checks/bio/readback.json) | 30 | 1 | 0 | 29 | 83 | 112 |

[中断核验](../../abra-experiments/task-25-genv1-harness/aligned/outage.py)确认 106 次 503，另 6 次在首条流式事件后异常终止。全部 112 次均无已提交补丁。DSH 的 22 次接入中断有 17 次仅用可见消息即可复现额度下降，另 5 次末次工具输出未落盘，按断言、未请求即中断、末次调用类型和既往输出规模复核。首批 280 个作答 Run 与 136 个验证 Run 均已按身份核验终态和清理。中断不进有效分数，各组分母不变，原先保留的正常失分没有进入续跑清单。

主仓 `d5df75e58b9945a30ab2b01eaedebda64cd674b2` 固定原账本与中断证据，续跑清单采用 `4cc0839e523b7a5b676a0c9d5b7c285209fc78c1` 的[补集核对](../../abra-experiments/task-25-genv1-harness/aligned/continuation.py)。每列原题序与清单摘要在各自的 `t25-resume-<程序>-<模型>/checks/<模型>/alignment.json`。新 Pi 沿用原版 Pi 提交，其他续跑复用[修复镜像](../../abra-experiments/task-25-genv1-harness/aligned/pressure-build/build.json) `sha256:d3b44d3d1e9caeadec6eaec8b5754a71b28b84488c9fe9398bb19b51100b0be4`，mini 与 AGY 的行为及边界矩阵未变。原版 DSH 修复批派发一题，停测时取消。四列新模型续跑均未派题。

### 停测核销

14:06 UTC 两路作答额度设为零，停止评审、探测和补测，按[回执与会话](../../abra-experiments/task-25-genv1-harness/aligned/checks/owner-stop/request.json)确认原版 DSH 一题、mini 两题的在途归属后取消。14:09 UTC 三笔均已回读清理完成并释放本地额度。原控制器暂停时的状态文件保留为历史证据，终态以[按运行核对](../../abra-experiments/task-25-genv1-harness/aligned/checks/owner-stop/all-runs.json)和[资源快照](../../abra-experiments/task-25-genv1-harness/aligned/checks/owner-stop/inventory.json)为准。14:10:58 UTC 核对九个目录、429 个终态运行、零活跃沙盒、零待清理资源，预存模板未变。

主仓 `b4c7f554caf5aef41532a9f27d38158cb1b1a791` 保存[终止核对程序](../../abra-experiments/task-25-genv1-harness/aligned/stopped.py)、[配对统计](../../abra-experiments/task-25-genv1-harness/aligned/patterns.py)、[脱敏结果](../../abra-experiments/task-25-genv1-harness/aligned/results/stopped.json)和[页面生成程序](../../abra-experiments/task-25-genv1-harness/aligned/publish.py)。发布页面直接读取冻结记录。12 小时目标、故障续跑与完整横评门禁只适用于停止前的原方案。

## 历史首轮范围

首轮执行窗口为 2026-12-19 17:54 至 12-20 05:54 UTC，优先完整回收三组 P0。留出最后一题 10,800 秒作答、1,800 秒验证及归档收尾时间。根据首题与实测吞吐调整 P1 投入。未通过隔离、协议与正负对照验证的路径不扩跑。

## 对照与评判

- 对五组各 113 条 DeepSWE 会话按 Task-21、22 留存的 owner、任务、源文件哈希和压缩位置核验。把模型生成正文、Pi 拼接的历史和文件清单、最近保留消息、下一次请求分开。按首次与后续压缩统计提交义务、修改、测试、下一步和错误。以工具结果与当时可见的信息核实，区分信息未输入、输入后丢失和可见但行为偏离。用同参同内容、位置、编辑及测试反馈识别重复读取，避免将所有重读判为无效。
- 以模型输出前已冻结的历史为抽样框，按组别、压缩序号与原轨迹结局分层。同一状态复用 Pi 1.0.0 的切点、上下文序列化、模板、上一次真实摘要及预算，两模型同用 max，每状态各采一次。按状态配对分析可核实事实覆盖和错报，区分描述性指标与语义判断。抽样为机制覆盖设计，不直接推算自然发生率。
- 主干预沿用 Task-20 原始 GenV1 协议，固定 Pi 的 320,000 窗口、303,616 触发线、20,000 近期保留、默认采样、思考回传、单轮 65,536 上限和工具。只在 Pi 摘要调用切换原版 1214，核对请求指纹与实际落盘摘要。按每次实际写入前的记录逐个重建摘要输入，额外请求单列。所有原题都进入分母。用配对胜负、差值及按题重采样区间比较 51/113。按原批是否压缩作辅助分层，避免以干预后的行为选题。
- 新 Harness 各自验证发行版本、原生提示和工具、兼容服务、凭据隔离与补丁导出。按同一批题上原版减 GenV1 的分差对比 Pi 的 41 题差值，分开报告绝对变化、交付与实现，单次采样不作确定性因果归因。

## 评测和资源

复用 Task-22 子集摘要 `ad3cf72f0229d794c172f1071408c2ff3e7fd1c94e05dba63473de9f05d77b19`，逐题比对原始清单绑定。每列分母固定 113。沿用已定标的 DeepSWE 独立验证，只导出已提交差异，干净同版 DinD 容器运行隐藏测试。单采、私有服务和工具条件与外部榜单分开。保留首次有效作答，空补丁、错答、应用失败及长度截断计零，未知或缺测单列。已核实基础设施异常每阶段至多补两次，已有完整补丁只重放判分。判分后复核身份和资源归属，不清理历史存量。

复用通用框架的文件锁、UUID 预登记、共享额度暂停和回执恢复。在 eval-pre 核验 rollout-01、模板净化、镜像、在途及 FC 存量。跨任务核对保留量，独立模型服务分别观测，单任务沿用 128 作答与 8 验证，全账号遵守框架 256 作答和 272 沙盒上界。并发 1 先做 1 至 3 题，核验归档、补丁、复判及清理，再按实测余量放量。分析机按原路径读取，不落明文，不执行历史动作。

## 版本与验收

编排仓库 /SPXvePFS/users/wndai/abra-rollout 使用 main，起点 eedcbe26a37203f666cc6bde3bccff73c2326d13。外层 /SPXvePFS/users/wndai/.codex/worktrees/task-25-genv1-harness/AbraNext 使用 codex/task-25-genv1-harness，从 257a67623ee1cbf0bb98f15806075146bbacda28 派生，摘要路由已推送并回读 1833f1ddabb2c27c5bb9b6b199f8d1a12cb54ff1。Node 24.22.3 与 Abra CLI 0.1.14。两服务开发入口流式短答均通过，外层通用测试 49 项通过，另用合成响应核对摘要路由、认证、max 和 13,107 上限。

## 证据与批次

历史审计按任务与切点核对 565 条轨迹的归档哈希。每次只取 Pi 实际生成的正文，另算文件后缀和保留段。成功 edit / write 的文件名若在此后新增段的完整记录里都未出现，用它追踪无新提示下的延续。文件名只是定位信号。测试计数只对照工具输出中可见的部分，不把漏写数字等同于忘记测试。重复读采用 Task-21 的工具参数和返回双重匹配，进一步核对修改位置和编辑所需原文。

同历史集冻结 50 个不同题，五组各十题，每组按首压六题、更新四题抽取，每层原轨迹通过与未通过各半。唯一变化是摘要端点与模型，比较两臂实际输入 token 与历史记录。首压用分段模板和 8,192 上限，后续用更新模板和 13,107 上限。生成结束为 length 时 Pi 拒绝安装，按无可用摘要记录。既有会话确实写入的空正文单独计数。

语义检查给原版 1214 同一段摘要输入和匿名候选，不给后续动作及分数。目标、工程状态、验证、下一步和提交分别取 0 至 2 分，来源无依据的项目单列。事实矛盾要求候选和来源两处引文可定位。配对样本调换顺序复核。优先采用通过正确、空白和虚构三种合成对照的 medium 设置。原版同时参与对照与裁判，以客观锚点和实际独立测试交叉检验。裁判截断、条数错误和缺字段均记为缺测，不改变原始候选。

Pi 组编排提交 50f823459cc57126c2ea5cc1f7942ed2745d0656，外层镜像 sha256 为 fe95fcbc83bec2a73730690b72e7c8f48de2b18bb06582992efb78b40e663efb。首题真实压缩一次并继续作答，独立判分和归档复判均通过，18:33 UTC 扩至全量。[首题回执](../../abra-experiments/task-25-genv1-harness/t25-swap/checks/pilot.json)与[摘要记录](../../abra-experiments/task-25-genv1-harness/t25-swap/checks/journal.json)固定作答、验证和摘要请求身份。

DSH 采用 deepseek-harness-sdk 0.3.0rc2 的 sdk-minimal，使用持久 Bash 和原生模型插件，关闭遥测与图像工具。mini-SWE-agent 3.1.0 采用 DefaultAgent、mini.yaml、DockerEnvironment 及其动作和观察格式。选用保留仓库提交的通用任务配置，SWE-bench 配置的交付方式会改写本任务的提交要求。两者使用同一独立 DinD 题容器，外层仅负责模型传输、取证、超时和导出。统一 3 小时，mini 关闭独立费用上限。SDK 接入在外层提交 3620d74107686f5af99179d7e4eb1d9cec2c8767，编排提交 7a91fc9dd2adc3141a4bb5e13882db40ff64e624。

## 原生链路的入场核对

DSH、mini 共用 [SDK 镜像](../../abra-experiments/task-25-genv1-harness/native-build/build.json)，两组各两列均锁定 113 题。启动控制器版本为 dc09f810047d5e59444324cba35609e0d7f29170。通用准备入口对所有任务要求共享 FC 环境无存量实例，实测当时有 10 个，全部使用起始快照中已有的模板。本任务清单仅含 DinD，镜像同步作业为零。为此在准备前按框架格式保留完整 FC 存量快照与摘要，不触发同步和删除。核销分别检查本批 DinD 关闭、平台终态及 FC 调用次数，共享存量另列。[DSH 存量](../../abra-experiments/task-25-genv1-harness/t25-dsh/checks/inventory-base.json)和 [mini 存量](../../abra-experiments/task-25-genv1-harness/t25-mini/checks/inventory-base.json)给出时间与指纹。

AGY 的 [CLI 设置](https://antigravity.google/schemas/v1/settings.json)与本机模拟请求均指向 Gemini 格式的自定义模型。使用官方安装清单中 SHA-512 锁定的 1.6.1，CLI 和工具运行在原任务容器内，经只面向模型请求的标准输入输出通道到外层。题容器网络仍关闭，仅接收回环服务的临时占位密钥。外层保管真实认证，转为同服务的 OpenAI 请求，保留原始工具定义和观测，并按 CLI 回传的 thoughtSignature 定位此前的原模型消息。统一 max 由最外层模型适配器校验。外层提交 02d17eb4dda57af0a26239e86bdab744d76c8d5e 已推送回读，280 项原有测试通过。[受控双轮测试](../../abra-experiments/task-25-genv1-harness/checks/agy-fixture.json)核对两路模型配置的工具执行和思考回传。两列分别以真实任务验收。

语义盲审采用两种读法。主读法在历史审计时逐条判读，同状态对照时匿名成对并交换顺序。截断或数组条数不符均保留缺测。第二读法使用通用评测的 minimal、温度 0 和 32,768 上限，逐条判读无主结果的历史摘要，另对全部新摘要独立复核，保留两套记录。两种读法均用正确、空白、错称测试与提交均已完成的合成对照校准。另让 GenV1 以相同 medium 档和预算做[交叉判读](../../abra-experiments/task-25-genv1-harness/cross_read.py)，两种顺序均通过合成对照。逐请求核验其匿名输入指纹与主审一致，同时比较完全相同的可判读顺序，检查自偏好与位置偏差。可定位引文只证明两端原文存在，矛盾结论仍属裁判判断。重读的对照窗取同一切点前后各五次同类调用，固定参照为两窗之前且实际已移出的记录。区间按题整组重抽 5,000 次，保留同题的多次压缩和不同配置间依赖。

## 批次绑定和收集

[AGY 镜像](../../abra-experiments/task-25-genv1-harness/agy-build/build.json)与两列清单已核验，编排版本为 6289751d9e396070f44cced46f4f8ad618244661。DSH 两个首题均收到 `git branch` 的分页提示，等待 300 秒后终端重置并继续。SDK 设置的分页器和提示符未穿过 Docker exec 边界。保留两条首题及各自的独立判分，原账本停止新增。余下每列 112 题使用 [原生终端配置](../../abra-experiments/task-25-genv1-harness/terminal.py) 恢复 SDK 指定的 Bash 环境变量，仅透传显式终端项。修正后的外层提交为 5def5dddaad989773d5c386b687edc50d1369c4d，已推送回读。首题不重采，汇总另列剔除首题的配对敏感性。

[共享调度](../../abra-experiments/task-25-genv1-harness/fleet.py)按实际验证积压分配空余验证额度，容量收回以控制器确认和保留量共同判定。19:30 UTC [切换调度](../../abra-experiments/task-25-genv1-harness/checks/shared/handover.json)后，按服务额度限制新增作答，既有作答继续计入物理沙盒占用，给已归档样本留出独立验证空间。通用控制器可合并至多四个验证请求，单题运行协议会在预约前拦截。用[独立派发](../../abra-experiments/task-25-genv1-harness/isolated.py)在原账本上分发每份归档，保留[受影响样本的记录](../../abra-experiments/task-25-genv1-harness/t25-swap/checks/prepare-3922e5e8f642.json)。作答程序和判分器不变。

[对照统计](../../abra-experiments/task-25-genv1-harness/compare.py)以题为单位配对。新 Harness 分差减 Pi 分差取同题的四条结果，正值为差距扩大。按有无提交产物拆分未过题，分别核对独立验证中原本失败的测试是否转绿，以及回归测试是否保持。两列未齐全时同时列出固定分母中的缺测和实际可配对数。同时按两模型在新程序与 Pi 上都交付补丁的同题拆解实现差距，另给出仅允许明确作答超时改变时的算术上下界。按原始 Pi 是否压缩、是否交付划分的对照只描述已观察样本。除报告汇总外，保留[时序核查](../../abra-experiments/task-25-genv1-harness/after.py)区分摘要输入、保留段和稍后出现的工具结果。


## 实际验收与复核

三套原生程序的两列均通过首题门禁。表内为切换控制器、允许补位的 UTC 时间，实际开始取决于当时的剩余额度。mini 的 GenV1 首题正常失分并通过复核，其余五次验收样本均通过测试。

| 程序 | 原版 1214 | GenV1 | 首题依据 |
| --- | --- | --- | --- |
| DSH 修正终端后 | 20:34:13 | 20:11:16 | [原版](../../abra-experiments/task-25-genv1-harness/t25-terminal/checks/kd/pilot.json) · [GenV1](../../abra-experiments/task-25-genv1-harness/t25-terminal/checks/gen/pilot.json) |
| mini-SWE-agent | 20:20:34 | 19:18:27 | [原版](../../abra-experiments/task-25-genv1-harness/t25-mini/checks/kd/pilot.json) · [GenV1](../../abra-experiments/task-25-genv1-harness/t25-mini/checks/gen/pilot.json) |
| AGY | 20:31:08 | 19:45:05 | [原版](../../abra-experiments/task-25-genv1-harness/t25-agy/checks/kd/pilot.json) · [GenV1](../../abra-experiments/task-25-genv1-harness/t25-agy/checks/gen/pilot.json) |

DSH 原配置的首题只对实际提交的作答和验证做终态、归档判分和清理回读。[原版](../../abra-experiments/task-25-genv1-harness/t25-dsh/checks/kd/readback.json)与 [GenV1](../../abra-experiments/task-25-genv1-harness/t25-dsh/checks/gen/readback.json)均已核销，原账本余下 112 题各自保持未提交。两列分别在合并统计时恢复 113 题。

Pi 替换组 21:36 UTC 收齐 113 题，21:39 完成全量归档复核与[逐批核销](../../abra-experiments/task-25-genv1-harness/t25-swap/t25-swap-main/retirement.json)。两条作答超时轨迹的最后一轮中断，没有用量字段。保留超时与完整轮数，输出量只累加有计数的轮次。计算[摘要用时](../../abra-experiments/task-25-genv1-harness/results/summary-time.json)时，原组由正常作答以外的首个 HTTP 调用及后继事件识别，替换组逐请求核对摘要标记。请求到紧接的写入、下一次主请求或消息的时长包含服务等待，不能推断未写入时的模型终止原因。另查两次都无摘要写入、无额外 HTTP 尝试且请求与回答一一对应的题目，用于衡量未暴露于干预时的结果波动。

## 例外样本与容量调整

原生批次继续使用 128 个作答、8 个独立验证的总限额。DSH 原版的五分钟响应头等待中位数在 21:27 的 69 路为 5.46 秒，21:57 的 94 路为 16.85 秒，输出量在 90 路以上趋平。22:03 [调整原版服务并发](../../abra-experiments/task-25-genv1-harness/checks/shared/service.json)，GenV1 能补位期间原版以 80 路为目标，超过目标的已开跑作答继续保留。22:31 原版 80 路时同口径等待中位数 1.61 秒。各服务内仍按 DSH、mini、AGY 优先。

[原生中断复核](../../abra-experiments/task-25-genv1-harness/adjudicate.py)处理有完整导出证据的中断。DSH 最后一次请求收到 HTTP 200、无完整响应且 SDK 报 AssertionError。mini 原版有一条[末次请求 502](../../abra-experiments/task-25-genv1-harness/t25-mini/checks/kd/audit/d77ab9bf-3c50-4bdd-a996-a285b38b7caa.json)，服务未报额度耗尽，保留 48 次有效响应及原导出。单独核对 SDK、命令类型、会话、额度、容器和原补丁哈希，保留异常终止，按通用评分器的固定产物规则走原账本独立验证。AGY 原版的[第 112 次请求](../../abra-experiments/task-25-genv1-harness/t25-agy/checks/kd/audit/fef823f8-3a01-4843-bf3a-659dd030528e.json)也遇到 502，174 个动作均在声明的工具范围内。通过数与剔除中断题的同题差距分列。不把该类中断推定为模型主动结束或已证实的网络故障。

mini 的 GenV1 列有一例[超时且未导出](../../abra-experiments/task-25-genv1-harness/results/mini-timeout.json)。会话与模型请求均可校验，工具调用和观测按 ID 证明模型移除了容器设备文件，之后连续启动失败。通用收集器要求补丁存在才能完成归档，但既定严格判分先判 10,800 秒作答超时。本例保留归档异常，在[逐题复核](../../abra-experiments/task-25-genv1-harness/closeout.py)中按原评分器独立判超时，补丁字节数与工作区差异均保留缺测。首次作答不重采。

未能完整派发的列按同一逐题复核入口逐一核实已提交回执、终态、清理和判分。截止时未启动的题保持未决，原分母仍为 113，互换模型及程序的比较仅使用共同可观察的题。已提交但缺失证据的题与未启动题分开。

mini 的 GenV1 列在 22:48 收齐。通用训练转换要求每条请求有闭合的回复，超时中断的原生会话不满足这一前提。本任务不做训练交付。原生列沿用 [DeepSWE 判分复核](../../general-rollout/core/decisions.py)，将回执和归档源指纹绑定，独立从分析机重新核对会话、任务与动作记录，逐 Run 回读清理状态。首列 [214 个 Run](../../abra-experiments/task-25-genv1-harness/t25-mini/checks/gen/readback.json) 已回读，首个 DSH 批次另含 [4 个评分相关 Run 和共享构建](../../abra-experiments/task-25-genv1-harness/t25-dsh/resources.json)。同一构建只计一次。

多次压缩的 232 条轨迹各取首份、末份，提交线索覆盖全部，语义对照仅用两份均非空且相应维度可判的轨迹。满分占比变化按题整组重抽，避免五种配置和同题多个切点被当成独立题。按工程状态和下一步两项是否都得满分分层，复核压缩前后的等长重读窗口。分层用于检验单靠摘要缺漏解释重复读取是否充分。

## 首轮截止与覆盖

2026-12-20 01:50 UTC 停止新增作答，为已派任务保留完整作答、独立验证和收尾时间。共派 754 题次。Pi 代写一列、DSH 两列、mini 两列和 AGY 的 GenV1 列各派 113 题。AGY 原版最后一条回执在 01:49:39，覆盖冻结题序前 76 题，其余 37 题在首轮未派发。AGY 的差距变化以这 76 题同时重算两列 Pi，另报不依赖缺测分布的全量界限。末批控制器在已派作答和验证全部释放后才停止。

DSH 在 01:54 UTC 完成两列复核。后续两批[原版](../../abra-experiments/task-25-genv1-harness/t25-terminal/checks/kd/readback.json)和 [GenV1](../../abra-experiments/task-25-genv1-harness/t25-terminal/checks/gen/readback.json)各对应 112 题，合计 428 个 Run，与独立构建共同完成[资源回读](../../abra-experiments/task-25-genv1-harness/t25-terminal/resources.json)。原生首轮核对以同题的实际首请求指纹为准，分别核验角色、工具与各条消息，只检查会话差异，不改变输入。

历史 1,091 个切点和配对两种顺序的主审均已返回。无法判读的 169 个历史切点逐份补读，未替换有效判读。[判读回执](../../abra-experiments/task-25-genv1-harness/results/reviews.json)保留预登记 ID、配置、输入与输出指纹和有效性。历史、配对、交叉和逐份复核共 1,560 次，合成定标另列。对照生成另计 100 次，[配对记录](../../abra-experiments/task-25-genv1-harness/results/paired.json)逐对绑定真实历史与原会话身份。

AGY 的 GenV1 列 03:44 UTC 收齐，03:47 完成 [213 个 Run 回读](../../abra-experiments/task-25-genv1-harness/t25-agy/checks/gen/readback.json)。对原版 Pi 通过而 GenV1 四套程序均提交非空补丁并测试失败的三题，逐一核验独立测试报告哈希、测试集合、去重数和失败数。只输出集合摘要与交集计数，区分固定未修复项和位置变化。另在 AGY 原版已覆盖的前缀上对齐四套程序的八列。

mini 原版 03:54 UTC 收齐，03:55 完成 [218 个 Run 核验](../../abra-experiments/task-25-genv1-harness/t25-mini/checks/kd/readback.json)。[批次账本汇总](../../abra-experiments/task-25-genv1-harness/occupancy.py)按 Run ID 去重，单列共用构建及两次准备失败的构建，并核实全部清理状态。

## 首轮核验

12-20 04:51 UTC 原版 AGY 结束作答。首轮结束时余下 37 题未派发。已启动的 76 题均无待验证、在途或未知项，最后一列控制器确认归还容量后停止。04:53 完成 [76 题和 64 次验证回读](../../abra-experiments/task-25-genv1-harness/t25-agy/checks/kd/readback.json)，04:55 完成 [AGY 核销](../../abra-experiments/task-25-genv1-harness/t25-agy/resources.json)。其余批次见 [Pi](../../abra-experiments/task-25-genv1-harness/t25-swap/resources.json)、[mini](../../abra-experiments/task-25-genv1-harness/t25-mini/resources.json) 及上文两批 DSH。构建回读含外层准备阶段的 f6bc2234b1f524dce766b650906413045899b673 与 090b3c08a67f4ab9726a27935f5d85ae5e05da50，两次均未用于正式作答。最终分支在 GitHub 回读为 5def5dddaad989773d5c386b687edc50d1369c4d。

完整核验按[复现入口](../../abra-experiments/task-25-genv1-harness/README.md)执行。九列共同做样本身份与独立判分检查，逐题对照原始和归一后的上下文指纹。语义审计、差距、缺测上下界和调度分别固定脱敏结果。离线重建时从已脱敏切点和九列重新计算主要统计，要求汇总一致。

## 旧配置补测核销

2026-12-20 08:35 UTC 在 eval-pre 核对[服务探针](../../abra-experiments/task-25-genv1-harness/checks/kd-continuation/result.json)和[账号存量](../../abra-experiments/task-25-genv1-harness/t25-agy/checks/inventory-2026-12-20T083523.json)。沿用外层提交 02d17eb4dda57af0a26239e86bdab744d76c8d5e 和首轮账本。[37 份预登记回执](../../abra-experiments/task-25-genv1-harness/t25-agy/checks/kd/supplemental/receipts.json)与首轮 76 题无交集。[调度快照](../../abra-experiments/task-25-genv1-harness/t25-agy/checks/kd/supplemental/occupancy.json)覆盖 08:35:31 至 09:03:01，作答保留峰值 37，独立验证峰值 0。

09:03 UTC 按用户要求停止旧配置派发。用回执、运行身份和会话核对[取消范围](../../abra-experiments/task-25-genv1-harness/t25-agy/checks/kd/supplemental/stop-request.json)。09:07:15 [逐 Run 回读](../../abra-experiments/task-25-genv1-harness/t25-agy/checks/kd/supplemental/stop-readback.json)确认 37/37 已取消并清理，新增判分 0。09:07:56 [配额记录](../../abra-experiments/task-25-genv1-harness/t25-agy/checks/kd/supplemental/release.json)确认控制器和监控均已退出，作答、验证、沙盒和服务保留量均为 0。暂停前的 status.json 记录 37 个保留位，属历史快照。保留暂停标记，不恢复这份账本。首轮 1,432 个 Run 与补测 37 个 Run 分开核算，见[核销汇总](../../abra-experiments/task-25-genv1-harness/t25-agy/checks/kd/supplemental/settlement.json)。
