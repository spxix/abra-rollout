# 下一版蒸馏的八类题源与首批组合

**八类共选 25 个题源，首批每类接入两项。** 按后五批用量，现版办公题池最先见底。财务检索十批只入选 34 条，优先补文件交付和财报取证。SWE 和终端已占近半监督量，主要替换缺少复测、纠错和提交的长轨。数学和科学优先采能定位换法与收束时机的题。推荐范围限正文指定版本和子集，发布量不能相加估算净增。

| 分类 | 首批组合（左侧优先） | 选择依据与首批核验 |
|---|---|---|
| SWE | SWE-Gym-Verified ＋ FeatureBench | [512 题匹配对照](https://arxiv.org/html/2611.30207v1#S5)中，审计组在两套留出评测分别高 2.4、2.7 个百分点。先取严格筛选且进入训练池的 419 道缺陷题，再接排除 DeepSWE 同仓后的 198 道功能题，检查失败后修改、独立复测与提交。 |
| 终端操作 | Endless Terminals ＋ TermiGen | [1,000 题移植验证](https://huggingface.co/datasets/laion/endless-terminals-rootless-apptainer/tree/7cb408d5c17c1424a5a0d5797b752e134cafdc8f)均能区分参考解和空操作。[每组 800 条轨迹的对照](https://arxiv.org/html/2602.07274v1#S4)中，加入纠错示范后通过率高 3.2 个百分点。分别查终态和报错恢复。 |
| 科学 | PhysReason ＋ ClassicalMechanicsV1 | [1,000 条人工标注的推理过程](https://arxiv.org/html/2502.12054v1#S4)中，首错定位准确率为 98.04%。先查图示条件到方程的转换，再用[可执行力学解](https://arxiv.org/html/2603.14486v1)复算数值。 |
| 检索 | FinQA ＋ ORBIT-20K | [两位金融专家复答 200 题](https://arxiv.org/pdf/2109.00122)，平均执行准确率 91.16%。财报有程序可重算，网页有[逐事实核查点](https://huggingface.co/datasets/orbit-ai/orbit-20k/blob/de2220c6f0210a03941fe9ac0f350833ba30e73f/README.md)，都能查从证据到结论的最后一步。 |
| 数学 | SAND-Math ＋ MathConstruct | [两组各增训 500 条的对照](https://arxiv.org/html/2507.20527v1#S3)中，LIMO 加合成题四项均分 73.32%，加 OpenR1 为 72.51%。再用[逐性质验证](https://arxiv.org/html/2502.10197v1#S3)检查构造、反例和换法。 |
| 指令与对话 | SEQUOR ＋ COLLIE | [逐约束裁判在单轮正反对照上判对 94.85%](https://arxiv.org/html/2605.06353v1)。将 50 轮增删约束和[单轮位置、计数检查](https://collie-benchmark.github.io/)搭配，区分跨轮遗忘与末次编辑破坏格式。 |
| 算法编程 | CodeContests⁺ HQ ＋ BigCodeBench | [10,166 题约 172 万次正误提交回放](https://arxiv.org/html/2506.05817v1#S4)支持边界测试。[独立重写 33 题有 32 题全过](https://arxiv.org/html/2406.15877v1)，适合补多库函数交付。 |
| 办公 | AppWorld train ＋ Spreadsheet-RL | [30 个场景各有 3 种初态](https://arxiv.org/html/2502.01600v1#S5)，适合检查跨应用误改。以 [5,925 个论坛训练任务](https://huggingface.co/datasets/Spreadsheet-RL/Spreadsheet-RL/blob/e6a1764ce3e0b34bbd5ddd08328d12ad3dc8c952/README.md)补容量，固定工具后，[Excel 环境 RL 将外测从 19.3% 提至 23.4%](https://arxiv.org/html/2605.22642v1#S5)。 |

## 现版缺口与补量依据

[Task-14](../task-14-general-rollout/datasets.md) 的 16 个分项合计 588,766 题。[Task-16 十批报告](../task-16-general-rollout/report.md)与[统计总览](../task-16-general-rollout/summary.html)对应 2026-12-16-v1，10,000 道不同题留下 7,146 条，交付 52,213,797 个 K3 监督 token。该口径只计参与训练损失的助手思考、工具调用、回答和结束标记。可计量监督量留存率为 53.41%，低于条数留存率 71.46%。

| 分项 | 初始题池 | 第 5 批后余量 | 后五批派发 | 第 10 批后推算余量 | 十批采集 → 入选 | 入选 K3 监督 token（占该项采集 token） |
|---|---:|---:|---:|---:|---:|---:|
| Workplace | 1,800 | 1,305 | 586 | **719** | 1,081 → 983 | 1,841,270（55.96%） |
| DR Web | 1,021 | 757 | 244 | **513** | 508 → 439 | 5,334,930（46.58%） |
| DR Finance | 100 | 81 | 17 | **64** | 36 → 34 | 592,356（95.26%） |

[Task-16 计划的可用余量](../task-16-general-rollout/plan.md#L36-L62)是第 6 批前的历史快照。按实际派发扣减，与初始池减十批采集数一致，不回填落选题。若沿用后五批每批平均派发量，办公、网页、财务余量约够 6.1、10.5、18.8 批。财务留存条数最少，办公最先见底。DR Web 后五批从 224 条基础候选中仅删 14 条，却损失 30.38% 监督量，扩池还要查长链是否有效。

按 [Task-26 第一至四节](../task-26-genv1-synthesis/feishu.md)确定优先级。以下专项现象用于选题，公开训练增益不能直接换算成 GenV1 的恢复幅度。

- **修复和交付。** DeepSWE 净少 41 题，其中独立测试失败 21、空补丁 10。344 条教师 SWE 轨迹没有一次提交，失败后改实现再独立复测占思考量仅 0.63%。SWE 与 TMax 共 1,264 条却占 K3 监督 47.60%，应把监督从首写前转到失败后的修改、压缩后恢复和交付。
- **长推理和图形绑定。** 数学净少 110 题，104 道截断失分里至少 75 道从未出现正确候选。DeepMath 入选 944 条，全库末轮思考超 65K 仅 5 条。HLE 净少 250 题，双方正常交卷仍差 94 题。科学两池共入选 1,890 条，均源于 [Stack Exchange 改写题](https://huggingface.co/datasets/nvidia/Nemotron-RL-Science-v1/blob/main/README.md)。MMMU-Pro 有 23/28 道可追踪独输题首次表态就错。DocVQA、InfographicVQA、ChartQA、TextVQA 入选 361 条，监督约占 0.43%，末答合计仅 1,112 tokens。只在图中关系决定求解且可核验时引入视觉输入。
- **结论和约束。** OfficeQA 24 道独输中 20 道格式对而数字错。BrowseComp-Plus 净少 5 题，存在找到线索后未收束或摘要丢失。IFBench 43 道独输中 35 道仅违一条规则。AutomationBench 严格通过多 3 题，但禁止性断言失败从 13 增至 16。终端和算法没有专项退化证据，分别按工作流与验证强度补题。

## 十一项评测的来源隔离

**已核公开来源、派生关系、划分和部分元数据，未做题文、答案或图像级去重。** 以 [Task-13 正式范围](../task-13-omni/datasets.md#公开评测速查)及[冻结程序](../../abra-experiments/task-13-omni/data/blacklist.py)为准。每项先核对全部候选是否使用其母集、改写或答案，再查容易交叉的材料。下表最后一列说明具体比对结果，候选表末列用代号标出需展开的交叉。未点名的组合在所选版本公开构成中未见共同上游。

| 代号与一手依据 | 项目冻结范围 | 原题与派生排除边界 | 候选对照依据 |
|---|---|---|---|
| S [DeepSWE v1.1](https://github.com/datacurve-ai/deep-swe) | [0b9fabbb](https://github.com/datacurve-ai/deep-swe/tree/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea)，113 题，91 仓 | 活跃仓库上的原创工程任务。沿用项目整仓排除，回溯仓库别名、派生仓、基线与任务补丁，换 issue 文案不解除隔离。 | 三套 SWE 和两个算法种子仓的实查结果见下文。终端仅取无需外部仓的任务，算法赛题和 API 片段无工程初态。 |
| O [OfficeQA Pro v1](https://github.com/databricks/officeqa) | 133 题，697 份公报 | 美国财政部 Treasury Bulletin。整套公报、OCR、表格抽取、OfficeQA 系列问题和计算链一并隔离。公司年报按 L 另查。 | FinQA、TAT-QA 取企业披露，与财政公报分属不同档案。ORBIT 的证据页和 Excel 附件也须排公报摘录。 |
| B [BrowseComp-Plus](https://github.com/texttron/BrowseComp-Plus) | 测 150/830 | 来自 OpenAI BrowseComp，Plus 增配证据与干扰网页。从题库和检索库同时排除原问题族、Plus 索引、证据包及由答案反推的检索链。 | ORBIT 沿用主题分类，由独立维基页名生成。HotpotQA 用 2018 年众包页对。COLLIE 仅取语料衍生规则。三者均不取 BrowseComp 问答或 Plus 检索库。 |
| Z [AutomationBench v1.0.6](https://github.com/zapier/AutomationBench/blob/main/CHANGELOG.md) | 六域各 20，共 120/600 | Zapier 模拟业务世界与隐藏断言。按原场景、初态、预期状态变化及工具调用排除整个冻结版本，不能用[新版公开规模](https://github.com/zapier/AutomationBench)缩减。 | AppWorld 有自建应用及初态。两组文件任务改原生文件，SEQUOR 是日程对话，均不取 Zapier 的世界、轨迹或断言。 |
| A [Apex 2025](https://matharena.ai/apex/) | train 12 题全用 | 从 2025 赛事选题，包括证明改末答。对比原赛题、选拔赛、论坛转载及构造变种，时间以母题为准。 | MathConstruct 限 2024 年及以前的原赛题。SAND-Math 按分支出题。其他相关来源为旧编程赛、物理卷或教材。ORBIT 另排赛事解答网页。 |
| R [ArXivMath](https://matharena.ai/arxivmath/) | [两个冻结版本](../../general-rollout/benchmarks/arxivmath/arxivmath-f0a9cf83-dca0d771.json)，103+48 | 近期 arXiv 研究论文改题，按论文标识、定理、目标和符号归并版本、讲解与解答蒸馏。 | 数学、科学题分别取从零合成、历史赛事、教材或模拟器。终端和网页中剔除以论文定理改题或引用其解答的任务。 |
| H [HLE-Diamond](https://www.lastexam.ai/blog/hle-diamond) | 1,000 题，含 272 图文题 | 从专家撰写的 HLE 中选取并修订。排整个 HLE 家族、修订前后题解、选项化及转录图。 | 理科与数学均限定明确的试卷、教材、构造程序或生成流程。网页和混合工作区排 HLE 转录、题解和答案回推链。 |
| K [AA-Omniscience Public v1.1](https://huggingface.co/datasets/ArtificialAnalysis/AA-Omniscience-Public-v1.1/blob/main/README.md) | 六域公开 300 题 | [学术与行业资料生成](https://artificialanalysis.ai/evaluations/omniscience)的事实问答。排前版及派生题，按来源段落、询问关系和答案实体联合判断，不能只按短答案碰撞。 | 财报按报表和计算目标制题，维基按页对或种子制题。与科学题一样须查同材料同事实关系，不引入未知来源的知识问答包。 |
| M [MMMU-Pro](https://huggingface.co/datasets/MMMU/MMMU_Pro) | Vision-only 300/1,730 | 由 MMMU 大学多学科题筛改、扩选项与截图。排母集、标准版、截图和 OCR 变体，比较图形局部、关系和题文。 | PhysReason 来自中学物理卷，Geometry3K 来自 6–12 年级教材。仅收可追溯原图，排截图和重绘等价图。办公自渲染图不作试题输入。 |
| I [IFBench](https://arxiv.org/html/2507.02833v1) | IFBench_test 的 train 分片 300 题 | 留出的 WildChat 提示与 58 项测试约束。排同底问、约束复写、借用测试约束生成的多轮题和对应回答。训练侧 29 项另有来源，不能按分片名称判断。 | COLLIE 来自语料，SEQUOR 来自 LMSYS 规则与新编日程，Multi-IF 从 IFEval 扩写。三者均不取留出的 WildChat 底问或测试模板。 |
| L [AA-LCR v1.1](https://huggingface.co/datasets/ArtificialAnalysis/AA-LCR/blob/9a77ef56b717057ade24ceab4d273712a0b4f19e/README.md) | [9a77ef56](https://huggingface.co/datasets/ArtificialAnalysis/AA-LCR/tree/9a77ef56b717057ade24ceab4d273712a0b4f19e/extracted_text)，30 组材料 100 题 | 公司与行业报告、咨询、学术、法律、营销和调查材料。按文档集合、单文档、版本及摘录比对，排旧版问题、改答和相同材料重问。 | 企业财报、网页附件、工作簿按材料排除。OfficeRL 只选合成训练稿，不收真实文档分支。其余候选不使用该长文档包。 |

**已执行的来源排除（2026-12-21）。** 从 S 的 113 份公开 `task.toml` 仅取仓库 URL，统一所有者和仓名的大小写、尾斜杠与 `.git` 后得到 91 仓。与 [SWE-Gym-Verified 的 10 仓](https://datasets-server.huggingface.co/statistics?dataset=Arist12%2FSWE-Gym-Verified&config=tasks&split=train)、[FeatureBench full 的 24 仓](https://datasets-server.huggingface.co/statistics?dataset=LiberCoders%2FFeatureBench&config=default&split=full)、[SWE-smith 论文表 10 的 128 仓](https://arxiv.org/html/2504.21798v1)及 KodCode 两个种子仓比对，同名仓数依次为 0、1、0、0。FeatureBench 已扣除 `fastapi/fastapi` 两题。改名仓、派生仓和移植补丁仍需另查。

**文档边界。** L 的[数据卡](https://huggingface.co/datasets/ArtificialAnalysis/AA-LCR/blob/9a77ef56b717057ade24ceab4d273712a0b4f19e/README.md)列 234 份材料，冻结压缩包目录有 30 组、230 个文本文件，公司类均为 16 组 92 份。隔离覆盖全部组及旧版，不能只排卡片举例的两个年份。财务检索、网页附件和工作簿只取能分离来源的材料，原件、摘录、OCR、改版与镜像按同一文档处理。

**入池边界。** 只取问题、初态和必要的公开工作材料。与 11 项原题或母源相撞的翻译、换数、重绘、改写、题解页、答案生成题、模型回答及其蒸馏轨迹均排除。训练混合包与网页检索库同样适用。原解、隐藏测试、证据标签只供判分。入池前沿用[项目复扫](../task-13-omni/datasets.md#filters)的连续 13 词或中日韩 13 字匹配，另按上表比对跨语言改写、公式、图表、代码及文档指纹。来源无法分离的整组舍弃。再与 [16 个现有分项](../task-14-general-rollout/datasets.md)及候选彼此按母题合并，分别计独立题、合格任务和有效轨迹。下表所有数量均未扣完这些交叉。

**表格读法。** 英指英文指令，未标图像均无需原图。SFT 为监督微调，RL 为强化学习，PPO、GRPO 和 DAPO 为不同的 RL 方法。训练列区分原团队、独立复用和母集训练，未见采用指未找到该版本的实际训练记录。质量列说明实证对象，裁判准确率、程序可执行率和训练收益各有分母。示范列写新采要查的行为，只有明确报告的动作才算已观察到。低成本以转换和轻规则为主，中等需新验证器或索引，高成本需新运行环境或长状态会话。条件计数链接仅请求行数，统计接口随上游更新。

## SWE

| 优先级 · 题源与版本 | 发布量 → 取用范围 · 输入 | 训练采用与范围 | 题源与质量实证 | 内部多样性 | 相对现版的示范增量与核验 | 自动评分 · 接入成本 | 11 项隔离中的重点交叉 |
|---|---|---|---|---|---|---|---|
| 1 [SWE-Gym-Verified](https://huggingface.co/datasets/Arist12/SWE-Gym-Verified/tree/faf31c3d3b9147909304983cee0392645ff90518) 2026 | [2024 原集](https://arxiv.org/html/2412.21139v1) 2,438 → 发布 1,087。基模每题尝试 8 次，有成有败的共 570 题 → [严格子集 550](https://datasets-server.huggingface.co/filter?dataset=Arist12%2FSWE-Gym-Verified&config=tasks&split=train&where=%22base_resolved_of_8%22%3E0%20AND%20%22base_resolved_of_8%22%3C8%20AND%20%22in_strict_subset%22%3Dtrue&length=0) → [同时属 Clean 的 419 题](https://datasets-server.huggingface.co/filter?dataset=Arist12%2FSWE-Gym-Verified&config=tasks&split=train&where=%22base_resolved_of_8%22%3E0%20AND%20%22base_resolved_of_8%22%3C8%20AND%20%22in_clean%22%3Dtrue%20AND%20%22in_strict_subset%22%3Dtrue&length=0)。英，Python 仓 | Zhang 等在审计池用 Qwen3.5-9B 做 GRPO。Clean 与 Orig 各 512 题、重叠 314 题，匹配难度，三个随机种子下，Clean 在 SWE-bench Verified、Pro 上的均分分别高 2.4、2.7 个百分点。[§5](https://arxiv.org/html/2611.30207v1#S5)未单测 419 题 | 真实 issue 与 PR。按[发布卡](https://huggingface.co/datasets/Arist12/SWE-Gym-Verified/blob/faf31c3d3b9147909304983cee0392645ff90518/README.md)从 1,087 题中排除 48 道题面含完整解、5 道测试无关题。Clean 的 1,854 份基模过测补丁中 484 份被反例证伪。采用 Clean+FP，对有映射的任务加回归测试，Clean 全组共 143 题、493 条新测试，[对照未见稳定额外增益](https://arxiv.org/html/2611.30207v1#S5) | 按上述交集分仓计数，10 仓中 pandas 167、moto 63、mypy 58，三仓占 68.7%。难度只针对该基模 | 核对失败断言、实现差异、复测和提交，排只改测试的假修复。论文附录 F 抽查 300 份训练中过测的补丁，87 份确认错误，新增测试只拦下其中 25.3% | 中，按[重建说明](https://github.com/Arist12/SWE-Gym-Verified)拼接原任务和修订，干净容器验目标与回归 | S，10 仓无同名命中，按原 PR 和基线与 SWE-rebench 合并。仅 tasks 作题源，反例和新增测试留判分侧 |
| 2 [FeatureBench](https://github.com/LiberCoders/FeatureBench) v1.1，2026 | 2022 年 5 月至 2025 年 9 月仓库快照。3,825 为生成环境数。[full 200 题](https://huggingface.co/datasets/LiberCoders/FeatureBench/blob/76b4a4566e04f4bcc13c35125d4f301791efa736/README.md) → 排同仓后 198。英，Python 仓 | 未见 v1.1 训练采用。作者混合 RL 用同一生成工具，v1.1 是评测项 | 从 24 仓测试依赖图移除功能。[原版 §3.2–3.3](https://arxiv.org/html/2602.10975v1#S3)对成题做移除和回填对照，要求原回归仍过、目标测试失败、回填后全过。v1.1 主要改题面，未另报重测率 | 多函数、类和跨模块功能。[MLflow 49、Transformers 34](https://datasets-server.huggingface.co/statistics?dataset=LiberCoders%2FFeatureBench&config=default&split=full)合占剩余 198 题的 41.9%。lite 与 fast 不累加 | 补接口联调、阶段性回归。跨压缩点比对摘要未过项、后续命令和最终提交 | 高，逐仓镜像、长测试预算。隐藏目标与保留功能两组都过 | S，剔除 fastapi 全仓，剩 23 仓。跨 PR 归并同一被移除功能，不取数据生成工具产出的混合包 |
| 3 [SWE-smith](https://huggingface.co/datasets/SWE-bench/SWE-smith/tree/699b53400d3855206a0fbf3ff4beaf1a52f4f232) 2025 论文版 | 128 个 Python 仓 50,137 个注错实例。取 Procedural 15,641 和 LM Rewrite 4,173，共 19,814 个实例。英，代码 | Yang 等每种策略各抽千题，以 Claude 3.7 Sonnet 各 507 条成功轨迹微调 Qwen2.5-Coder-7B-Instruct。SWE-bench Verified 上两组分别 8.6%、8.8%，LM Modify 5.7%。[§4.1 表 4](https://arxiv.org/html/2504.21798v1#S4)。另用 5,016 条混合轨迹微调 Qwen2.5-Coder-32B-Instruct | 对真实仓做语法树变异或据签名和文档重写函数，执行后至少一个原本通过的测试失败才保留。[§2 表 1](https://arxiv.org/html/2504.21798v1#S2)两组产出率 40.2%、35.0%，衡量注错是否生效 | 两组分别以控制流、运算符变化和函数语义偏差为主。按仓、函数和故障家族并题，不叠加组合变异 | 补短诊断对照。查定位破坏点、修实现、原测试恢复和提交 | 中，复用旧适配器，固定注错后基线、恢复原测试、重放提交 | S，按表 10 原仓比对无同名命中，禁混 [59,136 行扩版](https://huggingface.co/datasets/SWE-bench/SWE-smith/blob/ea6d7173829c7ec8fa16c22055699ff2e9188091/README.md)。同函数等价变异合一 |

**组合。** 先混真实缺陷和跨模块开发，再用注错补可复现的短反馈。前两者都有仓库探索，后者能把定位、修复和回归拆开观察。现版 [SWE-rebench](../task-13-omni/datasets.md#rebench) 已有 18,187 个五语言真实 PR 任务，增量主要来自审过歧义的测试、功能级需求与独立交付。三源都要单独要求提交，公开测试通过不等于教师做过 `git commit`。

## 终端操作

| 优先级 · 题源与版本 | 发布量 → 取用范围 · 输入 | 训练采用与范围 | 题源与质量实证 | 内部多样性 | 相对现版的示范增量与核验 | 自动评分 · 接入成本 | 11 项隔离中的重点交叉 |
|---|---|---|---|---|---|---|---|
| 1 [Endless Terminals](https://github.com/kanishkg/endless-terminals) 2026，[LAION 固定转换版](https://huggingface.co/datasets/laion/endless-terminals-rootless-apptainer/tree/7cb408d5c17c1424a5a0d5797b752e134cafdc8f) | 原生 3,255 个任务 → 1,000 个移植任务 → 仅 975 个隔离网络任务。英，文件与命令 | Gandhi 等在 Apptainer 原池用 PPO 训练 Llama-3.2-3B-Instruct、Qwen2.5-7B-Instruct 和 Qwen3-8B-OpenThinker-SFT。[实验设置](https://arxiv.org/html/2601.16443v1)未单列移植子集 | 类别、难度和场景交叉合成，要求初态不通过，且 o3 在 16 次尝试中至少成功一次。[移植方](https://huggingface.co/datasets/laion/endless-terminals-rootless-apptainer/blob/7cb408d5c17c1424a5a0d5797b752e134cafdc8f/README.md)在 aarch64 对千题按指定环境做三次对照，参考解全过，空操作全败。排另 25 个联网任务 | 原池以文件操作为主，另有日志、数据、归档、脚本和数据库。移植版[全部标 easy](https://datasets-server.huggingface.co/statistics?dataset=laion%2Fendless-terminals-rootless-apptainer&config=default&split=train)，适合校准动作 | 在 TMax 已有的终态验证上补初态反例对照。查执行前后状态、受影响文件、最终读回，辨别空跑 | 高，移植 Apptainer 或重建等价镜像后重做正反对照，现场执行终态测试 | S、Z，自生成文件世界，限定隔离通道，剔除附带外部仓与平台任务的实例。不同打包按上游 ID 合一 |
| 2 [TermiGen](https://github.com/ucsb-mlsec/terminal-bench-env) 2026 Harbor | [3,566 个 Harbor 任务目录](https://github.com/ucsb-mlsec/terminal-bench-env/tree/03bddac74ada2fa344df0e93b4a3ace2034294d1/environments_harbor)，按 task.toml 计。论文 3,291 条轨迹含未解。只取可在隔离环境重建的构建、数据处理、科学计算任务，分项数未报。英，终端 | UCSB 团队用 3,291 条合成轨迹 SFT Qwen2.5-Coder-32B-Instruct，其中 2,040 条单测全过。[§3–4 表 2–4](https://arxiv.org/html/2602.07274v1#S4)未拆三个子类 | 按层级合成种子，Docker 构建并审查单测。等量 800 条下，真实反馈组与模拟反馈组得分为 25.0% 和 22.5%，纠错轨迹组与常规组为 25.0% 和 21.8%（TerminalBench 1.0）。支持采集方法，未验证全部移植测试 | 全集 11 类，记录过 420 种工具。选取编译依赖、文件变换和数值程序，按实际命令族分组 | 已有刻意注错记录。新采只数报错后诊断、换命令或改配置且复测过的自然纠错 | 中，Harbor 现场测试，逐环境补依赖和空操作对照 | S、R、H，按任务分类合成，排带真实 Git 仓、论文题和考试附件的工作区。Harbor、旧格式和第三方转换按同题合并 |
| 3 [OpenThoughts-Agent-v1-RL](https://huggingface.co/datasets/open-thoughts/OpenThoughts-Agent-v1-RL/tree/39ab71434e90d8f87d2cd69c13b6d8a0cb2c238f) 2025 | [2018 NL2Bash](https://github.com/TellinaTool/nl2bash) 母题 → 约 10,000 个合成任务 → [发布 train 728 行](https://datasets-server.huggingface.co/size?dataset=open-thoughts%2FOpenThoughts-Agent-v1-RL)，只取此版环境、指令和测试。英，Ubuntu | OpenThoughts [模型卡](https://huggingface.co/open-thoughts/OpenThinker-Agent-v1/blob/main/README.md)明确 Qwen3-8B 先用 15K 混合轨迹 SFT，再用此 RL 集训练 OpenThinker-Agent-v1 | [RL Data](https://www.open-thoughts.ai/blog/agent)中 GPT-5 Mini 改写后在沙盒执行自配测试，另用 GPT-5-Codex 筛掉零奖励，约 1 万题剩约 700。发布卡列强模型筛选为可选，不能推断 728 行均独立通过。同一 SFT 起点加入这套 RL 后，团队报告开发集约提升 2%，未隔离数据与算法贡献 | 查找、过滤和管道组合，指令短且同一原命令可多变，按命令结构归并 | 补快速选择参数、检查输出边界和及时结束。查实际命令、返回和目标文件 | 中，解包环境，Ubuntu 工作区运行随题 pytest，复核标准命令和空操作奖励 | S、B，种子为旧命令对，非 GitHub 问题或检索问答。只用 RL 三元组，不并 SFT |

**组合。** [TMax](../task-13-omni/datasets.md#tmax) 已有 6,851 个现场验证任务。第一组补初态与终态对照，第二组补报错后的动作，第三组补单条命令即可交付的短示范。三者都覆盖文件处理，与 TMax 目标状态和操作相同的简单转换只留一种，优先替换缺少反馈的长轨。

## 科学

| 优先级 · 题源与版本 | 发布量 → 取用范围 · 输入 | 训练采用与范围 | 题源与质量实证 | 内部多样性 | 相对现版的示范增量与核验 | 自动评分 · 接入成本 | 11 项隔离中的重点交叉 |
|---|---|---|---|---|---|---|---|
| 1 [PhysReason](https://huggingface.co/datasets/zhibei1204/PhysReason/tree/b63b7fa6e6bc99563038cafb1e136b060da2f91d) 2025 | full 1,200 道开放题。只取中等、困难两档中条件完整的推理题，两档各 300 题。英，文本或必要示意图。mini 不重复计 | 未见该切片训练记录。[原论文 §5](https://arxiv.org/html/2502.12054v1#S5)评测提示和错误反馈，未更新模型权重 | 2008–24 年物理竞赛、升学与模拟题。作者从 8,400 条模型推理抽 1,000 条人工标末答与首错。[表 2](https://arxiv.org/html/2502.12054v1#S4)中物理解答自动评分器（PSAS）配 DeepSeek-V3 分别判对 99.35%、98.04%，直接裁判为 89.78%、34.45%。此处衡量裁判准确率，未单测所选 600 题 | 据[表 1、§3](https://arxiv.org/html/2502.12054v1#S3)，中等、困难题平均 8.4、15.6 步。全库 147 条定理，含力学、电磁、光学等，按原大题合并子问 | 图题只取位置、方向或连接关系必须从图中确定者。查几何关系、定律、联立方程和各问结果，定位首个错式及改法 | 中高，原图或文本输入。接[分问和分步评分](https://github.com/dxzxy12138/PhysReason/tree/main/evaluation_src)，要求可见推导，等价解另核，隐藏定理与步骤标签 | M、H、K、A、R，来源限 2008–21 年国际物理奥赛、2010–24 年高考和印度 JEE Advanced、2015–24 年中国模拟题，排大学题库、截图重排、译题重复和研究论文改题 |
| 2 [ClassicalMechanicsV1](https://huggingface.co/datasets/erads/ClassicalMechanicsV1/tree/0de881709318578d924a7142f7507fdeb00b1657) [2025 数据](https://huggingface.co/datasets/erads/ClassicalMechanicsV1/commits/main)，2026 论文 | 165 个教材种子 → 1,415 个候选 → 发布 1,335 题。按表 3 取 2–3 公式层 1,075 条（261+814）中可稳定复算者。英，文本 | [IPG §4–5](https://arxiv.org/html/2603.14486v1)只报告 Qwen3-14B 零样本评估，未计采用 | 从 Verma 力学教材（论文引 2010 版）合成可执行解。[全库执行](https://arxiv.org/html/2603.14486v1#S5)有 2 道结果为非有限值，仅说明计算稳定性。Gemini 3 分层检查报告 2–3 公式层有效率超过 99%，未给该层复核分母。表 3 百分比仍按筛前算，取行数 | 7 章、102 种公式。全库刚体 355、功与能 200、运动学 185。用发布的公式标识、目标量和关系合并换数题 | 补依据条件选择模型、按数量级反查和修改假设。比对首次列式、Python 计算和最终量纲，要求换法有新证据 | 中，沿用有状态 Python，隔离执行参考程序，补有限值、单位与数值容差检查 | H、K、M、R，固定力学教材派生，不取开放混合科学题。排图缺失、与原科学池共享种子或同公式实例 |
| 3 [ScienceWorld](https://github.com/allenai/ScienceWorld) 2022 任务系 | 约 7,200 个变体、30 个子任务。取 [1.2.3 版](https://pypi.org/project/scienceworld/1.2.3/) train 的物态、测温、电路 11 类及同版标准路径。英，文字交互 | ScienceWorld 团队用训练示范微调 GPT-2。独立团队 [SwiftSage 表 2、附录 B](https://arxiv.org/pdf/2305.17390) 用 62,083 个动作样本做 Flan-T5-large 行为克隆。按表加总，所选 11 类含 1,062 个训练变体、31,069 步，属其下采样口径 | [原论文 Oracle Agents](https://arxiv.org/pdf/2203.07540)为 30 类任务写求解器。[SwiftSage 表 2、图 3 和图 5](https://arxiv.org/pdf/2305.17390)覆盖 30 类、270 个测试变体，报告标准轨迹稳定达 100 分。此为其环境结果，1.2.3 另做同版复验 | 三组分别 4、3、4 类，含未知物质判别、仪表读数、导通与供电。换地点或物体不新增题型 | 补主动获取缺失观测。按时序查假设、动作、读数、修正及目标，不能只凭最终判断正确留轨 | 高，JVM 模拟器、动作接口和状态评分，要求满分且终态达标。开发版 1.3.0 更改对象枚举，不能套旧路径 | H、M、Z，自有文字世界与课程任务，不用试卷截图或业务世界。按任务族与初态去重 |

**组合。** 现版两池来自同一科学问答源。PhysReason 用多问推导找首错，优先取电磁、光学及依图建模，力学重叠时保留有独立步骤的原卷。ClassicalMechanicsV1 用程序查数值，ScienceWorld 要求先测量再判断。三源重点补物理建模与实验，不能据此估算其他高难学科的补量。

## 检索

| 优先级 · 题源与版本 | 发布量 → 取用范围 · 输入 | 训练采用与范围 | 题源与质量实证 | 内部多样性 | 相对现版的示范增量与核验 | 自动评分 · 接入成本 | 11 项隔离中的重点交叉 |
|---|---|---|---|---|---|---|---|
| 1 [FinQA](https://github.com/czyssrs/FinQA) 2021 | 8,281 题、2,789 页 → train 6,251 题，按报告划分。英，财报表格和段落 | Liu 等独立复用，[Fin-R1 §2.3.2](https://arxiv.org/html/2503.16252v1#S2) 用 FinQA 和 ConvFinQA 对 Qwen2.5-7B-Instruct 做 SFT。未报本版覆盖量，对话改写不另计 | FinTabNet 的 1999–2019 年标普 500 公司财报，专业人员标证据和运算程序。另两名金融专业人员随机复答 200 题，平均执行准确率 91.16%，平均程序准确率 87.49%。[§4.3–4.4](https://arxiv.org/pdf/2109.00122) | 全集表格独用 62.43%、文本独用 23.42%、混用 14.15%。按报告分组，优先混用和多步 | 补查到表之后的行列、基数、符号与单位。查返回的原文是否包含所用操作数，检查程序重放值与末答 | 中，建财报页索引，接 FinQA 程序执行与数值比较。隐藏程序和证据标签 | O、L、K，企业年报独立制题，限定可定位报告及页码者，排相同披露文件、摘录和同事实重问，禁混对话版 |
| 2 [ORBIT-20K](https://huggingface.co/datasets/orbit-ai/orbit-20k/blob/de2220c6f0210a03941fe9ac0f350833ba30e73f/README.md) 2026 | 发布 train 20,147 对 → [外部模型核验通过 19,916 对](https://datasets-server.huggingface.co/statistics?dataset=orbit-ai%2Forbit-20k&config=default&split=train)，其中金融 1,464 对。只用附页能覆盖核查点者。英，网页文本 | Thakur 等以 Qwen3-4B 做 GRPO，等量混合 ORBIT、NQ、HotpotQA 得 ORBIT-4B，原配方在线搜索。[§3–4](https://arxiv.org/html/2604.01195v1#S3)未单测该切片 | 2025–26 年用 DeepSeek-V3.1 按维基页名反向出题。Qwen3-4B 据抓取页核验，未匹配的交 gpt-oss-120b 复核，判定涉及标答。论文模型 19,790、人工 210，发布标签分别为两模型 14,623、5,293 和人工 231。只计模型标签，每题由其中一个模型判过 | 15 域，科技 2,020、谜题 504。金融 1,484 中[人工 20](https://datasets-server.huggingface.co/filter?dataset=orbit-ai%2Forbit-20k&config=default&split=train&where=%22external_judge%22%3D%27Human%27%20AND%20%22topic%22%3D%27finance%27&length=0)。平均每对 4.36 个核查网址，同一目标实体和路径只算一次 | 补多源交叉定位和停止。把返回页映射到隐藏分解事实，查最后一跳是否出现在结论中，压缩后是否仍可追溯 | 中高，冻结清洗后网页、统一索引、短答匹配及引用核对。离线改变检索难度 | B、K、L、O、A、R、H，借用 BrowseComp 的 12 个主题类别，种子来自维基。排基准题链、题解页、同文档与公报。附页仅建清洗索引，不取裁判推理或混合包 |
| 3 [HotpotQA](https://hotpotqa.github.io/) 2018 v1 | [distractor train 90,447 题](https://huggingface.co/datasets/hotpotqa/hotpot_qa/blob/main/README.md)，不加 fullwiki 镜像。英，维基段落 | Jin 等独立复用，[Search-R1 §4](https://arxiv.org/html/2503.09516v1#S4) 合并该训练集与 NQ，在 Qwen2.5-3B/7B 上做检索 RL。[ORBIT §4](https://arxiv.org/html/2604.01195v1#S4) 也混用，二者都改变了检索库 | 众包按页面对写题并标支持句。开发和测试随机 1,000 题，每题另找至少 3 人。以初标为预测，复答为参照，答案、支持句和联合 F1 分别为 91.40、90.04、82.55。[§5.3 表 8](https://arxiv.org/pdf/1809.09600)是同协议复答 | 桥接实体与并列比较，关键段落混入干扰段。两跳为主，深度不及 ORBIT | 在短链定位遗漏证据的步骤。查两端实体和支持句是否齐全，比较题是否选对方向 | 中，索引题内段落含干扰项，官方答案、证据句和联合分分别记。此处改成工具检索 | B、K、I，2018 维基众包页对独立制题，无 WildChat 提示。排复用的基准题链，再与 ORBIT 按实体关系去重 |
| 4 [TAT-QA](https://github.com/NExTplusplus/TAT-QA) 2021 | 182 份财报、16,552 题 → 原始 train 2,201 组上下文、13,215 题。英，表格与文字 | Zhu 等用 train 监督训练 TAGOP 抽取和运算分类器，属专项模型。[§3–4](https://arxiv.org/pdf/2105.07624) | 来自发布前两年的 AnnualReports 财报。全库经检查、返修和交叉批准。测试集随机 50 组、301 题由标注员复答，精确匹配 84.1%、F1 90.8%。[§2、表 3、脚注 6](https://arxiv.org/pdf/2105.07624)为同协议外推 | 全集混合证据 5,219 题、算术 6,964 题，两维交叉。另含抽取、多片段和计数，同表多问高度相关 | 补跨表文尺度转换和多值交付。核验选中行、证据段、数量级。[TAGOP 映射](https://github.com/NExTplusplus/TAT-QA)由启发式生成，不充当人工证据标签 | 中，保留表头和段序，接官方数值、尺度及多片段 EM/F1。抽取与计算分开看 | O、L、K，限可定位公司、期间及表文出处的组，排公报、同报告摘录和事实重问，再与 FinQA 归并。只取 dataset_raw |

**组合。** [DR Web](https://huggingface.co/datasets/allenai/dr-tulu2-web) 已用维基种子，[DR Finance](https://huggingface.co/datasets/allenai/dr-tulu2-finance) 已用 SEC 披露材料。新来源仍可能共享页面，增量在财务程序和多源核查点。再用 HotpotQA 支持句区分“没找到”和“找到后没用”，用 TAT-QA 扩充跨材料量纲与多值题。与旧池按报告、页面和事实链合并，搜索库只放材料。ORBIT 金融题包含一般事实查询，不能折算成等量财报计算题。

## 数学

| 优先级 · 题源与版本 | 发布量 → 取用范围 · 输入 | 训练采用与范围 | 题源与质量实证 | 内部多样性 | 相对现版的示范增量与核验 | 自动评分 · 接入成本 | 11 项隔离中的重点交叉 |
|---|---|---|---|---|---|---|---|
| 1 [SAND-Math](https://huggingface.co/datasets/amd/SAND-MATH/blob/deb9b3de36297b3fcc7ee64a8ca7d0020854165c/README.md) 2025 | 论文筛后 8,842 题。只取公开 train_500 的 500 条合成题中有唯一可解析末答者。英，数学文本 | AMD 用 Qwen2.5-32B-Instruct 做 SFT。卡片明确 train_500 用于单独训练，四项均分 69.10%，等量 OpenR1 为 70.27%。[表 1](https://arxiv.org/html/2507.20527v1#S3)另报 LIMO 817 条加 500 条从 71.50% 到 73.32%，未明示两组 500 条逐题相同 | [§2](https://arxiv.org/html/2507.20527v1#S2)中 DeepSeek-R1 按分支从零出题并双解，23,437 中 17,578 末答一致，去 1,293 近重复和 4 个评测近邻，再做难度与网页筛选。双解一致只作初筛，训练对照支持混用 | [500 题全量统计](https://datasets-server.huggingface.co/statistics?dataset=amd%2FSAND-MATH&config=train_500&split=train)中数论 152、组合 140、几何 138、概率 36、三角 21、代数 13。前三项占 86% | 给 DeepMath 增加不靠论坛母题的难题。查错误路径能否由反例终止、改解后是否独立复算一次并交卷 | 低，隐藏原解，离线抽取可判的参考值，沿用单轮数学判等，无法判等者不混入 | A、R、H，生成无赛事或论文母题，AoPS 示例用于难度评分。原去污针对 AIME、AMC、MATH500 等。排加难改写包、LIMO 及教师轨迹 |
| 2 [MathConstruct](https://github.com/eth-sri/mathconstruct/tree/17a60e015ad0ccc208880f7e918a5b54feca1083) 2025，取 2026 检查器版 | 原论文 126 个母题。[不含备份](https://github.com/eth-sri/mathconstruct/blob/17a60e015ad0/src/math_construct/problems/__init__.py)的目录计 121 个题目文件。仅取文件名带 1998–2024 年份的 119 个中有赛事出处者。英，公式与对象 | 未见此版本训练采用。可检查多种有效答案，适合验证换构造 | 约 3,500 道赛题中选构造题。[原论文 §3.3](https://arxiv.org/html/2502.10197v1#S3)逐题同伴复核，显式给解后全题能通过解析与验算。仅证正例可接受。[2025 年 9 月复核](https://github.com/eth-sri/mathconstruct/blob/17a60e015ad0/README.md)另删 5 题、修 5 个检查器 | 矩阵、序列、集合等对象需满足多条性质。换参实例共享检查器，只算一个母题 | 核对反例否定哪条性质、下一种构造及最终对象。隐藏判分反馈不能算自主纠错 | 中，接逐题对象解析和性质校验，格式与性质分记，隐藏通解 | A、R、H，限定有出处的旧赛事构造题，按赛事、题序和目标排同族改写及论文题，不只看文件年份 |
| 3 [Geometry3K](https://github.com/lupantech/InterGPS) 2021 | 3,002 道中学几何题，[划分元数据](https://huggingface.co/datasets/hiyouga/geometry3k/blob/main/README.md) train 2,101。取原库有图独占关系且能验证推导者。英，原始几何图 | Jerge 等独立复用，[NC-GRPO 实验](https://arxiv.org/html/2608.21595v1)用 Geometry3K 做 Qwen2.5-VL-7B-Instruct 的 RL，60 步，答案奖励。未单列依图题 | 两本 2021 年前的 6–12 年级教材，人工标文字和图形谓词。测试集 601 题专家复答 90.9%，少于 1% 题仅凭文字可解。[§4 表 3–5](https://arxiv.org/html/2105.04165v1)原表 train 写 2,401，与合计冲突，采用发布划分 | 线、三角形、四边形、圆及复合图。全集图形关系 27,213 条，线上点和角度量可独立定位 | 图中共线、直角和等长标记决定方程。要求交付点线绑定、关键等式及数值，检查命名与图形关系，单选字母不收 | 中，复用图片输入与数学判等，补谓词匹配、选项到值的映射。隐藏形式标注 | M、A、H，中学图册来源区别于大学试题截图。剔除仅靠文字可解的题、重复图及重绘同构题，不混下游多模态拼盘 |

**组合。** 现版 [DeepMath](https://arxiv.org/html/2504.11456v1) 混合多路论坛和竞赛数据。合成题减少对旧母题的依赖，构造题允许多解，几何题补从图中绑定条件。三者分别核对换法后及时停止、逐条满足性质和从图到方程。赛题、几何重绘及旧池同题不因交付不同重复计数。

## 指令与对话

| 优先级 · 题源与版本 | 发布量 → 取用范围 · 输入 | 训练采用与范围 | 题源与质量实证 | 内部多样性 | 相对现版的示范增量与核验 | 自动评分 · 接入成本 | 11 项隔离中的重点交叉 |
|---|---|---|---|---|---|---|---|
| 1 [SEQUOR](https://github.com/deep-spin/SEQUOR) 2026 | 1,400 个 50 轮会话共享 200 组底层序列。只取 [Everything 200 组](https://github.com/deep-spin/SEQUOR/tree/6574f28abcc128f2a497ef8a7bf5b628aa432903/data/testsets/everything)。英，文本 | 未见该版训练采用，Qwen3-Next 用于出题 | 从 2023 LMSYS-Chat-1M 抽约束，按 Persona Hub 人设生成任务。500 对任务和约束，两个模型各生成满足和违反回答，共 2,000 例。GLM-4.7-FP8 总判对 94.85%，正例 91.10%、反例 98.60%。[表 1](https://arxiv.org/html/2605.06353v1#S3)是单轮合成对照，人工仅抽查 | 语言、风格、格式、数量。间隔 1–5 轮增添或替换，最多三条同时生效。复用人设和序列不另计 | 补现版 Arena 只采首问的缺口。对照逐轮有效规则，定位新增条件后遗忘和已撤销规则残留 | 中，需回放用户轮、记录有效约束并逐条判。按轮和完整序列分报，无法解析单列 | I、Z，任务为人设日程新编，规则取自 LMSYS，未复用 WildChat 留出提示或业务世界。与 Arena 比首问及任务序列，排裁判金答 |
| 2 [COLLIE-v1](https://github.com/princeton-nlp/Collie) 2023，ICLR 2024 | 2,080 实例、1,435 个不同提示。只取句、段、篇共 10 种结构，排单词生成，子集数未报。英，文本 | 未见该子集训练采用。原文可作正例，已知错例可定位具体违约 | 从维基、CC-News、Gutenberg 语料反推有原文见证的约束。[图 1 和 §4.3](https://arxiv.org/pdf/2307.08689)展示同一 GPT-3.5 错例同时检出超词数与指定词错位，各来源每结构至多 100 个目标中抽 5 个查验，未报总体准确率 | 4 种句、5 种段、1 种篇结构，跨词句层嵌套。位置规则仅换词不新增类型 | 补 Nemotron IF 与 IFEvalG 的细粒度格式诊断。重算最终文本每个索引，看最后一次编辑是否连带破坏别处 | 低，单轮接[分词、计数和位置谓词](https://github.com/princeton-nlp/Collie/blob/main/tests/test_constraints.py)，用原文与已知违约例定标，逐条全过 | I、B，从原始语料用自有语法构造，非 WildChat、网页问答或 IFBench 测试改写。按约束树与旧池合并 |
| 3 [Multi-IF](https://github.com/facebookresearch/Multi-IF) 2024 | [数据卡](https://huggingface.co/datasets/facebook/Multi-IF/blob/0ab97ce0b45c7f57772e8ba2ac1616f4b00bd3aa/README.md)列 test 4,501 个三轮对话，[发布索引](https://datasets-server.huggingface.co/statistics?dataset=facebook%2FMulti-IF&config=default&split=train)列 train 4,501 行。只取中文 454 行，文本 | 未见中文切片训练采用。Llama 3.1 用于数据构造 | 由 2023 IFEval 首问续写两轮。先用模型和人工排跨轮冲突。[§3.1–3.5](https://arxiv.org/html/2410.15553v1#S3)多语标注员复核全部译文的忠实性与自然度，七种语言平均改写 15%。证据限翻译质检，未报中文单独改写率或判分准确率 | 全集 8 语，后续从 30 种指令类型采样，大小写等不适用规则限制语言迁移。重复首问不另计 | 补跨轮增约束后的中文改稿。对照第二、三轮实际文本，看新增条件与先前条件能否同时满足 | 中，接原三轮驱动与多语检查器，记录分轮和分指令结果，验证中文分句边界 | I，IFEval 原题扩写。[IFBench 论文](https://arxiv.org/html/2507.02833v1)将 IFEval 模板列为训练侧，测试为另 58 条加留出底问。与旧 IFEvalG 对照母问和规则组，去同底问的平行翻译 |

**组合。** SEQUOR 验证英文长对话中规则的生效区间，COLLIE 以单轮可执行规则定位计数和位置错误，Multi-IF 补中文三轮改稿。首问相同的翻译不另计。选择依据分别是判分实证、违约检出和译文复核。

## 算法编程

| 优先级 · 题源与版本 | 发布量 → 取用范围 · 输入 | 训练采用与范围 | 题源与质量实证 | 内部多样性 | 相对现版的示范增量与核验 | 自动评分 · 接入成本 | 11 项隔离中的重点交叉 |
|---|---|---|---|---|---|---|---|
| 1 [CodeContests⁺](https://huggingface.co/datasets/ByteDance-Seed/Code-Contests-Plus/tree/96c850540fade31d384a25766461e0da6b08f5fc) 2025 | 2022 CodeContests 13,610 → 11,690 题，按论文 HQ 取 5× 配置中正误提交各至少 10 份、正确解通过率和错解拒绝率均 ≥0.9 的题。英，标准流，交集数未报 | ByteDance Seed 团队在相同 Qwen2.5-32B 冷启动后用 HQ 做 DAPO，LiveCodeBench 上每题采样 15 次，平均 pass@1 从原集训练的 62.2% 升至 63.7%。[§4 表 3](https://arxiv.org/html/2506.05817v1) | [§4.4](https://arxiv.org/html/2506.05817v1#S4)在有足够正负样本的 10,166 题回放约 172 万份提交。5× 测试下满足双阈值者接近原集两倍。直接用 [5× 表的提交和两项统计](https://datasets-server.huggingface.co/info?dataset=ByteDance-Seed%2FCode-Contests-Plus&config=5x)筛选 | 多竞赛平台，清掉交互、文件 I/O 等题，测试兼有随机与特殊边界。1×–5× 只是测试密度，未给 HQ 标签分布 | 补复杂度和极端输入推导。把候选程序在普通点与边界点的差异同其分析对照，回放错解验证检查器 | 中高，复用代码提取与断网执行。[5× 压缩约 382 GB](https://datasets-server.huggingface.co/size?dataset=ByteDance-Seed%2FCode-Contests-Plus)，分片取测试和专用输出检查器 | S、A，底层竞技程序题，非工程仓或 2025 数学竞赛。重点对 DeepCoder 三个上游按比赛、题号、题面与测试合并 |
| 2 [BigCodeBench](https://github.com/bigcode-project/bigcodebench) 2024 | [v0.1.0_hf](https://huggingface.co/datasets/bigcode/bigcodebench/blob/b74c0d0bf70d2c0bc459be537895cca163007f1a/README.md) 1,140 个函数任务，取 Complete 中断网可跑者。英，Python 文档串与签名，Instruct 不累加 | 未见该切片训练采用。保留理由是人工复写验证过的多库组合 | 从 ODEX（2022）收集的 Stack Overflow API 代码片段扩写，人工重构并交叉检查。11 人独立重写随机 33 题，32 题过全部测试。全库平均分支覆盖率 99%。[构建与表 1](https://arxiv.org/html/2406.15877v1) | 7 域、139 库，含表格、数据库与多步转换，平均每题 5.6 个测试。按依赖和数据类型分层 | 补标准流缺少的库间数据契约。查形状、顺序、返回类型和副作用 | 中高，预装依赖与数据文件，运行官方函数测试，隔离临时目录 | S、B，种子是 API 代码片段，排外部仓与在线查询任务。按原函数合并两种提示 |
| 3 [KodCode-V1](https://huggingface.co/datasets/KodCode/KodCode-V1/blob/97d81f0695ddd7c5c02bfe16436db9a17a4a21e5/README.md) 2025 | 发布 train 484,097 行。[局部统计](https://datasets-server.huggingface.co/statistics?dataset=KodCode%2FKodCode-V1&config=default&split=train)覆盖 387,278 行，v1.0 中 Algorithm 30,298、Data_Structure 20,075。只取这两类函数题，英，Python | Xu 等以 KodCode-SFT 的 R1 版本混合 50K、困难 18K 两组分别微调 Qwen2.5-Coder-32B-Instruct。[§4](https://arxiv.org/html/2503.02951v1#S4)未拆两类用量和收益 | 从 [The Algorithms](https://github.com/TheAlgorithms/Python) 与 [Keon](https://github.com/keon/algorithms) 的 2023、2018 年代码提取概念。[50,373 行有自验通过记录](https://datasets-server.huggingface.co/filter?dataset=KodCode%2FKodCode-V1&config=default&split=train&where=%22version%22%3D%27v1.0%27%20AND%20%28%22subset%22%3D%27Algorithm%27%20OR%20%22subset%22%3D%27Data_Structure%27%29%20AND%20%22gpt_pass_trial_num%22%3E0&length=0)，其中[42,584 行至少两次](https://datasets-server.huggingface.co/filter?dataset=KodCode%2FKodCode-V1&config=default&split=train&where=%22version%22%3D%27v1.0%27%20AND%20%28%22subset%22%3D%27Algorithm%27%20OR%20%22subset%22%3D%27Data_Structure%27%29%20AND%20%22gpt_pass_trial_num%22%3E1&length=0)。每次重新生成解和测试。[§3](https://arxiv.org/html/2503.02951v1#S3)的 78/80 外测来自 MBPP，不能当本组精度 | 数据结构操作与算法实现，自验仅一次通过 7,789 行。按算法和接口合并风格变体，重试不增题数 | 补抽象不变量到可调用函数。核查空集、重复键、更新后状态，拒绝只测标称输入的脚本 | 中，独立 Python 容器加 pytest、接口与类型核查，另用错解测误收 | S，两种子仓无同名命中。排 TACO、CodeContests 重写层、谨慎使用分片及教师轨迹，按原题标识并题 |

**组合。** 第一组直接用历史错解筛选测试，第二组补多库集成，第三组补较短的数据结构和接口不变量。[DeepCoder](../task-13-omni/datasets.md#deepcoder) 的 23,894 题已覆盖 LCBv5、PrimeIntellect、TACO，竞赛题若重复只能算加强测试。三组默认单轮交程序，判分日志不算作模型自己调试过的证据。

## 办公

| 优先级 · 题源与版本 | 发布量 → 取用范围 · 输入 | 训练采用与范围 | 题源与质量实证 | 内部多样性 | 相对现版的示范增量与核验 | 自动评分 · 接入成本 | 11 项隔离中的重点交叉 |
|---|---|---|---|---|---|---|---|
| 1 [AppWorld](https://github.com/StonyBrookNLP/appworld) 2024 公开训练集 | 论文 250 个场景、750 个任务，列 train 105 题。按 [LOOP 实取](https://arxiv.org/html/2502.01600v1#S5)及[公开转换版](https://huggingface.co/datasets/hamishivi/rlenv-appworld-train/blob/main/README.md)只计 30 场景、90 任务。英，模拟应用与 API | 独立复用，Apple [LOOP §5](https://arxiv.org/html/2502.01600v1) 取难度 1、2 共 24 场景做 RL。Wang 等的 [SAGE §4.1 及附录](https://arxiv.org/html/2512.17102v2#S4) 用训练集做 SFT 和 RL，顺序采样也限定难度 1、2。均用 Qwen2.5-32B-Instruct | 虚构用户与自建初态。[§3、图 3](https://arxiv.org/html/2407.18901v1#S3)对 750 任务要求验证程序经 API 执行后满足终态断言，持续端到端验证。此对照证可解，未给误改漏检率 | 全集 9 应用 457 API，每场景 3 种初态。train 不含必须用 Amazon 或 Gmail 的挑战任务，重在跨应用查询和写入 | 补 Workplace 固定五表外的歧义消解和只改目标对象。查操作前后差异及无关对象保持，按同场景三变体观察泛化 | 高，在云沙盒内接 AppWorld 引擎、模拟时钟、Python API 会话与数据库快照，跑官方全断言 | Z，自有应用、人物和设置程序，使用原引擎 train。转换卡只核量，排 Zapier 世界、第三方改写与现成解 |
| 2 [Spreadsheet-RL](https://github.com/Spreadsheet-RL/Spreadsheet-RL) 2026 | ExcelForum 2024 年起。取 [train_hermes.parquet 的 5,925 题及匹配工作簿](https://huggingface.co/datasets/Spreadsheet-RL/Spreadsheet-RL/blob/e6a1764ce3e0b34bbd5ddd08328d12ad3dc8c952/README.md)。[默认 23,700 行](https://datasets-server.huggingface.co/size?dataset=Spreadsheet-RL%2FSpreadsheet-RL)含[四份训练文件](https://huggingface.co/datasets/Spreadsheet-RL/Spreadsheet-RL/tree/e6a1764ce3e0b34bbd5ddd08328d12ad3dc8c952)。英，原生 Excel | Chi 等在 Excel 环境用 Qwen3-4B-Thinking-2507 做多轮 GRPO 得 Spreadsheet-RL-4B。[表 1、§5.3](https://arxiv.org/html/2605.22642v1#S5)中外测 SpreadsheetBench 按基础、交互、全工具、再 RL 依次为 12.0%、15.6%、19.3%、23.4% | [§3.2、§5](https://arxiv.org/html/2605.22642v1#S3)从 18,855 帖重建初稿与目标稿，在 Excel 执行，排报错和公式值不可算者，论文得 5,928 题。6 月 3 日发布方清理重算异常样本，按现版计量。未报人工语义通过率 | 论文 2,417 题含多份初始文件。公式、格式、透视及宏为论坛筛选范围，未报留存比例。只取能以重算和目标区域核对的任务 | 补财务检索后的原生文件交付。看引用范围、重算和非目标改动，区分有效公式与静态填值 | 高，需 Excel、工作簿工具和重算服务。区域值不能单独验证格式、透视和宏 | Z、O、L，限论坛训练附件，排同披露底稿与评测附件。按线程和工作簿并题，压缩包仅映射 train 的初稿 |
| 3 [OfficeRL-500](https://huggingface.co/datasets/baidu-frontier-research/OfficeRL-500/tree/f6af880165628ee53ff3423dd45af20b043c3e23) 2026 | 525 个训练任务，先取 Word、PowerPoint 各 175，共 350 个。英，原生文件 | 百度团队以 525 题为训练池，Qwen3.5-9B 做组相对 RL（DPPO-TV）得 OfficeRL-9B，未拆 350 题收益。[§4–5、表 4](https://arxiv.org/html/2612.13448v1#S4) | [§3.3–3.4](https://arxiv.org/html/2612.13448v1#S3)用角色和模板截图作样式参考，合成原生文件。525 题 1,275 个目标要求初稿逐条失败、金稿逐条通过，LibreOffice 重存一、两次仍成立 | 每应用 1/2/4/6 目标各 75/50/25/25 题，入选应用分别涉及 188、167 条不同规则。同一样式仅替换文字不计新题型 | 补段落、版面和幻灯片交付。论文四项外测中，训练后 81%–90% 的任务轨迹打开过渲染图。新采查编辑、读回及旁项保持，无必需原图输入 | 中高，[官方工具和评分](https://github.com/baidu-frontier-research/OfficeRL)，需 LibreOffice、OOXML 规则及整包完整性验证 | Z、O、L，仅 synth-doc，排 real-doc、源模板复刻、外部评测与 Val-96。只交初始文件，隐藏目标规则 |

**组合。** [Workplace](../task-13-omni/datasets.md#workplace) 已有 1,800 个固定初态任务，按五张业务表比终态。AppWorld 优先补误改，但 30 个场景不能解决容量。同步建设表格重算，承担持续采集。OfficeRL 先补文字和演示稿，避免两套 Excel 重复。文件题还必须查原生对象、可打开性与重算结果。

## 跨分类接入与验收

已按 [general-rollout 现有模块](../../general-rollout/benchmarks/)核对。下表按作答、交付、判分三个环节判断复用程度。即使协议可直接沿用，也要登记新来源、划分和材料摘要。只复用执行容器或传输接口的行，仍需新增判分逻辑。

| 分类与题源 | 可复用现有作答与判分协议 | 需补工具、沙盒或判分器 |
|---|---|---|
| SWE 三源 | [仓库与 shell](../../general-rollout/benchmarks/swe_rebench/__init__.py)、[只收已提交补丁及独立验证](../../general-rollout/benchmarks/deepswe/__init__.py) | 按来源重建基线、镜像与隐藏测试。现有 [SWE-smith](../../general-rollout/benchmarks/swe_smith/__init__.py) 取工作区差异，须改收提交并确保注错基线不被当成作答。干净环境回放原解、空补丁和错解。 |
| 终端三源 | [Harbor](../../general-rollout/benchmarks/_harbor.py) 与 [TMax](../../general-rollout/benchmarks/tmax/__init__.py) 的终端、保留现场、答后注入测试与二值奖励协议可用于后两源 | 适配各自测试路径及奖励文件，查测试确实执行。Endless 还需隔离运行时、架构复验与初态检查。 |
| 科学推导与计算 | [无工具](../../general-rollout/benchmarks/science_open/__init__.py)或[有状态 Python](../../general-rollout/benchmarks/science_python/bridge.py)，可复用末答提取框架 | PhysReason 补原图、分问加权及首错定位，裁判换型须重新定标。ClassicalMechanicsV1 补独立程序重放、有限值、量纲和精度。 |
| 科学模拟 | 复用逐题隔离会话和动作归档 | ScienceWorld 需文本动作接口、环境复位、与版本匹配的标准解路径和终态评分。 |
| 检索四源 | [DR Tulu 2](../../general-rollout/benchmarks/dr_tulu2/bridge.py) 的受限搜索、翻页和短答提取，[Office](../../general-rollout/benchmarks/office/__init__.py) 的只读文件交付 | 重建各域只读库和索引。FinQA 接程序执行，TAT-QA 接尺度及多值比较，ORBIT 接核查点与来源，HotpotQA 接支持句联合评分。 |
| 数学唯一末答（SAND-Math） | **协议可直接沿用** [DeepMath](../../general-rollout/benchmarks/deepmath/__init__.py) 单轮和 [Math-Verify](../../general-rollout/benchmarks/_validators.py) 等价判定 | 预检可解析目标。换法和收束另按过程核验。 |
| 数学构造与图形 | 构造复用文本作答，图形复用 [VQA 原图输入](../../general-rollout/benchmarks/vqa/__init__.py)及数值判等 | MathConstruct 需对象解析和逐题检查器，Geometry3K 需图形谓词与等式核查。均不能套短答投票。 |
| 指令与对话三源 | [IFEvalG](../../general-rollout/benchmarks/ifevalg/__init__.py) 的逐约束汇总、[裁判调用](../../general-rollout/benchmarks/_llm_judge.py)可复用 | 接 COLLIE 检查器。SEQUOR 维护跨轮约束增删，Multi-IF 补多语三轮协议。Arena 首问非空判定不够。 |
| 算法三源 | [DeepCoder](../../general-rollout/benchmarks/deepcoder/__init__.py) 的单轮代码、先归档后断网执行与全测通过协议 | 当前校验只接受三个旧来源。按新来源分别接专用输出检查器、BigCodeBench 依赖与单测、KodCode 函数测试，不能改名冒用原 runner。 |
| 办公业务 | [Workplace](../../general-rollout/benchmarks/workplace/bridge.py) 逐题业务会话、工具白名单、动作记录及[终态断言](../../general-rollout/benchmarks/automation/__init__.py)模式 | AppWorld 需独立模拟器、数据库还原和本源目标及禁止性断言。 |
| 办公文件 | 复用沙盒文件操作、产物归档与独立重放 | Spreadsheet-RL 需 Excel 与重算奖励。OfficeRL 需 LibreOffice 与文档包规则。正确文件、未修改原件及目标对但误改旁项的文件分开验证。 |

## 三项替代来源的实测与建议

**2026-12-21 追加。优先采用 Terminal-Lego 的编译、Git 和数据库任务，第二个终端来源选 NVIDIA Nemotron 的调试与数据分析任务，办公选 SheetCopilot 的 Linux 可判分子集。** 第二个终端来源须逐题筛选，抽查的 8 条公开轨迹只有 2 条能复现全通过。本节只更新下表三个位置。原表其余 22 项、版本及范围不变，包括 OpenThoughts-Agent-v1-RL、AppWorld train 和 OfficeRL-500。未改变 [Task-28](../task-28-next-data-integration/brief.md) 的实施清单。

| 原位置 | 替代来源与建议范围 | 轻量核查结果 | 训练增量 |
|---|---|---|---|
| Endless Terminals | [Terminal-Lego-15k](https://huggingface.co/datasets/Lego-X/Terminal-Lego-15k/tree/9c197f1c2e87b64cc316b1a5bfcef57b584929f0)，2026，英文，**221 题静态候选** | 一套 Ubuntu 22.04 环境。6 题原解全过，6 题空操作均未全过 | 从编译和链接错误定位到重建、检查 Git 状态、验证 SQLite 变更 |
| TermiGen | [Nemotron-Terminal-Synthetic-Tasks](https://huggingface.co/datasets/nvidia/Nemotron-Terminal-Synthetic-Tasks/tree/7e53648e183cee7bcb0aed623cc91a121d37fa38/skill_based/mixed)，2026，英文，**211 题待定标** | 一套 Ubuntu 24.04 环境。8 题空操作均失败，调试和分析各复现 1 个正例，两例破坏产物后均失败 | 在多文件初态下定位运行错误、检查依赖、重跑计算并核对结构化交付物 |
| Spreadsheet-RL | [SheetCopilot](https://github.com/BraveGroup/SheetCopilot/tree/09d38708a17e6a8a2aac25084849b929de3f04f2)，2023 题库、2026 Linux 评分版，英文，**129 题通过指定兼容性筛选** | Ubuntu 22.04、Calc 和 UNO 在本地及干净容器中运行。需补公式与旁项检查 | 修改原生 XLSX、重算并复核图表、透视表和工作表，保留无关数据 |

以上数量是选源依据，尚未扣除跨源母题和项目评测重合。三项都无需逐题制作镜像。两套终端环境和一套办公环境只在本地 Linux amd64 做了离线验证，未发布镜像、接入框架或运行模型。终端样本在隔离容器内分别还原初态，测试答后注入。下文用任务标识的 SHA-256 前 12 位定位样本，无平台 Session 或 Task ID。

### Terminal-Lego 的工程操作

**只取能把环境安装和题目初态分开的任务。** [转换包](https://huggingface.co/datasets/TMaxxx/agent-task-terminal-lego-15k-v1.1/tree/d0821c2e67f4a735b04c9f308ec7c80605bc9007)锁定原始发布版，实取任务归档和清单，15,048 个目录均有指令、Dockerfile、参考脚本、测试和运行配置。托管 SIF 已退役，清单中仅 47 个镜像标为已发布。[Docker Hub](https://hub.docker.com/r/hamishi740/agent-task-terminal-lego-15k/tags)实查也是 47 个标签，抽一份 amd64 清单与发布摘要相符。入选的 221 题全部标为待构建。

| 筛选阶段 | 剩余 | 核查依据 |
|---|---:|---|
| Ubuntu 22.04 且标注 medium 或 hard | 2,298 | 从任务配置读取，排除 easy |
| 可共用系统依赖且测试涉及目标工具 | 326 | 只含设工作目录、装已核实的系统包、复制输入或建输出目录等动作。测试调用子进程并涉及编译工具、Git、SQLite 或 Nginx |
| 可离线运行同一组测试依赖 | 287 | 至少 5 个测试函数和 5 处断言，导入限标准库和 pytest，检查脚本除安装和提示外执行相同的 pytest 命令 |
| 与独立复核记录交叉 | 263 | 按原路径匹配 [PrimeIntellect 的镜像记录和排除表](https://huggingface.co/datasets/PrimeIntellect/Terminal-Lego-15k/tree/9a87ff66321fa9f986453711e2106c7e891eb398)。其排除表含 234 个空操作通过项；这里仅扣匹配项 |
| 限定本次实测路径 | **221** | 过滤外部取材、动态装包及敏感操作信号，保留三类做过正反对照的路径。对应 221 个不同 Stack Overflow 问题，216 个 medium、5 个 hard |

| 方向 | 候选 | 含非空初始文件 | 有初始文件样本、无非空文件样本 | 参考解通过测试数 | 空操作通过测试数 |
|---|---:|---:|---|---|---|
| 构建与编译 | 168 | 32 | `0cd9dfc0f985`、`035b6619e758` | 12/12、14/14 | 0/12、0/14 |
| Git | 36 | 13 | `16d521d756f4`、`02f6b6ceec24` | 12/12、26/26 | 1/12、0/26 |
| SQLite | 17 | 7 | `15aab0164bfd`、`0d98451e13cc` | 7/7、27/27 | 0/7、1/27 |

优先取有非空初态的 **52 题**。另外 169 题多从空目录创建工程，其中 148 题由转换方恢复缺失的空目录。保留各题原始目录结构和输出目录约定。按任务全测通过判分，空操作通过个别断言仍为零分。测试数只反映检查粒度，采集时还要看是否出现真实构建、修复后复测、仓库或数据库状态读回。

[原论文附录 A.5](https://arxiv.org/html/2606.03461v1#A1.SS5)报告 36,846 个生成候选中 15,389 个通过 Docker 往返验证。[原团队](https://arxiv.org/html/2606.03461v1)用约 1.53 万条轨迹监督微调 Qwen3-32B，Terminal-Bench 2.0 得 24.3%。论文构建量、公开包题数和训练轨迹数分开计，未单测这 221 题的训练收益。

### Nemotron 的调试与数据分析

**用公开轨迹找可复验的正例。** [发布方论文 §4–5](https://arxiv.org/html/2602.21193v1#S4)明确合成分支没有标准解，训练实验包含失败轨迹。实取 `skill_based/mixed` 下两个压缩包，各 1,000 题，各域只有一种 Dockerfile 和一种测试入口。配置指向 NVIDIA 内部仓库，Dockerfile 还要安装依赖并复制逐题文件。公开基础镜像 `ghcr.io/laude-institute/t-bench/ubuntu-24-04` 可读 amd64 清单（摘要前缀 `9ae5033b4f62`），本机启动超时，验证改用官方 Ubuntu 24.04 与预装 Python 环境。

| 分支 | 能按 ID 和指令匹配[原始训练轨迹](https://huggingface.co/datasets/nvidia/Nemotron-Terminal-Corpus/tree/67a3e039a1b07079c04dcf9d0d03fc5798e24fd9/synthetic_tasks/skill_based/mixed) | 初筛 | 依赖及范围检查后 | 可提取离线命令的候选 | 初始非空文件、交互轮次、命令段中位数 |
|---|---:|---:|---:|---:|---|
| debugging | 950 | 418 | 369 | **66** | 8、5、16 |
| data_science | 944 | 302 | 295 | **145** | 5、5、20 |

初筛要求有实际文件、测试可解析、至少 4 个测试函数和 4 处断言，限定测试导入和依赖范围。再核对安装版本、命令可完整提取、至少 4 个非空输入和 6 段非空操作，排除需联网或交互式终端的回放信号及外部论文材料。调试集 42 题的测试涉及子进程，分析集 145 题的测试都涉及 CSV、JSON、NumPy 和 pandas。命令段来自原轨迹，含查看文件等动作，不能直接计作独立推理步骤。

按分支取任务标识哈希最小的 4 题，将原轨迹命令按顺序送入同一 Bash 会话。原生交互终端的键入时序没有复现。**8 题空操作均未全过，8 条来源轨迹仅 2 条全过。** 两条正例另起容器重放仍全过。再独立重放并将新产出的 JSON 或 CSV 换成缺字段内容，两题各有 3 个测试失败。

| 分支 | 样本摘要，按回放顺序 | 对应通过测试数 |
|---|---|---|
| debugging | `01c62b969fbd`、`054b21ae0c86`、`0784fbc7d4c9`、`07b4a57c2339` | 5/6、5/7、2/7、**6/6** |
| data_science | `000642fbac7a`、`023ae4ef899f`、`02b8c2efbc4c`、`06717c73fce5` | 5/6、**4/4**、3/5、3/8 |

六条未全过的记录保留未决，其中 `0784fbc7d4c9` 出现模块缺失。不能仅凭这些结果区分原轨迹错误、环境差异和回放偏差。只建议接收能复现正例全过、空操作失败且错误交付被拒的题。原轨迹仅做对照，不能交给答题模型或直接混入新示范。[论文表 7](https://arxiv.org/html/2602.21193v1#S5.SS4)显示，原团队用合成数据监督微调 Qwen3-8B 时，保留未成功轨迹也有训练价值。该结论覆盖更大的合成池，不改变本项目的入选要求。

### SheetCopilot 的 Linux 工作簿交付

**建议取 129 题，覆盖 27 本初始工作簿，其中 59 题含多个子步骤。** [任务表和原始文件](https://github.com/BraveGroup/SheetCopilot/tree/09d38708a17e6a8a2aac25084849b929de3f04f2/dataset)实配 221 题、28 本工作簿、390 对 v2 参考稿和检查表。按题取所有参考稿，任一合格即可。所选 129 题有 52 个可识别种子编号，另 12 题缺种子标记。按检查表并集统计，91 题查单元格、39 题查图表、31 题查透视表、24 题查条件格式、17 题查筛选，类别可重叠。

[官方 Linux 评分器](https://github.com/BraveGroup/SheetCopilot/blob/09d38708a17e6a8a2aac25084849b929de3f04f2/agent/ubuntu_eval/dispatcher.py)通过 openpyxl 读取单元格缓存、格式和筛选，通过 UNO 调用无界面的 LibreOffice Calc 读取图表与透视表。UNO 是 LibreOffice 的程序接口。实测保持这两条路径开启，未使用 Windows、Excel COM 或跳过图表检查的调试模式。

| 对照 | 实测结果 | 选源影响 |
|---|---|---|
| [官方正反对照](https://github.com/BraveGroup/SheetCopilot/blob/09d38708a17e6a8a2aac25084849b929de3f04f2/agent/ubuntu_eval/reliability_test.py) | 参考稿自比 390/390 通过，原件 4/390 通过，与[发布方记录](https://github.com/BraveGroup/SheetCopilot/blob/09d38708a17e6a8a2aac25084849b929de3f04f2/agent/README_ubuntu_eval.md)一致 | 剔除允许原件通过的 4 个完整任务，余 217 题、379 份参考稿 |
| Linux 重算并另存 XLSX | 每题按路径排序取首份参考稿，Calc 强制重算并另存，再与该题各份原参考稿比较，130/217 题通过 | 另 87 题本轮不取。每题只试一份重存输入，不能据此判定全部替代解都失败 |
| 公式与原值保留 | 130 题的首份参考稿重存前后公式坐标均一致。129 题有可核对的原始数值且全部保留 | 取这 129 题。保护范围限原件与所有参考稿在同名表、同坐标数值一致的常量格 |
| 故意交付错误文件 | 对这 129 题各自的首份原参考稿分别做两项改动。66 份含公式，删除公式并保留缓存后 65 份仍获通过。改动首个可用数值常量，129 份中 52 份仍获通过 | 只用原评分器会漏判。后一项测检查表覆盖范围，该数值格未必属于任务目标 |

**后续采集必须加两项检查。** 对提交件重新计算，按能够通过的同一份参考稿核对公式位置，拒绝静态值替代；另比对上表的受保护常量格。公式位置相同仍需检查计算结果。对要求不同但等价的布局，这个范围会偏保守。本轮验证了规则的可观测性，尚未把两项检查接入正式评分器。

另在干净的 Ubuntu 容器各抽一题，图表 `00c8d5fdebc2`、透视表 `0586ecb97ca3`、单元格 `075238000b83` 均接受参考稿、拒绝原件、接受重算另存稿。该结果覆盖三条路径，不能直接用于判断 [Task-28 的默认沙盒](../task-28-next-data-integration/report.md)是否已具备所需动态库。

[原论文](https://arxiv.org/abs/2305.19308)以这批任务评测电子表格控制，未查到对所选 129 题的独立训练收益。相对 AppWorld 和 OfficeRL-500 既定范围，它补工作簿对象编辑、公式和旁项保护。采集时查模型是否重新打开文件、复核数值和对象，答后评分器的重算不计作自主复测。**规模小于原候选的 5,925 题，不能等量补回办公容量。** 若用作训练，须从后续独立评测中隔离 SheetCopilot 同种子改写及同源工作簿。

### 环境、判分与来源隔离

| 共用环境 | 实际核查的 Linux amd64 基线与依赖 | 与公开运行方式的差异 |
|---|---|---|
| Terminal-Lego | [Ubuntu 22.04](https://hub.docker.com/_/ubuntu)，GCC/G++ 11.4、Make、Git 2.34.1、SQLite 3.37.2、Python 3.13.18 | 将系统包和测试依赖前置，初态按原目录送入 `/app/task_file`。6 题均运行原 `solve.sh` 和原测试 |
| Nemotron | [Ubuntu 24.04](https://hub.docker.com/_/ubuntu)，Python 3.12.13、NumPy 2.2.6、pandas 2.3.3、SciPy 1.15.3、PyYAML、packaging、pytest-asyncio、psutil、toml 等 | 只将 `environment/files` 内容送入 `/app`，未挂载外部轨迹和评分材料。测试依赖按版本约束与本地安装集核对，未复刻原调试器全集 |
| SheetCopilot | 同一 Ubuntu 22.04 基线，Calc 7.3.7.2、python3-uno、Python 3.10.12、openpyxl 3.1.5、NumPy 2.2.6、PyYAML 6.0.5 | 按[官方安装依赖](https://github.com/BraveGroup/SheetCopilot/blob/09d38708a17e6a8a2aac25084849b929de3f04f2/agent/setup_ubuntu_eval.sh)补齐运行库，使用独立用户配置启动 Calc。只用 Linux 比较器，不调用原 Windows 作答程序 |

终端核查直接运行原 `test_outputs.py`，两套环境均用 pytest 8.4.1 和 pytest-json-ctrf 0.3.5，核对退出码和逐测试结果。原 `test.sh` 会在线安装依赖，本轮未运行其装包与奖励文件包装层。Terminal-Lego 将测试失败写成零奖励，Nemotron 写零后还会返回 pytest 非零退出码。[现有 TMax 判分](../../general-rollout/benchmarks/tmax/__init__.py)会将非零命令退出码判作异常。后续可复用[保留现场、答后注入测试](../../general-rollout/benchmarks/_harbor.py)的方式，另接入共用镜像绑定、初态传输和离线判分。需区分断言失败与依赖缺失、收集失败、空报告和未运行测试，避免把环境错误记为模型失分。

**隔离沿用[原十一项依据](#十一项评测的来源隔离)。** 三项版本都未见以这十一项评测原题、改写或答案为生成输入。下表按原代号列出核查范围。已按脚本检查所选终端指令与初始文件的来源标记，剔除一份带 arXiv 标记的分析任务。未读取项目受限题库，未做题文、图像和答案级去重。

| 评测范围 | 本轮来源核对与保留边界 |
|---|---|
| S、Z | Terminal-Lego 从 Stack Overflow 问题生成局部工程，Git 题限沙盒内仓库。Nemotron 限技能合成，排除其 SWE 等适配分支。工作簿直接编辑文件，三者均不使用 Zapier 世界或断言 |
| O、L、B、K | 所选来源不依赖财政公报、AA-LCR 材料包、BrowseComp 检索库或事实问答集。工作簿按初稿和附件追溯，外部摘录、同材料同事实关系须另排 |
| A、R、H、M、I | 不取数学、考试、读图、WildChat 指令改写或上述评测的回答轨迹。分析限文件计算，图表限工作簿原生对象，排除论文与原题衍生附件 |

Terminal-Lego 的 Dockerfile 含 Terminal-Bench 模板标记，不能据此免除同源检查。入池前仍按原 13 词或 13 字规则和 Terminal-Bench 黑名单复扫。与 TMax、OpenThoughts、现版其他分项及新增来源分别按问题链接、初始文件与目标状态、工作簿及种子归并。来源轨迹、原解和隐藏断言只作判分侧材料。

<details>
<summary>冻结版本与复核摘要</summary>

上文链接固定数据及程序版本。以下为本轮实际读取的文件和镜像摘要。镜像摘要指基础镜像的 amd64 manifest，临时依赖环境未发布。

| 对象 | SHA-256 |
|---|---|
| Ubuntu 22.04 | `9040fa528ca1bf83869d9572c53fa2047335e980ac5606774b369d3363d97591` |
| Ubuntu 24.04 | `2cdbdced2e493da98397988c0b9d4da21e8d4e4294a9bda51ee17d2df95e246a` |
| Terminal-Lego 转换包 `task-data.tar.gz` | `17d1a53df1db86dcabd1e17234a1750d147429558457cbb3ecd02abcbe8a3b30` |
| Terminal-Lego `task-manifest.json` | `497daf2828d641dcd76153b892051e14b37ca5b63897b5b65718fff39e343be1` |
| PrimeIntellect `prime-data-excluded-tasks.jsonl` | `c8bc7e64d77f23f242f8c754574b00fac65299d5585bc20e562feba2b6e4e64d` |
| Nemotron `debugging.tar.gz` | `5d230bc87b2300f7abac0965beef9edc57e3de2e834779dd8a70369e99ce43e9` |
| Nemotron `data_science.tar.gz` | `632bd4fd0898f46df0a3fc24ae2beab777bdf280e37fd2577e9d59d9b698ceb7` |
| SheetCopilot 提交归档 ZIP | `63c2702ecdf9dee7b6ab6824551263ee72273ad87285b243b06077d9ec9143be` |

样本定位键依次为转换清单的 `task_id`、Nemotron 轨迹的 `task`、从 `dataset/task_sheet_answers_v2/` 起的相对任务目录（不带尾斜杠）。集合摘要按键升序、每键末尾一个 LF、UTF-8 计算。

| 候选集合 | SHA-256 |
|---|---|
| Terminal-Lego 221 | `61fc4a5d45ab891712f930ad62a77b1d0ce1cd0902d47e7b82b3eb7e3e7ad833` |
| Nemotron 调试 66 | `fb2621c1a1a8dbc41510b4d7100f44f7808525e465c3791a071467640957c554` |
| Nemotron 分析 145 | `cd51e5bcbe8363896851e4e9cedd175bbc37a3b0d54ddbce2a060bdc15372ba9` |
| SheetCopilot 129 | `af74b841c06a53360a62cb45c50dd90486236e4611f64d6435324fac948590d2` |

</details>

## 三项替代来源的题量与验证口径更正

**撤回上节将 221、211、129 作为三个来源建议取用范围的结论。** 这些数字仅描述当时为离线验证挑选的子集。筛选条件和集合摘要只供复核历史结果，不用于限制建池或正式采集。

| 来源 | 已核实的发布规模 | 验证结果的适用范围 |
|---|---|---|
| Terminal-Lego | 转换包共 15,048 个任务目录 | 221 题是按特定工具、依赖和测试数量等条件缩出的子集。6 题对照验证了三类操作的共用环境。其余复杂任务及变体仍在考察范围 |
| Nemotron-Terminal-Synthetic-Tasks | [发布目录](https://huggingface.co/datasets/nvidia/Nemotron-Terminal-Synthetic-Tasks/tree/7e53648e183cee7bcb0aed623cc91a121d37fa38/skill_based)共 9 个压缩包。仅 mixed 下的调试与数据分析两包就有 2,000 个任务目录，全集精确题数未核实 | 211 题是为重放旧轨迹挑选的子集。8 条轨迹中 2 条全过反映这次重放的结果，不能推算题目可用率。无需逐题寻找标准解 |
| SheetCopilot | 221 题、28 本初始工作簿、390 份 v2 参考稿 | 129 题符合一次特定重存和原值比对实验的条件。缺少可对照的数值格、首份参考稿重存失败都不直接淘汰整题。原件可过、静态填值漏判等实测问题按具体检查项处理 |

沿用 [Task-28 的验证口径](../task-28-next-data-integration/brief.md#接入与质量要求)。环境和判分器按代表性样本验证。保留符合原有质量、评测隔离和去重要求的全部题目及变体，终端仍以复杂操作为目标。测试函数数、断言数、文件数、命令数、旧轨迹是否存在或能否复现均不设为入池门槛。验证模型答错不影响接入资格，验证不占正式题额。本轮未建正式题池，三项合格净题量均未统计。

## 三项替代来源的最终建议

**建议三项均进入接入验证，其余 22 项保持不变。** 本轮已在 Linux 上用代表样本验证可行性，尚未在 Abra 上跑通端到端流程。下表与[题量更正](#三项替代来源的题量与验证口径更正)为本轮选源结论。

| 原来源 | 替代来源 | 已验证的能力 | 接入时还需验证 |
|---|---|---|---|
| Endless Terminals | [Terminal-Lego](#terminal-lego-的工程操作) | 编译、Git、SQLite 共用一套环境，6 题参考解全过，空操作均未全过 | 扩展通用镜像的依赖覆盖，核对不同任务的初始文件和工作目录 |
| TermiGen | [Nemotron-Terminal-Synthetic-Tasks](#nemotron-的调试与数据分析) | 调试、数据分析共用一套环境，两类都复现了成功交付，破坏产物后测试能检出错误 | 核查其余复杂任务类别的依赖，区分测试失败和环境故障。旧轨迹回放失败不影响题目资格 |
| Spreadsheet-RL | [SheetCopilot](#sheetcopilot-的-linux-工作簿交付) | Linux 下图表、透视表和单元格三条路径均跑通，无需 Excel COM | 补充公式与非目标区域检查，复核原件误过和重算另存后的判分差异 |

建池保留符合既有要求的全部题目和变体。代表性对照用于验证环境和评分器，无需逐题寻找标准解。终端优先覆盖复杂操作，避免简单 Bash 文本处理任务。

## SheetCopilot 官方判分口径

**直接使用[官方 Linux 判分器](https://github.com/BraveGroup/SheetCopilot/blob/09d38708a17e6a8a2aac25084849b929de3f04f2/agent/evaluation_ubuntu.py)，按官方结果计分。** 本节取代前文所有关于补充公式、非目标区域检查及据此筛题的建议。以发布的 221 题为接入范围，不添加自定义判分规则。

[离线对照](#sheetcopilot-的-linux-工作簿交付)中观察到的原件通过、删除公式后缓存值仍获通过、部分数值改动未检出及重算另存后的判分差异，仅作为官方判分器的已知现象记录。这些现象不影响来源接入，不据此排除任何题目或变体，也不改判官方得分。
