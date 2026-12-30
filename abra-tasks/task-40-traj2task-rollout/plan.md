# Task-40　traj2task 训练轨迹采集方案

按[任务需求](brief.md)，采用 [general-rollout 的训练采集流程](../../general-rollout/README.md#跨批采集入口)。在独立的 `collection` 实验中按终筛台账顺序纳入 1,178 题，由同一教师单批采集，每题一次。交付 traj2task 软件工程基础资产，后续合版按实际入选量另定。

## 已确认的采集配置

| 项目 | 正式配置 |
|---|---|
| 教师 | 沿用 [Task-39 训练配置](../../abra-experiments/task-39-general-data-v4-rollout/operate.py)的 Infron 服务 `gemini-4-carbon-infron`，模型 `google/gemini-4-carbon`，思考档 high，服务默认采样。要求保留思考和完整工具往返 |
| 执行环境 | eval-pre，AbraLite general，Sandbox v2 DinD。外层 4 核、12 GiB 内存、100 GiB 临时盘，内层 2 核、8 GiB 内存。内层禁网，仅开放 read、bash、edit、write，关闭记忆和子代理 |
| 多轮预算 | Lite 默认上下文窗口 360,000 tokens，单次输出上限 65,536，压缩预留 32,768，沿用默认压缩策略。按实际请求核对可用窗口、思考回传和工具权限 |
| 超时 | 多轮共享 10,800 秒作答预算，答后原地测试 300 秒。[提交器](../../general-rollout/backends/abra.py)据此计算单会话超时 12,300 秒、每个 Run 截止预算 15,900 秒 |
| 并发 | 作答和原地测试合计最多占用 256 个沙盒，独立验证沙盒用量为 0。轨迹审阅使用 `ds_flash_1214_gateway` 的 DeepSeek 1214，参照 [Task-39](../task-39-general-data-v4-rollout/plan.md#abralite-执行边界)设 32 路共享上限，与教师分账 |

题包和单批样例的作答时限均为 1,200 秒。本轮按已确认的训练预算延长到 10,800 秒，保留原题、初态、工具边界和测试时限。终筛使用 DeepSeek 1214，历史尝试次数也不同。历史成绩只用于分层，本轮统计 Carbon 单采的实际训练产出。

## 题集与版本

终筛台账和动态清单的题号集合一致，分层计数与[终筛报告](../../../openrouter/runs/unified-202612/docs/final_corpus_report.md)相符。以 `task_slug` 对应适配器题号，按 `corpus_index` 排序。1,178 条记录的题号和来源会话均唯一，`candidate_id` 只有 1,164 个不同值，不能单独用作去重键。

| 冻结依据 | SHA-256 |
|---|---|
| `.data/raw/general-rollout/traj2task/source.json` | `c3de31eb51633fe0b093e10b03b4e498d85352cdcf88c9ff1c609847e40b86fb` |
| 同目录 `unified-202612-final/tasks.zip` | `0c6a10af6c054f070ae9486c45d04af9214725fbeea13f2f8cf5fbcfce871218` |
| `../openrouter/runs/unified-202612/catalog/final_task_corpus.jsonl` | `2f52f2a28b31b67212f4fdf3d4d50f31f43ac1a14d58829f192c4970925e4306` |

**分层基数。** TierA 304 题、TierB1 原生测试 674 题、TierB2 合成验证 200 题。历史解出 956 题，未解 222 题。其中 209 题为 0/2、6 题为 0/3、6 题为 0/4，均有公平难题审计记录。另 1 题为 0/2，终筛台账及审计流水缺少公平性结论。该题保留在本轮，统计时单列，沿用实际测试结果和统一训练门槛。

**运行基线。** 编排仓库 `/SPXvePFS/users/wndai/abra-rollout` 在 `main` 基线 `625634b57a1a2c7548b528a2c3893321951b32e7` 上登记训练来源。采集控制器使用本地提交 `8a0999a10c25d2aa2491d5c6fc549c3d5972040e` 的干净工作树 `.local/t40`。复用 [Task-36 已验收构建](../task-36-abralite-general/plan.md#基线与复用范围)，外层仓库 `/SPXvePFS/users/wndai/AbraLite` 的 `wndai/general` 派生自 `795abf30e0ae4e435435dcb0decbdecb6c707c16`。提交顶层固定 `repo=abralite` 和已推送的 `eb3fd812e5328b5016725fd8948f62ab79bb9513`，已核对 ACR 镜像标签、源码版本与构建回执。

**复判版本。** 全部 Run 结束后，编排仓库 `main` 从 `fcbf06f068fb19673e764477be04c294f1cfcd3d` 派生本地提交 `81aea59e4345c8cae7dea042ce05ef4ea75e3912`，在同一工作树执行[后处理](../../abra-experiments/task-40-traj2task-rollout/finish.py)。按采集提交核对冻结依赖，Lite 的上下文及输出上限按运行回执与归档校验使用相同默认值。含错误轮的原轨先核实事件数、来源及内容指纹，按完整性规则整轨排除。相邻助手错误轮没有独立的监督边界，不删轮或改写消息以通过编码。分词器、教师配置、作答源码和评测协议均未改动。

## 训练接入与测试隔离

**题单预留。** [适配器](../../general-rollout/benchmarks/traj2task/__init__.py)从受限目录动态加载清单。[采集脚本](../../abra-experiments/task-40-traj2task-rollout/collect.py)按台账顺序绑定逐题材料摘要，已登记[题池](../../general-rollout/configs/pools.json)和 [OCC 来源](../../general-rollout/training/occ/sources.json)。[隔离检查](../../abra-experiments/task-40-traj2task-rollout/pool.json)确认 1,178 条输入唯一，历史训练指纹和评测隔离检查均为零命中。已在共享账本持锁预留全量题单。

**初态与产物。** 在上海 ACR 的 `spx-sandbox/traj2task-base` 按清单逐题核对镜像摘要。三种 v3 镜像 py-core、node-py、polyglot-all 分别覆盖 481、472、225 题。按台账，1,149 题有初始文件，用 `pre_solve` 恢复初态，按 `git_patch` 导出工作树变更。29 题为空初态，用 `final_message`，保留文件工具。冻结时按实际初始补丁复核两条路径。所有题只向教师开放题目要求和对应工作区，隐藏测试、历史作答、来源原解及审计标签均不可见。

**沿用终筛的原沙盒测试。** 已按题号核对[历史解题批次](../../abra-experiments/unified-202612/rounds/)的冻结任务规格与作答归档。1,178 题都在各自的作答沙盒内执行过 `post_verify`，测试限时 300 秒。两类初态均可查到奖励文件和判分记录，均未另开验证 Run。

[AbraLite](../../../AbraLite/packages/pi/abra-core/general/sandbox.ts) 结束作答并停止工具调用后，向原容器注入隐藏测试包并校验摘要。适配器根据最终工作区与初态生成候选补丁，运行题目自带测试。空初态题同样按文件成果判分。测试期间继续占用原作答槽。核对注入时序、验证命令、退出状态、奖励和产物摘要，发现测试受到干预时隔离审计。归档复判只重算已有证据，不能靠末答或截断的差异摘要重建工作区。

## 派发与异常处理

1. **提交预检。** 复用已有全量材料预检，按正式配置逐题核对冻结结果与提交参数。检查 [eval-pre 登录身份](../../docs/abra-login.md)、租户与原轨挂载、实时在途和可用额度、模板版本与环境净化、逐题路径与变量、资源、镜像和超时。离线核对两类初态、奖励异常、正式训练无首题等待和断点续接。原始材料与逐题索引留在受限目录。
2. **连续派发。** [训练批次](../../general-rollout/core/campaign.py)沿用 [控制器](../../general-rollout/core/controller.py)默认直发，省略显式 `direct_dispatch`，普通训练批次显式置真会被构建检查拒绝。预检通过后在 256 路与平台可用容量内直接派满，不定标、不试跑、不逐级放量。持锁先落脱敏回执和固定 UUID，受理不明先查原 UUID。排队、未确认和仍占资源的实例去重占槽，释放即补位，归档与判分并行。
3. **计分与核查。** 要求完整作答，以合法奖励和验证回执判 0/1，题目得分不调用模型裁判。有效错答、拒答、截断和空补丁保留首次结果计零。适配器将测试退出码 124、137 和 `verifier_error` 标为零分，保留原始标签并单列核查。奖励缺失或非法、证据冲突、未知终止和确认的环境故障保留未决，不归为模型失分。
4. **恢复与核销。** 局部故障按样本隔离。已归档作答只用原件恢复判分，证据不足保持未决。仅核实为基础设施故障且无有效作答时按原账本受控补跑，每阶段最多两次。明确额度耗尽时持久暂停同额度新增请求，继续独立收集、归档和判分。按时间戳核对预留、排队、实际运行、可派发余量及时间加权空闲原因，缺测单列，结清在途和资源引用，保留已有镜像与模板。

## 训练验收与交付

1. **原轨资格。** 完整轨迹保留在 AgenticFS，按 Run、Session、Task 和样本身份回源。`certify` 复判原件，从首次筛选起使用 [DeepSeek 1214 编码](../../general-rollout/training/flash.py)。要求正常完成、协议满分、原件与复判一致、分段前原轨不超过 400,000 tokens、至少一轮非空思考且已返回思考完整、工具调用和返回配对。
2. **整轨筛选。** 使用 `post_rollout` 策略，经 OCC 结构检查和 [whole-v1.1](../../general-rollout/training/post_rollout.py) 筛选后按原题序回读入选索引，核对保留集合。按[交付手册](../../docs/trajectory-delivery.md)复用锁定的上游版本 `68b0da5cd9fcd488d65aabf39b34880812ae8f24` 审计完整原轨。只对证据不足的风险调用质量裁判，区分正常调试与投机、泄漏或篡改，争议单列。
3. **基础资产。** 将全部合格原轨转换为 OCC JSONL 训练格式，按真实可见上下文分段，屏蔽重放历史。全量回读题目身份、工具配对、分段连续性、内容摘要和监督范围，每个原始助手轮恰好监督一次。按原轨去重，将段数、整轨 tokens 和有效监督 tokens 回加到交付总量，验收后在 `../general-rollout-traj/datasets/` 独立登记。
4. **结果核对。** 按[报告规范](../../docs/trajectory-report.md)在 `report.md` 中对齐固定分母、各阶段数量、淘汰原因、未决、用量和费用。按历史难度、技术栈、测试类型和初态分别统计入选率与监督量。参照 [Task-29 行为统计](../../abra-experiments/task-29-general-rollout/coverage_metrics.py)核对修改后主动复测、失败后再次修改并通过的原轨，排除系统答后测试。逐列抽查脱敏样例并记录运行身份。合版时按实际配方另行回读并生成 `summary.html`。OSS 归档和飞书发卡分别另行授权。

## 当前进展

**采集结束。** 2026-12-30 02:38 至 07:26 UTC，在 eval-pre 的实验 `t40-traj2task`、批次 `t40-traj2task-carbon` 中完成 600 个 Run，覆盖 1,178 题。[启动前容量检查](../../abra-experiments/task-40-traj2task-rollout/t40-traj2task/capacity.json)显示账户在途为零。[正式配置](../../abra-experiments/task-40-traj2task-rollout/t40-traj2task/collection.json)与 [1,178 题离线预检](../../abra-experiments/task-40-traj2task-rollout/t40-traj2task/offline.json)已冻结，清单 SHA-256 为 `5dd6124b34b59ae326a4036661e26a7962096b6bc8b816500d036bff0389a1d4`。首轮直接派满 256 题，独立验证沙盒用量为零。[逐 Run 回执](../../abra-experiments/task-40-traj2task-rollout/t40-traj2task/t40-traj2task-carbon/runs/)与[用量记录](../../abra-experiments/task-40-traj2task-rollout/usage.json)保留原始批次身份和调度时间。

**原件复判完成。** 首次判分 1,165 题、隔离 13 题。[复判记录](../../abra-experiments/task-40-traj2task-rollout/t40-traj2task/reconciliation.json)恢复 1 题通过和 1 题零分。其余 11 题导出补丁时返回 `invalid_size`，已核实资源释放回执，按用户决定保留未决且不补采。最终 844 题通过、323 题零分。73 条满分轨迹含错误轮，余下 771 条通过基础资格。

**分段与结构校验。** 从上述复判版本派生本地提交 `ddafe122388d86efa7c0c7d627a3e60d9f6d479c`，在同一工作树执行筛选与 OCC 验收。[分段程序](../../general-rollout/training/segments.py)按请求中实际发送的 `reasoning_details` 文本比对 Carbon 历史思考，按工具 ID 与轮次还原 Pi 对空结果的占位表示，真实上下文变化仍切段。旧版的 24 条诊断记录单独保留，771 条候选均用新版本检查。按组落盘，受限消息与工具数据只保存在 `.data/processed/task-40-traj2task-rollout/`。Lite 回放、采集、整轨筛选、分段、OCC 与异常复判相关的 72 项测试通过。

**本地验收完成。** 765 条通过结构检查，619 条通过整轨筛选和[索引回读](../../abra-experiments/task-40-traj2task-rollout/t40-traj2task/training.json)。原轨质量审计确认淘汰 104 条、隔离争议 43 条。最终资产 [`traj2task_2026_12_30_v1`](../../../general-rollout-traj/datasets/traj2task_2026_12_30_v1/README.md) 共 472 条、472 段、21,245,005 个有效监督 tokens。2026-12-30 08:56 UTC 通过 OCC 离线全量回读。[验收程序](../../abra-experiments/task-40-traj2task-rollout/evidence.py)复核原轨指纹、筛选集合、目录登记、逐轮监督与分层合计，结果见[验收汇总](../../abra-experiments/task-40-traj2task-rollout/acceptance.json)和[交付报告](report.md)。

**资源已核销。** 2026-12-30 09:05 UTC [平台清单](../../abra-experiments/task-40-traj2task-rollout/t40-traj2task/resources.json)确认作答与复用构建均为终态，在途及资源占用为零。

**OSS 已归档。** 按用户确认的名称 `traj2task_2026_12_30_v1` 登记独立资产，保留冻结输入的原始批次标签和筛选结果。2026-12-30 11:18 UTC 按资产 ID `occ_c955586c3561aab8` 完成[远端回读](../../abra-experiments/task-40-traj2task-rollout/archive.json)，3 个文件的相对路径、字节数及 MD5 均与本地一致。未合版，未发送飞书卡片。
