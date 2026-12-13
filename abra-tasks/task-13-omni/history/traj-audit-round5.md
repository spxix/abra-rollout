# Task-13 第五轮轨迹质检

| 待处理事项 | 状态 |
|---|---|
| [1. 继续排除思考缺失的轨迹](#正常回合的思考缺失) | 已确定，等待服务侧修复 |
| [2.1 取消提交前重复筛题，纠正未派题说明](#提交前重复筛题) | 已确定，待实施 |
| [2.2 移除 SWE 镜像探针和逐条 Git 历史核查](#swe-额外检查) | 已确定，待实施 |
| [3. SWE-rebench 选样复用通用满分条件](#swe-rebench-重复检查得分) | 已确定，待实施 |
| [4. 按服务名加载模型配置](#模型配置条目与实际服务名不一致) | 已确定，待实施 |
| [5. 公用框架与实验脚本职责梳理及精简](#公用框架与实验脚本职责梳理及精简) | 已确定，待实施 |
| [6. 减少数据与源码副本](#数据存储与目录管理整改) | 已确定，待实施 |

## 正常回合的思考缺失

第五轮 1,306 条已归档轨迹中，124 条在正常回合缺少 `thinking`（9.49%）。客户端响应记录中已缺少思考内容，本地未能定位根因。68 条满分训练轨迹未通过思考完整性检查，其中 63 条仅因此未入选。**最终入选的 517 条轨迹均无思考缺失或遮蔽。** [逐轮记录][turns] · [逐题索引][samples] · [训练筛选结果][assessment]

**处理意见。** 暂停本地排查，等待服务侧修复。继续执行[现有作答后筛选规则](brief-round5.md#rollout-前后固定筛选规则)，任一助手回合的 `thinking` 不完整、为空或被遮蔽，整条轨迹不入选。

## Rollout 前后的筛选规则与临时复查

后续统一执行[固定筛选规则](brief-round5.md#rollout-前后固定筛选规则)。以下两项为第五轮实跑中需要移除的额外检查。

### 提交前重复筛题

[第五轮计划](plan-round5.md#建池与选样)明确不重跑题目分类。题单确定后，程序又调用 DeepSeek 筛题。35 题曾在这一步暂缓，其中 31 题恢复、4 题未派。另有 2 题在镜像准备时暂缓。[筛题入口][admit] · [逐题记录][samples]

**报告已更正。** [未派题说明](report-round5.md#L17)中，[1 道 TMax][tmax3]只能确认因分类结果暂缓，不能认定为入侵任务。另有 3 道 MMMU 按例外条件放行。

**处理意见。** 保留[建池时的原有规则](datasets-round5.md#filters)，包括去除纯选择题、合成拒答题和需要实时交互裁判的算法题。题单确定后直接按清单派发，取消以下三步。

1. 按关键词、图片或分项触发的额外模型分类。
2. 对照题目来源和提交材料再次分类。
3. 为 MMMU 单独设置的[例外放行条件][admit-keep]。

### SWE 额外检查

第五轮在 SWE-rebench 官方测试之外增加了[镜像探针](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/guest_gate.py#L787)，[选样程序][strict-check]还读取探针结果、逐条核查本地 Git 历史。[1 条满分轨迹][sourceonly]仅因代码片段来源未明而未入选。

**处理意见。** 删除镜像探针、探针结果的读取与统计、逐条追查 Git 历史的代码。保留断网作答和官方测试，按[既定规则](plan-round5.md#建池与选样)选样。

## SWE-rebench 重复检查得分

[第五轮选样程序](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/round5_analysis.py#L1166)在通用满分条件之外，还单独检查 SWE 的原地测试得分。[本轮 48 份作答](report-round5.md#L73)中，42 份满分、3 份零分、3 份未决。

**处理意见。** 保留官方测试。选样时只用通用的 `score == 1` 判断得分，删除 SWE 重复的得分检查。报告分开统计零分和未决。

## 模型配置条目与实际服务名不一致

46 个批次使用 `ds41_metagross_tmp_router`，但[模型配置][models]只在 `suwen` 下列出 `deepseek-v4.1-flash-1017` 的参数。[加载器][model-loader]跨服务查找唯一匹配的模型 ID，仅补同名服务条目会导致匹配失败。[实跑配置][batch-model]

**处理意见。** 同步修改配置和加载器。先按 `service` 选择同名条目，再查模型 ID。用两个提供相同模型的服务验证作答和裁判各自的地址及参数，缺少同名条目时明确报错。

## 公用框架与实验脚本职责梳理及精简

**跨任务复用的运行能力归 `general-rollout/`。仅在 Task-13 各轮之间复用的逻辑留在实验目录，各轮差异写入配置。** 当前[实验目录][experiment]根目录及 `data/`、`runtime/`、`scoring/` 共 76 个 Python 文件、30,926 行，含测试 2,232 行，未计入 `checks/` 下的历史副本。

### 移除公用框架中的实验配置

| 问题 | 处理意见 |
|---|---|
| [评分器][grade-stop]用轮次名同时控制完整性判零和[四项满分二值化][grade-metric] | 框架提供两个独立的评分选项，由批次指定适用分项 |
| [公用适配器][pool-path]写死 Task-13 数据路径。[镜像准备][mirror-write]、[题池准入][pool-bind]和[子集绑定][subset-bind]又会改写公用配置。[第五轮][samples] SWE-rebench 的 22 个批次因追加镜像绑定冻结了 21 版 `source.json` | 实验侧冻结题池引用、清洗凭证、摘要和逐题镜像清单，保存归属账本与回执。框架负责镜像同步和输入、摘要、绑定校验，只读批次清单 |

### 提取跨任务共用能力

[Task-12][task12-build] 和 [Task-13][legacy-build] 都导入 Task-11 的构建脚本，Task-13 还替换了其提交函数。[框架][framework-run]已有调度、评分、导出等主流程，[实验脚本][export-check]在调用框架后还自行核对导出内容与原件。

**处理意见。** 优先复用现有入口，将构建、提交和版本校验从旧任务脚本中提取到框架。输入预检、原件复判、轨迹质检和导出对账只提取有跨任务复用需求的部分。新批次按[第 6 项](#数据存储与目录管理整改)使用固定版本源码，取消按批复制。

### 精简 Task-13 内部实现

| 问题 | 处理意见 |
|---|---|
| [第五轮入口][legacy-round]从第四轮脚本读取源码版本、服务名并调用其[选题逻辑][legacy-select] | 各轮共用 Task-13 的选题和实验编排程序。版本、服务、抽样参数、分批顺序和预算由各轮配置指定 |
| [预检][inventory-check]和[验收][accept-protocol]依赖评分协议名，[批次准备][batch-prepare]和[导出][batch-export]按批次名前缀选择流程 | 各环节按实际配置和运行状态执行，去掉按名称判断轮次的分支。实验侧保留验收标准、专项抽查、轮次对比和成本预测 |
| [验收脚本][candidate-check]用末次请求的 token 数初判长度，[选样脚本][selection-check]另用 K3 全轨长度判断，两处都维护满分和长度条件 | Task-13 只实现一套[固定选样规则](brief-round5.md#rollout-前后固定筛选规则)，包括 K3 全轨 400,000 tokens 上限。验收和汇总复用同一结果，末次请求用量仅用于诊断 |

### 验收标准

- **新任务独立运行。** 以 Task-14 复用已有基准为例，通过框架入口、实验配置和必要的专项代码完成评测，无须导入 Task-11 至 Task-13 的实验脚本或在框架中增加任务专属分支。
- **配置独立生效。** 用同一份框架验证两套配置，核对各自的评分选项、题池和镜像绑定，确认公用目录内容不变。
- **结果可复现。** Task-13 仅更换批次名后，用同一批原件复验，得分、未决状态和入选名单应一致。历史轮次按冻结协议复现，核对通过后再清理已被替代的代码。

## 数据存储与目录管理整改

Task-13 历代候选池合计占 53.41 GiB，其中[当前启用的 12 个题池][active-pools]占 8.82 GiB。[建池时][pool-row]保存题面和参考答案，[准备批次时][batch-inputs]还会为选中的题写入输入和参考。第五轮 46 个实跑批次共生成 41 份不同的[源码压缩包][batch-runtime]，其中包含 Git 未收录的源码。

1. **数据按版本存一份，候选池只存索引。** 重建后用 `sample_sha256` 核对样本身份和题序，用批次清单中的文件摘要核对输入和参考。跨分项仅按题号摘要去重会合并 [Apex][apex] 和 [BrowseComp-Plus][browse] 的两道不同题。
2. **分开凭据与数据。** 目标目录 `.data/raw/`、`.data/processed/`、`.data/pools/` 分别存原始数据、必要转换和索引，`.private/` 仅留凭据与私密配置。迁移受限数据前先调整[工作区存放约定](../../../AGENTS.md#存放与对应关系)和[任务约束](brief-round5.md#关键约束)，核验目录权限 `0700`、文件权限 `0600` 和 Git 忽略规则。
3. **源码由 Git 管理，不保留历史源码包。** 新批次直接运行固定提交，账本记录提交 SHA 和依赖版本。取消按批打包和根目录解压，移除[启动、续跑][frozen-entry]、[导出][runtime-export]和[历史核验][runtime-check]对压缩包及独立 `runtime.json` 的依赖。按原清单摘要核对历史版本，标明无法从 Git 还原的部分。完成下述迁移核对后，删除 Task-13 历轮全部源码压缩包、解压副本和旧 `runtime.json`。
4. **清理冗余数据。** 保留原始数据、必要索引、运行回执、作答原件、[裁判记录][judge-replay]、[测试结果][verify-replay]和正式评测结果。删除已由新索引替代的历代候选池副本、能从原始数据重建且摘要一致的批次输入和参考答案副本，以及无复现或证据价值的临时文件和中间产物。

**迁移核对。** 清理前，依据第五轮[逐题索引][samples]和[验收汇总][assessment]逐条核对全部 1,312 题。迁移前后，1,303 题的有效成绩、3 题的判分未决状态、6 题的未派发状态及 517 条轨迹的历史入选名单均须一致。

[turns]: ../../../abra-experiments/task-13-omni/checks/round5/missing-turns-1ee4b78346425942655788fc628da16150f87108c5eb62540a219d2ed47da1d0.jsonl
[assessment]: ../../../abra-experiments/task-13-omni/checks/round5/assessment-3e39d6a4ebb3df681fe8228e88f42fb69b229669df5b1538dbd6a5c72d1b5469.json
[admit]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/round5_admission.py#L41
[samples]: ../../../abra-experiments/task-13-omni/checks/round5/sample-index-aad2997921a0c656fccae0ba18654827d25b7d10e56594225154f32f8f19abfc.jsonl
[admit-keep]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/round5_admission.py#L249
[tmax3]: ../../../abra-experiments/task-13-omni/checks/round5/admission-review/tmax/dd32d281d97a79a039f35e29aee035a3eb0f7745e462896ad29c1dcfb09919fb.json
[sourceonly]: ../../../abra-experiments/task-13-omni/checks/round5/sample-index-aad2997921a0c656fccae0ba18654827d25b7d10e56594225154f32f8f19abfc.jsonl#L612
[strict-check]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/round5_analysis.py#L1149
[models]: ../../../general-rollout/configs/models.json
[model-loader]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/general-rollout/configs/service.py#L90
[batch-model]: ../../../abra-experiments/task-13-omni/round5-math/config.json
[experiment]: ../../../abra-experiments/task-13-omni/
[task12-build]: ../../../abra-experiments/task-12-scalable-rollout/execute.py#L43
[legacy-build]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/live.py#L129
[framework-run]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/general-rollout/rollout#L67
[export-check]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/finish.py#L32
[legacy-round]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/round5.py#L22
[legacy-select]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/round5.py#L159
[inventory-check]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/live.py#L60
[accept-protocol]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/accept.py#L308
[batch-prepare]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/live.py#L269
[batch-export]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/finish.py#L81
[candidate-check]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/accept.py#L215
[selection-check]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/round5_analysis.py#L1178
[grade-stop]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/general-rollout/core/grade.py#L59
[grade-metric]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/general-rollout/core/grade.py#L92
[pool-path]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/general-rollout/benchmarks/_closed.py#L11
[mirror-write]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/runtime/mirror.py#L857
[pool-bind]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/data/admit.py#L418
[subset-bind]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/data/active.py#L105
[active-pools]: ../../../abra-experiments/task-13-omni/data/active.json
[pool-row]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/data/pools.py#L407
[batch-inputs]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/general-rollout/core/prepare.py#L91
[apex]: ../../../abra-experiments/task-13-omni/checks/round5/sample-index-aad2997921a0c656fccae0ba18654827d25b7d10e56594225154f32f8f19abfc.jsonl#L58
[browse]: ../../../abra-experiments/task-13-omni/checks/round5/sample-index-aad2997921a0c656fccae0ba18654827d25b7d10e56594225154f32f8f19abfc.jsonl#L468
[frozen-entry]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/live.py#L348
[runtime-export]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/finish.py#L7
[runtime-check]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/general-rollout/core/ledger.py#L132
[batch-runtime]: ../../../abra-experiments/task-13-omni/sources.json#L490
[judge-replay]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/rescore.py#L498
[verify-replay]: https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/rescore.py#L481
