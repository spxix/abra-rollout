# Task-39　Carbon V4 采集清单

**八个来源共 4,627 题，独立额度余 373 题。** 下表按实际建池代码、冻结索引与调度回执核对。抽样均用 Python 随机种子 39、不放回，保留已派发题及首份有效作答。多步检索、并行工具、长思考和自验均为采后分析目标。版本链接锁定发布方数据，判分与批次身份见[采集计划](plan.md)。

| 数据集 | 目标 | 完整库存与选题审计 | 有效判分 |
|---|---:|---|---|
| [DR Tulu 2 Web][drweb] | 513 | 1,021 减 Carbon 实采 508，剩余全收，恢复跨模型误占的 26 题 | 官方检索问答模板 |
| [DR Tulu 2 Finance][drfin] | 64 | 100 减 Carbon 实采 36，剩余全收，恢复 32 题。Web 先派只影响派发顺序 | 官方金融模板 |
| [Nemotron-SFT-Math-v4][math4] | 800 | 全部 545,431 条，通过检查 94,709 个独立候选，再扣同轮 PolyMath 重合 11。保留已派 323，随机补 477 | NVIDIA NeMo-Skills 数学裁判 |
| [PolyMath][poly] | 800 | normal 5,897 题，合格 5,812，官方指标优先层 3,233。保留已派 18，随机补 782 | Math-Verify 0.9.0 |
| [Cisco RL Reasoning][sci266] | 600 | 4,728 中合格 4,717。学科与题型分层，最大余数法 | HLE 206、官方量表 394 |
| [SPARK-234K][spark] | 600 | 234,377 中合格 233,614。按学科随机抽取 | 对照官方解答做语义等价验证 |
| [EnvFactory-RL][envfactory] | 250 | 全量 3,092 中合格 2,124，零派发时等额重抽。无工具次数、并行调用或状态变化要求 | 官方单决策轮，回放工具、终态和末答 |
| [OpenResearcher][researcher] | 1,000 | 3 片共 6,102 题，安全排除 1，从 6,101 题随机抽取。选题只读题号、题面、参考答案 | 全量隔离语料上的 Lucene BM25，官方问答判分器 |

确认无有效作答的基础设施故障仅在原题下补采。原预约、抽样分组和完整输入不变，补采不扩充题池。七个来源的 OCC 交付与 OpenResearcher 镜像拉取故障分列在[报告](report.md)。

## 数学题库存与抽样

[数学重抽](../../abra-experiments/task-39-general-data-v4-rollout/closed.py)按发布方分片与行序遍历，按实际输入保留首个合格记录。没有分片上限、来源比例、数学分支配额、长度或答案格式偏好。[持锁快照](../../abra-experiments/task-39-general-data-v4-rollout/math-hold.json)保留已完成、在途、排队和提交未确认项。先抽 PolyMath，再按实际输入消除跨源重复。旧池仅预约未采的题仍可入选。

- [Nemotron 库存与分布](../../abra-experiments/task-39-general-data-v4-rollout/mathv4.json)按行计，安全相关排除 86 + 8，纯证明 71，已锁定输入 1,052，重复输入或 Carbon 历史实采 449,026，评测题面 450、材料 29。新旧重合 324 题，其中未派发重合 1 题。最终 Math StackExchange 573、AoPS 227，CoT 775、TIR 25。题库没有可用于本轮统计的统一数学分支标签。
- [PolyMath 库存与分布](../../abra-experiments/task-39-general-data-v4-rollout/poly.json)扣除锁定 19、重复或实采 27、评测题面 35、材料 4。OSS 20B Medium 零通过率 4,359 题中有两条实际作答 4,332 题、一条 20 题、缺失 7 题。仅前两类参与零通过优先，原题原解完整且未转换 3,289，合格 3,233。补抽中 775 题有两条记录，7 题有一条。Gemini 3 Flash Low 全库为零，未用于区分。新旧重合 221，含未派发 203。最终组合 297、几何 212、数论 149、代数 71、逻辑与谜题 36、微积分 21、不等式 8、其他 6。
- [原池 1,600 题核查](../../abra-experiments/task-39-general-data-v4-rollout/math-scope.json)结合任务义务与答案类型，识别 Nemotron 纯证明 1 题，派发前已等额替换，PolyMath 0 题。证明关键词或解析失败均不能单独排除。保留需要推导才能得出独立答案的题。新池已按原始分片逐题核对原问与完整末答。

[NVIDIA 技术报告第 26 页](https://research.nvidia.com/labs/nemotron/files/NVIDIA-Nemotron-3-Ultra-Technical-Report.pdf#page=26)给出的 545,431 条是 DeepSeek-V4-Pro High 生成、GPT-OSS-120B 对照参考答案验证的轨迹。Task-39 用 [NeMo-Skills 数学模板](https://github.com/NVIDIA-NeMo/Skills/blob/b123c1ac994f105a0624c099725229bfd1fd19d8/nemo_skills/prompt/config/judge/math.yaml)和独立 deepseek-v4.1-flash-1214 对全部 Nemotron 有效回答核对末答。发布方未在该页指定模板提交。本轮固定版及与发布方的差异见[判分协议](plan.md#独立判分协议)。PolyMath 的符号验证不参与 Nemotron 判分、筛题或留存。

## 工具题库存

[EnvFactory 回放检查](../../abra-experiments/task-39-general-data-v4-rollout/envfactory.json)逐条用锁定工具与初态执行原始目标调用，98 条初态不能加载，7 条缺少目标工具，291 条目标调用失败，567 条所得状态与官方终态不符，另排安全 3 和评测材料 2。桥接器允许官方模块的离线操作，禁用外网。抽中 250 题均通过正例及缺失调用检查，189 题带历史上下文，685 次参考调用，68 题有状态变化。与上一次预约有 27 个题号重复，桥接文件更新后完整输入重合为零。[OpenResearcher 抽样摘要](../../abra-experiments/task-39-general-data-v4-rollout/researcher-draw.json)可独立重放，不读发布方检索轨迹、访问域名或调用计数。[官方语料核验](../../abra-experiments/task-39-general-data-v4-rollout/search-image.json)覆盖 98 个分片，14,878,084 页中剔除评测重叠 9,052 页，Lucene 回读 14,869,032 页。

## 科学题分层抽样

**Cisco 和 SPARK 各 600 题，合计 1,200 题。** 配额参考 [HLE-Diamond 的学科构成](../../abra-experiments/task-37-general-data-v3-review/strata_analysis.json#L154)、两库库存和另列的 1,600 道数学题。Cisco 主要提供物理、化学和数学，SPARK 补充生命科学、医学和工程。下表为实抽数，全部学科均按目标取满，补位数为零，Cisco 两个题型列已包含在该来源的配额内。

| 学科 | Cisco | 其中量表题 | 其中可验证题 | SPARK | 合计 |
|---|---:|---:|---:|---:|---:|
| 物理 | 180 | 125 | 55 | 20 | 200 |
| 化学 | 220 | 213 | 7 | 20 | 240 |
| 生命科学 | 1 | 1 | 0 | 150 | 151 |
| 医学与健康 | 0 | 0 | 0 | 170 | 170 |
| 数学与计算机 | 140 | 0 | 140 | 20 | 160 |
| 工程与制造 | 0 | 0 | 0 | 110 | 110 |
| 材料科学 | 16 | 16 | 0 | 20 | 36 |
| 地球与大气科学 | 0 | 0 | 0 | 35 | 35 |
| 天文与空间科学 | 0 | 0 | 0 | 35 | 35 |
| 跨学科 | 31 | 28 | 3 | 0 | 31 |
| 能源与动力 | 0 | 0 | 0 | 20 | 20 |
| 纳米科学 | 12 | 11 | 1 | 0 | 12 |
| **合计** | **600** | **394** | **206** | **600** | **1,200** |

- **抽样。** 先做安全检查、Carbon 实采去重、评测隔离和材料完整性检查。Cisco 在各学科内按原始 `rubric` 和 `verifiable` 占比分配，按最大余数法取整后分层随机抽取。SPARK 按官方学科直接随机抽取。两源均用种子 39，不放回。科学题不按关键词、题面或参考答案长度、推理连接词排序，不引入模型选题或其他难度筛选。
- **补位。** 某题型合格库存不足，先从同一来源、同一学科的其他题型补，再从另一来源的同一学科补。仍不足则缩量，记录缺口和原因。分学科、题型保留原始库存、合格库存、实抽数、种子、补位数和最终题集摘要。
- **采后分析。** [HLE-Diamond 的知识与推理分区](../../abra-experiments/task-37-general-data-v3-review/strata_analysis.json#L70)各 500 题，仅用于对照。评分形式不作为能力标签。采后按来源和学科分析知识与推理覆盖、Carbon 实际思考长度、正确率和最终训练留存率，单列思考在 30,000–80,000 tokens 的正确长解。

## 预约与去重

**[全局额度复核](../../abra-experiments/task-39-general-data-v4-rollout/balance/capacity-4627.json)通过。** [科学两批](../../abra-experiments/task-39-general-data-v4-rollout/science-release.json)、[EnvFactory](../../abra-experiments/task-39-general-data-v4-rollout/envfactory-release.json)和 [PolyMath](../../abra-experiments/task-39-general-data-v4-rollout/poly-release.json) 修正题池时均为零派发。后续数学重抽和 [EnvFactory 全库存重抽](../../abra-experiments/task-39-general-data-v4-rollout/uniform-release.json)均原额替换，索引、共享预约和调度登记同步。OpenResearcher 的 1,000 题已完成冻结和调度登记。全部 4,627 个输入互异，余量 373 题。服务故障补采按原样本回填，作答尝试数独立于题量统计。已有有效回答时只重放判分。

**[六个新增来源的题号核查](../../abra-experiments/task-39-general-data-v4-rollout/identifier-current.json)。** EnvFactory 和 PolyMath 分别采用 `envfactory_rl:<题号>` 和 `polymath:<题号>`。原先建池时裸数字误排 90 和 154 个候选，修正后六库按带来源标识检查均无题号交叉误命中。OpenResearcher 与 SPARK 已区分来源，Nemotron 和 Cisco 使用非纯数字标识。来源名只限定题号匹配范围，完整题面、原题、变体和材料继续跨来源检查。

**训练去重只看 Carbon 实采的完整题目和实际输入，评测隔离保持严格。** [Carbon 已采](../task-16-general-rollout/report.md#L108) Web 508/1,021 题、Finance 36/100 题。[本轮预约检查](../../abra-experiments/task-39-general-data-v4-rollout/isolate.py)按模型和实际输入核对，已放行此前只由其他模型作答的 58 题。

[drweb]: https://huggingface.co/datasets/allenai/dr-tulu2-web/tree/3107632776b7d985ca7c575223912aab5617a290
[drfin]: https://huggingface.co/datasets/allenai/dr-tulu2-finance/tree/42ea10d51164c24986ea0958342e4a5f6d5e31ac
[math4]: https://huggingface.co/datasets/nvidia/Nemotron-SFT-Math-v4/tree/6ff59db36a066c3382c1febb8d0b4a87d14320c6
[poly]: https://huggingface.co/datasets/AIMO-Corpus/PolyMath/tree/22e85180acdc366c18df90701fac7f70c1307dfb
[sci266]: https://huggingface.co/datasets/fdtn-ai/sci-synthetic-data/tree/b4539b997dcbeb49cfcbcbdbf5148bedc1a05b04
[spark]: https://huggingface.co/datasets/OpenDataArena/Spark-234K/blob/9cbf7513c53bdb8d0074906d7db92edeb97aa706/README.md
[envfactory]: https://huggingface.co/datasets/LARK-Lab/EnvFactory-RL/tree/963ec0607c016b7fafbd81570987daaf8d571153
[researcher]: https://huggingface.co/datasets/OpenResearcher/OpenResearcher-Dataset/tree/1edca18c5d7c9c105762da4f3c5c2b83855b3c6e
