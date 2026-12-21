# Task-28 下一版蒸馏数据集接入实测

**25 个来源已逐项复核，12 个来源可供正式采集。验证占用正式题额为 0。** 全量索引覆盖 [79,326 道独立题](../../abra-experiments/task-28-next-data-integration/available/9672014effa9c370dd61162b3d52c3eda16d2e2bc54165c0d6b2d73cf4e46368.json)或[含变体的 85,396 道题](../../abra-experiments/task-28-next-data-integration/available/a817b8b1d70c710ff4e3e77b581cfeb0e03d9ee7cc38986d531c6a10753c080f.json)。两份题单重叠，按所选回执中的 `relative_path` 读取受限题单。后续分批时按[选题说明](../../abra-experiments/task-28-next-data-integration/README.md)从正式账本重建。

另有 ORBIT-20K、ScienceWorld 两项跑通作答和判分，小批未产生合格训练轨迹，题池单独保留。其余 [11 项](#暂不派发的-11-个来源)在环境、隔离或判分环节遇到无法通过局部修改补齐的缺口。本阶段仅验证接入可行性。正式教师尚未选定，本次结果不用来评价其示范质量。

## 题池规模与小批验证

[全量对账](../../abra-experiments/task-28-next-data-integration/checks/full/inventory.json)覆盖 86,576 个通过材料、评测隔离和判分门禁的实例，按母题及材料关系归并为 79,372 组。ORBIT 的 35 道和 ScienceWorld 的 1,145 个初态共 46 组，全部暂存。其余 12 源每组取一个代表得到独立题索引，保留全部合格变体多出 6,070 道。[逐源复核](../../abra-experiments/task-28-next-data-integration/checks/full/coverage.json)核对了 14 项建池数量、定标与排除记录，以及 11 项作答前停止的依据。表中实取量按数据行、任务包或题目配置计，MathConstruct 的换参由发布方生成，单列实例。

**验证与正式采集分账。** [15 份验证索引](../../abra-experiments/task-28-next-data-integration/checks/full/validation.json)共 40 条记录，OpenThoughts 首次启动失败后沿用原 3 题，合计 37 道不同题。12 个可用来源的 33 道验证题全部恢复，含 29 道入选题和 4 道失分题。另 4 道失分题随两个暂存来源保留。正式选题只扣正式预留，验证得分及整轨筛选结果均不影响题额。

**正式选题复验。** [两份索引](../../abra-experiments/task-28-next-data-integration/checks/full/selection.json)与[分账前题单](../../abra-experiments/task-28-next-data-integration/checks/full/before-separation/selection.json)逐题比对，原有题目和材料摘要全部保留，新增题目恰为上述 33 道。使用临时账本分别执行框架初始化，各 24 个分片完整覆盖所选题单，再用重叠题单初始化第二个正式批次均被拒绝。未新增正式预留、模型请求或派发。

14 项在 eval-pre 冻结 37 道题，均已判分。协议满分 29 道，整轨筛选剔除 0 条，29 条经独立回读入选。8 道失分包括目标未完成 3 道、答案不符 3 道、约束违反和测试未通过各 1 道。全部保留首次有效结果。扩池只做原解、反例和材料校验，没有逐题调用教师。

| 来源及逐题证据 | 实取 | 合格实例 | 母题组 | 独立可用 | 含变体可用 | 满分 / 已判 / 固定分母 | 入选 | K3 整轨 / 监督 tokens | 作答秒 / 排队毫秒 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| [FinQA](../../abra-experiments/task-28-next-data-integration/checks/finqa.outcomes.json) | 6,251 | 715 | 715 | 715 | 715 | 3 / 3 / 3 | 3 | 5,357 / 2,078 | 58.5 / 406 |
| [HotpotQA](../../abra-experiments/task-28-next-data-integration/checks/hotpot.outcomes.json) | 90,447 | 63,203 | 58,941 | 58,941 | 63,203 | 1 / 3 / 3 | 1 | 4,081 / 3,037 | 103.0 / 469 |
| [ORBIT-20K](../../abra-experiments/task-28-next-data-integration/checks/orbit.outcomes.json) | 20,147 | 35 | 35 | 0 | 0 | 0 / 1 / 1 | 0 | 0 / 0 | 62.0 / 189 |
| [ClassicalMechanicsV1](../../abra-experiments/task-28-next-data-integration/checks/mechanics.outcomes.json) | 1,335 | 1,043 | 466 | 466 | 1,043 | 3 / 3 / 3 | 3 | 8,601 / 7,575 | 107.4 / 355 |
| [PhysReason](../../abra-experiments/task-28-next-data-integration/checks/phys.outcomes.json) | 1,200 | 277 | 277 | 277 | 277 | 3 / 3 / 3 | 3 | 34,465 / 32,381 | 345.4 / 449 |
| [ScienceWorld](../../abra-experiments/task-28-next-data-integration/checks/scienceworld.outcomes.json) | 1,464 | 1,145 | 11 | 0 | 0 | 0 / 3 / 3 | 0 | 0 / 0 | 508.3 / 343 |
| [SAND-Math](../../abra-experiments/task-28-next-data-integration/checks/sand_math.outcomes.json) | 500 | 349 | 349 | 349 | 349 | 3 / 3 / 3 | 3 | 6,236 / 5,736 | 40.3 / 583 |
| [MathConstruct](../../abra-experiments/task-28-next-data-integration/checks/mathconstruct.outcomes.json) | 121 | 1,002 | 66 | 66 | 1,002 | 3 / 3 / 3 | 3 | 29,481 / 28,960 | 196.7 / 350 |
| [Geometry3K](../../abra-experiments/task-28-next-data-integration/checks/geometry.outcomes.json) | 2,101 | 57 | 4 | 4 | 57 | 1 / 1 / 1 | 1 | 1,196 / 633 | 6.5 / 258 |
| [COLLIE-v1](../../abra-experiments/task-28-next-data-integration/checks/collie.outcomes.json) | 2,080 | 912 | 739 | 739 | 912 | 2 / 3 / 3 | 2 | 1,080 / 849 | 11.2 / 466 |
| [BigCodeBench](../../abra-experiments/task-28-next-data-integration/checks/bigcode.outcomes.json) | 1,140 | 409 | 409 | 409 | 409 | 2 / 3 / 3 | 2 | 2,175 / 1,296 | 34.2 / 565 |
| [KodCode-V1](../../abra-experiments/task-28-next-data-integration/checks/kodcode.outcomes.json) | 484,097 | 17,287 | 17,287 | 17,287 | 17,287 | 3 / 3 / 3 | 3 | 6,275 / 4,941 | 55.0 / 609 |
| [OpenThoughts-Agent-v1-RL](../../abra-experiments/task-28-next-data-integration/checks/openthoughts.outcomes.json) | 728 | 52 | 43 | 43 | 52 | 3 / 3 / 3 | 3 | 10,407 / 7,997 | 119.3 / 443 |
| [AppWorld](../../abra-experiments/task-28-next-data-integration/checks/appworld.outcomes.json) | 90 | 90 | 30 | 30 | 90 | 2 / 2 / 2 | 2 | 24,134 / 9,061 | 140.6 / 253 |
| **合计** | — | **86,576** | **79,372** | **79,326** | **85,396** | **29 / 37 / 37** | **29** | **133,488 / 104,544** | **1,788.3 / 5,738** |

## 保留范围与主要损失

### 数学

- **MathConstruct** 的论文有 126 个母题，锁定版本有 [121 个非备份配置](../../abra-experiments/task-28-next-data-integration/checks/full/mathconstruct.scope.json)，119 个符合赛事文件名年份和出处要求。全量核对原题及发布方主实验、消融和长度实验的参数集合。每个可接入实例都要通过原解、另一可行构造、单处修改造成的性质违反、错误格式四项对照。[91 个母题](../../abra-experiments/task-28-next-data-integration/checks/full/mathconstruct_parameters.publisher.json)至少有一组参数通过，排除要求证明、穷举或最优性判断的构造后有 70 组。数值参考与评测窗口重合的 103 个实例均已排除，另有干净实例的组保留。最终 [66 组共 1,002 题](../../abra-experiments/task-28-next-data-integration/checks/full/mathconstruct.families.json)，含 61 道原始参数题、941 道换参题。新增分数、实数和嵌套对象支持，[三套判分包](../../abra-experiments/task-28-next-data-integration/checks/full/mathconstruct.bound.json)均经框架独立回放。31 个换参对照超时、两道原解公式解析失败，均未据此放行。
- **Geometry3K** 用 InterGPS train 的 2,101 题，去掉选项，复核通过图像比对的 1,361 幅原图。按[图形谓词](../../abra-experiments/task-28-next-data-integration/checks/full/geometry.scope.json)找到求斜边 18、直角边 13、内角 1、三角函数比例 25 题。按四种推导结构保守合并，全部 57 个图题保存在含变体视图。逐题校验点位、数值和等式，[57 个等价解通过、449 个错误对照被拒](../../abra-experiments/task-28-next-data-integration/checks/full/geometry.certificates.json)。未验证任意几何证明。
- **SAND-Math** 的 500 题经可解析性与隔离检查留 409 题，整数和非整数末答均参与 [Math-Verify 0.9.0 对照](../../abra-experiments/task-28-next-data-integration/checks/full/sand_math.publisher.json)，362 题通过，去重后 349 题。只检验末答，不能据此推断作答过程发生了换法。

### 检索

- **HotpotQA** 把 v1 distractor 每题的 10 篇材料改成题内只读检索。90,447 题经[首次筛查](../../abra-experiments/task-28-next-data-integration/checks/full/hotpot.screen.json)留 65,279 题，另按原文桥接关系和答案唯一性[补回 46 题](../../abra-experiments/task-28-next-data-integration/checks/full/hotpot_literal.screen.json)。共 65,325 题通过官方联合评分和本地对照。以支持文章对分组，问题及支持句组合均不同的 4,262 道作为变体，剩余 2,122 条重复或组间冲突记录排除。小批共搜索 16 次、翻页 16 次，1 题同时通过答案和证据精确匹配，另两题答案不符。
- **FinQA** 从 6,251 题中排除 124 个非数值结果、381 个不可追溯或不支持的程序，其余隔离排除 238 题。5,508 个[原程序](../../abra-experiments/task-28-next-data-integration/checks/full/finqa.publisher.json)与[可见页证据](../../abra-experiments/task-28-next-data-integration/checks/full/finqa.pages.json)通过。按 Task-27 的同披露文件排除要求，同报告归组，合并重复问题后剩 715 题。三题均搜索、翻页且末答正确。
- **ORBIT-20K** 使用冻结网页，未验证开放互联网。20,147 条中，13,071 条缺所引用页面，另有核验或种子重合、清单不全、页面及问题风险等[排除项](../../abra-experiments/task-28-next-data-integration/checks/full/orbit.screen.json)。1,593 份原解参加[逐事实复核](../../abra-experiments/task-28-next-data-integration/checks/full/orbit.verdicts.json)，36 份全过，去掉 1 份共用种子或页面的记录。裁判三次未给出有效判决的 2 份已含在排除数中。实跑 1 题，7 次搜索、4 次翻页，末答和两个核查点均未通过。35 题全部暂存。

### 科学

- **ClassicalMechanicsV1** 的 1,335 题中，双公式或三公式层 1,075 题。排除程序、内容、单位与量级问题后，[1,043 道参考程序](../../abra-experiments/task-28-next-data-integration/checks/full/mechanics.units.json)可重复复算。逐题检查等价单位、错量纲、1% 偏差、空答和非有限值。按公式组合归并为 466 组。小批 3 题通过，仅 1 题调用 Python。
- **PhysReason** 的 1,200 道中取中等和困难 600 道，单图 501 道、无图或多图 99 道。[单图](../../abra-experiments/task-28-next-data-integration/checks/full/phys.scope.json)保留 467 道，[其余](../../abra-experiments/task-28-next-data-integration/checks/full/phys.extra.json)保留 87 道进入原解判分。图题要求图片不可替代，纯文本题要求条件自足。[554 题判分](../../abra-experiments/task-28-next-data-integration/checks/full/phys.verdicts.json)通过 277 题，其中无图 47、单图 222、两图 5、三图 2、四图 1，已逐种验证输入。排除数含 1 个裁判三次无有效判决的实例。实跑 3 道单图题共 7 个分问通过，均未检出推导错误。
- **ScienceWorld** 1.2.3 实取目标 11 类 [1,464 个 train 初态](../../abra-experiments/task-28-next-data-integration/checks/full/scienceworld.publisher.json)。全部分片按初态重置并两次重放同版标准路径。319 个未满足一致回放及终态满分条件，另有 1,145 个通过[满分、空操作与跨任务错配对照](../../abra-experiments/task-28-next-data-integration/checks/full/scienceworld.replay.json)。隔离后保留 11 类全部 1,145 个合格初态。原 9 个初态有 1 个未派发实例未能复现，保留原始字节供旧索引回放，新索引已排除该例。小批[调用工具 45 次](../../abra-experiments/task-28-next-data-integration/checks/scienceworld.trace.json)共 167 次状态转移，终态分为 −100、33、−100，均未达到 100。保留交互和终态判分能力，暂不派发。

### 指令与对话

**COLLIE-v1** 排除单词级 205 题，10 类共 1,875 题，原文通过 1,323 题，[错位等反例可区分](../../abra-experiments/task-28-next-data-integration/checks/collie.publisher.json)的有 1,220 题，隔离后 1,203 题。合并同模板和重复条件保留 739 组及 173 个约束变体。实跑 2 题整段满足，1 题违反约束。多轮保持和撤销规则仍缺真实用户后续轮次。

### 算法编程

- **BigCodeBench** 1,140 条 Complete 题经内容及依赖检查，支持标准库及 NumPy、Pandas 等常用库 221 条，额外科学库 436 条。隔离后分别测试 217、429 条，[常用依赖](../../abra-experiments/task-28-next-data-integration/checks/full/bigcode.offline.json)通过 208 条，[科学依赖](../../abra-experiments/task-28-next-data-integration/checks/full/bigcode_extra.publisher.json)通过 201 条。保留官方函数测试、空实现和错误实现对照。小批 2 题通过，1 题函数测试失败。
- **KodCode-V1** 从 484,097 条取 Algorithm 和 Data_Structure 的 64,249 条。检查明确单入口函数 33,028 条、含辅助函数 2,383 条，隔离后 34,685 条用独立 pytest 回放标准解、空实现和错误实现，31,034 条通过。[回查原始指令](../../abra-experiments/task-28-next-data-integration/checks/full/kodcode.origins.json)排除 375 条，合并 13,372 条同源、相同接口测试或等价实现后剩 17,287 条。3 题实跑通过。两项编程题的测试均发生在归档后，未观察到作答阶段自主复测。

### 终端、办公与 SWE

- **OpenThoughts-Agent-v1-RL** 的 728 个发布包按字节比较输出文件，未附 pytest。82 个命令在现有只读工具范围内，55 个有可追溯的种子和输出。[独立对照](../../abra-experiments/task-28-next-data-integration/checks/full/openthoughts.publisher.json)通过 53 个，隔离后保留 43 组、52 个环境。小批分别调用 2、2、3 次命令，交付均精确通过。适用范围限命令与文件交付。
- **AppWorld** 使用完整 train，30 个场景各 3 个任务。[88 个初态](../../abra-experiments/task-28-next-data-integration/checks/full/appworld.publisher.json)和[另 2 个初态](../../abra-experiments/task-28-next-data-integration/checks/full/appworld.payments.publisher.json)均通过官方应用引擎、标准解和空操作对照。后两项的敏感词仅出现在模拟支付元数据中，题面和测试复核通过，全部原始字节仍参与隔离。小批 2 题通过。正式可选 [30 个场景](../../abra-experiments/task-28-next-data-integration/available/e269721d998bb715fc8b53e7fc7f0d015ad6e4dbe15b2554aef3bf703f765ded.json)或 [90 个初态](../../abra-experiments/task-28-next-data-integration/available/a2748d650263989082ce1be6f5ee2909ec47623c35a5bb45a3b00ebee2d239e4.json)。原生办公文件重算、编辑和渲染另受环境限制。
- **SWE** 三项均未跑通干净基线及提交后独立验证。当前不能按仓库修改任务派发。

## 验收与证据范围

**题源隔离。** [评测母表](../../abra-experiments/task-28-next-data-integration/checks/evaluation.json)含 6,351 条记录、91 个受保护仓库和 30 组长文材料，提取 826,207 个题文窗口和 6,439,218 个长文窗口。[旧池比对](../../abra-experiments/task-28-next-data-integration/checks/historical.json)覆盖 12 池、16 分项、588,766 条记录。规范化后按连续 13 词或中日韩 13 字及长文窗口筛查题面、参考、原图关联材料和环境，另查图像、仓库、改写、披露文件、原始代码及初态关系。分块复扫及历史预留对账后按材料摘要发布，逐源证据见[全量检查目录](../../abra-experiments/task-28-next-data-integration/checks/full/)。[目录回读](../../abra-experiments/task-28-next-data-integration/checks/full/catalog.json)核对原 12 池绑定、14 个新增池及全部已派发材料，旧索引前缀仍可读。框架回归 145 项通过。

**模型与交付。** [原基线及修订](plan.md)按 eval-pre 实测固定。作答、模型判分、整轨筛选均为 `ds_flash_1214_gateway` 上的 `deepseek-v4.1-flash-1214`，用途参数分开冻结。[真实工具对照](../../abra-experiments/task-28-next-data-integration/gateway/t28-affinity-tool/verified.json)覆盖流式返回、两次 Python 调用及 0、1、2 条历史思考的逐轮回传。[已知标签对照](../../abra-experiments/task-28-next-data-integration/gateway/controls.json)在实际框架触发裁判、整轨筛选三个视角及离线回放。合成作答及其复判、两份裁判对照和六次整轨视角请求共核实 12 个独立会话。三路同模可能有共同偏差，判分分歧未用于扩充题池。模型判分仅用于 ORBIT 与 PhysReason 的语义内容，其他题按计算、程序、约束或模拟环境断言复判。

训练回读检查完整交付、协议满分、可回源、K3 整轨不超过 400,000 tokens、思考回传和工具成对，再走 whole-v1.1。逐条重算消息顺序、图像和助手监督位置。抽查可直接按表中分项的 `samples` 数组联查 [工具与会话明细](../../abra-experiments/task-28-next-data-integration/trace_audit.py)，例如 HotpotQA 第一题的支持句正确且末答错误，和第二题的两项全对形成对照。37 份有效作答均以 `stop` 结束。共核对 140 次成功请求、673 条逐轮重传的历史思考、130 次工具往返，工具错误 0 次。37 个作答会话和 4 个语义判分会话互异。整轨扫描未触发额外模型复核，三视角实际调用的证据来自保留和剔除对照。

**故障处理。** [AppWorld 首次请求](../../abra-experiments/task-28-next-data-integration/checks/7b7dc150-2d46-4553-a888-95d5d01389b7.incident.json)的所有 12 次 HTTP 尝试均返回 503，四轮错误占位，没有有效回答或工具动作。核对空回答摘要、终态和[网关恢复对照](../../abra-experiments/task-28-next-data-integration/checks/gateway-recovery.json)后，按同一清单续跑。原包保留，单独记录[失败归档释放](../../abra-experiments/task-28-next-data-integration/outage.py)。[OpenThoughts 首次初始化](../../abra-experiments/task-28-next-data-integration/checks/openthoughts.startup.json)在镜像用户 1001 创建工作区时权限不足，模型及工具调用均为 0。恢复时仅更改初始化身份，受限命令仍以 65534 执行。[前后对照](../../abra-experiments/task-28-next-data-integration/guest_recovery.py)验证输入差异，三题顺序和清单摘要保持原值。两次无效尝试均单列，未加到首份有效作答的耗时或分母中。

**运行与资源。** 2026-12-21 16:42:01 UTC 在 eval-pre [逐 UUID 回查](../../abra-experiments/task-28-next-data-integration/checks/operations-a988f2f7e591.json)。平台受理 134 个 Run，包括网关对照 4 个、独立验证 82 个、小批作答 39 个、独立判分 9 个。平台完成 133 个，另有 1 个基线请求头配置被拒。其中两次作答尝试无有效输出。另有 3 个离线依赖包提交未被受理，均已按原 UUID 复查为 404，拆包后完成实际对照。14 批额度归零，自有运行全部终止，无自有资源待核销。共享实例未删除。

小批 rollout 期间作答和独立验证各限 1 个并发，后续全量定标另用最多 12 个断网验证客体。[控制器采样](../../general-rollout/core/timing.py)按相邻事件时长加权，14 批可观测时长合计 1,436.0 秒，作答、验证分别保留 474.5、138.3 槽秒，可见运行 532.3 槽秒、排队状态 362.9 槽秒。作答剩余 961.5 槽秒处于分片尾段，可派发却空闲为 0。各项口径有重叠。事件间隔超过中位数三倍的 3,754.7 秒排除在统计外，另有排队状态缺测 249.9 秒、轨迹缺测 92.0 槽秒。平台实际排队耗时见上表，不能从控制器快照推断整批吞吐。

## 暂不派发的 11 个来源

[全量重查](../../abra-experiments/task-28-next-data-integration/checks/full/recheck/)重新读取锁定的来源、任务包和检查器。每项先核查是否具备原协议要求的材料和环境。以下项目均未通过作答前门禁，小批分母为 0，未计作答失分，未产生训练轨迹或监督 token。

| 来源 | 实取与复用检查 | 停止条件与恢复所需证据 |
|---|---|---|
| [SWE-Gym-Verified](../../abra-experiments/task-28-next-data-integration/checks/compatibility/swe_gym.json) | 1,087 条复核记录筛出 419 条，全部与 2,438 条原任务映射。416 条有镜像摘要，140 条有反例测试。382 条同时有修复和回归测试。 | [发布方运行器](../../abra-experiments/task-28-next-data-integration/checks/swe_gym.harness.json)还需重建题目修订、测试挂载、补丁与结果解析。34 题改了题面，32 题删了回归项。现有镜像不能直接套用 DeepSWE 验证文件，缺干净基线和只改测试的负对照。 |
| [FeatureBench](../../abra-experiments/task-28-next-data-integration/checks/feature.harness.json) | 200 题中排除 fastapi 全仓 2 题和内容隔离 16 题，182 题可定位测试命令，153 题有两套测试。 | 需要先移除功能再从干净提交收取增量。[实测](../../abra-experiments/task-28-next-data-integration/checks/patch_contract.json)提交模式不能与作答前重建钩子同用。81 份补丁自身已超过初始化命令预算，小补丁也须重新建立不可见历史的干净仓库并回放回填对照。 |
| [SWE-smith](../../abra-experiments/task-28-next-data-integration/checks/smith.harness.json) | 50,137 条中两种目标生成法有 19,814 条。排除空缺 14,550 条及隔离 159 条，5,105 条含两组测试和补丁。 | 仓库级镜像仍需逐题注错、清除原实现历史、冻结新提交并恢复测试。工作树差异会混入注错修改，无法核实空提交边界。需另接官方测试及解析流程。 |
| [Endless Terminals](../../abra-experiments/task-28-next-data-integration/checks/endless.harbor.json) | 1,000 条中 975 条符合隔离网络范围，完整测试与奖励脚本均在。975 份配方均需装包，未提供可直接固定的题目镜像。 | [既有 TMax 入口](../../general-rollout/benchmarks/tmax/)无法直接使用这些配方。先要在 amd64 重建 975 种环境中的选定子集，再验证初态、命令和终态。原架构上的验证不能移用。 |
| [TermiGen](../../abra-experiments/task-28-next-data-integration/checks/compatibility/termigen.json) | 3,566 个完整 Harbor 包，有 3,556 份不同配方。类别和标签不能区分目标域。关键词得到的 926 个候选均需装包。 | 未发现可直接引用的成品环境，3,566 包均缺标准解脚本。除构建外还需要独立建立正例并确认测试真的覆盖目标。仅有 pytest 和奖励文件无法定标。 |
| [TAT-QA](../../abra-experiments/task-28-next-data-integration/checks/compatibility/tatqa.json) | 2,201 组表文，13,215 个问题。原始记录没有发行人或文件名。250 组有疑似发行人及年份的词面线索。 | [补查正文和 TAGOP 版](../../abra-experiments/task-28-next-data-integration/checks/tatqa.location.json)仍没有确切财报定位。不能用猜测的同年公司名核销与长文评测、旧财报池及 FinQA 的报告级重合。保留材料待取得报告映射。 |
| [SEQUOR](../../abra-experiments/task-28-next-data-integration/checks/compatibility/sequor.json) | Everything 的 200 组均有完整 50 轮，首问互异。合成 50 轮经实际读取器只还原 1 个用户轮和 50 个助手轮。 | 缺逐轮注入、旧约束撤销、压缩后续答及监督边界。拼成一条长提示会改变任务。 |
| [Multi-IF](../../abra-experiments/task-28-next-data-integration/checks/compatibility/multi_if.json) | 总计 4,501 条，中文 454 条完整，首问去重 420 条。3 轮对照只还原 1 个用户轮和 3 个助手轮。 | 同样需要改造会话及训练读取流程。后两轮无法独立验证，停止逐轮判分接入。 |
| [CodeContests⁺ HQ](../../abra-experiments/task-28-next-data-integration/checks/full/contests.layout.json) | 39 个分片共 11,690 题，测试列元数据共 1,136,238 对输入输出。正误程序各至少 10 份的有 10,405 题，其中 5,933 题满足双 0.9。实取全部筛选列与检查器，未下载全部测试正文。 | 5,933 个检查器全须 C++ testlib。[断网验证镜像](../../abra-experiments/task-28-next-data-integration/checks/environment.json)无 C++ 编译器。现有 Python 函数验证器无法复用多程序编译、逐例执行和特判。全分片均无测试页索引，补齐整套运行环境和跨语言评测超过局部适配范围。 |
| [Spreadsheet-RL](../../abra-experiments/task-28-next-data-integration/checks/compatibility/spreadsheet.json) | train_hermes 的 5,925 份题面、初稿及目标配对完整，初稿与目标均不同。发布方依赖 Windows Excel COM 原生全量重算。 | [沙盒实测](../../abra-experiments/task-28-next-data-integration/checks/environment.json)没有 Excel 或 Wine。现有 Linux 环境不能验证 Excel 的公式、重算后区域与旁项不变。缓存值对比会接受静态填值，未采用。 |
| [OfficeRL-500](../../abra-experiments/task-28-next-data-integration/checks/compatibility/office_rl.json) | 525 个训练任务，Word 和 PowerPoint 各 175 个，350 对文档包有效，涉及 355 种规则。实取[发布方依赖和 LibreOffice 发行包](../../abra-experiments/task-28-next-data-integration/checks/office.environment.json)。 | [目标沙盒加载探针](../../abra-experiments/task-28-next-data-integration/checks/office.load.json)缺 24 项外部动态库，程序退出 127。仅验证了提取的核心文件。替代镜像只核实清单。缺完整渲染、字体及重存一两次后的正反对照，暂时保留为环境缺口。 |

**环境边界。** 三项 SWE 分别读取了代表镜像的清单和配置，压缩量约 5.56、10.18、1.42 GB。没有把检查镜像清单算作启动成功。[提交契约对照](../../abra-experiments/task-28-next-data-integration/patch_contract.mjs)验证了普通提交及工作树模式的区别。现有内网同步可复用成品镜像，分析机有 crane，禁网客体缺 Docker、Podman 和 Apptainer。两项终端构建及三项 SWE 都需要另行验收环境制作或官方运行器，超出本轮局部改动范围。各项的 [版本摘要](../../abra-experiments/task-28-next-data-integration/sources/)和[镜像证据](../../abra-experiments/task-28-next-data-integration/checks/images/)单列保留。
