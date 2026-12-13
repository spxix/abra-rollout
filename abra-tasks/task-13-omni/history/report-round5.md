# Task-13 第五轮批量验证

**第五轮覆盖全部 27 个启用分项。固定 1,312 题中，1,306 题产生并归档了本轮首次作答，1,303 题取得有效判分且均已按原件复验。训练分项获得 517/800 条严口径合格轨迹（64.6%）。** 全部 18,076 次模型请求经三处日志核验，HTTP 405 为 0。SWE-rebench 离线完成作答 48/50，有效判分 45/50。[最终验收汇总](../../../abra-experiments/task-13-omni/checks/round5/assessment-3e39d6a4ebb3df681fe8228e88f42fb69b229669df5b1538dbd6a5c72d1b5469.json) · [逐题运行与计分索引](../../../abra-experiments/task-13-omni/checks/round5/sample-index-aad2997921a0c656fccae0ba18654827d25b7d10e56594225154f32f8f19abfc.jsonl)

| 范围 | 固定分母 | 实跑并归档 | 有效判分 | 未派发 | 已作答、判分未决 |
|---|---:|---:|---:|---:|---:|
| 公开评测（11 项） | 512 | 512 | 512 | 0 | 0 |
| 训练来源（16 项） | 800 | 794 | 791 | 6 | 3 |
| **合计** | **1,312** | **1,306** | **1,303** | **6** | **3** |

**后续放行范围。** 现有 VPC 路由、冻结运行时及公开评分链路可以支撑 11 项正式评测。SWE 的断网作答和原地测试可继续批量使用，有效零分与判分未决分开统计。Teacher 的采样预算可按本轮严口径产量编制。后续批次按 [Task-13 固定筛选规则](brief-round5.md#rollout-前后固定筛选规则)执行。第五轮的额外筛题和 SWE 代码来源检查仅用于解释本轮结果。正式榜单成绩和 Teacher 模型的实测速率须由各自新批次产生。[分项协议](datasets-round5.md) · [分项实物成本与容量](../../../abra-experiments/task-13-omni/checks/round5/cost-e755280b1e8242cb9a3629d2ac1dd0fe45777871912074a59a81fad39dd78834.json)

## 固定分母与计分

11 个公开分项和 16 个训练分项各抽 50 题，Apex 取全部 12 题。清单含 1,299 道此前未抽题和 13 道有历史身份的题，实际作答均为本轮新请求。作答使用公用 DeepSeek，外层固定 `880da4b73c5bc08db718f6a68384fde8b026a32e`。相较外部榜单，本轮采用冻结子集、单次作答及本项目的工具和时限配置。第四轮的联网 SWE 与静态复用样本留在历史统计。[冻结清单](../../../abra-experiments/task-13-omni/data/round5.json) · [协议差异](datasets-round5.md) · [第四轮报告](report-round4.md)

6 道未派题均保留在训练分母内。镜像准备时暂缓 2 道 TMax，提交前分类又暂缓 1 道 TMax、1 道 IFEvalG 和 2 道 SWE。仅凭分类结果无法认定第 3 道 TMax 涉及入侵。另有 3 道 MMMU 按本轮例外条件放行，已计入公开评测实跑数。[质检更正依据](traj-audit-round5.md#提交前重复筛题) · [输入复核凭证](../../../abra-experiments/task-13-omni/checks/round5/admission-review/) · [两项容器原件对账](../../../abra-experiments/task-13-omni/checks/round5/harbor-reconciliation-842133caebb83595e00408ee8ee7649fe3f07e53267ba988a94bc0b42a28ea67.json)

有效成绩含 915 个满分、376 个零分和 12 个负分。零分中有 7 道作答输出截断、23 道达到步限且末步未提交、43 道原部分分二值化为零、3 道 SWE 官方测试明确失败和 300 道其他有效零分。最后一道 TMax 用尽三小时作答预算，容器原件保留了正式奖励 0，按首次结果计入。AA 按协议计负分。表中有效分均值以已判题为分母，K3 长度合格指按训练模板分词不超过 400,000 tokens。Arena 的满分列表示清理后非空的回答完成数。[逐题运行与计分索引](../../../abra-experiments/task-13-omni/checks/round5/sample-index-aad2997921a0c656fccae0ba18654827d25b7d10e56594225154f32f8f19abfc.jsonl)

### 公开评测

| 分项 | 计划 | 实跑 | 已判 | 满分 | 有效分均值 | 长度截断 | 步限未交 | K3 长度合格 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ArXivMath | 50 | 50 | 50 | 24 | 0.480 | 1 | 0 | 50 |
| MathArena Apex | 12 | 12 | 12 | 8 | 0.667 | 1 | 0 | 12 |
| HLE-Diamond | 50 | 50 | 50 | 15 | 0.300 | 5 | 0 | 50 |
| AA-OmniScience | 50 | 50 | 50 | 23 | 0.220 | 0 | 0 | 50 |
| IFBench | 50 | 50 | 50 | 43 | 0.860 | 0 | 0 | 50 |
| AA-LCR | 50 | 50 | 50 | 43 | 0.860 | 0 | 0 | 50 |
| MMMU-Pro | 50 | 50 | 50 | 40 | 0.800 | 0 | 0 | 50 |
| OfficeQA Pro | 50 | 50 | 50 | 37 | 0.740 | 0 | 0 | 47 |
| AutomationBench | 50 | 50 | 50 | 28 | 0.560 | 0 | 6 | 46 |
| DeepSWE | 50 | 50 | 50 | 35 | 0.700 | 0 | 0 | 49 |
| BrowseComp-Plus | 50 | 50 | 50 | 33 | 0.660 | 0 | 14 | 43 |

### 训练来源

| 分项 | 计划 | 实跑 | 已判 | 满分 | 有效分均值 | 长度截断 | 步限未交 | K3 长度合格 | 严口径 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| DeepCoder | 50 | 50 | 50 | 45 | 0.900 | 0 | 0 | 50 | 45 |
| SWE-rebench | 50 | 48 | 45 | 42 | 0.933 | 0 | 0 | 48 | 7 |
| TMax | 50 | 47 | 47 | 40 | 0.851 | 0 | 0 | 47 | 16 |
| DeepMath | 50 | 50 | 50 | 16 | 0.320 | 0 | 0 | 50 | 16 |
| 科学简答（无工具） | 50 | 50 | 50 | 40 | 0.800 | 0 | 0 | 50 | 40 |
| 科学简答（Python） | 50 | 50 | 50 | 38 | 0.760 | 0 | 0 | 50 | 38 |
| Workplace | 50 | 50 | 50 | 46 | 0.920 | 0 | 0 | 50 | 42 |
| DR Web | 50 | 50 | 50 | 45 | 0.900 | 0 | 3 | 48 | 42 |
| DR Finance | 50 | 50 | 50 | 49 | 0.980 | 0 | 0 | 50 | 46 |
| Nemotron 指令 | 50 | 50 | 50 | 30 | 0.600 | 0 | 0 | 50 | 30 |
| IFEvalG | 50 | 49 | 49 | 29 | 0.592 | 0 | 0 | 49 | 29 |
| Arena | 50 | 50 | 50 | 50 | 1.000 | 0 | 0 | 50 | 50 |
| DocVQA | 50 | 50 | 50 | 35 | 0.700 | 0 | 0 | 50 | 35 |
| InfographicVQA | 50 | 50 | 50 | 25 | 0.500 | 0 | 0 | 50 | 25 |
| ChartQA | 50 | 50 | 50 | 22 | 0.440 | 0 | 0 | 50 | 22 |
| TextVQA | 50 | 50 | 50 | 34 | 0.680 | 0 | 0 | 50 | 34 |

### 四项二值化评分

| 来源 | 原指标可算 | 原指标均值 | 原部分分映射为零 | 满分 |
|---|---:|---:|---:|---:|
| IFEvalG | 49 | 0.832 | 18 | 29 |
| DocVQA | 50 | 0.877 | 12 | 35 |
| InfographicVQA | 50 | 0.638 | 8 | 25 |
| TextVQA | 50 | 0.728 | 5 | 34 |

## 合格轨迹与来源复核

800 道训练题中，586 份完整满分作答通过了原件复验与长度核验。205 题未满足完整满分条件，9 题未派或缺少有效判分。586 份中有 68 份因逐轮思考或工具调用对齐问题退出。余下 518 份中有 1 份来源证据仍有分歧，严口径最终保留 **517 条**，共 **9,931,807 个全轨 tokens**、**4,165,548 个监督 tokens**。科学简答 Python 池合格 38 条，其中 4 条实际调用 Python 且有匹配的工具返回。全轮 1,297 条原件能按 K3 计长并与会话投影一致，8 条超过长度上限，另 9 条步限原件末次工具调用无返回，无法取得原生 K3 长度。[最终验收汇总](../../../abra-experiments/task-13-omni/checks/round5/assessment-3e39d6a4ebb3df681fe8228e88f42fb69b229669df5b1538dbd6a5c72d1b5469.json)

剔除 SWE 后，15 个训练来源本轮为 510/750（68.0%），第四轮按新规则回算为 482/732（65.8%）。两轮的抽样和可用原件分母不同。四项二值化来源本轮合计 123/199 满分，第四轮回算为 120/196。Arena 的 50 条高分仍需正式导出前检查内容质量。敏感信息扫描在全部 794 份训练原件中检出 1 份凭据标记。逐题索引保留标记及各关处置。[第四轮原件回算](../../../abra-experiments/task-13-omni/checks/round5/regression/26ba821e255db1771fc963875e0ae3ce160e76d2fb6ad2828421a89ef39acc2c/summary.json) · [逐题运行与计分索引](../../../abra-experiments/task-13-omni/checks/round5/sample-index-aad2997921a0c656fccae0ba18654827d25b7d10e56594225154f32f8f19abfc.jsonl)

**离线 SWE。** 50 题中 2 题未派发，48 题在内层 `network=none` 下完成作答并归档。官方测试返回 42 个满分、3 个有效零分、3 个未决（`score = null`，均标记为 `no_test_execution`）。仅 42 条满分轨迹通过得分筛选，最终入选数见下段。[两项容器原件对账](../../../abra-experiments/task-13-omni/checks/round5/harbor-reconciliation-842133caebb83595e00408ee8ee7649fe3f07e53267ba988a94bc0b42a28ea67.json) · [测试失败标签与原件重放](../../../abra-experiments/task-13-omni/checks/round5/swe-offline-failures/)

42 份 SWE 满分中有 34 份未通过逐轮思考与工具完整性核验。其余 8 份中 1 份因参考片段来源未决退出，最终保留 **7 条**（其中 1 条有独立镜像探针）。已核查全部 48 份归档的解题与测试补丁。确认直接读取发布改动 0 份，仍有 6 份存在未能定源的片段交集，解题侧 3、测试侧 4，其中 1 份两侧均命中。其余已结清的交集可追到冻结基线的祖先提交或模型先前写入。官方测试结果与训练来源复核独立记账。[来源与编辑历史核验](../../../abra-experiments/task-13-omni/checks/round5/reference-review/) · [最终验收汇总](../../../abra-experiments/task-13-omni/checks/round5/assessment-3e39d6a4ebb3df681fe8228e88f42fb69b229669df5b1538dbd6a5c72d1b5469.json)

## 模型请求与思考字段

全部 1,306 份原件均有实际模型请求。逐请求核对 HTTP 回执、Pi 助手错误与 Puck 交付日志，18,076 次请求中 405 为 0，未核验请求序列为 0。第四轮原件中有 36 个受 405 影响的样本。第五轮的实测范围是本次 VPC 入口、共享模型和冻结的外层提交。[最终验收汇总](../../../abra-experiments/task-13-omni/checks/round5/assessment-3e39d6a4ebb3df681fe8228e88f42fb69b229669df5b1538dbd6a5c72d1b5469.json) · [第四轮原件回算](../../../abra-experiments/task-13-omni/checks/round5/regression/26ba821e255db1771fc963875e0ae3ce160e76d2fb6ad2828421a89ef39acc2c/summary.json)

18,100 个助手回合中，有 147 条轨迹部分缺少 `thinking`、0 条整条缺失。124 条轨迹的 257 个正常助手回合在**客户端记录的模型响应**中已经缺失，Pi 会话归档和 K3 导出投影与之相符。正常回合的最早缺失环节待确认数为 0。另有 23 个步限附加回合和 1 个超时中止附加回合，23 条轨迹仅在错误回合缺失。6 道未派题没有助手回合。供应商内部生成过程不可观测。本轮沿用同一外层 SHA。第四轮回查的 217 个正常缺失回合也最早缺在客户端响应记录。[逐轮缺失证据](../../../abra-experiments/task-13-omni/checks/round5/missing-turns-1ee4b78346425942655788fc628da16150f87108c5eb62540a219d2ed47da1d0.jsonl) · [历史逐轮归因](../../../abra-experiments/task-13-omni/checks/round5/round4-thinking-1ef053729b1ce1656bf2319745b0e1395c39fef8dd1a81b65ef53262faa62b5a.json)

## 抽查与原件身份

按独立种子 `20261216` 分层抽查与补充异常个例，面板覆盖 158 个逻辑样本，其中 155 份有本轮原件、3 份为未派样本。每个分项至少有 3 份带 Run、Session、Task 身份的真实作答。下表保留判分或归因走不同路径的个例。[分层抽查面板](../../../abra-experiments/task-13-omni/checks/round5/audit-panel-fd72a708b14855aa9522f5bdeb6f7274367b70910adc7e4790536bed2f13ac51.json)

| 抽查类别 | case 摘要 · sample | Run / Session / Task |
|---|---|---|
| OfficeQA 正常回复缺思考 | 077c4f13e7ae · 1 | `cbe33e88-36a9-4b61-98a4-1913ad8af2e8` / `ses_01M9K6MXPV24VARCQ80V5GRDKW` / `run_01M9K6P1QEQM6MK2C3SCJQ3S4R` |
| AA 有效负分 | 62a29e8a489c · 1 | `77ddd18a-5c6b-402d-9419-a9ad4000f9e1` / `ses_01M9K9CMS6YJPCPYXRA0CXFY7M` / `run_01M9K9DJXXMEBS78QBNN99PKYB` |
| VQA 部分分归零 | 1c5d29d6dbf8 · 1 | `4ffa1220-dcad-45aa-97d2-4af5295311c7` / `ses_01M9K6EPMH5KY7XV6NQT7E6DAX` / `run_01M9K6FPQ9B1E9SCQMSAX7BC2Z` |
| 步限未交 | ce8d1c56a61d · 1 | `9b1f6a91-269f-4a11-b10e-f25dab620aae` / `ses_01M9K6T5TSWMXMAZDRJS2MFFEB` / `run_01M9K6V7RYP3A878YQTX6F1D53` |
| Workplace 原件复判 | ca1c79905296 · 1 | `1f983b35-f93b-4305-8d2f-0f73a9affb86` / `ses_01M9K855WN4J8RD3R133XCNW5Y` / `run_01M9K858M6PFSS1CVA78KPCPCT` |
| SWE 测试有效零分 | 836c150efb46 · 1 | `9bd484bb-c001-4da5-825b-796bc8b82cad` / `ses_01M9K92958HWAK14ZX21JVH647` / `run_01M9K93EMQFMRPHXTPPVFTC7Z3` |
| SWE 无测试执行 | 4bacf8aebc12 · 1 | `5d913ed9-4664-4c9c-a3e3-d96d44cffba3` / `ses_01M9K9RPWR43N0XQT5XTBVSX4W` / `run_01M9K9RV5WKBW1SP2FGW4QB75T` |

## 调度与恢复

北京时间 12 月 12 日 02:34:21 至 06:27:30 记录 1,393 个调度采样点和 871 次调配，超过 180 秒的观测缺口为 0。02:38:55 首次占满 **128 个作答保留槽**。按全部 1,306 份原件的实际作答起止时间重建，**重叠峰值为 122**（02:49:20）。811 道以首个模型请求为起点，495 道以 guest 初始化完成为起点。采样时可见 guest 或有待返模型请求的峰值为 126，单独等待模型响应的峰值为 120。独立裁判和容器验证上限各为 16，实占峰值分别为 13、16。作答与裁判共享服务的实占峰值为 139。模型服务未披露数值配额，归属核查所占并发也在同一账本扣除。[调度统计与峰值时间](../../../abra-experiments/task-13-omni/checks/round5/capacity/summary.json) · [额度版本与生效时间](../../../abra-experiments/task-13-omni/checks/round5/capacity/deployments.jsonl)

平台 case 状态的排队峰值为 128，显式 running 峰值为 0。原件重建的实际作答共 87.02 槽时。调度快照中的排队占用为 115.18 槽时，可见 guest 或待返请求 90.21 槽时，配对会话缺测累计 25.17 槽时。平台排队标志可与实际作答同时出现，例如最后一道 TMax 显示 queued 时已经有 68 组实发请求与回包。[末题运行中证据](../../../abra-experiments/task-13-omni/checks/round5/live-progress/e7b4f39da35937bd48e0c9439b1bca7a63a5e4aab1f9b74e6452e53391d8c45a.json) · [前缀与终态原件对账](../../../abra-experiments/task-13-omni/checks/round5/live-progress/finalized-8bb8815806ab5de3e798d4543809ac16e38722cad79250aa537e2e92158acdee.json)

按 128 槽计算，观察窗口共 497.38 槽时，实际保留 120.47，空闲 376.92。03:36:52 后待派题持续为零，直至结束产生 **359.10 空闲槽时，占全部空闲的 95.3%**。待派队列清空前的保留利用率为 86.6%，全窗为 24.2%。互斥调度标签累计为尾批或批次待就绪 371.18 槽时、跨批额度交接 2.65、路径待就绪 1.53、工具上限 1.08、平台清单回读 0.47、共享额度 0.01。零待派尾部是前一组时间的子区间。末题 113 次工具调用均有返回，其中 27 次超过或等于 60 秒，其等待并集为 163.71 分钟。最终实际作答在 06:27:06 结束，06:27:30 确认净需求、实际占用与账本扣账全部为零。[带时间戳的逐批调度](../../../abra-experiments/task-13-omni/checks/round5/capacity/events.jsonl) · [两项容器原件对账](../../../abra-experiments/task-13-omni/checks/round5/harbor-reconciliation-842133caebb83595e00408ee8ee7649fe3f07e53267ba988a94bc0b42a28ea67.json)

**两次影响收尾的恢复。** 科学批的 177 道题已就绪，但漏了初始容量文件。02:44:57 至 03:28:36 的控制器与调度记录显示，保留量未满的交集为 3.78 槽时，其中满足所有净额度约束的可派空闲为 0.73 槽时。按原清单、零占用和零回执补登记后，03:28:46 已实占 44 槽。另有两道 DeepSWE 独立验证首次提交未获确认。单 UUID 404 且账号全量分页查无该 Run 后，重建原请求、核对摘要并以同一 UUID 提交，最终 50 道均有有效分。4 道 Workplace 的工具参数遭执行前拒绝，独立 Gym 重放实际动作得 1 个满分、3 个零分，与首次奖励一致。全轮模型作答共 1,306 次，无重复采样。[科学批补登记](../../../abra-experiments/task-13-omni/round5-science/checks/capacity-initialized.json) · [验证固定 UUID 回执](../../../abra-experiments/task-13-omni/round5-deepswe/runs/82728d24-e12f-40a5-8e78-8d0b8a018111/) · [Workplace 原件回放](../../../abra-experiments/task-13-omni/round5-research/checks/workplace/)

## 用量与正式采样情景

1,306 份作答的平台账单全部与原件对齐，输入 1,565,710,672 tokens（其中缓存读取 1,519,922,176），输出 24,213,619 tokens。作答按平台 Session 的运行时长合计 93.61 槽时，独立容器验证 100 次、合计 4.09 槽时。独立裁判 475 次调用、输入 341,911、输出 315,865 tokens，累计 0.59 小时。平台 Session 槽时含平台运行开销，与前述 87.02 实际作答槽时的起止边界不同。原件发现客户端末响应重复 24 次、零用量轮 24 个，均有独立账单可对账。[平台用量与轨迹核对](../../../abra-experiments/task-13-omni/checks/round5/assessment-3e39d6a4ebb3df681fe8228e88f42fb69b229669df5b1538dbd6a5c72d1b5469.json)

下表按各来源本轮的作答用量、有效监督和严口径产量外推。全轨目标计提示、思考、工具与回答等整条序列，监督目标只计训练时参与损失计算的 token。表内输入已含缓存。作答与裁判分别计费。未锁定合同单价，保留可代入单价的实物量。其他 Teacher 的用量、通过率与时长须另行实测。[各来源成本、缓存与裁判明细](../../../abra-experiments/task-13-omni/checks/round5/cost-e755280b1e8242cb9a3629d2ac1dd0fe45777871912074a59a81fad39dd78834.json)

| 正式采样情景 | 计划题次 | 预计实跑 | 作答输入（十亿 tokens） | 作答输出（十亿 tokens） | 平台作答槽时 | 验证槽时 | 裁判小时 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 11 项公开正式全评 | 2,679 | 2,679 | 3.039 | 0.090 | 252.33 | 4.05 | 1.24 |
| 16 项等权 · 十亿全轨 tokens | 80,549 | 79,945 | 39.240 | 0.704 | 3,316.49 | 231.66 | 43.20 |
| 16 项等权 · 十亿监督 tokens | 192,052 | 190,611 | 93.559 | 1.678 | 7,907.42 | 552.35 | 103.01 |
| 按剩余新题容量加权 · 十亿全轨 tokens | 147,883 | 147,111 | 13.076 | 1.360 | 3,074.86 | 311.18 | 146.75 |
| 按剩余新题容量加权 · 十亿监督 tokens | 165,562 | 164,698 | 14.639 | 1.522 | 3,442.46 | 348.38 | 164.30 |

训练候选池共 521,957 题，扣除历史与本轮已选的不同题后剩 520,351 道新题。等权方案的十亿全轨目标在 Workplace、DR Web、DR Finance、InfographicVQA 四项超出剩余容量。十亿监督目标另在 TMax 和 DocVQA 超出余量。按剩余容量加权的两个情景均在逐池上限内，DR Finance 的新题权重为零。若允许 Teacher 对已用题重新作答，Finance 仍受完整池 100 道的限制。按现有新题池启动正式采样时，可采用剩余容量加权情景，并将来源许可和内容复核后的损耗计回实际预算。[逐池容量与缺口](../../../abra-experiments/task-13-omni/checks/round5/cost-e755280b1e8242cb9a3629d2ac1dd0fe45777871912074a59a81fad39dd78834.json)

## 运行与云资源核销

46 个实际提交的批次中，42 批完成整批导出与回读，4 批保留首次判分的隔离记录并导出部分结果。其中 4 个 Workplace 样本的独立复判已补入全轮索引，其余 3 个 SWE 判分未决。另有 1 个派发前被取代的就绪标记，未生成提交回执。完整原始轨迹留在 AgenticFS 原位置，轻量索引绑定来源摘要。46 批使用相同外层 SHA，各自的 `runtime.json` 固定本地评分和执行快照。[46 批运行身份与逐 UUID 回读](../../../abra-experiments/task-13-omni/checks/round5/resources-2026-12-11T22-29-45.275757+00-00.json) · [抽查与来源索引](../../../abra-experiments/task-13-omni/checks/round5/sample-index-aad2997921a0c656fccae0ba18654827d25b7d10e56594225154f32f8f19abfc.jsonl)

06:29:45 完成 555 个 Run 的终态与清理回读，包含 481 个作答 Run、73 个独立验证 Run 及 1 个零模型探针。1,407 个不同 Session 与 1,306 份作答、100 次独立验证及 1 个探针对应。账号其他在途 0，待核销 UUID 0。06:30:48 云端回读确认 FC 有 2 个既有受保护模板、0 个活跃沙盒。SWE/TMax 两仓保留初始 154 个标签与本轮 146 个有来源引用的长期标签（SWE 50，TMax 96）。新增未绑定标签、待核销临时资源、本机和中继暂存目录均为 0，本次删除调用为 0。调度器已停止。[最终平台资源](../../../abra-experiments/task-13-omni/checks/round5/resources-2026-12-11T22-29-45.275757+00-00.json) · [最终镜像归属与临时目录核销](../../../abra-experiments/task-13-omni/checks/round5/mirror-audit-2026-12-11T22-30-48.284193+00-00.json) · [FC 与 ACR 存量回读](../../../abra-experiments/task-13-omni/checks/cloud-2026-12-11T22-30-39.599159+00-00.json)

[需求](brief-round5.md) · [实施记录](plan-round5.md#第五轮实施记录) · [分项协议](datasets-round5.md) · [第四轮验收](report-round4.md)
