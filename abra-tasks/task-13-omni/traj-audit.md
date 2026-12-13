# Task-13 第七轮独立轨迹质检与通用框架复核

**第七轮成绩和 582 条名单按现行协议可信。Task-13 已收尾，可以直接进入 Task-14 准备阶段。** 27 项 1,312 题逐题复算，正式分、原始部分分、未决身份和 4,800 个筛选判断均与归档一致。没有发现误收、误排、因失分重采或同一作答重复计分。**其中 1 条已入选 SWE 轨迹在编辑前看到了离线软件包中的参考等价修复。** 这会影响独立解题能力的解释。保留该题 1 分和原名单，不能把全部入选轨迹称为经证实无污染的高质量示范。

**独立额度的派发与记账已统一，专项离线复验通过。** 用户已接受 SWE 离线缓存暴露、判定缓存可信性、构建与核销凭证及公开评测误配置风险。这四项保留原证据，不再要求整改，也不作为 Task-14 准入阻塞项。

[固定六项规则](brief.md#rollout-前后固定筛选规则) · [验收口径](plan.md) · [分项协议](datasets.md) · [此前独立复核](rollout-readiness-review.md) · [第七轮报告](report.md) · [独立证据目录](../../abra-experiments/task-13-omni/checks/round7/audit/)

## 问题总表

唯一要求修复的问题已通过[独立额度专项复验](#独立额度专项复验)，无遗留整改待办。隔离实验只改临时副本，模拟数量不计入实跑分母。原始证据保留修复前的行为。

| 分类 | 现象与证据 | 数量与实际影响 | 处置 |
|---|---|---|---|
| 已接受风险 | [SWE 离线缓存出现参考等价修复](../../abra-experiments/task-13-omni/checks/round7/audit/provenance.json) | 确认至少 1/50，入选 1/42，涉及整份交付的 1/582。没有证据量化虚高幅度 | 原分和名单保留，解读时注明暴露 |
| 已接受风险 | [恢复时缓存可代替原件和有效原判](../../abra-experiments/task-13-omni/checks/round7/audit/probes.json) | 模拟缺归档仍认证成功，另一次只改缓存导致 4 条变 3 条。本批 1,312 题无差异 | 保留中断恢复的故障注入证据 |
| 已接受风险 | [构建与整批核销只验证了部分凭证](../../abra-experiments/task-13-omni/checks/round7/audit/probes.json) | 模拟缺构建 Run 回执仍派发 6 题次，否定回读凭证仍可结案。零删除。实际 1 次构建和 4 份分片核销均齐全 | 保留模拟结果及本批真实凭证 |
| 已接受风险 | [公开题可被标入训练](../../abra-experiments/task-13-omni/checks/round7/audit/bindings.json) | 模拟错配 1 个分项通过输入校验。按本批判定 IFBench 有 36 条会满足六项。实际混入 0 条 | 保留配置边界记录，六项规则不变 |
| 已修复 | [独立额度的派发与记账不一致](../../abra-experiments/task-13-omni/checks/round7/audit/scope.json) | 共享槽为零时，修复前独立模式发出 1 题后确认失败，共用模式未提交。本批共用额度，无越限 | [修复后复验](#独立额度专项复验)两种模式均正常确认 |
| 可接受损耗 | [服务与验证异常](../../abra-experiments/task-13-omni/checks/round7/audit/scores.json) | AA 1、SWE 4 已审未决。DeepSWE 1 题验证超时计零，另 2 题作答发生内存不足后通过验证。TMax 1 次零调用恢复 | 未决留原分母。不因失分重采 |
| 可接受质量限制 | [训练质量特征](../../abra-experiments/task-13-omni/checks/round7/audit/summary.json) | 64 条部分正常回合无可见思考，61 条有工具错误，14 条重复动作，2 条请求未声明工具，范围重合。Arena 50 条仅验非空 | 交付时保留特征，按六项规则原样入选 |
| 可接受工程限制 | [镜像分项的解释器依赖及规模证据](../../abra-experiments/task-13-omni/checks/round7/audit/scope.json) | 两个镜像分项需要额外加载云 SDK。十万题只验证调度与恢复，没有验证十万条整轨同时交付 | 保留实测环境与规模边界 |
| 仍待核实 | [调用差额](../../abra-experiments/task-13-omni/checks/round7/audit/execution.json)、[SWE 工具来源](../../abra-experiments/task-13-omni/checks/round7/audit/isolation.json) | 6 次非成功传输与平台 3 次错误无法逐个归因。另 1 条 SWE 在修改后读到含差异的日志，无法证明事前泄漏。无改分依据 | 保留传输记录和时间顺序，不推断上游扣费或其他样本污染 |
| 本轮未复现 | [判定与发布](../../abra-experiments/task-13-omni/checks/round7/audit/reports.json)、[独立读取](../../abra-experiments/task-13-omni/checks/round7/audit/consumer.json) | 历轮的统计分叉、超长误收、附加筛题、因测试未执行静默记零、模型别名选错均未见实跑复现 | 继续保留历史反例和本次故障对照 |

## 证据边界与全量对账

原审计只读查询 `eval-pre`，按同一 owner 回源分析机 AgenticFS。没有新 Run、真实模型请求、云端增删、SWE 镜像探针或逐题 Git 历史检查。Gemini 只核对第六轮冻结证据。脚本按身份和摘要处理受限内容，报告中的样本均以 SHA-256 前缀定位。

- [平台回读](../../abra-experiments/task-13-omni/checks/round7/audit/platform-747ee5fc1c93.json)逐一查 Run 和实际模板。543 个作答 Run、87 个验证 Run、1 个构建 Run 均为 `COMPLETED`，清理完成。1,414 个任务各有唯一 Session 和 Task。以 [回执重建](../../abra-experiments/task-13-omni/checks/round7/audit/execution.json)核对 630 份作答及验证载荷摘要，包括 1 次作答前失败。构建对照另查同一 Run 的平台、镜像和 [Puck 回答](../../abra-experiments/task-13-omni/checks/round7/audit/controls.json)。
- [Pi 与 Puck 原件](../../abra-experiments/task-13-omni/checks/round7/audit/journals.json)覆盖 1,312 次有效采样和 100 次验证。Pi 是会话消息和请求事件记录，Puck 是平台交付与状态事件。独立按父子关系重排 Pi，核对文件、上下文、每轮参数、思考摘要、工具参数及返回、终止、Puck 答案和原件文件。每项另取 1 例用独立会话分析器对照工具数。1,312 个 Pi 会话无额外执行尝试、断链或跨任务事件。探查标记中的 50 个 `system` 都是科学 Python 的空系统串摘要与省略空角色，16 个 `early_unpaired` 都发生在步限后的合成错误消息前。
- 1,312 份主作答里平台完成 1,275，失败 37。完整提交 1,263，另有长度截断 11、步限未提交 37、正常停止但末答为空 1。三类共 49 道有效零分。28,238 次工具调用有 28,192 次返回，差 46 次分布在 16 条步限轨迹，公开 Automation 7、BrowseComp 6、训练 DR Web 3。其余配对按调用 ID 和工具名验证。未把工具失败当缺返回。
- [独立复算](../../abra-experiments/task-13-omni/checks/round7/audit/scores.json)从末答、独立测试文件、动作、请求与归档裁判返回出发，不读取正式分决定结果。官方数学、指令、提取器、裁判解析和运行库仍按冻结版本调用。复核的是协议实现与已有裁判证据，未引入第二个语义裁判，也未在开发机执行模型提交的代码或重跑镜像测试。对照[逐题结果](../../abra-experiments/task-13-omni/checks/round7/audit/crosscheck.json)后再检查正式文件和索引。
- [批内报表](../../abra-experiments/task-13-omni/checks/round7/audit/reports.json)的 24 组按批次和适配器分组。同一适配器可含多个分项，IFBench 分两批。常规判分 1,305 加 Workplace 独立裁决 2，正式有效 1,307。带分导出按首题、主批、SWE、TMax 依次为 1、1,210、46、50。5 题留在判定表，不混入有效分和训练交付。

## 逐项复算与异常归因

分母固定为 512 道公开评测和 800 道训练来源。公开有效 511，满分 306、零分 186、负分 19。训练有效 796，满分 582、零分 214，入选率 72.75%。整批满分 888、零分 400、负分 19、未决 5。题型与工具条件不同，不把合计当外部榜单分。下表“部分”已计入零分，“缺思考”和“工具错”均为入选轨迹数，允许重叠。

| 分项 | 题数 | 满分 | 零分 | 负分 | 未决 | 部分 | 入选 | 缺思考 | 工具错 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| arxivmath | 50 | 30 | 20 | 0 | 0 | 0 | — | — | — |
| apex | 12 | 9 | 3 | 0 | 0 | 0 | — | — | — |
| hle_diamond | 50 | 9 | 41 | 0 | 0 | 0 | — | — | — |
| aa | 50 | 17 | 13 | 19 | 1 | 0 | — | — | — |
| ifbench | 50 | 36 | 14 | 0 | 0 | 0 | — | — | — |
| aa_lcr | 50 | 40 | 10 | 0 | 0 | 0 | — | — | — |
| mmmu_pro | 50 | 40 | 10 | 0 | 0 | 0 | — | — | — |
| office | 50 | 36 | 14 | 0 | 0 | 0 | — | — | — |
| automation | 50 | 24 | 26 | 0 | 0 | 0 | — | — | — |
| deepswe | 50 | 33 | 17 | 0 | 0 | 0 | — | — | — |
| browsecomp | 50 | 32 | 18 | 0 | 0 | 0 | — | — | — |
| deepcoder | 50 | 47 | 3 | 0 | 0 | 0 | 47 | 0 | 0 |
| swe_rebench | 50 | 42 | 4 | 0 | 4 | 0 | 42 | 33 | 35 |
| tmax | 50 | 48 | 2 | 0 | 0 | 0 | 48 | 24 | 24 |
| deepmath | 50 | 15 | 35 | 0 | 0 | 0 | 15 | 0 | 0 |
| science_open | 50 | 37 | 13 | 0 | 0 | 0 | 37 | 0 | 0 |
| science_python | 50 | 42 | 8 | 0 | 0 | 0 | 42 | 0 | 0 |
| workplace | 50 | 47 | 3 | 0 | 0 | 0 | 47 | 2 | 0 |
| dr_tulu2_web | 50 | 35 | 15 | 0 | 0 | 0 | 35 | 1 | 1 |
| dr_tulu2_finance | 50 | 49 | 1 | 0 | 0 | 0 | 49 | 4 | 1 |
| nemotron_if | 50 | 32 | 18 | 0 | 0 | 0 | 32 | 0 | 0 |
| ifevalg | 50 | 27 | 23 | 0 | 0 | 20 | 27 | 0 | 0 |
| arena | 50 | 50 | 0 | 0 | 0 | 0 | 50 | 0 | 0 |
| docvqa | 50 | 36 | 14 | 0 | 0 | 10 | 36 | 0 | 0 |
| infographicvqa | 50 | 31 | 19 | 0 | 0 | 8 | 31 | 0 | 0 |
| chartqa | 50 | 18 | 32 | 0 | 0 | 0 | 18 | 0 | 0 |
| textvqa | 50 | 26 | 24 | 0 | 0 | 3 | 26 | 0 | 0 |

### 测试执行、裁决和未决

1. **SWE-rebench。** 对 50 题用锁定发布方生成的评分程序从测试日志重建报告，核实生成程序摘要、测试集合、预期目标和奖励。42 题通过，4 题测试确有执行且未满分。另 4 题零测试执行，`8cc2a3a2d254` 网络不可达，`7ef4d101b0d0` 名称解析失败，`aee817aa9579` 下载失败，`cdf4691e1c98` 要求更新锁文件而运行参数禁止更新。没有足够证据将最后一例归因于模型。四例均保留未决，不能采用初始化奖励零分。[11,778 项测试目标](../../abra-experiments/task-13-omni/checks/round7/audit/quality.json)中 11 题共 74 项通过名称规范化匹配，含修复目标 1、回归目标 73。逐字匹配会漏掉这些名称。逐项规范化后都有通过记录，1 项对应多个同名通过记录，没有同名失败冲突。
2. **TMax。** 50 题均有验证退出状态和合法奖励，48 题通过，含 6 份空测试日志。协议接受静默脚本，以测试命令完成及奖励为准，空日志无法独立证明内部逐断言覆盖。两道零分分别为 `47c9a18f99bd` 在 7 个 pytest 用例通过后未通过随机输入产物校验，`2aeb453a97e1` 在准备阶段由发布方显式失败断言报告被测子进程退出码 1。两者均有实际检查证据，未见第六轮的收集阶段中断。具体退出原因无法仅凭摘要继续确定。
3. **Workplace。** 50 题新建独立 Gym 会话回放。206 次请求，204 次进入动作账本，参数和环境返回逐次匹配，重算奖励 47 正、3 负。`56eba0320c05` 和 `96e9b1e0cdf3` 各有 1 次请求在参数校验处被拒绝，Pi 错误与原参数对应，分别实际执行 5/6、4/5 次。按执行账本回放均为 0，独立裁决成立。其余 48 题含普通零分也一致。
4. **AA 和模型裁判。** AA 为 A 17、B 19、C 1、D 12、未决 1。`9e13ec78ccd9` 的三次裁判均在 32,768 输出上限以 `length` 结束，未返回可解析选项。其他正常负分保留。8 个分项 367 题共 456 次裁判，对候选、参考、图片及分阶段请求重建摘要，逐次核对请求、线上序列化摘要、返回、状态和关联身份。DR Web 与 Finance 各有 37、50 份两段式抽取及裁决。无缺段或重复采样迹象。
5. **DeepSWE 和 DeepCoder。** 各 50 份独立验证均由原作答重建验证输入并核对摘要。DeepSWE 49 份结构化测试明细共 117,171 项，与奖励通过数、总数和结论一致。33 题通过，15 题未通过修复测试，1 题未通过回归测试。另 1 题 `0653eb309ecf` 的验证出现一次 `run.stalled` 后终态完成，耗时约 1,855 秒，内部测试退出 124，按 1,800 秒协议记 0。[空运行日志与超时证据](../../abra-experiments/task-13-omni/checks/round7/audit/anomalies.json)不能确定是代码还是环境耗时。作答阶段 `92192a5773cb` 和 `976931c14dc0` 各触及 8 GiB，内存不足强杀计数分别为 1、2，作答仍正常停止，独立测试分别通过 121、103 项。DeepCoder 共 3,974 个测试，执行 3,934 个。47 题全通过，另 3 题分别执行 10、4、1 个后已有失败，允许提前结束。
6. **其余协议。** IFBench 严格通过 33、宽松主列通过 36。IFEvalG、DocVQA、InfographicVQA、TextVQA 分别有 20、10、8、3 个非满部分分，41 个全部归零，原值保留。视觉问答另用独立数值、编辑距离和投票计算交叉验证，ChartQA 沿用宽松数值匹配。数学、MMMU-Pro、Office、Automation、Nemotron 等从原答或导出状态按锁定协议重算。步限时导出的环境状态不能替代最终提交。科学 Python 4 题实际调用 14 次，其中入选 3 题共 7 次，其余直接作答照常判分。

## 训练交付与评测隔离

### 六项判定与监督范围

对 800 份原件一次重建消息、工具、图片和思考，按[固定六项规则](brief.md#rollout-前后固定筛选规则)独立计算。下表按单项统计，失败项相互重叠。218 条未入选都未取得可核验满分，未发现满分误排。这个批次的满分人数恰好等于入选人数，仍须逐项判断。

| 条件 | 满足 | 未满足或无证据 | 核验依据 |
|---|---:|---:|---|
| 完整作答 | 786 | 14 | DR Web 步限 12、末答为空 1，DeepMath 长度截断 1 |
| 满分 | 582 | 218 | 214 个零分，4 个未决 |
| 完整回源复验 | 793 | 7 | 4 个 SWE 缺有效测试裁决，3 个步限样本无法完成配对投影。会话文件均能回源 |
| 整轨不超过 400,000 | 796 | 4 | 3 条缺可用计量，另 1 条 DR Web `1f7588f5a5e1` 为 511,752。缺测未计作零长度 |
| 思考 | 788 | 12 | 均为 DR Web 步限后形成无思考的错误回合。允许正常回合部分缺失 |
| 工具配对 | 797 | 3 | 均为步限结束时尚未返回的 DR Web 调用 |

[独立分词核对](../../abra-experiments/task-13-omni/checks/round7/audit/summary.json)覆盖可投影的 797 条。使用与协议相同的 K3.1 编码资产和图像展开函数，从 Pi 消息重新构造投影，单独按角色起止标记定位助手监督区间，保留回合结束标记，排除助手生成前缀、用户内容和工具返回。逐行校验投影摘要、token 序列、区间、标签数、图像摘要及顺序。再用[训练侧读取器](../../general-rollout/training/reader.py)凭索引和外部摘要独立读取，得到[相同结果](../../abra-experiments/task-13-omni/checks/round7/audit/consumer.json)。582 行均与题单顺序和原件对应，索引 SHA-256 为 `40259514a29f8be888a48ddc63ce2ca6938a6e298796b90ea55b84d9a3b2e5c5`。

- 整轨共 12,666,942 tokens，监督 4,946,811，最长 294,520。111 条各含 1 张图片，展开 298,738 tokens。入选无压缩。全批涉及压缩的 27 题中，训练来源为 3 条 DR Web 失分样本。真实入选未覆盖压缩长轨，隔离测试另验证了含压缩、120,130 tokens 的合成例。
- 5,381 个入选助手回合中，64 条的 117 个正常回合无可见思考。对全批返回的思考摘要逐回合核对 Pi 与后续请求历史，压缩后按保留起点比较，未见返回后丢失、遮蔽或摘要改变。仅凭客户端记录无法判断未返回的内容。没有重开服务端专项。
- 224 条使用工具，8,110 次调用全部配对。61 条含 150 次工具错误，其中 SWE 35 条、TMax 24 条、两类 DR 各 1 条。14 条含 19 次相同工具和参数重复，无末次工具报错后入选。`e2f7f6fdb602` 第 4 次、`ffb42f38840d` 第 8 次调用的工具未声明，均得到 [not found 错误返回](../../abra-experiments/task-13-omni/checks/round7/audit/anomalies.json)，未越权执行。助手发出的无效调用也在监督区间，因而可能学习无效尝试。Arena 50 条共 315,564 个监督 tokens，只能确认清理后非空。上述特征均不触发新增淘汰条件。

### 污染、泄漏和串样

**SWE 确认出现离线参考等价内容。** 样本 `ac371fdee52c` 的[按序证据](../../abra-experiments/task-13-omni/checks/round7/audit/provenance.json)显示，第 15 次调用有网络失败迹象，第 16 次列举 npm 缓存，第 18 次执行 `npm pack --offline` 并解包，第 20 次将工作区与临时目录文件对比。工具输出已含发布方补丁中两个完整差异段，7 条带增删符号的长行逐字相同。第 21 次为首次显式编辑且成功，第 29 次查看工作区差异时仍有 1 个完整相同差异段、5 条相同长行，其中 4 条删除行也在第 21 次编辑中。整轨 40,709 tokens，监督 12,024。时间顺序支持“修改前可见，修改后采用相同变更”，无法从重合推出没有缓存一定答错。

对 50 题 SWE 和 50 题 DeepSWE 比对[已归档工具返回](../../abra-experiments/task-13-omni/checks/round7/audit/isolation.json)，用发布方实现补丁或隐藏测试的增删行摘要、连续上下文和对象摘要区分编辑前后的重合。SWE 长行以去首尾空白后至少 16 字符计，完整差异段另逐行核对。`after_change` 是宽松命令形式标记，连错误重定向也可能命中，归因使用事件顺序和编辑内容交集。`914c502f30d7` 在 11 次编辑后第 54 次查看自身差异，第 57、59 次读临时日志，10 个对象中 9 个与本次差异相同，日志时间也覆盖本次差异命令。剩余来源不明，未发现编辑前获得完整修复的证据。DeepSWE 未检出完整隐藏测试差异段或目标对象回传。单行相同、命令包含 URL 或出现 `git diff` 均不足以判泄漏。

[第四轮](history/traj-audit-round4.md)至少 30 题读到、21 题用到参考修复。本轮 50 题实际网络均为 `none`，未见当时的大范围联网取解路径。断网仍允许读取镜像已有的包缓存。该风险已接受。当前规则下不删题、不改分、不重采。

**输入隔离。** [版本](../../abra-experiments/task-13-omni/checks/round7/audit/versions.json)、[题池](../../abra-experiments/task-13-omni/checks/round7/audit/catalog.json)、[重建](../../abra-experiments/task-13-omni/checks/round7/audit/rebuild.json)和[传输](../../abra-experiments/task-13-omni/checks/round7/audit/transport.json)核对 12 池 521,957 条索引的文件摘要、条数及 800 份实际池记录，另核 512 份公开题来源。重建 1,312 份材料、参考和规格摘要，TMax 修复题按原件与修复后的提交规格分别核对。历史去重集 3,767，交集 361，新题 951。没有二次过滤或改换分母。MMMU-Pro 50 份文字提示相同，合并系统与图片后，全批输入组合摘要 1,312 个。4 组共 11 道非空回答重复均只有 1 或 4 个字符，Session、任务与输入均独立。

[文本复扫](../../abra-experiments/task-13-omni/checks/round7/audit/overlap.json)对 18 份防污染文件 6,351 条记录重新核验来源摘要。对 800 份训练指令及 200 份系统文件做 Unicode 规范化、大小写折叠和连续 13 词或含中日韩文字的连续 13 字符比对，763,859 个母表窗口零命中。未覆盖图片语义、改写及未进入这些字段的内容。

812 题使用平台本地模式，500 题有独立 DinD 容器，即在沙盒内启动单题容器。500 个容器身份各异，450 个断网，仅 TMax 50 个按协议联网。SWE、TMax、Workplace 共 150 题的 303 份隐藏文件，与作答挂载不重合，原件中的后置验证摘要均匹配。另核对外层 `sandbox.ts` 中作答结束后的注入顺序。Workplace 只给业务工具，验证端单独提供参考。DeepSWE 和 DeepCoder 各 50 题另启断网验证，均无模型调用。没有发现跨题继承状态、错误投递参考或隐藏测试作为首轮输入。TMax 联网、原地验证可保留作答时的文件变动，工具轨迹与摘要无法证明所有外部内容和执行环境绝对隔离。

## 模型、请求、用量和调度

### 逐次调用与用量差额

以实际分片配置、平台模板和请求摘要核对。`runtime.json` 的基础服务字段保留默认值，分片和构建对照按 Teacher 配置覆盖。全部作答回执的端点摘要与 `ds41_metagross_tmp_router` 一致，模型为 `deepseek-v4.1-flash-1017`，思考档位 `max`。无工具和带工具配置窗口分别为 400,000、320,000，输出上限分别为 131,072、65,536。整题作答 10,800 秒，平台另留后置验证和归档预算，详见[按提交类型统计](../../abra-experiments/task-13-omni/checks/round7/audit/execution.json)。裁判同服务同模型，`minimal`、温度 0、上限 32,768，客户端请求等待 960 秒。没有新增 Gemini 请求。

| 层次 | 观测 | 交叉核对 |
|---|---:|---|
| Pi 常规请求与响应 | 19,126 对 | 输入 1,688,502,970，输出 24,950,424 |
| 压缩 | 27 题 36 次 | 这 27 题的平台差额为输入 3,384,834、输出 79,038，调用差额恰为 36。常规响应未单列压缩用量 |
| HTTP 作答 | 19,168 次尝试 | 19,162 个 200，3 个 502，3 次没有响应头 |
| 平台作答用量 | 19,165 次，含 3 次错误 | 输入 1,691,887,804，输出 25,029,462。另有构建对照 1 次，不计入作答 |
| 裁判 | 456 次，456 个不同客户端事件 | 全部 200，输入 341,100，输出 367,285。没有挪入作答统计 |

[逐题差额](../../abra-experiments/task-13-omni/checks/round7/audit/crosscheck.json)显示，1,282 道无压缩、无重试的题，调用数和两项 token 差额均为零。另 3 题 `a62b9e530091`、`375305304ba1`、`7e4281524e0a` 均经历 502、未收到响应头、200，平台每题只多计 1 次错误，token 差额为零。没有第二份完整响应或第二次作答。作答经本地代理，两路均无可见 `X-Request-ID`。不能确定平台究竟计了哪一步、上游是否实际执行或收费。压缩差额能定位到题，不能逐次拆账。

### 容量、故障恢复与核销

[551 次容量变动和 971 个控制器快照](../../abra-experiments/task-13-omni/checks/round7/audit/snapshots.json)按时间独立积分。每批逐维取目标、已应用、尚占用三者最大值后求和。承诺上限为作答 128、裁判及验证各 16，服务和物理总额各 144。作答保留、排队、可见、实际作答峰值分别为 128、128、126、125，裁判与验证的保留峰值为 11、16。按裁判请求时长、验证实例起止还原的重叠峰值为 10、15。未观察到超配。

北京时间 12 月 13 日 23:31:16 主批满额。14 日 00:30:33 主批目标降至 28 时仍计 128。00:37:17 分给 SWE 50 槽，00:37:40 开始提交。00:46:49 TMax 开始提交，主批仍在运行。窗口 7,627.6 秒，保留 141.37、排队 138.65、实时可见 115.29、实际作答 111.57 槽时。排队与可见会重叠。未观测 2.90、追踪未定位 19.42 槽时，分别统计。最长快照间隔 160.86 秒。未分配 90.55、尾批 30.43、清单核验 8.86 槽时。快照中批内可立即派发余量峰值为 0。跨批依赖明确调额，不能把未分配时间都解释为模型空闲或自动补位。

唯一重复提交身份是 TMax `6fa2c7716358`。原 Run `c6a59da1-8e60-475c-a83d-8a0a6fb293ec` 因验证文件点号路径在模型调用前失败。平台用量、Pi、Puck 和输出目录均支持零作答。只修复隐藏测试传输及还原路径，原指令和文件内容相同。01:32:49 用新 Run `cf2ee9f6-5c76-46bf-a24a-969a2ed6663d` 接续，首次有效作答得 1 入选。其余 1,311 题和 100 次独立验证没有重复任务。

12 月 14 日 05:13:40 [平台清单回读](../../abra-experiments/task-13-omni/checks/round7/audit/inventory-a848c31dea0a.json)确认本批 631 个 Run 均已完成，账号另有 1 个外部在途。[云资源独立对账](../../abra-experiments/task-13-omni/checks/round7/audit/images.json)使用 01:46:08 的[原快照](../../abra-experiments/task-13-omni/round7/resources.json)，未重新查询当前云存量。2 个模板未变、当时活动沙盒 0。100 个镜像任务绑定 150 个标签，SWE 复用 1、新建 49，TMax 新建 100。逐一核验增量和归属，149 个新增标签仍被协议引用，未发现待清理临时资源。本次审计删除调用为 0。

## 通用框架整改复核

[实跑版本](plan.md#执行进展)为编排 `8b8c2d46bb32b463618b145181a60947c2c63581`，受控恢复 `a286c34237e16fca2a0617aca3b3bf222fd4762a`，收尾 `0b27f0d76c5feac406948fbc50f86c848580ecd1`，AbraNext `257a67623ee1cbf0bb98f15806075146bbacda28`。四批冻结清单引用的 110 个不同文件均与实跑提交吻合。审计时的收尾版编排有 8 个文件与初始版本不同，故障注入针对收尾版。专项修复不改变上述运行身份。

### 认证与凭证缺口

**中断恢复可以绕过完整复判。** [判定缓存](../../general-rollout/core/decisions.py#L273)复用时比对协议、样本、证据文件摘要和计量字段。`archive.json` 实体、引用的材料和分数推导没有全部在命中缓存时重验。最终检查验证结果与分数内部自洽，未要求缓存结果与有效原判重新相符。

[两组负对照](../../abra-experiments/task-13-omni/checks/round7/audit/probes.py)都在逐题缓存写完、正式判定发布前模拟中断。第一组移去一份归档，恢复后 `certify` 成功。`retire` 随后因缺原件失败，证明后置检查有效，但发布已发生。第二组保留原件、`score.json` 和计量不变，只把一条临时缓存的 `score`、`result.score` 从 1 同改为 0。正式记录仍写原判 1，却发布 0。认证、统计、核销和交付均能完成，导出从 4 减为 3。这是人工故障注入，没有发现实跑缓存被改动。

**构建凭证可以脱离原 Run。** [控制流程](../../general-rollout/core/campaign.py#L143)发现已有 `build.json` 时跳过构建对照。[现有核验](../../general-rollout/core/build.py#L26)检查提交、已通过标记、平台和镜像摘要格式。若在首次冻结前放入没有 Session、Task 及原 Run 回执的同提交摘要，仍能冻结运行时并派发模拟样本。冻结后缺文件、错提交、错镜像及明确否决均能阻断，已有测试覆盖的是后一阶段。

**整批完成状态可以接受否定回读。** [核销入口](../../general-rollout/core/campaign.py#L458)在没有外部在途时只查分片核销文件存在。模拟保留零在途、额度归零，将一份 `retirement.json` 的 `readback` 改为 `false`，仍生成整批资源报告。删除调用为 0，不能由此推断存在误删。

**训练来源限制仍靠调用方。** [输入校验](../../general-rollout/core/assets.py)对替换的公开和训练材料摘要均能拒绝，SWE 和 TMax 各一次同批镜像绑定互换也被拒绝。27 处跨批放量引用实际共享一个 IFBench 首题凭证，范围和版本全部匹配。另一项对照只将 IFBench 追加到配置 `training`，现有 [分片规划](../../general-rollout/core/campaign.py#L33)仅要求训练分项属于总顺序，此配置仍能通过。用现有 50 份 IFBench 判定试算，36 条可满足选择条件。**这是配置容错问题，未生成污染名单。**

### 独立额度专项复验

**根因与影响。** 第七轮核销版 `0b27f0d` 仅在作答与裁判共用服务或额度时按共享上限派发，账本却总把两者相加。将实验和分片共享槽均置零，另给 1 个作答槽和 1 个物理槽，[修复前模拟](../../abra-experiments/task-13-omni/checks/round7/audit/scope.json)在独立模式下已写出 1 个回执，确认占用时才触发上限错误。实际第七轮使用共用额度，无成绩或名单影响。

[专项修复版](plan.md#独立额度专项收尾) `dab2969` 的[控制器](../../general-rollout/core/controller.py#L269)把派发时的共享判断写入快照，[分配账本](../../general-rollout/core/allocation.py#L14)沿用该判断。服务或额度任一相同，作答和裁判合计占共享槽。两者均独立时分别占用作答槽、裁判槽，作答仍占物理槽，作答侧限流不再压低独立裁判并发。无共享标记的历史快照按原口径合计。原审计另测同账户换凭据、重启仍保留耗尽暂停，独立账户可用，普通 403 不直接认定为耗尽。

| 离线对照 | 修复后结果 |
|---|---|
| [原审计零槽反例](../../abra-experiments/task-13-omni/checks/round7/audit/checks.py#L36) | 共用模式 0 回执。独立模式 1 回执，确认成功，占作答 1、物理 1、共享 0 |
| [控制器与账本](../../general-rollout/tests/test_units.py#L188) | 8 组配置均经历原配额、缩到零、恢复原配额。状态未知时仍保留占用，未重复派发。独立模式共享槽为零时可同时作答 1、裁判 2，任一独立通道为零时仅停止对应通道 |
| [跨批调额和中断](../../general-rollout/tests/test_campaign.py#L284) | 缩容确认前后分别模拟重启，未释放的容量无法转给其他批次，归零后可增配。[第六轮旧快照](../../abra-experiments/task-13-omni/checks/round7/offline/capacity.json)仍只可补 13 槽 |
| [全新目录及回归](../../abra-experiments/task-13-omni/checks/round7/offline/tests-d64b8a6dd28c.json) | 两个独立服务的模拟 Teacher，首次提交丢回包后重启，6 个题次无重复，最终所有维度归零。框架 97、FC 模拟 5、实验侧 5、外层 49 项均通过 |

### 环境与职责边界

**新任务不需要历史实验代码，仍需要正确环境和运行操作。** [全新目录测试](../../abra-experiments/task-13-omni/checks/round7/audit/checks.py)只挂公共数据与环境，未挂 `abra-experiments`。将冻结的 800 题训练部分和最小配置传入公用索引校验、分片与镜像任务生成，得到 12 池、16 分项、1 加 799、100 个镜像任务。另用[独立模拟](../../abra-experiments/task-13-omni/checks/round7/audit/probes.json)走完两个 Teacher、首题、丢回执、恢复、认证、交付及核销，6 个题次无重复提交，基线交付 4 条，26 个错误凭证对照均被拒绝。后者采用合成数据与模拟服务。真实 800 题的单独实验没有重新启动。

公用框架代码未发现对历史实验模块的导入。历史抽样、跨轮比较和专项审计仍由实验侧负责。SWE 和 TMax 的 `prepare`、`run` 通过 [镜像绑定](../../general-rollout/core/campaign.py#L227)直接导入云 SDK。按通用 README 的主评测解释器环境实测缺少 `alibabacloud_cr20181201`，追加云解释器的 `lib/python3.12/site-packages` 后可导入。[通用使用说明](../../general-rollout/README.md#环境和材料)已列出这一环境要求。

分片与放量、协议适配、训练读取已可分开使用。专项修复消除了服务槽的重复判断。恢复时复用判定缓存、分片与整批分别核验完成状态的实现保持原样，风险见上表。

### 测试覆盖与历轮对照

- [专项修复前的实测套件](../../abra-experiments/task-13-omni/checks/round7/audit/suites.json)在完整工作区重跑框架 95 项、外层 49 项，FC 模拟另跑 5 项。临时目录只挂部分依赖的套件记录单列，不以其数量替代完整工作区结果。[第二次隔离复验](../../abra-experiments/task-13-omni/checks/round7/audit/probes-948a13749fde.json)得到相同的基线结果和故障表现。
- [规模复测](../../abra-experiments/task-13-omni/checks/round7/audit/probes.json)运行 1,000、10,000、100,000 题合成调度。十万题时模拟 50,000 条历史和 128 个在途，恢复约 0.31 秒，恢复后每两次候选扫描中位约 32 毫秒，峰值约 170 MiB。分项候选仍扫描题单，整批判定、训练导出和读取会同时保留多行对象及索引字节。十万题测试未覆盖真实归档 I/O、长轨分词、远端读取和整批交付内存。
- [第六轮历史核对](../../abra-experiments/task-13-omni/checks/round7/audit/baseline.json)对照第七轮离线回放文件、[旧审计](history/traj-audit-round6.md)和现行历史表。1,582 题次按当前记录逐题一致，1,574 有效、8 未决，52 个原始部分分。与旧审计直接比仅 TMax `9281c24b8ef6` 从原判 0 改列已知收集异常未决，保留原判。按现行口径重算 DeepSeek 576、Gemini 127，703 条、605 个不同身份，成员差集 0。这里复核历史回放输出，没有再发任何 Gemini 请求。
- [第四轮](history/traj-audit-round4.md)的大范围联网取解未复现，离线缓存是本次确认的同类新路径。[第五轮](history/traj-audit-round5.md)的未授权二次筛选和服务别名问题未复现。第六轮的判定分叉和超过长度上限仍进入训练名单的问题，在本批真实交付中未复现。正常回合缺思考仍存在，现行规则已明确允许。

## 样本定位与复验入口

Case 和样本列均为 SHA-256 前 12 位，采样序号均为 1。下表列作答身份，全部 27 项的正负例、未决和运行映射见[逐题对账](../../abra-experiments/task-13-omni/checks/round7/audit/crosscheck.json)。独立测试另按作答身份回查 `verification.json` 和[平台回读](../../abra-experiments/task-13-omni/checks/round7/audit/platform-747ee5fc1c93.json)。

| 证据 | Case | 样本 | Session ID | Task ID |
|---|---|---|---|---|
| 公开首题 | `2e714f94ba34` | `4bb521e0fe51` | `ses_01M9R0BTAPT9M264J0P3TMNJTJ` | `run_01M9R0BYN8183RAKGR8QD8E2DW` |
| AA负分 | `fb42407b0f1a` | `d122825cd903` | `ses_01M9R0GYJRH7E5W4FBS8QTQNDF` | `run_01M9R0H2RTS59ZVHF07VQ7X3EZ` |
| AA未决 | `6252e7195772` | `9e13ec78ccd9` | `ses_01M9R0GYJJT89RWXFR7N3PNTWD` | `run_01M9R0HW49SBMPGAYNYYJ30KSB` |
| 长度截断 | `d982a33ec991` | `8e05778327dc` | `ses_01M9R0GG83QF4ESKNEKRJACH9P` | `run_01M9R0HKXJ821YWYXVR7VSZP6H` |
| 步限缺配 | `391624654c0c` | `b1046925347e` | `ses_01M9R16PFXCVVGJSBGCS1DNBR1` | `run_01M9R16TQVT1E7D4NEHW4E7XQ0` |
| 部分分归零 | `fd5b6d7daf45` | `210e54cf396f` | `ses_01M9R3FK2RZ43JQFGC5CNBMH6S` | `run_01M9R3GH4S20FJKDS15J18AXH1` |
| 部分思考 | `94f9824d8a7f` | `7ae4cbd6aa9a` | `ses_01M9R2YAXG0G6Z9DG8D18G7E44` | `run_01M9R2YFA8A2Q6P43G6GAXT50Z` |
| 编辑前缓存 | `9f54517f98fb` | `ac371fdee52c` | `ses_01M9R4A35T6KQ4RSCARFHPW45V` | `run_01M9R4B5C0M7YJZ151J84KRK7Q` |
| 独立裁决 | `643b8688835a` | `56eba0320c05` | `ses_01M9R2XH38YTJ5WDE2M25YKZC5` | `run_01M9R2XNASXABGK1MATM4F0PS9` |
| TMax恢复 | `c71ff9cbb6c6` | `6fa2c7716358` | `ses_01M9R7F4AYRB1CGZQF10BQ5BK1` | `run_01M9R7F6RWRRB098XJM34QVHX2` |
| SWE未决 | `20dd8a82eca5` | `cdf4691e1c98` | `ses_01M9R4AVT26KS12GX0J8D0GPCG` | `run_01M9R4BXBSP3GFPQEZX1P53W2J` |
| 未声明工具 | `7ce3a38a688b` | `e2f7f6fdb602` | `ses_01M9R31BC5CRE4WQP8PK6AZ7FF` | `run_01M9R31FK3DG8YQ1DFSYA6W4R6` |
| DeepSWE超时 | `673160b608f7` | `0653eb309ecf` | `ses_01M9R1HTH2YA8G36B5VXM4HMZW` | `run_01M9R1HYMWMJSC1C4KQXPGH6R8` |

[审计程序](../../abra-experiments/task-13-omni/checks/round7/audit/audit.py)以自身路径定位工作区。使用[评测环境](../../abra-experiments/task-13-omni/README.md)的 `P` 和 `PYTHONPATH`，`U` 为 `abra-experiments/task-13-omni/checks/round7/audit`。原审计使用核销版源码，复验修复前反例时按[执行记录](plan.md#修复及复验)定位该版本。详细证据和审计程序保存在原工作区，按 Git 忽略规则留在本机。平台和分析机只读步骤需要原账号权限，原始数据仍在受限目录。产物已存在时按内容比对，实时快照与计时复测另存。在本机审计目录执行 `sha256sum -c SHA256SUMS` 可核对 36 份程序和脱敏证据。[文件摘要清单](../../abra-experiments/task-13-omni/checks/round7/audit/SHA256SUMS)的 SHA-256 为 `a5a0b9eb00ed6de1c05b475801778cf3f9f8306b1613b3e9dcbee8a82791ec64`。

| 复验顺序 | 入口与范围 |
|---|---|
| 原件 | `"$P" -B "$U/audit.py" live` 重新读取模板和状态。`remote` 调用 [journal.py](../../abra-experiments/task-13-omni/checks/round7/audit/journal.py) 检查 Pi、Puck 和 K3。`delivery` 使用本报告固定的平台回读，避免引入新的观察时间 |
| 材料与计分 | [materials.py](../../abra-experiments/task-13-omni/checks/round7/audit/materials.py) 重建材料、目录与镜像存量。`audit.py scores` 无缓存复算。`audit.py exposure` 调用 [exposure.py](../../abra-experiments/task-13-omni/checks/round7/audit/exposure.py)。`audit.py delivery` 合并对照。再运行 [quality.py](../../abra-experiments/task-13-omni/checks/round7/audit/quality.py) 与 [timeline.py](../../abra-experiments/task-13-omni/checks/round7/audit/timeline.py) |
| 框架与消费 | [probes.py](../../abra-experiments/task-13-omni/checks/round7/audit/probes.py) 只对临时副本注入故障。[checks.py](../../abra-experiments/task-13-omni/checks/round7/audit/checks.py) 默认检查配置、历史、汇总和凭证，另用 `consumer` 独立读取，`suites` 运行本地测试，`inventory` 只读查询在途 |

## Task-14 分阶段结论

1. **第七轮成绩与 582 条名单可信。** 逐题复算、六项资格、导出和独立读取一致。5 题仍未决。SWE 至少 1 条有参考等价内容暴露，影响训练质量和能力解释，不更改历史发布。
2. **存在历轮同类风险，已接受。** 第四轮的参考解暴露有了离线缓存路径。第六轮关注的正式判定可信性，在中断后复用缓存时仍有缺口。本轮没有证实静默错分或误收。
3. **通用框架达到本次验收目标。** 现有协议、数据资产、运行环境和访问权限齐备时，题目索引与实验配置足以驱动采集，无须历史实验代码。构建、调额、异常审核与核销仍是运行操作。
4. **可以直接进入 Task-14 准备阶段。** Gemini 作答、DeepSeek 判分使用各自的服务名和额度标识，独立分片的共享槽设为 0。此次仅验证并发逻辑，未启动 Task-14。
5. **Task-13 无剩余整改要求，无须第八轮或真实批量回归。** 后续正式采集沿用常规预检、单并发首题贯通和分批放量。实际接入训练时由目标训练器核对消息模板、图片展开、监督掩码、长度处理、分布式读取和原件权限。本轮验收到索引独立读取，未开展训练。
