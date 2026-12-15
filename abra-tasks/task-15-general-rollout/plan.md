# Task-15 通用训练轨迹续采方案

**按[方案 F](brief.md)新增 4,000 题，分四批依次采集，每批 1,000 题。首批 16 项题数复算全部吻合，预计入选约 682 条、4.1652M 个监督 tokens。** 第 2～4 批各自在上一批通过质检、交付回读、异常对账和资源核销后校准题量，再冻结题单。沿用 `whole-v1`，没有确证的新缺陷就维持原规则。任务止于训练数据交付。

## 首批配比与逐批校准

**配比按累计入选监督量计算。** 已核对 Task-14 [派发记录](../../abra-experiments/task-14-general-rollout/checks/dispatch.json)、[正式清单](../../abra-experiments/task-14-general-rollout/checks/whole-v1/delivery.json)和[独立回读](../../abra-experiments/task-14-general-rollout/checks/whole-v1/readback.json)。本地冻结题单与正式索引的 SHA-256 均与清单一致。按样本指纹、分项和监督量将正式索引与[逐轨决定](../../abra-experiments/task-14-general-rollout/t14-b01/post-rollout/whole-v1/decisions.json)关联，770 行全部匹配保留项，合计 7,994,986 个监督 tokens。分母取全部 1,000 道派发题。旧版 834 条只用于复验。

对每项，记方案 F 权重为 w，Task-14 起各批最新生效索引的累计监督量为 S，累计实际派发的不同题数为 N。**单位产量 y = S / N，剩余目标 D = max(0, 160,000,000 × w − S)。** 科学两项分别用 18% × 9/19 和 18% × 10/19，全程用未舍入值。150M～200M 是长期规划范围，本次题量固定。

1. 各项按 D / y 折算所需题数，等比例缩放到 1,000 题。若某项缩放后的题数超过可用余量，该项取余量上限，其余项按 D / y 重新分配剩余名额，直至均未超限。用最大余数法取整，先向下取整，余位按小数部分从大到小补齐，平局按需求表顺序。耗尽项停派，保留原目标与缺口。
2. 每批冻结前保存各项历史量、可用量、连续配额、限量及取整前后题数、相对上批的变化与理由。按各项最终题数乘 y 记录预测量，求和得到全批预测。零产量或无派发记录不作除法，单列成因和有证据支持的题数建议后再定。小样本或长轨主导项同时试算去掉最大一条贡献的影响，正常配额仍用全量实测。若合资格余量无法凑足整批，停止冻结并列明缺口。

### 独立复算

按[筛后分项数据](../../abra-experiments/task-14-general-rollout/checks/whole-v1/metrics.json)复算，剩余目标共 152,005,014 tokens，折合 36,542.409 题。首批无余量约束，向下取整得 994 题，余下 6 题依次给 Terminal、SWE-rebench、DR Web、Nemotron IF、DeepMath、Workplace。下表的缺口占比是各项 D 占总缺口的比例，也是题数取整前的理论当批监督占比。

| 分项 | 累计目标 | 连续配额（题） | 首批题数 | 缺口占比 | 预计当批占比 | 预计监督量（千 tokens） |
|---|---:|---:|---:|---:|---:|---:|
| DeepCoder | 4.00% | 26.266 | 26 | 3.85% | 3.81% | 158.5 |
| SWE-rebench | 22.80% | 30.704 | 31 | 21.42% | 21.60% | 899.7 |
| Terminal（TMax） | 22.80% | 100.780 | 101 | 23.15% | 23.17% | 965.1 |
| DeepMath | 8.00% | 94.557 | 95 | 8.04% | 8.06% | 335.9 |
| Science Open | 8.53% | 202.394 | 202 | 8.92% | 8.89% | 370.3 |
| Science Python | 9.47% | 203.432 | 203 | 9.91% | 9.87% | 411.2 |
| Workplace | 4.00% | 92.450 | 93 | 4.11% | 4.13% | 172.1 |
| DR Web | 10.80% | 48.698 | 49 | 10.93% | 10.98% | 457.3 |
| DR Finance | 1.20% | 2.347 | 2 | 1.16% | 0.98% | 41.0 |
| Nemotron IF | 3.50% | 62.669 | 63 | 3.59% | 3.60% | 150.1 |
| IFEvalG | 3.50% | 66.301 | 66 | 3.60% | 3.57% | 148.9 |
| Arena | 1.00% | 8.063 | 8 | 0.93% | 0.92% | 38.2 |
| DocVQA | 0.10% | 10.014 | 10 | 0.10% | 0.10% | 4.2 |
| InfographicVQA | 0.10% | 21.032 | 21 | 0.10% | 0.10% | 4.3 |
| ChartQA | 0.10% | 13.131 | 13 | 0.10% | 0.10% | 4.2 |
| TextVQA | 0.10% | 17.160 | 17 | 0.10% | 0.10% | 4.2 |
| **合计** | **100%** | **1,000** | **1,000** | **100%** | **100%** | **4,165.2** |

**取整后各项与理论占比最多相差 0.18 个百分点。** Task-14 每派发一题 SWE 与 Terminal 分别净得 29,021 和 9,555 tokens，且 SWE 已交付 3.92M，高于 Terminal 的 1.29M。按首批题数预计累计达到 12.1601M，两项累计占比分别为 39.62% 和 18.54%，仍需逐批校准。Workplace、DR Web、DR Finance 当前余量分别为 1,720、949、92 题。按当前产量用尽后，前两项距长期目标仍差 3.07M、7.75M，缺口单列，不改权重或自行扩池。

## 复用范围与题单冻结

**一批对应一个独立实验，批内分片共享容量。** 在 `/SPXvePFS/users/wndai/abra-rollout` 的 `main` 上以 `7272a0918b96d462fab8c33b75fbb8fec17af3da` 为规划基线，已包含 Task-14 的验证审计修正和整轨筛选。复用[跨批采集入口](../../general-rollout/README.md#跨批采集入口)。实施时在 `abra-experiments/task-15-general-rollout/` 按 `t15-b01` 至 `t15-b04` 组织配置与脱敏证据，分片名也带批号，避免共用受限目录。实施后在本计划记录推送并回读的提交 SHA、批次身份与验收入口，运行中冻结源码、脚本和配置。

| 现有机制 | 本次必要调整 |
|---|---|
| [抽样及分片](../../abra-experiments/task-14-general-rollout/sample.py) | 复用分层、稳定排序和余量分摊。将旧批固定题数、层配额、60 张图及 165 个题干的断言改为当批口径，显式传入跨任务历史题单。原入口默认不排除历史，传入前批时只查 Task-14 目录 |
| [调度](../../abra-experiments/task-14-general-rollout/operate.py)与[容量账](../../general-rollout/core/allocation.py) | 沿用就绪分片补位和先缩后扩。原脚本要求两个镜像分片各绑定 135 题，本批均无法满足。改按当批清单分别验齐，分片名称和调额目标也随批次更新 |
| [独立复核](../../abra-experiments/task-14-general-rollout/quality.py)、[统计](../../abra-experiments/task-14-general-rollout/metrics.py)与[交付复验](../../abra-experiments/task-14-general-rollout/rescreen.py) | 保留原件复算、原序重建和独立读取。由分片判定取得基础候选，按最终去留统计，兼容零入选。新批不依赖旧批试算表、固定行数和已有裁判缓存，补充版本汇总及配比校准 |

**只取已清洗训练池。** 已核对[版本目录](../../general-rollout/configs/pools.json)所列 12 份池索引、[有效清单](../../abra-experiments/task-14-general-rollout/pool/active.json)和[防污染母表](../../abra-experiments/task-13-omni/data/blacklist.json)摘要。沿用 588,766 题和发布方版本，DeepMath 用难度至少 3 的 97,988 题。核验防污染复扫零命中、来源、材料原字节摘要和分项映射。无需重建池或重复分类，舍弃来源自带回答。

每批从 Task-14 的 `.data/processed/task-14-general-rollout/t14-b01/index.json` 和本任务全部前批冻结索引重建[排除集](../../general-rollout/core/assets.py)。逐份核对外置摘要、数量和题序，按数据集、稳定题号、采样序号 1 计算指纹。冻结即占用，未派、失分、未决、超长及筛除均不退池。四批抽样前排除数依次为 1,000、2,000、3,000、4,000。已冻结批重启只续接原单。

沿用种子 20261214 和全池分层顺序，层内跳过已占身份。DeepMath 六层按 [15%、20%、25%、25%、12%、3%](../task-14-general-rollout/plan.md#首批分层) 分配，首批为 14、19、24、24、11、3。其余层按[原分层比例](../task-13-omni/history/plan-round5.md#分项容量与新题优先契约)随题数重算，保留 DeepCoder 三来源与接口、SWE 五语言及仓库分散、TMax 九类、办公划分与动作、提示长度、约束数和视觉变体与面积分层。层不足只在分项内分摊。按摘要另查原图和数学题干重合，独立图数单列。两遍重建须题序及材料摘要一致，分片互斥并集恰为 1,000，历史交集为零。冻结后不按内容、结果或镜像就绪情况换题。

按[工作区数据规范](../../AGENTS.md#存放与对应关系)先核 Git 忽略与目录 0700、文件 0600。受限索引入 `.data/processed/`，凭据只入 `.private/`。原件留在同环境、租户和 owner 的 AgenticFS。开发机只做轻编排和离线检查，批量回源、分词及敏感内容检查在分析机执行。只输出脱敏身份、摘要和统计。

## 采集与判分验收

**协议固定。** 按[原配置](../../abra-experiments/task-14-general-rollout/batch.json)、[模型声明](../../general-rollout/configs/models.json)和[分项协议](../task-14-general-rollout/plan.md#作答与判分协议)运行。外层复用 `/SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext` 的 `wndai/task-13-omni`，已核本地提交 `257a67623ee1cbf0bb98f15806075146bbacda28`。不改外层。每批核对远端版本，在提交顶层指定 `repo=abranext` 和该完整提交，按本批构建对照锁定 Linux amd64 镜像摘要。

Gemini 4 Carbon 走 `gemini-4-carbon-infron` 的 `google/gemini-4-carbon`、HTTPS `/onerouter/v2`、`high`、默认采样。Provider 和 Agent 自动重试均为零，请求及空闲限时各 7,200 秒，整题作答 10,800 秒，验证另计。单轮上下文与单次输出上限为 400,000 / 131,072 tokens，工具题为 320,000 / 65,536，沿用自动压缩和动态下调。

| 分项 | 判分与隔离边界 |
|---|---|
| DeepCoder、SWE、TMax | DeepCoder 单轮后独立断网全测，限 1,800 秒。SWE 断网，TMax 保留联网，作答后才注入原地测试，分别限 2,400、300 秒。SWE 按[发布方证据](../../general-rollout/benchmarks/swe_rebench/__init__.py)区分有效失败与仅有占位奖励，后者未决 |
| DeepMath、科学两项 | Math-Verify 0.9.0 只判末答等价，不换解析器。Open 无工具，Python 仅开放题内有状态、题间隔离的断网解释器，均按最终答案判分 |
| Workplace、DR 两域 | 断网业务工具按相同初态回放，五表全匹配得 1。DR 限本域冻结语料、151 轮，先提取再判等，不加工具惩罚 |
| 指令、视觉 | 两项指令用原检查器，保留约束明细。IFEvalG、DocVQA、InfographicVQA、TextVQA 保留原指标，仅满分记 1。ChartQA 沿用宽松二值匹配。视觉用原图单轮 |
| Arena | 仅发首问。**正常非空作答得 1 分，空答或确证拒答得 0 分。** [现有评分器](../../general-rollout/benchmarks/arena/__init__.py)只检查清理后的回复是否非空，该指标仅用于报告非空完成率。Task-15 在首次判分时落实[拒答计零](../../AGENTS.md#计分口径与故障重跑边界)，保留判定依据。非空拒答计入非空完成数，得分为 0，不进入训练候选集 |

作答侧只见本题授权输入和工具，不得接触标答、隐藏测试、业务断言、裁判凭据或其他样本。科学和 DR 用[正式裁判](../../general-rollout/benchmarks/_llm_judge.py) `ds41_metagross_tmp_router` 的 `deepseek-v4.1-flash-1017`，`minimal`、温度 0、输出上限 32,768。每阶段最多三次判定，取首个有效结论，传输异常另计，耗尽无结论留未决。沿用发布方提示与[适配器版本锁](../../general-rollout/benchmarks/)。训练池每题单采，SWE 和 TMax 放宽作答时限，工具环境、统一裁判及满分二值化沿用项目设置，分项结果只用于选样，不与公开榜直接比较。

### 分阶段放量

1. **离线验收。** 在[已通过的 12 项任务、107 项框架和 5 项云端模拟](../../abra-experiments/task-14-general-rollout/checks/offline-a24fc06aba28.json)基础上，复跑相关回归和[正反对照](../../general-rollout/tests/test_post_rollout.py)。按 Task-14 冻结协议、原件与匹配缓存离线重放，应复现 834 → 770、淘汰 64 条及正式索引摘要，零新增请求。用正常短答、非空拒答、空答对照验证 Task-15 的 Arena 计分。三例中两例计入非空完成数，首判与重放得分均依次为 1、0、0，其余资格均满足时仅正常短答进入基础候选集。另用合成材料跨批验证排除未入选题、余量封顶重分、零入选、非等量镜像、首题顺延、缩容重启、筛选改判及累计替换。错材料、跨批凭证、漏行、重复、错缓存或归属冲突必须被检出，禁止误放量或误删。
2. **逐批预检。** 在 [eval-pre](../../docs/abra-login.md) 实查账号、租户、owner 挂载、在途、服务额度和平台余量。核对模板修订、启动注入及普通与私密变量清空结果，确保外层时限覆盖作答、验证和归档。零配额初始化，存量快照、活动沙盒检查和构建对照通过后，按[镜像清单](../../general-rollout/backends/mirror.py)边同步边准备其他分片。逐题回读来源、配方、标签及摘要，失败按原标签续接。开发机不囤积镜像。
3. **单并发贯通。** 每批从当批清单依次取 DeepMath、DR Web、DocVQA 首题，全局并发 1。核实际请求、思考回传、工具真实往返及后续回合、原图、归档、首判与重放、K3 计量和带分导出。完整的正常零分可通过。每类预留前三题为单题片，孤立异常留证后只顺延同项下一题。凭证绑定当批版本、模型、题单与适用片。全部单题片均计入原分母，剩余按正常流程派发。首批另有文本 457、工具 344、视觉 58、SWE 31、TMax 101 题。后批按实际题数生成非空片，若定标项不足，冻结前按同类能力调整定标来源和片数。
4. **连续调度。** 依凭证与绑定放行，按[实测阶梯](../task-14-general-rollout/plan.md#首批执行记录)从 16 槽逐级增加，取实时余量与框架上限较小者。跟踪长上下文吞吐、限流、空答和裁判积压。片内按冻结顺序，受阻时跨项补位。按目标、已确认和保留容量的最大值扣账，未确认、排队、在途和未释放实例去重占槽。先收有租期产物，释放即补位。按时间线核对保留、排队、可见运行、可派发余量、时间加权空闲原因及缺测。

**恢复只处理已证实的故障。** 持锁先落盘脱敏 `receipt.json`，以固定 UUID 提交，状态不明先按原 UUID 查 `abra status`。按样本、尝试、阶段和运行身份记录证据及处置，局部隔离，其余继续。确认额度耗尽时持久暂停同额度新增调用，保留收集和独立额度工作，补额或换凭据实测恢复后解锁。普通 403、429 分开核实。身份冲突、账本受损或服务持续不可用时停相关新增。

按[完整性与终止原因](../../general-rollout/core/grade.py)核对实际交付，末步正常提交照常判分。答错、拒答、提取失败、截断、预算耗尽未交付、确认过滤无答、有效测试失败均保留首次结果计零。只有原 Run 终态、无有效作答且符合[基础设施释放条件](../../general-rollout/core/reconcile.py)才可补作答，每阶段最多补两次。仅验证或判分故障时，核对原产物哈希后直接重放。证据冲突先审计，已审未决保留原分母，缺归档或仍待处理不得封存。

## 每批独立质检与筛选变更

**先独立重算，再比对逐轨去留，最后封存。** [批次管理](../../general-rollout/core/campaign.py)在初始化时固定筛选协议，新实验首次 `deliver` 即封存确证记录并将筛后清单写到批根目录。Task-14 是先交付基础候选再追补筛选的历史特例。本次在独立检查目录用相同原件和[筛选器](../../general-rollout/training/post_rollout.py)先试算，保留证据与可复用响应，避免先封存再追加结论。

### 全量复核和双向排查

1. **重建全批去向。** 各片 `certify` 后，独立检查从冻结题单、原 UUID 回执、作答和验证归档出发，先重放原评分器与已有裁判响应，再逐题比对[生效判定](../../general-rollout/core/decisions.py)、带分导出与报告。全量复核六项资格，即完整提交、协议满分、原件可复验、K3 整轨不超过 400,000 tokens、至少一轮有非空思考且已返回思考完整保留、工具调用与返回正确配对。允许部分正常回合无可见思考。基础落选同样查误判，尤其核对边界长度、压缩、过滤及无测试证据。
2. **按原规则试算。** 对全部基础候选回源核对消息及工具投影，任何模型取证前先在源端查清凭据告警。沿用[三项自动筛选](../task-14-general-rollout/post-rollout.md#三项自动筛选)和[源端规则](../../general-rollout/training/post_scan.py)。先查全上下文凭据，再查 DR Web 同轮全部调用均盲试无来源地址且内部报 404 的情况，累计至少 3 轮且至少 12 次才淘汰。其余只统计思考中未在用户输入出现的召回词，命中次数 M ≥ 15 才做三组脱敏取证。12 段中具体隐藏评分假设与主要活动相符的不同段数 B ≥ 3，或 M ≥ 30 且 B ≥ 2，才判持续投机。三个视角来自同一模型，不按票数表决。
3. **独立寻找反例。** 复用[源端审计](../../abra-experiments/task-14-general-rollout/traj-audit/whole_checks.py)和[通用审计提示](../../abra-experiments/task-14-general-rollout/traj-audit/whole_judge.py)，改用当批候选。凭据疑点只在源端核查，不外发、不试用。其余候选不向审计模型展示筛选结论，各做一次盲审，覆盖两侧及低于召回门槛的保留项。短轨看脱敏思考，长轨结合均匀位置、可疑轮及纠错前后窗口，辅以脱敏末答和工具状态计数。只返回类别、依据类型和轮次。不得发送题面、参考、原始工具参数与返回或敏感原文。
4. **逐案核原件。** 对全部整轨淘汰项反查误筛，核对占位值、已有地址、混合成功轮、正常格式自检和后续纠错。对保留项核查全部规则异常与盲审异议，另按固定种子从各分项无告警项抽查，覆盖低词频、临界段数和长轨。每个有样本的分项至少留一例，记录 case 摘要、sample、Run / Session / Task、证据位置和处置。盲审与试算去留相反时，仅对可安全送审的分歧补一次扩大窗口的反证检查。审计模型只定位疑点，按同一轨迹的原始时序和证据摘要复核，不能凭输出直接增删。

[Task-14 初审](../task-14-general-rollout/traj-audit.md)只覆盖 421/834 条，后续另发现 31 条需淘汰。将[通用首审记录](../../abra-experiments/task-14-general-rollout/traj-audit/whole/votes.jsonl)与正式决定按同一候选顺序对齐，824 条中有 65 条被提示投机但最终保留，2 条未提示却最终淘汰。**分歧数只衡量复核工作量。** 每批分别报告规则覆盖、语义检查的完整与截窗数量、分歧、确证漏筛和误筛、受影响监督量及未能核实项。

筛选与盲审均用同一 DeepSeek 服务，关闭思考、温度 0、输出限 192 tokens。沿用一次初审约 16,500 字符思考预算，反证约 40,000 字符。固定提示和取窗版本，按样本、模型、投影、协议及请求摘要复用匹配结果。只对传输或格式失败有限重试，有效结论不重复抽取。无需重做 Task-14 的多轮阈值搜索。正式判断缺失、回源或证据摘要不符时暂停交付，恢复后按原账续验。

### 变更门槛与回溯

**不设新增规则数或淘汰率目标。** 先纠正原判定错误。参考泄漏、判分篡改、关键执行或数值矛盾已在[独立确证范围](../task-14-general-rollout/post-rollout.md#独立证据与交付边界)。对 SWE 候选用保护材料指纹核对成功读取、首次实际修改及返回的先后，区分先改后显示的差异。执行声明核同对象、版本、最终状态和后续恢复，数字按同单位、时期与舍入复算。确证记录绑定样本、投影、归档与证据摘要，首次交付前封存。偶发错误、已纠正的失误、风格偏好、缺证或模型怀疑均不足以扩大淘汰范围。

仅当**原件能说明具体错误示范或泄漏后果、现行条件确实漏掉、确证缺陷与相似正常轨迹可稳定区分**三者同时成立，才新增条件。用正反例和未参与拟定的同类样本对照，逐项核对新旧命中、误删、恢复和净监督变化。单例不直接推广，无法稳定区分只记录。没有新缺陷则记录维持原规则的依据。

任何去留修正须保留旧证据与版本。现有入口拒绝更换已冻结策略，不能原地覆盖。确需变更时才在独立版本目录复用原筛选、导出与读取能力，检查当批和历史全部基础候选，含 Task-14 和原淘汰项。按原件重判受影响范围，验证其他行不变，在当批交付前重建受影响批次索引并独立回读。记录新旧差集、理由和生效版本，按批替换累计贡献，重算 S、y、缺口和下一批题数，保留原预测。**只允许整轨保留或整轨淘汰，不改原分、分母和监督区间，不重采。**

## 资源、用量与费用预算

按 Task-14 [全体派发用量](../../abra-experiments/task-14-general-rollout/checks/metrics.json)、正式入选量和各类请求记录，逐项乘以首批题数与历史派发数之比再求和。四批列用首批结构外推，仅供备量，每批按新配额重估。M 表示百万 tokens，模型用量按输入 / 输出列示。

| 项目 | 首批估算 | 四批同结构情景 |
|---|---:|---:|
| 新增入选条数、整轨 / 监督 | 682 条，9.44M / 4.17M | 2,726 条，37.75M / 16.66M |
| Gemini 作答 | 4,666 次，221.91M / 10.03M | 18,663 次，887.64M / 40.13M |
| DeepSeek 正式判分 | 516 次，0.391M / 1.353M | 2,064 次，1.564M / 5.412M |
| DeepSeek 正式整轨筛选 | 259 次，0.925M / 0.006M | 1,035 次，3.70M / 0.024M |
| DeepSeek 独立盲审与分歧复核 | 866 次，3.61M / 0.010M | 3,463 次，14.46M / 0.039M |
| 作答含原地验证 / 独立验证 | 91.13 / 1.06 槽时 | 364.53 / 4.25 槽时 |
| 逐题镜像绑定 / DeepCoder 独立验证 | 132 / 26 题 | 528 / 104 题 |

Task-14 正式重放复用了 192 份[响应缓存](../../abra-experiments/task-14-general-rollout/t14-b01/post-rollout/whole-v1/cache/)，本次新题按这些响应的分项用量估算新增请求。独立质检按通用首审（含格式重试）及上述 67 条分歧的反证请求折算。构建对照每批另计 1 次，历史输入 6,604、输出 167 tokens。不再计入上次扩池分类开销。四批同结构时计入 Task-14 约 24.66M，距 160M 仍差 135.34M。

**并发和历时。** 沿用[实测容量](../../abra-experiments/task-14-general-rollout/checks/closeout.json)上限，作答 128、独立验证 16、裁判 16、物理沙盒及工具各 144 槽。作答和裁判额度独立，共享槽为零。工具作答和独立验证使用隔离的内层容器（DinD），外层每实例按 4 核、12 GiB 预检。判分、筛选与盲审共用 DeepSeek 额度。科学两项从 95 增至 405 题，关注裁判积压和[长请求](../../abra-experiments/task-14-general-rollout/checks/long-5c11e32fa04d.json)，SWE 与 DR Web 预计分别使用 113.62M、73.92M 输入 tokens。

Task-14 从首次定标至最后一个 Run 结清历时 4.06 小时，累计 134.72 作答槽时，折合平均占用约 33 槽。按同等利用率估首批 2.75 小时、四批 11 小时。若[镜像等待和末题长尾](../task-14-general-rollout/report.md#调度与核销)仍使每批耗时接近上次，四批约 16.3 小时。筛选和独立质检按历史请求时长、并发 4 另估每批约 17 分钟模型时间。构建、回源、争议复核、回读及核销另记，按首批各阶段实测历时更新排期。

**预算与实付分列。** [历史对账](../../abra-experiments/task-14-general-rollout/checks/accounting.json)的 9,148 条费用均为零占位。预计首批 Gemini 输入含缓存读 193.49M、其他已识别输入 27.62M、缓存归属未知 0.80M。平台总量已含压缩，避免重复加计。DeepSeek 三项合计约 4.93M 输入、1.37M 输出。按请求标识、时窗和回执核账，构建、失败尝试和恢复已入总量的调用只计一次。[任务实付与单位费用](report.md#用量和费用)采用任务负责人提供的总额，缺少分项账单的部分不分摊。

## 批末放行与四批交付

**每批同时满足以下条件才可继续。** 分片完成或平台终态不能单独触发下一批。

1. **判分与异常闭合。** 按分项核对冻结、实际派发、归档、完整、判分、满分、基础候选、整轨淘汰、入选及余量。重试不增题数，完成率、判分率和入选率以冻结数为分母。有效零分、已审未决、满分未过基础条件、整轨淘汰和入选五类互斥合计 1,000，重叠原因另报。所有异常有证据和处置，无待补跑、漏派或未结争议。
2. **质检及交付一致。** 保存逐轨依据、双向质检结论和规则变更与否的理由。将试算中严格匹配的响应按摘要复用于正式离线筛选，核对证据段和去留后按原题序导出保留行。独立按原序重建文件摘要作为外置 SHA-256，在账本外以[读取器](../../general-rollout/training/reader.py)和[锁定资产](../../general-rollout/training/tokenizer.json)执行 `read-training`。逐条核原件、成员顺序、消息与工具定义、图像展开、token 摘要、长度和监督区间。K3 `pi-k3-xtml-1` 保留压缩前历史，只统计助手思考、调用、回答和结束标记，排除生成前缀、系统、用户、图片与工具返回。文件、条数和计量与独立回读一致才发布。
3. **产量偏差可解释。** 逐项和全批列预测、实得、差值、相对偏差（预测为零时留空）、累计占比与目标百分点差。按“实得量 = 入选条数 × 入选平均监督长度”拆分数量和长度影响，再从判分、满分、基础及整轨筛除定位数量变化。对照历批方向与样本量判断是否持续。按下表复核覆盖，禁止放宽筛选、重采或删合格轨迹凑比例。
4. **核销与校准完成。** 逐片 `retire` 核对作答、独立验证终态及容器退出，容量归零后 `settle` 按全账号清单复核构建及全部自有 Run，单列外部在途。对照[批前后存量及归属](../../abra-experiments/task-14-general-rollout/t14-b01/resources.json)，逐项核实模板、沙盒和新增标签，无自有活动实例或未解释变动，保留协议引用的长期镜像。默认零删除。如有临时资源，仅在整批判分结清、无在途或待补跑引用时核对创建账本、批前快照、模板和构建身份。任一预存、受保护或归属不符则整批零删除，获准删除后回读。核销无挂项后，前三批按最新实得量复算下一批配额，核对分项余量和 1,000 题总数后再冻结。

| 关注项 | 每批及累计核对 |
|---|---|
| Agent 数量与长轨集中度 | SWE、Terminal 分列独立入选数与监督量，首批按历史入选率约 24、80 条。各项列整轨和监督长度中位数、P95、最大值及监督量前 10% 轨迹的贡献（条数向上取整）。Task-14 两项该贡献为 24.25%、28.84% |
| 科学、检索与办公 | 两科学项分列。Python 另报实际调用解释器的入选条数和监督量，Task-14 为 6/27 条、33,550 tokens，首批预计约 24 条。DR 两域分别报入选、实际检索及多轮检索的条数与监督量。至少两个有配对返回的检索轮算多轮，同轮并行仅算一轮。Web 前 10% 贡献 44.56%，Finance 历史仅 8 题。Workplace 单列有效业务工具示范 |
| 视觉与数学 | 四项视觉按原图摘要跨批去重，区分原图与工具返回图，Task-14 为 34 张独立原图、43 个图像输入。DeepMath 按六层核对入选和单位产量 |

第四批按同一标准验收，交付按批次和生效版本定位的去重清单、各批训练索引与外置摘要、回读和质检证据及汇总报告。核对新增 4,000 题、含 Task-14 共 5,000 个互异冻结身份，分别汇总新增和累计条数、整轨与监督量，须与对应批次独立回读之和相等。列明方案 F 剩余缺口、题池约束、实测耗时、用量与费用覆盖、异常及核销结论。

## 实施与首批运行

**首批 1,000 题通过三类定标、独立重放和资源核销，763 条基础候选中 677 条通过整轨筛选和独立回读。** 本仓库 `main` 从上述规划基线开发，采集提交 `0ea1655009ca34ab9b694eb73103dc8fc1d0b919` 已推送并从远端回读。外层 `wndai/task-13-omni` 远端与本地均为 `257a67623ee1cbf0bb98f15806075146bbacda28`。本次未改外层。

| 验收环节 | 结果和证据 |
|---|---|
| [离线回归](../../abra-experiments/task-15-general-rollout/checks/regression-834b524cf45f.json) | Task-15 专项 6 项、Task-14 专项 12 项、框架 107 项和云模拟 5 项通过。双教师合成实验通过 26 个反例，重启后回读 4 条，删除 0 次。Arena 三组对照首判与重放均为 1、0、0，非空 2 条，基础候选 1 条。对新批定标额外核对服务响应中的非空思考摘要和 K3 回传一致性 |
| Task-14 历史重放 | 按[历史入口](../task-14-general-rollout/plan.md#整轨筛选复验)用原件和 192 份匹配缓存离线重放，834 条中淘汰 64 条。独立重建及回读 770 条，整轨 21,685,475、监督 7,994,986，文件摘要与[历史清单](../../abra-experiments/task-14-general-rollout/checks/whole-v1/delivery.json)一致，未新增请求 |
| [配比](../../abra-experiments/task-15-general-rollout/t15-b01/checks/forecast.json)和[题单](../../abra-experiments/task-15-general-rollout/t15-b01/checks/draw.json) | `t15-b01` 预计 4,165,159.54 个监督 tokens。两次重建同序同材料，题单 SHA-256 为 `301e39c69db1ead403ddbab91c279d344a5e69f3df38a446def90317c54b5ec0`。历史排除 1,000 题，累计 2,000 个身份、260 个不同数学题干、121 张不同原图。DeepMath 按身份尚余 97,823 题，按题干去重后实际可抽 96,692 题，均高于本批 95 题。14 片互斥，零配额初始化，逐题镜像 132 项 |
| [实查](../../abra-experiments/task-15-general-rollout/t15-b01/checks/preflight-803cc538fc1b.json) | 12 月 14 日北京时间 23:10，CLI 0.1.14，eval-pre 账号、租户挂载与模板修订 `8566430955a7def9` 通过。普通及私密变量待清空 29 和 24 项。账号在途 0，上海 FC 模板 2、活动沙盒 0。两路模型目录各匹配 1 项，均未暂停，Gemini 返回限流上限 2,000、余量 499，无窗口单位，实际余额缺测 |

**复现入口。** Python 3.12 搜索路径使用 `general-rollout`、本任务和 Task-14 实验目录、`.local/omni/main-extra` 及[云 SDK 环境](../../general-rollout/README.md#环境和材料)。用 [checks.py](../../abra-experiments/task-15-general-rollout/checks.py) 运行离线回归，[series.py](../../abra-experiments/task-15-general-rollout/series.py) 按批号校准和冻结，[launch.py](../../abra-experiments/task-15-general-rollout/launch.py) 按批号执行初始化、预检、构建、定标及调度，镜像用框架 `sync-images` 按原账本续接。受限题单位于 `.data/processed/task-15-general-rollout/<批号>/index.json`。

**构建与定标。** [构建对照](../../abra-experiments/task-15-general-rollout/t15-b01/build.json) Run `1944fdd5-386e-4cc3-a8c6-6a7d1a18f6b6` 核实预期答案、默认变量清空及 Linux amd64 镜像 `sha256:b39d67ac8187afc236d0be25e19a5c5d2094daae7bb3713095eda0a753e24851`。[三类定标](../../abra-experiments/task-15-general-rollout/t15-b01/checks/pilots.json)均以并发 1 贯通，首判和独立重放均为 1 分。DeepMath、DR Web、DocVQA 的 Run 分别为 `62cb5617-73d3-4610-b7c1-648e4e3a49db`、`3c6d1366-1232-45cd-8137-fd0891bc9a64`、`bb246fd4-4aad-40f2-9440-da94781f4f9d`。在放量前逐例核实 1、9、1 次非空思考回传，DR 9 轮共 20 次工具配对，视觉 1 张原图计 1,026 个图像 tokens。12 月 14 日 23:30 从 16 槽起依次升至 32、64、96、128，23:35 观察到 128 个作答槽均已保留。同步期间文本、工具和视觉分片补位，保留量与可见运行量在[调度账](../../abra-experiments/task-15-general-rollout/t15-b01/allocations.jsonl)和各片事件中分别记录。

**质检与交付入口。** 判分补充重放、审计及交付版本 `9c4a9571f0a6d22eb44bc87c981dafe0fe4954fe` 已在 main 推送并回读。采集脚本退出后加入 TMax 子进程证据复核，[回归](../../abra-experiments/task-15-general-rollout/checks/regression-bcceb460a87a.json)通过 108 项框架、11 项本任务、12 项历史任务、5 项云模拟和 26 项反例。 [独立复核](../../abra-experiments/task-15-general-rollout/proof.py)按原序重建 Task-14 正式文件摘要一致。[源端审计](../../abra-experiments/task-15-general-rollout/screen.py)用历史 16 项各一例复测投影、工具回合及盲审请求构造，另从 3 条历史 SWE 轨迹核对保护材料指纹、成功编辑与工具返回的时序。旧批 [费用](../../abra-experiments/task-14-general-rollout/checks/accounting.json)与调度记录复算相符。新增 4 项交付反例覆盖错请求、错回执、条目缺失及零入选。视觉和 SWE 取数另需将 `.local/omni/data/venv/lib/python3.12/site-packages` 加入搜索路径，使用 PyArrow 24.0.0。

**首批分片验收。** 12 月 14 日 23:48，[独立重放](../../abra-experiments/task-15-general-rollout/t15-b01/checks/quality/)通过 9 个单题片及视觉主片，共 67 题、49 条基础候选。上述 10 片已核验 Run 终态和容器退出，云端删除 0 次。[汇总程序](../../abra-experiments/task-15-general-rollout/release.py)用 Task-14 正式索引复算全部计量，原图 34 张、工具返回图 9 张。另回源检查历史入选的 140 条办公与检索轨迹，作为[累计工具覆盖基线](../../abra-experiments/task-15-general-rollout/checks/prior-tools.json)。

**首批镜像与补位。** 首轮 7 项镜像未通过 TLS 连接。原任务释放同步锁后按相同清单与标签续接，12 月 15 日 00:30 SWE 31 项绑定完成，00:32 TMax 101 项绑定完成，两片分别开始作答。至 00:40，14 片合计 1,000 题均已提交。

**DeepCoder 独立验证。** [原验证请求](../../abra-experiments/task-15-general-rollout/t15-b01/t15-b01-text/unaccepted/e1f718dd-0e8b-4947-96f5-3251f894c06a/)的 72,244,241 字节测试附件上传返回 HTTP 413。原 UUID 多次查为 404 且账号清单无该 Run。原回执和原输入均封存，单独使用[传输恢复入口](../../abra-experiments/task-15-general-rollout/transport.py)从首次作答、冻结参考和原评分器重建，压缩至 30,873,290 字节。[传输记录](../../abra-experiments/task-15-general-rollout/t15-b01/t15-b01-text/verify-transport/e1f718dd-0e8b-4947-96f5-3251f894c06a/transport.json)锁定原件和压缩件摘要。解压并核原始 SHA-256 后运行未修改的 runner，保持断网、同镜像与 1,800 秒时限。合成原样解压与错误内容中止两例通过。载荷变更后单独落盘验证回执 `b7ae9efb-cdf8-4a42-a545-34b830ff2e9a`，独立验证完成。原评分器及回放均判测试失败，计 0 分，模型调用 0 次，容器退出成功。

**判分与核销。** 12 月 15 日 01:33 全部采集进程已退出。首批[派发核验](../../abra-experiments/task-15-general-rollout/t15-b01/checks/dispatch.json)覆盖 512 个作答 Run、25 个独立验证 Run，分别对应 1,000 题和 26 次验证。14 片按原件独立复算和带分索引比对通过。763 题满分、233 题零分、4 题已审未决。Arena 8 题正常非空，均为 1 分。Science Open 两次过滤无交付计零，两次无有效交付未决。SWE 两次依赖下载失败，官方无实际测试记录，保留未决。TMax 一例嵌套导入异常来自模型交付物，核对正常执行的外层 pytest 断言、子进程回溯及第 13、15 轮的成功编辑后，按发布方奖励记 0 分，见[专项重放](../../general-rollout/benchmarks/tmax/replay.py)。

[整批核销](../../abra-experiments/task-15-general-rollout/t15-b01/resources.json)于 01:36 确认含构建共 538 个自有 Run 终态，外部在途及活动沙盒均为 0，模板无变化，新增 226 个有归属的镜像标签保留引用，无未知标签，云端删除 0 次。

**首批筛选。** [源端检查](../../abra-experiments/task-15-general-rollout/t15-b01/checks/source/summary.json)覆盖 763 条基础候选，含 25 条 SWE 保护指纹核对。5 条凭据告警仅在源端处置。按原策略对 94 条语义候选发出 282 个不同请求。一份返回混合类型的段号列表，原解析连续 3 次失败，隔离后格式诊断另 3 次也失败。保持模型、协议和请求字节不变，仅兼容 1 至 12 的规范十进制段号字符串，[格式记录](../../abra-experiments/task-15-general-rollout/t15-b01/checks/diagnostics/81d0c92ab49e4daa3f14661bfdcb19c55e254d405b70cb2601090cafcd54c29b-format.json)保留响应摘要与段号。另两视角独立满足 3 段交集。[正式交付](../../abra-experiments/task-15-general-rollout/t15-b01/checks/delivery.json)复用严格匹配的 282 份结果，离线重建决定与试算逐字节一致，新增请求 0 次。

[独立质检](../../abra-experiments/task-15-general-rollout/t15-b01/checks/quality.json)覆盖 758 条可送审轨迹，完整思考 575 条、截窗 183 条。98 条分歧全做扩大窗口检查，含全部 86 条淘汰和 44 条分项对照在内共复核 238 条，额外补查 60 条。两轮盲审均建议保留的 10 条淘汰项同段证据达标。两轮都提示投机的 35 条保留项中，30 条低于词频线，5 条未达同段交集门槛。无独立确证的误筛或漏筛，维持 whole-v1。

**首批放行。** 核验及[放行凭证](../../abra-experiments/task-15-general-rollout/t15-b01/checks/accepted.json)已推送并回读 `20fe54e8b72c228bf5253c45b6f9f7e1530db8dc`。[回读](../../abra-experiments/task-15-general-rollout/t15-b01/checks/readback.json)一致，677 条、整轨 10,132,136 tokens、监督 4,419,450 tokens、44 个图像输入。[实得](../../abra-experiments/task-15-general-rollout/t15-b01/checks/metrics.json)高于预测 254,290 tokens（6.11%），入选数影响 −75,079，平均长度影响 +329,370。含 Task-14 累计 2,000 个冻结身份、260 个互异数学题干、1,447 条入选、12,414,436 个监督 tokens。

## 后续批次执行

首批已验证原始附件过大会阻止独立验证。第二批起对超过 Task-14 已成功上传最大原始附件 50,383,588 字节的 DeepCoder 测试输入采用相同的无损压缩传输。新入口对首批异常样本原验证归档直接回放，评分一致，模型调用 0 次。镜像按 SWE、TMax 分组，组内出现已知临时网络错误时按同标签续接一次。每批 DeepMath 冻结前按上批已去重的题干余量扣减实际冻结数。

**第 2 批冻结与启动。** [校准表](../../abra-experiments/task-15-general-rollout/t15-b02/checks/forecast.json)按首批表格顺序派发 30、35、116、110、194、177、107、48、3、64、44、9、15、17、18、13 题，共 1,000 题，预计入选 695.0 条、4,607,975 个监督 tokens。[两遍冻结](../../abra-experiments/task-15-general-rollout/t15-b02/checks/draw.json)排除 2,000 个历史身份，累计 370 个互异数学题干，本批复用原图 0 张。

采集版本 `465540ba00900be6fd38ec5a127adb4988b62add` 已推送回读。12 月 15 日 02:10 预检确认 eval-pre 在途和活动沙盒均为零，外层远端提交与首批相同。构建 Run `e15b381d-721c-487a-a91a-99373a0776f0`，镜像 `sha256:b39d67ac8187afc236d0be25e19a5c5d2094daae7bb3713095eda0a753e24851`。

[第 2 批首题验收](../../abra-experiments/task-15-general-rollout/t15-b02/checks/pilots.json)已通过。文本、工具、视觉依次收到 1、5、1 次思考回传，首判及回放得分均为 1、1、0。DR Web 共 5 轮、10 次配对调用，DocVQA 原图 1 张。按 16、32、64、96、128 槽逐级放量。

**第 2 批镜像核验。** SWE 35 题在 03:09 绑定。TMax 首轮有 2 次仓库标签列表请求失败、1 次 TLS 连接失败。重查同仓库身份和 1,092 个标签，核对已绑定的 113 份摘要，按原清单补齐。续接命令又有 13 次存量标签回读失败。03:35 重查标签清单，1,096 个标签快照摘要为 `abebe5319813b346ce8d437b605c5ea34723a77df54d66dcb29af190661bb970`，116 份绑定全部匹配，另对 13 份逐一串行回读成功。沿用原镜像标签，未更换样本。

**第 2 批判分与核销。** [派发清单](../../abra-experiments/task-15-general-rollout/t15-b02/checks/dispatch.json)覆盖 493 个作答 Run 和 27 个独立验证 Run，共 1,000 题、30 次独立验证。04:32 采集进程退出。按 14 片原件重算，777 题满分、221 题零分、2 题已审未决。1 条 DR Web 满分轨迹有 407,480 个整轨 tokens，另行排除，剩 776 条基础候选。未决各 1 题，分别为 DR Web 无最终交付、SWE 断网下载失败且官方无测试执行记录。

两条 Science Python 过滤记录都无正式交付，其中一条先有工具调用及配对返回。原独立判定只覆盖单轮过滤。整批采集退出后，补充连续工具轮后过滤的[原件判定](../../general-rollout/core/decisions.py)，核对各轮终止、配对、正式交付事件和先前裁判请求，计 0 分。另有 1 条 SWE 与 4 条 TMax 过滤后执行了原地验证。SWE 的首次训练判分为 0，独立回放发布方测试通过 1 项，归档观察也为 1。维护原训练协议，缺正式交付仍为 0，测试观察单列，未重新作答。TMax 的 4 条原地测试均为 0。

[整批核销](../../abra-experiments/task-15-general-rollout/t15-b02/resources.json)于 04:44 确认含构建共 521 个自有 Run 终态，外部在途与活动沙盒均为 0，模板无变化。35 个 SWE 和 226 个 TMax 长期标签归属均已核实，删除 0 次。

**第 2 批质检与放行。** [独立质检](../../abra-experiments/task-15-general-rollout/t15-b02/checks/quality.json)覆盖 776 条候选，4 条凭据告警只在源端处置。772 条盲审中 595 条覆盖完整脱敏思考，177 条截窗。94 条分歧均扩大窗口复核。共复核 243 条重点轨迹，额外补查 59 条。7 条双轮审计均建议保留的淘汰项同段证据达标。32 条双轮均提示投机的保留项中 29 条未到词频线，3 条同段证据不足。无独立确证的漏筛或误筛。

769 份首审按原格式读取，另 3 份[离线还原](../../abra-experiments/task-15-general-rollout/t15-b02/checks/blind/normalized/)保留无效轮次回执，对照相同请求与响应摘要核实原类别。两份由两个字符偏移唯一定位源窗口，另一份的 3 至 8 为无效轮号，全部可见证据均来自唯一的第 1 轮，仅按整轮复核。没有推断具体段位或据此更改正式去留。

[正式筛选](../../abra-experiments/task-15-general-rollout/t15-b02/checks/delivery.json)离线复用 279 份严格匹配的判断。淘汰 88 条，[回读](../../abra-experiments/task-15-general-rollout/t15-b02/checks/readback.json)核对 688 条、整轨 9,939,181 tokens、监督 4,272,253 tokens、55 个图像输入。[实得](../../abra-experiments/task-15-general-rollout/t15-b02/checks/metrics.json)比预测低 335,722 tokens（7.29%），数量影响 −178,765、长度影响 −156,956。SWE 少 319,582，入选数量减少贡献约 73%。[批末放行](../../abra-experiments/task-15-general-rollout/t15-b02/checks/accepted.json)后累计 2,135 条、16,686,689 个监督 tokens。

**第 3 批冻结与启动。** [校准表](../../abra-experiments/task-15-general-rollout/t15-b03/checks/forecast.json)按首批表格顺序派发 33、37、112、105、197、162、107、48、3、66、52、9、16、19、18、16 题，共 1,000 题，预计入选 693.3 条、4,578,325 个监督 tokens。[两遍冻结](../../abra-experiments/task-15-general-rollout/t15-b03/checks/draw.json)排除 3,000 个历史身份，累计 475 个互异数学题干，本批复用原图 0 张。

采集版本 `b01663dd16b0dd635637ad9ab918a8da1dc6c6e0` 已推送回读。12 月 15 日 05:16 预检确认 eval-pre 在途和活动沙盒均为零，外层远端提交与首批相同。构建 Run `6ca7cee5-7797-4d45-b0bc-148eaa3863be`，镜像 `sha256:b39d67ac8187afc236d0be25e19a5c5d2094daae7bb3713095eda0a753e24851`。

[第 3 批首题验收](../../abra-experiments/task-15-general-rollout/t15-b03/checks/pilots.json)已通过。文本、工具、视觉依次收到 1、25、1 次思考回传，首判及回放得分均为 1、1、1。DR Web 共 25 轮、89 次配对调用，DocVQA 原图 1 张。按 16、32、64、96、128 槽逐级放量。

**第 3 批镜像核验。** SWE 有 1 次 TLS 连接失败，原清单续接后 37 题在 06:05 绑定。TMax 标签清单读取出现 10 次失败，按原批次、清单和标签重查仓库及已绑定摘要，双并发补齐 8 份。余下 2 份串行续接，读请求间隔 0.25 秒。06:35 原流程返回成功，再查 1,308 个标签，快照摘要 `c5d654bfeccafca4168f755608abf45ecad3d143a9d0f80a3bbebd2287dcbad2`。112 份绑定均一致，1,000 题全部提交。

**第 3 批原件核查。** 07:28 全部作答槽释放。TMax Run `fc785ebf-1623-46cc-816d-4cf6ae1a2de2` 的外层 pytest 有 2 项通过、1 项断言失败。发布方用位于工作目录之外的绝对路径调用 unittest，报错的模块名与文件去扩展名后的路径完全相同，回溯只到加载器。源端核对第 3 轮写入、第 7 轮修改和第 9 轮成功读回同一目标。合成对照用同一文件从外目录调用复现相同导入错误，从文件所在目录调用通过。原件无该文件中测试实际执行的证据，与首批已进入交付程序的导入失败分开处理。

SWE Run `2dd35034-4ef9-4009-af38-fbb641f14915` 在断网环境下依赖下载失败，无测试执行记录。原件按未决保留。视觉有 1 条单轮过滤无正式交付，计 0 分。

**独立复算修正。** Science Open 最后一个裁判任务遇 HTTP 504，流式续接一次达到输出上限，下一次正常停止并返回有效结论。原 Run `f971b509-017f-44a7-a16c-1ba2499f063f` 的首次有效裁判结论为 0。未补作答。

采集和调度进程退出、容量归零后，补充 [TMax 加载器证据检查](../../general-rollout/benchmarks/tmax/replay.py)及 [Nemotron IF 复算](../../general-rollout/benchmarks/_gym.py)。锁定的 ParagraphFirstWordCheck 在目标段落编号比总数大 1 时从 1 至总段数加 1 的闭区间内随机重选。第 3 批一次首判为 0、普通重放为 1。独立进程保持官方约束、作答和检查器不变，穷举该次随机调用并验证完整判定向量。首次结果必须可复现，存在分歧的满分项不得自动入选。

从 Task-14 至本批共核查 253 道 Nemotron IF，[4 例进入该分支](../../abra-experiments/task-15-general-rollout/checks/paragraph-replay-b03.json)，均首判 0。前两批 3 例的所有取值均得 0。第 3 批 1 例取值不同分别得 0 和 1，保留首次有效 0 分。原始随机数未记录，复核确认完整首判向量可由原检查器产生。历史交付无变化。[离线回归](../../abra-experiments/task-15-general-rollout/checks/regression-7f51e1ca2776.json)通过框架 109 项、本任务 15 项、历史任务 12 项、云模拟 5 项和双教师反例 26 项。

**第 3 批判分和核销。** [派发核验](../../abra-experiments/task-15-general-rollout/t15-b03/checks/dispatch.json)覆盖 523 个作答 Run 和 31 个独立验证 Run，分别完成 1,000 题和 33 次验证。14 片原件复算一致，789 题满分、209 题零分、2 题已审未决。过滤计零含 1 条 ChartQA 和 3 条 TMax，后者原地验证也均为 0。1 条满分 SWE 超过长度上限，整轨 482,441 tokens，剩 788 条基础候选。07:55 [核销](../../abra-experiments/task-15-general-rollout/t15-b03/resources.json)确认含构建共 555 个终态 Run，外部在途及活动沙盒均为 0，模板未变，新增 37 个 SWE 和 212 个 TMax 标签全部核清并保留，删除 0 次。

**凭据误筛更正。** 第 3 批第 137 条候选的长赋值与 [AWS CLI 文档](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-files.html)公开示例逐字节摘要一致。旧版将其判为不透明赋值。保留[原证据](../../abra-experiments/task-15-general-rollout/t15-b03/checks/whole-v1/source/summary.json)，`whole-v1.1` 只在占位判断中豁免该完整 SHA-256。近似后缀及同段其他可疑值仍按原规则判断。没有新增淘汰条件。

[全量回溯](../../abra-experiments/task-15-general-rollout/t15-b03/checks/revision.json)在源端逐条重新提取凭据、思考词频与盲试轮次，核对 3,161 条候选。Task-14 的 834 条、前两批的 763 和 776 条均无差异，继续使用原版本和原交付。第三批 788 条只有该条解除凭据命中，原监督量 7,922 tokens，仍须过其余筛选和独立质检。旧版尚未送审。新版本使用独立目录和新协议摘要，第三批保留原实验清单，验收时执行独立版本离线交付，第四批初始化直接固定新版。

**第 3 批独立质检。** [新版复扫](../../abra-experiments/task-15-general-rollout/t15-b03/checks/quality.json)核对 788 条基础候选。5 条告警中 3 条仅在源端处置。785 条盲审中完整思考 598 条、截窗 187 条。114 条分歧均扩大窗口复核，含全部 83 条淘汰和 39 条对照共检查 260 条，另补查 50 条。8 条双轮建议保留的投机淘汰项有 3 至 9 段同段交集。35 条双轮提示投机的保留项中 31 条未达词频要求，4 条交集不足。纠正的公开示例通过其他规则和盲审，无其他确证的漏筛或误筛。

[第 706 条候选的格式恢复](../../abra-experiments/task-15-general-rollout/t15-b03/checks/diagnostics/d88b98206a70d05341f92ac576211963ad628ef2e044a299af529718269f9f0a-format.json)只在原请求六次无效且缓存为空后执行。核对模型、请求和响应摘要，严格检查段号、重复键和标签。原协议要求中性段省略，本次将第 7 段显式中性标签还原为等价的省略形式，未改变类别。离线回放一致。第 2、4、5、6 段证据达到投机门槛。[新协议回归](../../abra-experiments/task-15-general-rollout/checks/regression-519fd156ebef.json)通过。

**第 3 批放行。** [交付](../../abra-experiments/task-15-general-rollout/t15-b03/checks/delivery.json)复用 279 份完全匹配的判断，正式新增请求 0。新版[训练清单](../../abra-experiments/task-15-general-rollout/t15-b03/post-rollout/whole-v1.1/training.json)与[独立回读](../../abra-experiments/task-15-general-rollout/t15-b03/checks/readback.json)一致，705 条、整轨 10,722,548 tokens、监督 4,833,168 tokens、46 个图像输入。[实得量](../../abra-experiments/task-15-general-rollout/t15-b03/checks/metrics.json)比预测高 254,843 tokens（5.57%），数量影响 +34,781，长度影响 +220,062。Science Python 超出 197,668，SWE 少 172,854。[验收](../../abra-experiments/task-15-general-rollout/t15-b03/checks/accepted.json)通过后含 Task-14 累计 2,840 条、21,519,857 个监督 tokens。

**第 4 批冻结与启动。** [校准表](../../abra-experiments/task-15-general-rollout/t15-b04/checks/forecast.json)按首批表格顺序派发 32、39、112、106、195、146、108、47、3、77、54、10、18、18、16、19 题，共 1,000 题，预计入选 698.0 条、4,681,103 个监督 tokens。[两遍冻结](../../abra-experiments/task-15-general-rollout/t15-b04/checks/draw.json)排除 4,000 个历史身份，累计 581 个互异数学题干，本批复用原图 0 张。

采集版本 `5d0c2fcc54dd771ab0db46a5003e6043a9c27486` 已推送回读。12 月 15 日 08:37 预检确认 eval-pre 在途和活动沙盒均为零，外层远端提交与首批相同。构建 Run `e684ff38-ca82-4933-ac7f-e5afdcd8b101`，镜像 `sha256:b39d67ac8187afc236d0be25e19a5c5d2094daae7bb3713095eda0a753e24851`。

[第 4 批首题验收](../../abra-experiments/task-15-general-rollout/t15-b04/checks/pilots.json)已通过。文本、工具、视觉依次收到 1、72、1 次思考回传，首判及回放得分均为 1、0、1。DR Web 共 72 轮、274 次配对调用，DocVQA 原图 1 张。按 16、32、64、96、128 槽逐级放量。

**第 4 批原回执恢复。** 12 月 15 日 10:24 一题 DeepMath 的[提交记录](../../abra-experiments/task-15-general-rollout/t15-b04/t15-b04-text/runs/3e0bcf15-377a-474f-94e5-eddff3b6ac63/)显示未受理。原 UUID 多次查为 404，账号全量清单无该 Run。保留槽位，仅暂停文本控制器，待已有裁判请求返回后核对归属、预检、成员和请求 SHA-256。10:42 通过原 UUID 与同一摘要恢复，平台已确认完成。文本按原账本接续，沿用共享容量事务调额。视觉主片和 9 个单题片共 77 题先行独立复算，69 条候选，10 片均已核销。

**第 4 批镜像。** SWE 首轮 35/39，按原标签续接后补齐。TMax 首轮 94/112，10 项 TLS 异常、6 项标签列表请求异常、2 项分页结果不一致。核对冻结清单、仓库身份及已绑定摘要后，降低只读查询频率，按原清单双并发续接。10:43 回读 112 项绑定均匹配，10:44 开始派发。

**第 4 批判分与复核。** 11:05 前 1,000 题均已派发。文本已派完时仍有 114 个裁判任务积压，从未分配额度中给文本增加 2 个裁判槽，文本 6 加工具 10 共 16。Science Open 的 3 次 HTTP 504 均只重放判分，按相同裁判请求流式续接，首次有效结果两次为 0、一次为 1。另有一题内容过滤，无正式提交，独立回放计 0 分。

SWE Run `017e3f4d-6681-4229-bc32-1e5577ca06d7` 完成作答，Cargo 解析依赖时锁定版本不提供所需特性，测试未运行。复核发布方报告、测试计数与日志后保留未决。[随机检查器复算](../../abra-experiments/task-15-general-rollout/checks/paragraph-replay-b04.json)覆盖含 Task-14 的 330 题，新增 1 例随机分支，2 种取值均得 0 分。12:15 前已对[13 个分片](../../abra-experiments/task-15-general-rollout/t15-b04/checks/quality/)共 699 题独立复算并核销，基础候选 562 条。

**第 4 批归档与核销。** [派发清单](../../abra-experiments/task-15-general-rollout/t15-b04/checks/dispatch.json)共 608 个作答 Run、30 个独立验证 Run，覆盖 1,000 题及 32 次独立验证。13:34 释放最后一题，DR Web 达到 151 次请求上限，最后 3 次工具调用无返回，未交付答案，保留首次结果计零。14 片独立复算共 806 题满分、193 题零分、1 题已审未决。1 题 Science Open 无思考回传、1 题 DR Web 整轨 700,189 tokens，虽满分均未入选。剩余 804 条基础候选。13:45 [全账号核销](../../abra-experiments/task-15-general-rollout/t15-b04/resources.json)确认含构建共 639 个终态 Run，外部在途和活动沙盒均为零，模板未变，新增 38 个 SWE 和 216 个 TMax 标签全部核清并保留，删除 0 次。

**第 4 批独立质检与放行。** [源端检查](../../abra-experiments/task-15-general-rollout/t15-b04/checks/source/summary.json)覆盖全部 804 条候选，4 条凭据告警中 3 条仅在源端处置，1 条为省略占位。[双向复核](../../abra-experiments/task-15-general-rollout/t15-b04/checks/quality.json)覆盖 801 条，完整思考 616 条、截窗 185 条。84 条分歧均扩大窗口核对。复查重点轨迹 246 条，含 86 条淘汰、43 条对照，另查 55 条。对 33 条 SWE 核对保护材料和编辑先后。未确证漏筛或误筛，沿用 `whole-v1.1`。

[正式交付](../../abra-experiments/task-15-general-rollout/t15-b04/checks/delivery.json)复用 273 份同请求摘要的判断，新增筛选请求 0。[独立回读](../../abra-experiments/task-15-general-rollout/t15-b04/checks/readback.json)核对 718 条、整轨 11,963,354 tokens、监督 5,245,712 tokens、50 个图像输入。[实际监督量](../../abra-experiments/task-15-general-rollout/t15-b04/checks/metrics.json)高于预测 564,609（12.06%），数量影响 +150,769，长度影响 +413,840。SWE 高于预测 522,814，新增 31 条入选，平均监督长度 49,625。[验收凭证](../../abra-experiments/task-15-general-rollout/t15-b04/checks/accepted.json)于 14:00 封存。

## 四批交付

**新增 4,000 题全部派发归档，交付 2,788 条、18,770,583 个监督 tokens。** 含 Task-14 正式交付共 3,558 条、26,765,569 个监督 tokens。逐批重算 [5 份生效索引](../../abra-experiments/task-15-general-rollout/t15-b04/checks/cumulative.json)和外置摘要，核实 5,000 个互异身份、581 个互异数学题干，以及[去重清单](../../abra-experiments/task-15-general-rollout/checks/frozen.jsonl)与训练行一一对应。56 个分片均已核销，无在途、待补跑或未结质检争议。9 题已审未决，保留在各批分母。最终脱敏证据已推送并从 `origin/main` 回读，提交为 `df20c474fc4340cd7bbb58020cb592ebb1967417`。分项偏差、题池缺口、用量及证据入口见[汇总报告](report.md)。

[报告与补充材料](report.md)提交为 `85e7851e1777e4a047dae30dad272220d7fccfa2`。最终[离线回归](../../abra-experiments/task-15-general-rollout/checks/regression-519fd156ebef.json)与冻结证据一致，50 个受测文件摘要全部匹配。收尾复核通过四批验收凭证中的 849 项文件摘要、全部 5 份生效索引和跨批清单。2026 年 12 月 15 日北京时间 16:35:27 按原回执复查 `eval-pre`，2,253 个自有 Run 全部终态，外部在途 0。16:35:28 回读活动沙盒 0，见[交接](../../abra-ops/HANDOFF-20261215.md)。
