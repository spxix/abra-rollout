# Task-11 实施与进展

[需求](brief.md) · [框架入口](../../general-rollout/README.md) · [正式账本](../../abra-experiments/task-11-general-eval-refactor/task11-formal/) · [交接状态](../../abra-ops/state.json)

**正式批和双侧作答超时专项均已结清。** [验收报告](report.md)汇总七项结果、裁判超时和调度效率。七项固定分母 2,309，首题和后续样本共用账本。各项独立通过端到端验收即可补位，无全局串行门禁。显式 FC 单独记账、定标和核销，只保留三项工具各一题的兼容验证。取消 GPQA Diamond、跨服务切换与多采样在线专项，保留已有代码和离线证据。已通过的历史复算不再执行。

## 运行版本与边界

外层仓库 `/SPXvePFS/users/wndai/AbraNext`，独立工作树 `/SPXvePFS/users/wndai/.codex/worktrees/task-11-general-eval-refactor/AbraNext`，分支 `wndai/task-11-general-rollout`。从 `25206b440c85fa5d9efef6e7d2931bb6f2753028` 派生，已推送并回读 `fbf51ea4ff8fc20256e8fa7804660456fd373f37`。[镜像](../../abra-experiments/task-11-general-eval-refactor/calibration/fbf51ea4/build.json)已核验 linux/amd64、OCI revision 和默认主线回答。初版 `5c783fdbb14488ece0cc2001f98de40b35b134d9` 在平台代理下错误比较会话地址，已改为在运行配置核验真实上游路由，纯判分直接执行并验证零模型调用。

在 eval-pre 使用[正式配置](../../abra-experiments/task-11-general-eval-refactor/task11-formal/config.json)与[日程](../../abra-experiments/task-11-general-eval-refactor/task11-formal/schedule.json)。顶层显式固定提交，清空模板预置环境和密钥，核对镜像、请求参数、思考回传与实际工具。专享 `ds41_metagross_tmp_router` 的 `deepseek-v4.1-flash-1017` 以 max 思考单次作答。知识题裁判独立配置为同服务 medium、温度 0。实验期间冻结[有效源码](../../abra-experiments/task-11-general-eval-refactor/task11-formal/runtime.json)、输入和协议。旧框架与历史批次保留原路径。

平台保存会话。外层只负责单样本工具、隔离、终止记录和产物导出。编排核心持有唯一清单，后端负责请求与资源，基准目录持有版本、提示和评分。闭卷禁工具，工具客体禁网，隔离隐藏测试、答案与凭据。受限原件仅存于私有目录，通过样本、Run、Session、Task 和可用的 Execution ID 双向定位。会话根布局缺少执行 ID 时如实留空。开发机仅轻编排，符号数学在分析机判分。

## 协议与固定分母

[基准目录](../../general-rollout/benchmarks/)锁定发布方数据、评分源码及文件摘要。下表同时列出相对公开榜需要控制的差异。本轮使用指定模型、工具环境和单次采样，报告按同题历史批次配对。数学两项和 HLE 的目标输出上限为 131,072 token，主基线采用 Task-9 对 Task-8 DeepSeek 的离线截断复算。AA 采用修订后的 Task-8。工具三项采用 Task-10 同后端正式逐题来源，AutomationBench 首轮仅供参考。Task-8 前三项实际请求上限为 262,144，离线模拟对超限作答记零，限内沿用原判。其余四项上限均为 262,144。

| 基准 | 题数 | 执行与计分 |
|---|---:|---|
| ArXivMath | 151 | local，锁定 MathArena 提示和解析器，直接导入上游判等 |
| Apex 2025 | 12 | 同上，原表序号映射历史编号 |
| HLE-Diamond | 1,000 | local，保留 272 张原图，首题含图。固定裁判最多三次实际输出，判分失败单列 |
| AA-Omniscience-Public | 300 | local，四分类按全体样本计算净指数 |
| DeepSWE v1.1 | 113 | DinD，导出已提交补丁，在干净实例执行官方测试。退出码 124 计零，正常退出读取官方奖励 |
| OfficeQA Pro 文本版 | 133 | DinD，非 root 只读语料，官方评分同时报告零容差和 1% 容差 |
| AutomationBench v1.0.6 | 600 | DinD，保留参数兼容、错误反馈和终态，50 步上限，官方严格断言全部通过得分 |

## 调度、恢复与核销

按日程顺序跨项补位。各项先并发 1 贯通提交、归档、协议核验和判分，正常失分也可放量。共享 128 个作答槽，另有 16 个无模型判分槽。排队、未确认回执和仍占资源的实例去重预留。释放后立即补位，归档和评分分池，优先抢救有租期的产物。按实测限流和可用容量调整。FC 使用独立小批，在共享资源有余量时推进。

文件锁下先写固定 UUID 和请求摘要。提交不明先查原 UUID，证实未受理才原样重投。首次有效作答锁定，答错、拒答、过滤、提取失败、长度截断、空补丁、应用失败依协议计分。未知终止、身份冲突或协议偏离保留原件并隔离审计。仅核实基础设施异常且无有效作答时补采，判分环境故障仅按相同原件哈希重判，传输故障独立记账，连续故障按调度上限暂停审计。诊断缺失不影响完整官方证据。未决不改分母。

明确额度耗尽则持久暂停同额度新增请求，实测恢复后接续。普通 403 单列，短期限流退避。继续独立额度、归档与确定性判分。每批结清后按冻结清单核销。FC 核销仅检查本批资源及其引用，其他运行可继续。删除前整批核验创建前存量、账号、模板、构建、派生标签、源镜像与零引用，任一不符整批零删除，删后回读。正式批无模板删除，保留全部受保护资源。

## 已有证据与执行状态

- [离线测试](../../abra-experiments/task-11-general-eval-refactor/gates/offline-3963192ec2c7.json)通过类型检查、lint、270 项外层测试、12 项编排测试和 4 项 FC 测试。[声明对账](../../abra-experiments/task-11-general-eval-refactor/gates/contracts.json)核实 2,309 份输入均可解析，覆盖 108 个原版镜像摘要。对照 Task-10 仅新增 OfficeQA 只读检查。
- [历史复算](../../abra-experiments/task-11-general-eval-refactor/gates/history.json)已匹配 Task-8、Task-10 和 Task-4 共 3,353 题次，保留 GPQA 198 题及[工具回放](../../abra-experiments/task-11-general-eval-refactor/history/)证据。
- [定标](../../abra-experiments/task-11-general-eval-refactor/calibration/fbf51ea4/)中 DinD 正例、空补丁、损坏补丁、超限日志和缺失日志依次得 1、0、0、1、1。首个正例的额外禁网标记被官方脚本移走，平台样本失败，保留[原状态和官方分](../../abra-experiments/task-11-general-eval-refactor/calibration/fbf51ea4/dind-oracle/incident.json)。后两组正例正常归档。FC 正例 1，空补丁在原实例上测试超时，按退出码 124 计 0。其余三组演练取消。两实例均回读 404，[定标核销](../../abra-experiments/task-11-general-eval-refactor/calibration/fbf51ea4/fc/retirement.json)在正式批运行期间完成，三仓恢复 115 标签、108 个摘要。
- [FC 兼容批](../../abra-experiments/task-11-general-eval-refactor/task11-fc/)三项各一题串行。DeepSWE 得 1，OfficeQA 和 AutomationBench 预算到期，按首次原件各计 0。[三批核销](../../abra-experiments/task-11-general-eval-refactor/task11-fc/retirement.json)于北京时间 09:16 完成，回读仅余两个受保护模板、零活跃实例，原版摘要完好。兼容期间正式批使用 127 个作答槽，现已恢复 128。
- 七项[正式清单](../../abra-experiments/task-11-general-eval-refactor/task11-formal/manifest.json)于北京时间 12 月 7 日 06:02 启动。13:01 控制器退出，13:04 按原账本续接，云端作答持续，观察空档单列。13:41 全部派完，14:43 结算 2,309/2,309，未重采。历史停滞标记按最终评分和恢复证据逐题核清。14:44 [资源回读](../../abra-experiments/task-11-general-eval-refactor/inventory/2026-12-07T06-44-13.664508+00-00.json)确认无待核销项。

## 复现入口

[冻结运行时](../../abra-experiments/task-11-general-eval-refactor/task11-formal/runtime.json)记录源码包和清单摘要，配合原配置、日程及受限原件复现。[配对入口](../../abra-experiments/task-11-general-eval-refactor/compare.py)按基准名核验本轮原件和已有裁判记录，AutomationBench 使用框架说明中的专用解释器。分析参数 `protocol`、`judge`、`scheduling`、`feedback` 分别汇总请求差异、裁判时延、调度和工具反馈。用 `primary` 从已有配对和 [Task-9 截断记录](../../abra-experiments/task-9-kimi-k31-pro/truncation.json)生成[主表与抽查](../../abra-experiments/task-11-general-eval-refactor/comparison/primary.json)和[逐题来源](../../abra-experiments/task-11-general-eval-refactor/comparison/primary-pairs.json)，核对原件摘要、运行身份及历史分值。旧分项文件保留实际请求和两版 AutomationBench，供兼容核查。调度仍对照 Task-8 实际运行。

## 默认异常报告

[通用统计](../../general-rollout/core/diagnostics.py)离线汇总回执、评分、故障与裁判日志。后续批次随原归档提取逐请求等待，DeepSWE 专有异常由适配器标记。默认输出及历史配对用法见[框架说明](../../general-rollout/README.md#默认报告中的异常)。17 项编排测试和 4 项 FC 测试通过。

本次用 `timeouts.py runtime new` 还原原批源码以核验清单。使用当前框架运行 `compare.py primary` 和 `compare.py diagnostics` 时不设置 `TASK11_RUNTIME`。历史格式转换读取已保存的工具轨迹、平台摘要和闭卷用量，按主基线映射后调用相同统计入口。[含异常的正式报告](../../abra-experiments/task-11-general-eval-refactor/comparison/diagnostics.json)逐项核对原汇总，单独保存，保留冻结原件。无需在线取数或复算评分。

## 裁判超时恢复

HLE 出现持续超过 420 秒的读取等待，已有超过 800 秒后正常返回的实例。冻结作答与裁判请求不变，通过[原件恢复入口](../../abra-experiments/task-11-general-eval-refactor/experiments.py)核对请求摘要、历史超时和次数，延长恢复请求的读取等待，最多三次实际裁判输出。耗尽仍无有效裁决时按固定分母单列 `judge_failed`，区分服务超时与裁判输出无效。

[流式小批](../../abra-experiments/task-11-general-eval-refactor/gates/judge-pilot.json)选 3 题首次超时的 HLE 原件，对照启动前后各 5 分钟内自然派发的 4 题非流式第二次判分。两组读取等待均为 2,400 秒，分别 3/3、4/4 取得有效裁决。逻辑请求不变，单独校验流式传输摘要。三题首事件均晚于 694 秒，原读取时限下仍会失败。保留非流式默认值。后续 81 次非流式续判全部有效。HLE 对 16 题按原件追加 17 次判分，修订为 233/1,000，18 题均实际返回三次截断。修订前评分、原摘要和每次请求均保留。框架已改为传输故障单独退避，13 项测试通过。复查原批时将源码包解压到工作区直属临时目录，通过该目录的 rollout 读取账本，配对程序以 TASK11_RUNTIME 指向该目录。


## 双侧作答超时专项

按用户追加要求，独立记录[846 对来源](../../abra-experiments/task-11-general-eval-refactor/timeouts/pairs.json)。仅对各侧作答预算到期重新作答。另一侧沿用原件，首个未到期结果立即锁定，分数、测试超时、长度和步数均不触发替换。再次到期先检查轨迹与服务再受控补跑，未决保留分母。正式工具成绩及历史账本不变。

[专项入口](../../abra-experiments/task-11-general-eval-refactor/timeouts.py)核对 Task-10 的实际逐题来源。20 题均来自原始回归，使用原提交 `82e458e20c00d6a1972b5b6053b40975b8fd8711`，按三份原控制器快照各建一批。Task-11 的 61 题使用正式批源码包和原提交。均核对原镜像、输入文件、服务、预算与版本，复用已贯通依据。北京时间 14:56 开始首轮，旧侧 20 槽、新侧初始 36 槽。15:04 核实首批活跃会话首包正常后，新侧开放至 61 槽。按原轨迹、平台统计、时段、并发及代码核对首包等待、生成、工具与计时开销。用 `competition` 对齐 AA、HLE 裁判请求区间与作答轨迹，区分客户端并发和服务端占用。补跑结果属于按结束条件筛选的比较。

北京时间 16:05 前后完成四批核销和[资源回读](../../abra-experiments/task-11-general-eval-refactor/inventory/2026-12-07T08-05-39.985311+00-00.json)。81 次补跑均首次未到期。按 OfficeQA 1% 容差，原正式 514 对 485，更新为 519 对 529，分母仍为 846。[最新结果](../../abra-experiments/task-11-general-eval-refactor/timeouts/comparison.json)及 [Task-10 更新入口](../../abra-experiments/task-10-dind/feedback/timeout-comparison.json)同时保留原始、条件及各分组翻转。闭卷四项不变。

离线复现依次调用专项入口的 `pair_report`、`supplemental_timing`、`publish`。已保存全部所需计时，按归档摘要、两侧实际会话和预算核验。用 [old-samples.json](../../abra-experiments/task-11-general-eval-refactor/timeouts/old-samples.json) 或 [new-samples.json](../../abra-experiments/task-11-general-eval-refactor/timeouts/new-samples.json) 可对照更新后口径，前者闭卷部分仍为分项主基线。原正式异常报告保留实际负载和超时，不用补跑替换调度统计。
