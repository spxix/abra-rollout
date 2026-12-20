# Task-23 · DeepSeek V4.1 Flash 1214 GenV1 GenBioV1 评测与超时影响

**全部 59 道作答超时题补测后，DeepSWE 多通过 15 题，从落后 GenV1 8 题变为领先 7 题。BrowseComp-Plus 多答对 9 题，与 GenV1 的差距从 14 题缩至 5 题。** OfficeQA 补测未得分。独立测试超时的 1 份原补丁重验仍超时，得分不变。其余 8 项原样保留。

[六列离线网页](summary.html) · [首轮成绩](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/comparison.json) · [完整对照和 66 条抽查](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/comparison.json) · [逐题替换记录](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/replacements.json) · [协议与运行计划](plan.md)

相对 GenV1，首轮 5 项领先、1 项持平、5 项落后，替换后为 6 项领先、1 项持平、4 项落后。**DeepSWE 的相对排名对超时很敏感。** 跨模型常规对照保留同预算首轮，替换列用于判断给超时题一次额外机会会改变哪些结论。历史对照没有追加同样的机会。

## 完整分项成绩

首轮和替换列各判完 11 项、2,679 题，分母固定。下表为答对或通过题数，末列为替换后相对 GenV1 的同题胜、平、负。AA-OmniScience 按答对减答错计净分，同题按 −1、0、+1 比较。不同指标不合成总分。

| 基准 | 题数 | 首轮 | 超时替换后 | 1214 GenV1 | GenBio KDv1 | 原版 1214 KD | 1214 Suwen | 胜 / 平 / 负 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| DeepSWE v1.1 | 113 | 43 | **58** | 51 | 77 | 92 | 86 | 24 / 72 / 17 |
| OfficeQA Pro v1，1% 容差 | 133 | 88 | 88 | 80 | 84 | 96 | 95 | 22 / 97 / 14 |
| BrowseComp-Plus 子集 | 150 | 90 | **99** | 104 | 90 | 109 | 106 | 12 / 121 / 17 |
| AutomationBench v1.0.6 子集，严格 | 120 | 66 | 66 | 71 | 75 | 68 | 70 | 8 / 99 / 13 |
| Apex 2025 | 12 | 0 | 0 | 0 | 12 | 12 | 11 | 0 / 12 / 0 |
| ArXivMath | 151 | 11 | 11 | 12 | 106 | 110 | 115 | 3 / 144 / 4 |
| HLE-Diamond | 1,000 | 91 | 91 | 80 | 270 | 330 | 331 | 53 / 905 / 42 |
| AA-OmniScience Public v1.1 净分 | 300 | +23 | +23 | +8 | −20 | −4 | +8 | 59 / 192 / 49 |
| MMMU-Pro Vision-only 子集 | 300 | 222 | 222 | 216 | 227 | 249 | 246 | 25 / 256 / 19 |
| IFBench，宽松 | 300 | 226 | 226 | 219 | 234 | 239 | 234 | 24 / 259 / 17 |
| AA-LCR v1.1 | 100 | 73 | 73 | 74 | 82 | 78 | 87 | 9 / 81 / 10 |

两列 OfficeQA 严格匹配均为 71/133，IFBench 严格通过均为 215/300。按表头顺序，历史四路的严格成绩分别为 OfficeQA 62、71、80、80 和 IFBench 210、222、221、217。AA-OmniScience 两列均为答对 86、答错 63、部分正确 9、未尝试 134、长度截断 8，净分率 +7.67%。相对 GenV1 的 +15 分由多答对 1 题、少答错 14 题构成。

替换后相对 GenBio KDv1 领先 OfficeQA、BrowseComp-Plus、AA-OmniScience 三项。相对原版 KD 和 Suwen，仅 AA-OmniScience 的净分更高。原版 KD 在该项答对 115 题，同时答错 119 题。若看答对题数，本模型仍少 29 题。数学差距依然很大，Apex 和 ArXivMath 共 163 题有 146 题触及输出上限，本次追加实验不改变这部分成绩。

历史四路复用 [Task-20 首轮](../task-20-deepseek-1214-genv1/report.md#原始-128k-评测)，不使用其 256K 重采列。前三路各有 2,679 题已判。Suwen 已判 2,677 题，HLE-Diamond 的 1 题无交付和 1 题裁判截断保留分母且不计为答错，另有 1 道 AutomationBench 缺输出计量。同题比较只用双方已判样本。

## 超时影响

核对首轮全量终止记录后，确认作答超时 59 题，占 2.20%，后续新增 0 题。各补测一次，新会话与原题、采样序号、输入及参考摘要一一对应。59 个位置均用补测结果，独立验证的 1 个位置只替换测试裁决，其余 2,619 个位置保留原记录。两轮都按 10,800 秒作答、独立测试 1,800 秒执行，未按得分择优。

| 作答超时子集 | 补测数 | 完整交付 | 新增得分 | 完整但未得分 | 再超时 | 长度截断 | 空回答或空补丁 | GenV1 同题得分 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| DeepSWE | 37 | 20 | 15 | 5 | 13 | 3 | 1 | 16 |
| OfficeQA | 1 | 1 | 0 | 1 | 0 | 0 | 0 | 0 |
| BrowseComp-Plus | 21 | 12 | 9 | 3 | 4 | 4 | 1 | 10 |
| 合计 | 59 | 33 | 24 | 9 | 17 | 7 | 2 | 26 |

完整交付取框架的 `complete` 标记，要求正常终止、提交标记与原件一致、无预算耗尽或截断。它与内容是否有效分开统计，例如首轮有 1 份按协议完整提交的空补丁，得分为零。全量交付从 2,014/2,679（75.18%）增至 2,047/2,679（76.41%），GenV1 为 2,073/2,679（77.38%）。补测中 24/59（40.68%）得分，17/59（28.81%）再次超时。九份有效但未得分的交付包括 5 份未通过测试的补丁和 4 个错误答案。

- **DeepSWE** 从 38.05% 升到 51.33%，按原始计数计算提升 13.27 个百分点，超过 GenV1 的 45.13%。在原超时的 37 题上，补测比 GenV1 少通过 1 题。其余 76 题领先 8 题，原补丁重验未改变这一差距。
- **BrowseComp-Plus** 从 60.00% 升到 66.00%，弥补原 14 题差距中的 9 题。原超时的 21 题仍少答对 1 题，其余 129 题少答对 4 题。
- **OfficeQA** 从超时变为有效错答，仍为 66.17%。独立的 DeepSWE [原补丁重验](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/verification/t23-test-7ef150b2379c216b4e/result.json)核对了补丁和测试包摘要，模型调用为零。两次退出码均为 124，没有通过证据，按协议计零，单列为测试超时。

### 单路速度与输出代价

按每题已记录的输出 tokens 除以首次模型请求至作答结束的墙钟时间，包含模型等待、工具执行和轮间开销。表中速度、时长都是逐题中位数，输出总量只算作答模型，包含思考与工具调用，不含输入、工具返回和裁判。超时中断时未回传的部分没有额外估算。

| 同题范围 | 首轮 token/s | 补测 token/s | 提速题数 | 首轮秒 | 补测秒 | 首轮输出 | 补测输出 |
|---|---:|---:|---:|---:|---:|---:|---:|
| DeepSWE | 24.65 | 38.40 | 37/37 | 10,800 | 8,911 | 9,923,136 | 11,802,548 |
| OfficeQA | 32.76 | 45.12 | 1/1 | 10,800 | 1,992 | 353,787 | 89,849 |
| BrowseComp-Plus | 31.78 | 37.05 | 16/21 | 10,798 | 7,151 | 7,535,691 | 5,093,929 |
| 全部超时题 | 26.68 | 38.28 | 54/59 | 10,800 | 8,487 | 17,812,614 | 16,986,326 |

54 题的整题输出速度上升，中位数升幅约 43%。补测重新生成了答案，题目路径、工具调用和同期服务负载都在变化。24 题得分反映这一次补测实际挽回的成绩，无法单独量化降并发的因果贡献。

首轮输出 174,217,786 tokens，实际追加 16,986,326，合计 191,204,112。替换列只计每题入选的一份作答，输出 173,391,498，平均 64.7K，较 GenV1 的 67.7K 少 4.34%，仍为原版 KD 的 2.46 倍。各项均值、中位数、P95 及计量覆盖见[网页长度表](summary.html#lengths)。

## 计分协议与失分核对

使用 [Task-17 题池和冻结协议](plan.md#样本与判分)，确认与 Task-20 首轮题序、输入和参考摘要一致。[公开实现与差异](../task-13-omni/datasets.md#公开评测速查)包括本轮每题首采一次、三个固定子集、工具题离线、独立容器验证和固定裁判。作答采用 max 思考，单轮最多 131,072 tokens，多轮每次最多 65,536，压缩触发线为 303,616。BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-OmniScience 统一用原版 1214 KD，minimal 思考、温度 0、上限 32,768。替换列按首轮超时筛题，和公开榜的单次评测协议有额外差异。

| 基准 | 首轮未得满分原因 | 替换后未得满分原因 |
|---|---|---|
| DeepSWE | 作答超时 37、测试失败 14、截断 11、空补丁 7、测试超时 1 | 作答超时 13、测试失败 19、截断 14、空补丁 8、测试超时 1 |
| OfficeQA | 错答 42、截断 2、作答超时 1 | 错答 43、截断 2 |
| BrowseComp-Plus | 错答 28、作答超时 21、截断 8、空答 3 | 错答 31、作答超时 4、截断 12、空答 4 |
| AutomationBench | 未通过 53、截断 1 | 同首轮 |
| Apex | 截断 11、错答 1 | 同首轮 |
| ArXivMath | 截断 135、错答 5 | 同首轮 |
| HLE-Diamond | 错答 504、截断 401、空答 4 | 同首轮 |
| AA-OmniScience | 答错 63、部分正确 9、未尝试 134、截断 8 | 同首轮 |
| MMMU-Pro | 错答 68、截断 10 | 同首轮 |
| IFBench | 未通过 69、截断 4、空答 1 | 同首轮 |
| AA-LCR | 错答 27 | 同首轮 |

首轮长度截断 591 题，替换后 598 题。截断与作答时间耗尽分别计数，未对首轮截断、空答、答错或测试失败重采。所有 2,679 个首轮位置与 59 个补测位置均完成原件核对和判分重放，首判差异为 0，未决为 0。

## 调度与运行核验

[开发机](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/probes/public.json)和[沙盒](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/probes/runs/b200e3c3-be27-442b-a2d1-cf6967dccd79/verified.json)均实际请求目标模型。初始鉴权返回 401，核实 EAS 登记的双地址后，只同步本地受限配置中的本服务令牌。开发机模型列表、非流式及流式短答和沙盒短答均成功。未修改云端配置。

2026-12-19 16:29 至 12-20 08:18 UTC，主批从派发到首判结束约 15 小时 49 分。补测于 05:01 至 08:13 与主批重叠。主批[调节记录](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/adjustments.jsonl)和[跨批记录](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/adjustments.jsonl)保留派发上限变更。128 路启动，首响应变慢时减量，单轮任务期间按负载回升至 112 路。补测全部受理时合计 89 路，降至约 77 路后长请求提速。06:20 工具题与 IFBench 同时变慢，短时降至约 50 路。07:04 延迟回落，先后恢复到约 71、78、86 路。没有取消在途作答。

| 核验项 | [主批运行统计](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/operations.json) | [补测运行统计](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/t23-timeout/checks/operations.json) |
|---|---:|---:|
| 作答 Run / 独立验证 Run | 2,155 / 62 | 59 / 21 |
| 作答保留 / 轨迹可见 / 作答区间重叠峰值 | 128 / 128 / 128 | 59 / 59 / 59 |
| 首个 HTTP 响应头等待中位数 / P95，秒 | 2.04 / 15.80 | 1.22 / 19.19 |
| 有效观测 / 缺测，秒 | 41,194 / 15,737 | 3,009 / 8,540 |
| 排队状态缺测，秒 | 13,061 | 269 |
| 个别轨迹缺测，槽秒 | 78,668 | 1,443 |
| 可派发余量峰值 | 0 | 0 |
| 尾批空闲 / 共享配额限制，槽秒 | 46,735 / 7,351 | 46,084 / 0 |

合计控制器峰值为作答 128、验证 6、裁判 8、作答与验证合计 128。另有原补丁重验单独预留 1 路，在两批合计低于 90 路时执行。平台排队标记峰值 128，可与轨迹实际生成重叠。作答区间从首次模型请求计至作答结束，含工具时间。响应头等待不等于首 token 延迟。每占用或空闲一个槽位一秒计一槽秒。相邻快照间隔超过中位数三倍的时段归为缺测，补测尾段快照稀疏，不外推全程利用率。主批另有 473 秒整段轨迹观测缺失。

主批 10 次相邻基准切换均观测到重叠。12-19 19:21:49 UTC，尚有 55 道 OfficeQA 在途时首道 BrowseComp-Plus 获得槽位。12-20 07:34:41，36 道 AA-LCR 与 3 道 AA-OmniScience 同时在途。核对依据为[主批调度事件](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/t23-main/events.jsonl)与[补测调度事件](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/t23-timeout/t23-resample/events.jsonl)。

[主批审计](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/audit.json)记录 5 次活动观测超时、3 次取件错误和 1 次归档审计异常。IFBench 的一次不完整快照通过[重取同一会话](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/recapture/f4509f71-0df9-4ff6-a7d3-ad2e8f04316c/s-d1c5500841563d07b27d9568b120a3da/verified.json)恢复，原件重放得 1 分。主批和补测作答 HTTP 200 分别为 27,700 和 9,484 次，另有 4 次和 1 次无状态码，均为 DeepSWE 作答预算耗尽时的末次请求。裁判共 1,117 次 HTTP 200。

## 逐列抽查与资源核销

[逐列抽查明细](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/comparison.json)的 `spot_checks` 保留 11 项各 6 列的 case 摘要、sample、Run、Session、Task、原件哈希及得分。下列 DeepSWE 同题样本 case SHA-256 前 16 位为 `dd0d22e9aa772547`，sample 为 1。此题首轮有效，替换列沿用同一会话。

| 列 | Session ID | Task ID | 得分 |
|---|---|---|---:|
| 首轮 | `ses_01MA7J79YARXWSHZHN7ZZNGS1Z` | `run_01MA7J7E84EM3PJBQ87V2TJY8H` | 1 |
| 超时替换后 | `ses_01MA7J79YARXWSHZHN7ZZNGS1Z` | `run_01MA7J7E84EM3PJBQ87V2TJY8H` | 1 |
| GenV1 | `ses_01MA3X0PVYFZD8RD95RSMECQWV` | `run_01MA3X11179GEEMVWWSCG63Z01` | 1 |
| GenBio KDv1 | `ses_01MA2ENXHJ0SSZ39AR03N2P1GG` | `run_01MA2EP1NQMAQQW7T4N2XY3VCT` | 1 |
| 原版 1214 KD | `ses_01M9YWYS7F6RXQ6BMCQFTVHG17` | `run_01M9YWYXCHXTWN8RDQBK6Y6JES` | 1 |
| 1214 Suwen | `ses_01M9YWYFH5AKMGCZ2XKS347GRK` | `run_01M9YWZN1XG7Y4784RFYT615RC` | 1 |

[整体验收记录](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/settlement.json)于 2026-12-20 08:49:36 UTC 回读确认，Task-23 新提交的 2,299 个 Run 全为 COMPLETED。包括[主批](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/resources.json) 2,217 个、[补测](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/t23-timeout/resources.json) 80 个、沙盒探针和独立重验各 1 个。另有两批共用的 1 个存量构建 Run 已终止。作答和验证在途均为 0，FC 活跃沙盒 0，2 个预存模板未变，未创建临时镜像标签、未执行云端删除。账号内其他 37 个活跃 Run 未作操作。

网页已单独断网打开，核对 66 个成绩格、72 个长度格、各行能力分类及 AA 分项计数。320 至 1,920 像素宽的 12 种视口无可见内容溢出，A4 横向打印为两页。
