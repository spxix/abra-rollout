# Task-20 DeepSeek 1214 GenV1 评测计划

**11 项 2,679 题原始评测和 543 题 256K 对照均已完成，正式复判逐题一致，资源已核销。** [内部报告](report.md) · [原始汇总](summary.html) · [256K 对照](budget-256k.html) · [四路明细](../../abra-experiments/task-20-deepseek-1214-genv1/comparison.json)

按[需求](brief.md)使用[通用 rollout 跨批入口](../../general-rollout/README.md#跨批采集入口)，只新增 GenV1 一路。[主批配置](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1.json)沿用 [Task-19](../task-19-deepseek-1214-kd/plan.md) 的全量单批、原版 KD 裁判和题序。

## 对照与计分

复用 Task-17 题池索引，SHA-256 为 `4a88705001c352846048a9654d4fc77e8c1c5ac4252034d8f62e162177588cde`。派发前核验来源和去重，逐题比较 Task-19 清单的样本、顺序、输入和参考摘要，确认 516 题 DinD 隔离容器、2,163 题闭卷。无训练样本。

| 基准 | 固定分母 | 主指标 |
|---|---:|---|
| DeepSWE v1.1 | 113 | 独立测试解决率 |
| OfficeQA Pro v1 | 133 | 1% 容差正确率 |
| BrowseComp-Plus 固定子集 | 150 | 裁判正确率 |
| AutomationBench v1.0.6 固定子集 | 120 | 严格通过率 |
| Apex 2025 | 12 | 正确率 |
| ArXivMath | 151 | 正确率 |
| HLE-Diamond | 1,000 | 裁判正确率 |
| MMMU-Pro Vision-only 固定子集 | 300 | 正确率 |
| IFBench | 300 | 宽松通过率 |
| AA-LCR v1.1 | 100 | 裁判正确率 |
| AA-OmniScience Public v1.1 | 300 | 答对减答错的净分率 |

沿用[版本、提示和评分依据](../task-13-omni/datasets.md#公开评测速查)。与公开榜的差异包括单采、三个固定子集、本地环境及独立裁判。工具题离线执行，OfficeQA 限本地公报，BrowseComp-Plus 限本地检索，MMMU-Pro 不随机猜测。隐藏参考和测试隔离。DeepSWE 仅收已提交补丁，在同版干净容器独立验证，限时 1,800 秒。OfficeQA、IFBench 另报严格指标。AA 单列答对、答错、部分正确、未尝试、规则零分和未判。

BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-OmniScience 统一由 `ds_flash_1214_kd` 的 `deepseek-v4.1-flash-1214` 判分，固定 minimal、温度 0、最多 32,768 tokens，核对端点摘要和实际响应模型。直接沿用 [Task-19 统一裁判结果](../../abra-experiments/task-19-deepseek-1214-kd/comparison.json)，摘要 `a14c37f8b99e64403bc19599dabcee481274d9b69e21e2fcf362ce922b24ef89`。按生效样本核对三路汇总和原件绑定。Suwen 的 HLE-Diamond 有 1 题历史无交付、1 题裁判截断，保留原分母，另有 1 题 AutomationBench 缺计量。无需再次对历史回答发起裁判请求。

## 执行环境与验收

- 工作区 `/SPXvePFS/users/wndai/abra-rollout` 使用 `main`，基线 `63f3d7714fad671191b28fcadc67ea1b10cd5f01`。[模型表](../../general-rollout/configs/models.json)登记提交 `dbafbaf224a18630c368aab38f521e8b73c1e448`。相对 Task-19 冻结提交 `38cb23a7edf146f7a84d1bdc008d94e58524477f`，框架仅增加服务声明。使用 `ds41_1214_genv1_tmp_router` 的 `deepseek-v4.1-flash-1214-genv1`，max 思考、默认采样和多轮思考回传。开发机用 `url`，作答只用 `sandbox_url`，服务不可用时不切换。
- 外层复用 `/SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext` 的 `wndai/task-13-omni`，顶层提交固定 `257a67623ee1cbf0bb98f15806075146bbacda28`。以[原构建](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd/build.json)摘要和沙盒回读核验镜像。沿用 Python 3.12 评测环境和独立 AutomationBench 环境，云端盘点另加载云 SDK。每题作答 10,800 秒。
- 提交前核验 eval-pre 身份、模板、配额、在途、镜像及云资源存量，清空继承环境。先持锁落盘脱敏回执再提交固定 UUID，状态不明查原 UUID。复用已定标的评分器、工具协议和沙盒链路。双入口验收及清单核验通过后按 Task-19 直接启动 128 路作答，工具与闭卷共用，独立验证和裁判各 8 路，物理沙盒上限 136。多轮题独立 Run，按表序跨项补位。
- 按分钟分项跟踪吞吐、首响应等待、工具进度、实际运行、排队和剩余预算。拥塞时收紧新增，确认恢复再提至上限。仅对归属明确、连续观测确认卡死且全部未完成会话均无有效交付的 Run 受控取消，核实终态和清理后按原账本补跑。明确额度耗尽则暂停共享额度的新增，保留收集和判分。
- 保留首次有效作答。答错、截断、步限、空补丁或补丁应用失败按协议记零。已核实基础设施异常每阶段最多补两次，判分故障只重放原件。身份冲突、未知终止与缺件单列审计。作答、归档、正式复判、审计与核销分别验收，无引用后核对全部 Run 终态和云资源归属，保留存量资源。

## 报告与复核

按题号、分项和采样序号对齐。对照顺序为 GenV1、GenBio KDv1、原版 KD、Suwen。内部报告分别给出分差、共同判分数、同题胜平负、输出变化、失分与未决、逐列抽查和加权空闲原因。离线网页依照[报告规范](../../docs/evaluation-report.md)按能力分类展示成绩，长度按 GenV1 均值降序。只统计已判且有计量的逐题累计模型输出，含思考和工具调用，排除输入、工具返回和裁判输出。复核两表各格、全体分位数、缺测及手机、桌面和打印布局。

## 执行记录

2026-12-18 UTC，框架 119 项测试通过。06:12 [开发机验收](../../abra-experiments/service-checks/ds41_1214_genv1_tmp_router/20261218/public.json)确认服务只列 GenV1，非流式和流式均 HTTP 200、回答 42、模型匹配且正常结束。06:14–06:18 [沙盒验收](../../abra-experiments/service-checks/ds41_1214_genv1_tmp_router/20261218/runs/b8c4f9b0-c6d1-451e-bd99-da2a3cc38921/verified.json)一次 HTTP 200，回答 42，核验请求模型、思考、实际端点、镜像、输入和 AgenticFS 归档，已完成清理。探针不计入分母。裁判端点摘要及模型列表均与 Task-19 一致。

06:19–06:21，`main` 冻结提交 `15f12b4487368d8e11c237328b33f1d94b4b63ed`，框架内容与登记提交一致，未由本任务推送。[预检](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1/preflight.json)确认模板清除 33 个普通变量和 25 个私密变量，上海 FC 有 2 个存量模板，活跃沙盒 0。[账号盘点](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1/checks/inventory.json)确认提交前无外部在途。[清单核对](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1/checks/alignment.json)通过，11 项、2,679 题顺序、输入、参考及调度协议均与 Task-19 相同。

06:21 UTC 以 128 路启动，首批 113 道 DeepSWE 和 15 道 OfficeQA 均已接受，128 份回执的端点摘要均与沙盒验收一致。[首份回执](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1/t20-main/runs/909228df-534a-4651-bd47-95fb7b8d6f36/receipt.json)及同级目录保留各次固定 UUID。运行入口是 `rollout run` 对应的 `t20-main`，解释器为 `.local/general-rollout/omni/py312/bin/python`，运行时加载 `.local/omni/main-extra`。[检查与监测入口](../../abra-experiments/task-20-deepseek-1214-genv1/records.py)的 `align`、`monitor`、`regulate` 分别核对材料、每分钟监测和调节并发，复用 Task-19 监测逻辑。观测记录见[实时状态](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1/t20-main/status.json)、[额度](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1/allocation.json)和[分钟记录](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1/checks/minutes.jsonl)。

06:24–06:28，轨迹确认首批 128 个会话均已发起模型请求。[离线比较](../../abra-experiments/task-20-deepseek-1214-genv1/results.py)的 `--history` 校验通过，三路已判分别为 2,679、2,679、2,677。用 GenBio 已判原件回放新统计流程，复现 Task-19 全部 33 个成绩格、22 组同题比较、作答峰值、等待和加权占用。历史抽查和长度复核只读生效记录，不调用在线裁判。

[收尾入口](../../abra-experiments/task-20-deepseek-1214-genv1/finish.sh)在全量判分、控制器退出、额度归零及无隔离项后，依次执行正式复判、四路汇总、原件回读和整批核销，再由[离线网页入口](../../abra-experiments/task-20-deepseek-1214-genv1/summary.py)生成两表。

07:04:08 UTC 开始派发 BrowseComp-Plus 时，账本仍保留 DeepSWE 和 OfficeQA，作答 128、独立验证 4。10:15:31 HLE-Diamond 仍占 127 路，MMMU-Pro 补入首题。10:37:22 AA-OmniScience 首次补位时，MMMU-Pro、IFBench 和 AA-LCR 仍占 8、47、71 路。按题序最后一次新建回执为 10:44:22。四份取件异常均在原会话第二次取件后完成校验，另一次活动采集超时后恢复。

10:41:59 UTC 一份 AA-OmniScience 回执未获受理，保留原额度，其他样本正常推进。原 UUID 查询及框架复核均为 [404 未找到](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1/t20-main/runs/445f19c7-4829-4ed7-ab13-3b1aed28306b/confirmed-absent.json)。10:52:43 本地控制器停止新增，按原回执核对输入和请求摘要。10:52:59 用同一 UUID 受理，随后按原目录恢复。未新增逻辑作答。全量 1,588 个作答 Run、96 个独立验证 Run，分别绑定 2,679 题和 101 份补丁，各自无重复。

10:54:05 UTC 最后一次作答结束，10:54:23 全量首判完成，隔离和保留额度均为 0。11:09:55 正式[复判和索引回读](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1/t20-main/evaluation.json)通过。11:10 完成[审计](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1/checks/audit.json)与四路同题核对。44 个成绩格、48 个长度格及 44 条同题抽查身份逐项核对。断网检查 320 至 1,440 像素宽度、桌面与手机布局和双页打印。

11:22:12 UTC 完成[主批核销](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1/t20-main/retirement.json)，逐份核对生效原件和 DinD 容器退出记录。11:23:17 [平台与云端回读](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1/resources.json)确认本批 1,684 个 Run 和 1 个复用构建均已结束，外部在途和活跃沙盒均为 0。11:23:18 收尾完成，最终网页与已验收版本逐字节一致。

## 追加实验 · 256K 单轮预算

按[追加需求](brief.md#追加实验--单轮输出预算)在同一任务下独立建账。使用[筛选与对齐入口](../../abra-experiments/task-20-deepseek-1214-genv1/budget.py)读取首轮核准结果，逐题核实单轮、一次请求、HTTP 200、长度结束和实际输出 131,072。按原顺序冻结[范围摘要](../../abra-experiments/task-20-deepseek-1214-genv1/budget-256k/scope.json)，题池 SHA-256 为 `34d773ee77ba0546b0ca5c8a831ec645ed3d4da8221de63dede8a9ebc630f64d`。Apex、ArXivMath、HLE-Diamond、MMMU-Pro、IFBench、AA-OmniScience 分别为 10、132、384、5、8、4 题。19 题多轮截断及其余未选题保留原结果。

本仓库路径与分支同上，派生基线 `639994d195dcb6a9b792fb0e91dbd7c95256243e`，框架冻结 `183c9adaf6fda143a205f7b7f5dff61d2bd27630`，本任务未推送。框架新增单轮上限选项并强制核验 256K 请求的实发参数和摘要，默认值及多轮路径不变。[独立配置](../../abra-experiments/task-20-deepseek-1214-genv1/budget-256k/config.json)仅更换样本范围、账本身份及单次最大输出。复用同一外层提交、已验收镜像和 400,000 上下文，保留模型端点、max 思考、默认采样、题面、图像、提示、时限、评分、原版 KD 裁判与原并发策略。核对材料摘要及最终请求上下文，禁止隐式压缩或回退。

先查服务短答和账号余量，再按原序以并发 1 派发计划内单题，发出后停止新增，核验请求上限、实际生成、归档、终止与判分。若首题正常提前停止，继续用下一道计划内样本核验上限。以实际生成至 262,144 并因长度停止为服务支持的直接证据。通过后在同一账本按原策略恢复 128 路，包含先行样本共 543 次有效新采样，按原规则处理异常。收尾逐题复判、回读所有 Run 和云资源，原批次保留。

分项以选中题数为固定分母。正常交付须正常终止且有非空回答，另列正常停止但空答。AA 同时报答对率和答对减答错的净分。输出增量为新输出减去同题旧输出，另报实际新采样开销。模拟列无条件替换选中的全部结果，其他 2,136 题逐题沿用。以原版 KD 为主要对照，定量分解原分差、净挽回和剩余差距，异质指标分列。单次重采含采样波动，不能视为接续原轨迹或纯预算因果估计。

2026-12-18 UTC，CLI 0.1.14、Node 24.22.3。14:36:29 [开发机短答](../../abra-experiments/task-20-deepseek-1214-genv1/budget-256k/probe.json)以 262,144 请求成功，实出 41 tokens，仅验证参数可接受。框架 120 项测试通过，含上限缩减及指纹冲突的拒绝样例。14:38:36 [账号盘点](../../abra-experiments/task-20-deepseek-1214-genv1/budget-256k/inventory.json)确认 eval-pre 无外部在途。[预检](../../abra-experiments/task-20-deepseek-1214-genv1/budget-256k/t20-budget-256k/preflight.json)确认环境净化、配额和资源存量，复用原批构建，无需镜像同步。[材料与协议对齐](../../abra-experiments/task-20-deepseek-1214-genv1/budget-256k/t20-budget-256k/checks/alignment.json)确认 543 份输入和参考均未变。14:39:33 首题 Run `d2052f81-f9a9-4839-a5e3-cf193b6d440c` 预留后将新增作答额度置零，保留在途和判分。

[首题验收](../../abra-experiments/task-20-deepseek-1214-genv1/budget-256k/t20-budget-256k/checks/pilot.json)核实单次请求输出上限与参数指纹均为 262,144，服务 HTTP 200，实际输出 262,144，因长度结束，按协议计零，原件复判一致。与同题旧请求相比，仅最大输出及其审计摘要变化。15:00:33 UTC 再次核验身份、额度和在途后恢复原并发，首题计入 543 题。[验收入口](../../abra-experiments/task-20-deepseek-1214-genv1/budget_check.py)和[收尾入口](../../abra-experiments/task-20-deepseek-1214-genv1/budget_finish.sh)分别负责首题回读放量与后续监测调节、复判、统计及核销。原结果回填测试逐项复现原四路成绩及输出统计，另核验空答、AA 负分和新输出长短两种情况。

15:24:58 UTC，HLE-Diamond 补位时仍保留 Apex 7 路和 ArXivMath 120 路。16:47:39 MMMU-Pro 与 HLE-Diamond 并行。16:49:02 AA 首题补位时 HLE、MMMU-Pro、IFBench 仍保留 114、5、8 路。[运行统计](../../abra-experiments/task-20-deepseek-1214-genv1/budget-256k/t20-budget-256k/checks/operations.json)覆盖首判前 161 次分钟观测，最大间隔 62.1 秒。16:49:43 创建最后一份回执，17:19:37 最后一次作答结束，17:19:58 首判结束。17:22:55 [正式复判](../../abra-experiments/task-20-deepseek-1214-genv1/budget-256k/t20-budget-256k/t20-256k/evaluation.json)确认 543 题全部一致，无隔离或未决。

[同题复核与替换程序](../../abra-experiments/task-20-deepseek-1214-genv1/budget_results.py)确认原始四路回放一致，并按同题摘要无条件替换 543 份，保留其余 2,136 份。回读时主仓另有多轮压缩阈值变更，按原冻结提交核对 67 份运行时文件，单轮配置未启用该选项。[汇总生成器](../../abra-experiments/task-20-deepseek-1214-genv1/budget_summary.py)输出独立网页，55 个成绩格、60 个长度格、6 项恢复统计和 55 份抽查身份均已复核。断网检查 320 至 1,650 像素宽度和三页打印。

17:26:02 UTC [本批原件核销](../../abra-experiments/task-20-deepseek-1214-genv1/budget-256k/t20-budget-256k/t20-256k/retirement.json)完成。17:27:09 [平台与云端回读](../../abra-experiments/task-20-deepseek-1214-genv1/budget-256k/t20-budget-256k/resources.json)确认本批 322 个作答 Run 和 1 个复用构建均为终态，账号另有 5 个外部 Run 在途。保留上海 FC 两个存量模板，活跃沙盒和云端删除调用均为 0。17:27:10 收尾退出。
