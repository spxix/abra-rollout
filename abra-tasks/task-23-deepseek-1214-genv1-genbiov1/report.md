# Task-23 · DeepSeek V4.1 Flash 1214 GenV1 GenBioV1 评测

**与 1214 GenV1 相比，GenV1 GenBioV1 在 11 项基准中领先 6 项、持平 1 项、落后 4 项。** DeepSWE 通过 58/113，比 GenV1 多 7 题。OfficeQA 多答对 8 题，HLE-Diamond 多答对 11 题。BrowseComp-Plus 和 AutomationBench 各少 5 题。平均每题输出 64.7K tokens，较 GenV1 少 4.34%。

[离线成绩与长度表](summary.html) · [五路数据与抽查记录](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/results.json) · [评测协议](plan.md)

## 分项成绩

本模型 2,679 题全部判完，每题只计一份作答。各项使用固定分母，表内为答对或通过题数。AA-OmniScience 用答对减答错计净分，逐题得分为 −1、0 或 +1。末列为本模型相对 GenV1 的同题胜、平、负。各项指标不同，不合成总分。

| 基准 | 题数 | GenV1 GenBioV1 | 1214 GenV1 | GenBio KDv1 | 原版 1214 KD | 1214 Suwen | 胜 / 平 / 负 |
|---|---:|---:|---:|---:|---:|---:|---:|
| DeepSWE v1.1 | 113 | **58** | 51 | 77 | 92 | 86 | 24 / 72 / 17 |
| OfficeQA Pro v1，1% 容差 | 133 | **88** | 80 | 84 | 96 | 95 | 22 / 97 / 14 |
| BrowseComp-Plus 子集 | 150 | **99** | 104 | 90 | 109 | 106 | 12 / 121 / 17 |
| AutomationBench v1.0.6 子集，严格 | 120 | **66** | 71 | 75 | 68 | 70 | 8 / 99 / 13 |
| Apex 2025 | 12 | **0** | 0 | 12 | 12 | 11 | 0 / 12 / 0 |
| ArXivMath | 151 | **11** | 12 | 106 | 110 | 115 | 3 / 144 / 4 |
| HLE-Diamond | 1,000 | **91** | 80 | 270 | 330 | 331 | 53 / 905 / 42 |
| AA-OmniScience Public v1.1 净分 | 300 | **+23** | +8 | −20 | −4 | +8 | 59 / 192 / 49 |
| MMMU-Pro Vision-only 子集 | 300 | **222** | 216 | 227 | 249 | 246 | 25 / 256 / 19 |
| IFBench，宽松 | 300 | **226** | 219 | 234 | 239 | 234 | 24 / 259 / 17 |
| AA-LCR v1.1 | 100 | **73** | 74 | 82 | 78 | 87 | 9 / 81 / 10 |

OfficeQA 严格匹配为 71/133，IFBench 严格通过为 215/300。按表头顺序，历史四路的严格成绩分别为 OfficeQA 62、71、80、80 和 IFBench 210、222、221、217。

**AA-OmniScience 的优势主要来自更少的错答。** 本模型答对 86、答错 63、部分正确 9、未尝试 134、长度截断 8，净分率 +7.67%。相对 GenV1 多答对 1 题、少答错 14 题。原版 KD 答对 115 题、答错 119 题，答对数比本模型多 29 题，净分低 27 分。

与 GenBio KDv1 相比，本模型在 OfficeQA、BrowseComp-Plus 和 AA-OmniScience 领先。与原版 KD、Suwen 相比，仅 AA-OmniScience 净分更高。数学两项差距最大，Apex 和 ArXivMath 共 163 题，有 146 题触及输出上限。

## 交付和失分

本模型按时完整交付 2,047/2,679（76.41%），GenV1 为 2,073/2,679（77.38%）。完整交付要求正常终止、提交标记与归档一致且无预算耗尽或截断，交付内容仍需单独判分。模型累计输出 173,391,498 tokens，平均长度是原版 KD 的 2.46 倍。[长度表](summary.html#lengths)逐项列出均值、中位数、P95 与计量覆盖。计量包含思考和工具调用，排除输入、工具返回及裁判输出。

| 基准 | 未得满分原因 |
|---|---|
| DeepSWE | 作答超时 13、测试失败 19、截断 14、空补丁 8、测试超时 1 |
| OfficeQA | 错答 43、截断 2 |
| BrowseComp-Plus | 错答 31、作答超时 4、截断 12、空答 4 |
| AutomationBench | 未通过 53、截断 1 |
| Apex | 截断 11、错答 1 |
| ArXivMath | 截断 135、错答 5 |
| HLE-Diamond | 错答 504、截断 401、空答 4 |
| AA-OmniScience | 答错 63、部分正确 9、未尝试 134、截断 8 |
| MMMU-Pro | 错答 68、截断 10 |
| IFBench | 未通过 69、截断 4、空答 1 |
| AA-LCR | 错答 27 |

598 题触及输出长度上限，17 题用尽作答时间，另 1 份补丁的独立测试超时。三类分别统计。原件核对和正式复判已完成，复判差异与未决均为 0。

## 可比范围与验证

沿用 [Task-17 题池和冻结协议](plan.md#样本与判分)，题序、输入和参考摘要与 [Task-20 的 128K 评测](../task-20-deepseek-1214-genv1/report.md#原始-128k-评测)一致。历史四路复用对应的既有记录，作答异常处理范围见[运行计划](plan.md)。与[公开实现](../task-13-omni/datasets.md#公开评测速查)的差异包括三个固定子集、离线工具、独立容器验证及固定裁判。使用 max 思考，单轮最多 131,072 tokens，多轮每次最多 65,536，压缩触发线为 303,616。BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-OmniScience 统一用原版 1214 KD 判分，minimal 思考、温度 0、上限 32,768。

历史前三路各判完 2,679 题。Suwen 判完 2,677 题，HLE-Diamond 有 1 题无交付、1 题裁判截断，保留分母，另有 1 道 AutomationBench 缺输出计量。同题比较只用双方已判样本。

[逐列抽查](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/results.json)共 55 条，覆盖 11 项和 5 个模型列，记录 case 摘要、sample、Run、Session、Task、原件哈希及得分。下列 DeepSWE 同题样本的 case SHA-256 前 16 位为 `dd0d22e9aa772547`，sample 为 1。

| 列 | Session ID | Task ID | 得分 |
|---|---|---|---:|
| GenV1 GenBioV1 | `ses_01MA7J79YARXWSHZHN7ZZNGS1Z` | `run_01MA7J7E84EM3PJBQ87V2TJY8H` | 1 |
| GenV1 | `ses_01MA3X0PVYFZD8RD95RSMECQWV` | `run_01MA3X11179GEEMVWWSCG63Z01` | 1 |
| GenBio KDv1 | `ses_01MA2ENXHJ0SSZ39AR03N2P1GG` | `run_01MA2EP1NQMAQQW7T4N2XY3VCT` | 1 |
| 原版 1214 KD | `ses_01M9YWYS7F6RXQ6BMCQFTVHG17` | `run_01M9YWYXCHXTWN8RDQBK6Y6JES` | 1 |
| 1214 Suwen | `ses_01M9YWYFH5AKMGCZ2XKS347GRK` | `run_01M9YWZN1XG7Y4784RFYT615RC` | 1 |

[开发机](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/probes/public.json)与[沙盒](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/probes/runs/b200e3c3-be27-442b-a2d1-cf6967dccd79/verified.json)两个服务地址均验证生成成功。[调度和审计](plan.md#调度与运行核验)记录各批占用和异常处理。2026-12-20 08:49:36 UTC [整批回读](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/settlement.json)确认本任务新增的 2,299 个 Run 全部完成，在途及活跃 FC 沙盒均为 0。两个预存模板未变，无待回收资源。
