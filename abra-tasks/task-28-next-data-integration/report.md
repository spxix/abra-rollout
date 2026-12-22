# Task-28 下一版蒸馏数据集接入实测

## 八大类题量汇总

| 类别 | 数据集数 | 独立题量 | 含变体题量 |
|---|---:|---:|---:|
| 终端操作 | 3 | 187,840 | 187,849 |
| 检索 | 4 | 75,564 | 79,826 |
| 算法编程 | 3 | 21,583 | 21,583 |
| SWE 软件工程 | 3 | 5,457 | 5,457 |
| 指令与对话 | 3 | 1,214 | 1,421 |
| 科学 | 3 | 754 | 2,465 |
| 办公 | 3 | 446 | 622 |
| 数学 | 3 | 419 | 1,408 |
| **合计** | **25** | **293,277** | **300,631** |

## 25 个数据集明细

| 类别 | 数据集名称 | 数据集描述 | 独立题量 | 含变体题量 |
|---|---|---|---:|---:|
| 终端操作 | OpenThoughts-Agent-v1-RL | 执行 Shell 命令，处理文件并交付指定输出 | 43 | 52 |
| 终端操作 | Terminal-Lego-15k | 排查编译和链接错误，操作 Git 仓库、SQLite 数据库及工程环境 | 9,705 | 9,705 |
| 终端操作 | Nemotron-Terminal-Synthetic-Tasks | 在多文件环境中调试程序、处理和分析数据、完成科学计算 | 178,092 | 178,092 |
| 检索 | FinQA | 检索财报页面，从表格和正文中提取数据并计算财务指标 | 4,812 | 4,812 |
| 检索 | HotpotQA | 跨文档查找证据，串联多条事实回答问题 | 58,941 | 63,203 |
| 检索 | ORBIT-20K | 搜索和浏览网页快照，交叉核查事实 | 35 | 35 |
| 检索 | TAT-QA | 结合财务表格和相关段落推理，计算数值并确定单位和数量级 | 11,776 | 11,776 |
| 算法编程 | BigCodeBench | 按接口要求编写 Python 函数，组合使用多个软件库 | 409 | 409 |
| 算法编程 | KodCode-V1 | 编写算法与数据结构函数，处理边界输入 | 17,287 | 17,287 |
| 算法编程 | CodeContests⁺ HQ | 用 C++ 解决竞赛算法题，处理复杂输入输出和多种合法答案 | 3,887 | 3,887 |
| SWE 软件工程 | SWE-Gym-Verified | 根据真实项目的问题描述定位缺陷，提交修复补丁并检查回归 | 382 | 382 |
| SWE 软件工程 | SWE-smith | 在代码仓库中定位并修复人为引入的缺陷 | 4,928 | 4,928 |
| SWE 软件工程 | FeatureBench | 根据功能需求跨文件修改代码，恢复缺失功能并保持原有行为 | 147 | 147 |
| 指令与对话 | COLLIE-v1 | 按单轮指令编辑文本，同时满足内容与格式约束 | 739 | 912 |
| 指令与对话 | Multi-IF | 在中文多轮对话中遵循新增指令，保留仍然有效的约束 | 416 | 450 |
| 指令与对话 | SEQUOR | 在长对话中追踪多轮指令的新增、变更和撤销 | 59 | 59 |
| 科学 | ClassicalMechanicsV1 | 组合多条经典力学公式求解，换算单位并核对量纲 | 466 | 1,043 |
| 科学 | PhysReason | 结合物理图示和文字条件建立模型，完成多步推导与计算 | 277 | 277 |
| 科学 | ScienceWorld | 在交互式实验环境中操作器材、观察状态并完成实验目标 | 11 | 1,145 |
| 办公 | AppWorld | 调用多个应用的接口，查询、修改业务记录并完成跨应用任务 | 30 | 90 |
| 办公 | OfficeRL-500 | 编辑 Word 文档和 PowerPoint 演示文稿，交付原生文件 | 312 | 312 |
| 办公 | SheetCopilot | 编辑 Excel 工作簿中的单元格、透视表和图表 | 104 | 220 |
| 数学 | SAND-Math | 通过数学推理求出精确数值或等价表达式 | 349 | 349 |
| 数学 | MathConstruct | 构造满足多项数学条件的对象，验证构造是否符合要求 | 66 | 1,002 |
| 数学 | Geometry3K | 根据几何图中的已知关系推导边长、角度和三角函数值 | 4 | 57 |

<details>
<summary>接入记录</summary>

**25 个来源均已通过链路验收，正式预留为 0，未开始正式采集。** 可选[独立题 293,277 道](../../abra-experiments/task-28-next-data-integration/available/4586e6318b8c769187615d6d3d9830bab92d4ddf70def27d045fc3c94ef6ee87.json)或[含变体 300,631 道](../../abra-experiments/task-28-next-data-integration/available/6bdf99394d09bf9b013fdded038922d7f36300161fecc8c5f58d2af5b393080d.json)。两份题单重叠，按回执内的 `relative_path` 定位。后续分批按[选题说明](../../abra-experiments/task-28-next-data-integration/README.md)重新扣除正式预留。

原 22 项保留 105,376 道独立题、112,614 个实例。最初 12 项的独立题和全部变体材料摘要均保留。FinQA 恢复 4,097 题，ORBIT、ScienceWorld 沿用已有零分实跑。新增的三个替代来源贡献 187,901 道独立题、188,017 个实例。相对原 12 源，独立题增加 213,951 道，含变体增加 215,235 道。

## 逐源题量与验证结果

以每个来源的冻结题单为分母，按首份有效产物判分。已判 48/48 题，其中 36 题满分，整轨筛选后保留 34 条。作答、模型判分和整轨筛选均用 DeepSeek V4.1 Flash 1214。模型失分和整轨筛除不影响来源资格，也不扣正式题额。

表中实取按发布记录、任务目录或配置计。母题每组取一题，实例含保留的变体与换参。满分、已判和分母以整道任务计，多轮按整段计。K3 两列仅统计通过训练回读的轨迹。来源链接中的 `samples` 含每题的 case 摘要、sample 序号、Run、Session、Task、终止原因及得分。

| 分类 | 来源与逐题证据 | 实取 | 母题 | 实例 | 满分 / 已判 / 分母 | 入选 | K3 整轨 / 监督 tokens |
|---|---|---:|---:|---:|---:|---:|---:|
| 检索 | [FinQA](../../abra-experiments/task-28-next-data-integration/checks/finqa.outcomes.json) | 6,251 | 4,812 | 4,812 | 3 / 3 / 3 | 3 | 5,357 / 2,078 |
| 检索 | [HotpotQA](../../abra-experiments/task-28-next-data-integration/checks/hotpot.outcomes.json) | 90,447 | 58,941 | 63,203 | 1 / 3 / 3 | 1 | 4,081 / 3,037 |
| 检索 | [ORBIT-20K](../../abra-experiments/task-28-next-data-integration/checks/orbit.outcomes.json) | 20,147 | 35 | 35 | 0 / 1 / 1 | 0 | 0 / 0 |
| 检索 | [TAT-QA](../../abra-experiments/task-28-next-data-integration/checks/tatqa.outcomes.json) | 13,215 | 11,776 | 11,776 | 1 / 1 / 1 | 1 | 2,993 / 766 |
| 科学 | [ClassicalMechanicsV1](../../abra-experiments/task-28-next-data-integration/checks/mechanics.outcomes.json) | 1,335 | 466 | 1,043 | 3 / 3 / 3 | 3 | 8,601 / 7,575 |
| 科学 | [PhysReason](../../abra-experiments/task-28-next-data-integration/checks/phys.outcomes.json) | 1,200 | 277 | 277 | 3 / 3 / 3 | 3 | 34,465 / 32,381 |
| 科学 | [ScienceWorld](../../abra-experiments/task-28-next-data-integration/checks/scienceworld.outcomes.json) | 1,464 | 11 | 1,145 | 0 / 3 / 3 | 0 | 0 / 0 |
| 数学 | [SAND-Math](../../abra-experiments/task-28-next-data-integration/checks/sand_math.outcomes.json) | 500 | 349 | 349 | 3 / 3 / 3 | 3 | 6,236 / 5,736 |
| 数学 | [MathConstruct](../../abra-experiments/task-28-next-data-integration/checks/mathconstruct.outcomes.json) | 121 | 66 | 1,002 | 3 / 3 / 3 | 3 | 29,481 / 28,960 |
| 数学 | [Geometry3K](../../abra-experiments/task-28-next-data-integration/checks/geometry.outcomes.json) | 2,101 | 4 | 57 | 1 / 1 / 1 | 1 | 1,196 / 633 |
| 指令与对话 | [COLLIE-v1](../../abra-experiments/task-28-next-data-integration/checks/collie.outcomes.json) | 2,080 | 739 | 912 | 2 / 3 / 3 | 2 | 1,080 / 849 |
| 指令与对话 | [Multi-IF](../../abra-experiments/task-28-next-data-integration/checks/multi_if.outcomes.json) | 4,501 | 416 | 450 | 1 / 1 / 1 | 1 | 1,846 / 1,396 |
| 指令与对话 | [SEQUOR](../../abra-experiments/task-28-next-data-integration/checks/sequor.outcomes.json) | 200 | 59 | 59 | 0 / 1 / 1 | 0 | 0 / 0 |
| 算法编程 | [BigCodeBench](../../abra-experiments/task-28-next-data-integration/checks/bigcode.outcomes.json) | 1,140 | 409 | 409 | 2 / 3 / 3 | 2 | 2,175 / 1,296 |
| 算法编程 | [KodCode-V1](../../abra-experiments/task-28-next-data-integration/checks/kodcode.outcomes.json) | 484,097 | 17,287 | 17,287 | 3 / 3 / 3 | 3 | 6,275 / 4,941 |
| 算法编程 | [CodeContests⁺ HQ](../../abra-experiments/task-28-next-data-integration/checks/contests.outcomes.json) | 11,690 | 3,887 | 3,887 | 1 / 1 / 1 | 1 | 1,245 / 788 |
| 终端 | [OpenThoughts-Agent-v1-RL](../../abra-experiments/task-28-next-data-integration/checks/openthoughts.outcomes.json) | 728 | 43 | 52 | 3 / 3 / 3 | 3 | 10,407 / 7,997 |
| 终端 | [Terminal-Lego-15k](../../abra-experiments/task-28-next-data-integration/checks/lego.outcomes.json) | 15,048 | 9,705 | 9,705 | 1 / 1 / 1 | 1 | 5,002 / 2,790 |
| 终端 | [Nemotron-Terminal-Synthetic-Tasks](../../abra-experiments/task-28-next-data-integration/checks/nemotron.outcomes.json) | 254,702 | 178,092 | 178,092 | 0 / 1 / 1 | 0 | 0 / 0 |
| 办公 | [AppWorld](../../abra-experiments/task-28-next-data-integration/checks/appworld.outcomes.json) | 90 | 30 | 90 | 2 / 2 / 2 | 2 | 24,134 / 9,061 |
| 办公 | [OfficeRL-500](../../abra-experiments/task-28-next-data-integration/checks/office_rl.outcomes.json) | 525 | 312 | 312 | 1 / 1 / 1 | 0 | 0 / 0 |
| 办公 | [SheetCopilot](../../abra-experiments/task-28-next-data-integration/checks/sheetcopilot.outcomes.json) | 221 | 104 | 220 | 0 / 1 / 1 | 0 | 0 / 0 |
| SWE | [SWE-Gym-Verified](../../abra-experiments/task-28-next-data-integration/checks/swe_gym.outcomes.json) | 1,087 | 382 | 382 | 1 / 1 / 1 | 1 | 26,592 / 5,974 |
| SWE | [SWE-smith](../../abra-experiments/task-28-next-data-integration/checks/smith.outcomes.json) | 50,137 | 4,928 | 4,928 | 1 / 1 / 1 | 0 | 0 / 0 |
| SWE | [FeatureBench](../../abra-experiments/task-28-next-data-integration/checks/feature.outcomes.json) | 200 | 147 | 147 | 0 / 1 / 1 | 0 | 0 / 0 |
| **合计** | **25 项** | — | **293,277** | **300,631** | **36 / 48 / 48** | **34** | **171,166 / 116,258** |

**12 题未获满分，另有 2 条满分轨迹被筛除。** 约束未满足 2 题，末答错误 3 题，代码或终端测试失败 3 题，环境目标未达成 3 题，工作簿未通过 1 题。全部保留首次结果，未决 0 题。OfficeRL-500、SWE-smith 各 1 条被整轨筛选排除。

## 八类来源的覆盖与限制

相对[现版采集](../task-16-general-rollout/report.md)，可优先组合已有入选轨迹的来源，补足提交补丁、编译特判、财报检索与连续对话。其余来源仍可选题。小批尚未得到的示范留待正式教师验证，不能据此推算正式入选率。

| 类别 | 已验证的示范与组合 | 尚缺的证据 |
|---|---|---|
| 数学 | SAND-Math 的末答判等、MathConstruct 的构造和 Geometry3K 的图形推导可互补 | 开放证明与最优性验证 |
| 检索 | FinQA 与 TAT-QA 增加财务计算，HotpotQA 补多跳检索 | ORBIT 的网页交叉核查成功示范 |
| 科学 | 力学公式和 PhysReason 图文推理均有入选轨迹 | ScienceWorld 达成完整交互目标的示范 |
| 指令与对话 | COLLIE 的单轮约束与 Multi-IF 的三轮执行可组合 | SEQUOR 长对话全部约束同时满足的示范 |
| 算法编程 | BigCodeBench 与 KodCode 补函数实现，CodeContests⁺ HQ 补 C++ 编译与特判 | 其他编译工具链及未取回的完整测试分片 |
| 终端 | OpenThoughts 的命令交付与 Terminal-Lego 的编译操作可组合 | Nemotron 复杂调试的成功示范 |
| 办公 | AppWorld 有应用状态变更示范，OfficeRL 与 SheetCopilot 已支持原生文件 | 后两项通过整轨筛选的示范 |
| SWE | SWE-Gym 已取得含 Git 提交的入选轨迹，SWE-smith 与 FeatureBench 分别覆盖修复与功能恢复 | 后两项的入选轨迹及更多项目的镜像兼容性 |

### 数学

- **MathConstruct** 的论文有 126 个母题，锁定版本有 [121 个非备份配置](../../abra-experiments/task-28-next-data-integration/checks/full/mathconstruct.scope.json)，119 个符合赛事文件名年份和出处要求。全量核对原题及发布方主实验、消融和长度实验的参数集合。沿用首轮已完成的原解、另一可行构造、单处修改造成的性质违反、错误格式四项对照。[91 个母题](../../abra-experiments/task-28-next-data-integration/checks/full/mathconstruct_parameters.publisher.json)至少有一组参数通过，排除要求证明、穷举或最优性判断的构造后有 70 组。数值参考与评测窗口重合的 103 个实例均已排除，另有干净实例的组保留。最终 [66 组共 1,002 题](../../abra-experiments/task-28-next-data-integration/checks/full/mathconstruct.families.json)，含 61 道原始参数题、941 道换参题。新增分数、实数和嵌套对象支持，[三套判分包](../../abra-experiments/task-28-next-data-integration/checks/full/mathconstruct.bound.json)均经框架独立回放。31 个换参对照超时、两道原解公式解析失败，均未据此放行。
- **Geometry3K** 用 InterGPS train 的 2,101 题，去掉选项，复核通过图像比对的 1,361 幅原图。按[图形谓词](../../abra-experiments/task-28-next-data-integration/checks/full/geometry.scope.json)找到求斜边 18、直角边 13、内角 1、三角函数比例 25 题。按四种推导结构保守合并，全部 57 个图题保存在含变体视图。逐题校验点位、数值和等式，[57 个等价解通过、449 个错误对照被拒](../../abra-experiments/task-28-next-data-integration/checks/full/geometry.certificates.json)。未验证任意几何证明。
- **SAND-Math** 的 500 题经可解析性与隔离检查留 409 题，整数和非整数末答均参与 [Math-Verify 0.9.0 对照](../../abra-experiments/task-28-next-data-integration/checks/full/sand_math.publisher.json)，362 题通过，去重后 349 题。只检验末答，不能据此推断作答过程发生了换法。

### 检索

- **HotpotQA** 把 v1 distractor 每题的 10 篇材料改成题内只读检索。90,447 题经[首次筛查](../../abra-experiments/task-28-next-data-integration/checks/full/hotpot.screen.json)留 65,279 题，另按原文桥接关系和答案唯一性[补回 46 题](../../abra-experiments/task-28-next-data-integration/checks/full/hotpot_literal.screen.json)。共 65,325 题通过官方联合评分和本地对照。以支持文章对分组，问题及支持句组合均不同的 4,262 道作为变体，剩余 2,122 条重复或组间冲突记录排除。小批共搜索 16 次、翻页 16 次，1 题同时通过答案和证据精确匹配，另两题答案不符。
- **FinQA** 的 5,508 道可核验程序题按问题去重，保留 [4,812 题](../../abra-experiments/task-28-next-data-integration/checks/full/finqa.json)。仍合并 696 道同题或同形记录，取消同报告限额。三次实跑均有检索、翻页，末答均正确。
- **ORBIT-20K** 使用冻结网页，未验证开放互联网。20,147 条中，13,071 条缺所引用页面，另有核验或种子重合、清单不全、页面及问题风险等[排除项](../../abra-experiments/task-28-next-data-integration/checks/full/orbit.screen.json)。1,593 份原解参加[逐事实复核](../../abra-experiments/task-28-next-data-integration/checks/full/orbit.verdicts.json)，36 份全过，去掉 1 份共用种子或页面的记录。裁判三次未给出有效判决的 2 份已含在排除数中。实跑 1 题，7 次搜索、4 次翻页，末答和两个核查点均未通过。35 题全部可选。
- **TAT-QA** 的 13,215 道 train 问题通过初筛 12,874 道，源内合并 1,083 道，跨源排除 15 道。沿用[原始表格、段落与官方尺度评分](../../abra-experiments/task-28-next-data-integration/checks/tatqa.controls.json)，实跑精确匹配、F1 和尺度均为 1。两项财报源共 16,588 题，均取消财报专项隔离与归组。

### 科学

- **ClassicalMechanicsV1** 的 1,335 题中，双公式或三公式层 1,075 题。排除程序、内容、单位与量级问题后，[1,043 道参考程序](../../abra-experiments/task-28-next-data-integration/checks/full/mechanics.units.json)可重复复算。逐题检查等价单位、错量纲、1% 偏差、空答和非有限值。按公式组合归并为 466 组。小批 3 题通过，仅 1 题调用 Python。
- **PhysReason** 的 1,200 道中取中等和困难 600 道，单图 501 道、无图或多图 99 道。[单图](../../abra-experiments/task-28-next-data-integration/checks/full/phys.scope.json)保留 467 道，[其余](../../abra-experiments/task-28-next-data-integration/checks/full/phys.extra.json)保留 87 道进入原解判分。图题要求图片不可替代，纯文本题要求条件自足。[554 题判分](../../abra-experiments/task-28-next-data-integration/checks/full/phys.verdicts.json)通过 277 题，其中无图 47、单图 222、两图 5、三图 2、四图 1，已逐种验证输入。排除数含 1 个裁判三次无有效判决的实例。实跑 3 道单图题共 7 个分问通过，均未检出推导错误。
- **ScienceWorld** 1.2.3 实取目标 11 类 [1,464 个 train 初态](../../abra-experiments/task-28-next-data-integration/checks/full/scienceworld.publisher.json)。全部分片按初态重置并两次重放同版标准路径。319 个未满足一致回放及终态满分条件，另有 1,145 个通过[满分、空操作与跨任务错配对照](../../abra-experiments/task-28-next-data-integration/checks/full/scienceworld.replay.json)。隔离后保留 11 类全部 1,145 个合格初态。原 9 个初态有 1 个未派发实例未能复现，保留原始字节供旧索引回放，新索引已排除该例。小批[调用工具 45 次](../../abra-experiments/task-28-next-data-integration/checks/scienceworld.trace.json)共 167 次状态转移，终态分为 −100、33、−100，均未达到 100。全部合格初态可选。

### 指令与对话

**COLLIE-v1** 排除单词级 205 题，10 类共 1,875 题，原文通过 1,323 题，[错位等反例可区分](../../abra-experiments/task-28-next-data-integration/checks/collie.publisher.json)的有 1,220 题，隔离后 1,203 题。合并同模板和重复条件保留 739 组及 173 个约束变体。实跑 2 题整段满足，1 题违反约束。多轮保持和撤销规则仍缺真实用户后续轮次。

**Multi-IF 与 SEQUOR** 共用真实用户消息追加。前者 454 条中文记录中保留 450 段、416 个不同首问，实跑 3 轮全部满足。后者保留 59 段完整 Everything 对话，实跑 [50 轮](../../abra-experiments/task-28-next-data-integration/checks/sequor.trace.json)共核对 1,225 次历史思考回传，47 轮满足要求，整段记 0。SEQUOR 按发布规则逐约束裁判，裁判也使用本轮 1214，不能与使用其他裁判的榜单直接比较。

### 算法编程

- **BigCodeBench** 1,140 条 Complete 题经内容及依赖检查，支持标准库及 NumPy、Pandas 等常用库 221 条，额外科学库 436 条。隔离后分别测试 217、429 条，[常用依赖](../../abra-experiments/task-28-next-data-integration/checks/full/bigcode.offline.json)通过 208 条，[科学依赖](../../abra-experiments/task-28-next-data-integration/checks/full/bigcode_extra.publisher.json)通过 201 条。保留官方函数测试、空实现和错误实现对照。小批 2 题通过，1 题函数测试失败。
- **KodCode-V1** 从 484,097 条取 Algorithm 和 Data_Structure 的 64,249 条。检查明确单入口函数 33,028 条、含辅助函数 2,383 条，隔离后 34,685 条用独立 pytest 回放标准解、空实现和错误实现，31,034 条通过。[回查原始指令](../../abra-experiments/task-28-next-data-integration/checks/full/kodcode.origins.json)排除 375 条，合并 13,372 条同源、相同接口测试或等价实现后剩 17,287 条。3 题实跑通过。两项编程题的测试均发生在归档后，未观察到作答阶段自主复测。
- **CodeContests⁺ HQ** 全量扫描 5× 的 11,690 道，5,933 道符合 HQ 定义，4,094 道通过通用检查，合并 207 道后留 3,887 道。GNU++17 编译并调用题目自带的 testlib 检查器，实跑通过全部 37 个测试。[正反程序与特判对照](../../abra-experiments/task-28-next-data-integration/checks/contests.controls.json)覆盖代表项。完整大分片按选题获取，未逐题下载执行。

### 终端操作

- **OpenThoughts-Agent-v1-RL** 的 728 个发布包按字节比较输出文件，未附 pytest。82 个命令在现有只读工具范围内，55 个有可追溯的种子和输出。[独立对照](../../abra-experiments/task-28-next-data-integration/checks/full/openthoughts.publisher.json)通过 53 个，隔离后保留 43 组、52 个环境。小批分别调用 2、2、3 次命令，交付均精确通过。适用范围限命令与文件交付。
- **Terminal-Lego-15k** 的[转换包](../../abra-experiments/task-28-next-data-integration/sources/lego/data.json)共 15,048 个目录，全部进入核查。按[来源排除表、环境与通用筛查](../../abra-experiments/task-28-next-data-integration/checks/full/lego.screen.json)保留 9,705 题，其中编译 721、Git 538、SQLite 368。未按测试数或标准解筛选。Git 判分改用作答文件属主，三个[正例](../../abra-experiments/task-28-next-data-integration/checks/full/lego.controls.json)分别通过 12、12、7 项测试，空操作均未通过。模型用 5 次工具完成编译样本，通过 12/12。
- **Nemotron-Terminal-Synthetic-Tasks** 的 [9 个包](../../abra-experiments/task-28-next-data-integration/checks/nemotron.inventory.json)共 254,702 题。包括 easy 44,969、两个 medium 分片 159,004 和 44,745、混合类 5,984。保留 178,092 道，覆盖调试、文件操作、数据处理、数据科学和科学计算。安全类包、材料风险、不可用测试依赖等按[逐项记录](../../abra-experiments/task-28-next-data-integration/checks/full/nemotron.screen.json)扣除。调试样本对照为 6/6 和 0/6。历史命令只用于对照。实跑使用 53 次工具，官方测试通过 2/7。

这两项与 SheetCopilot 共用[一份 Ubuntu 24.04 镜像](../../abra-experiments/task-28-next-data-integration/checks/images/ubuntu.bound.json)。按题注入初始文件。正式选题时，Terminal-Lego 优先编译、Git 和 SQLite，Nemotron 优先混合任务与中等难度任务。各类不设题量上限。终端在模型结束后注入未改写的测试，保留[发布方的离线准备步骤](../../abra-experiments/task-28-next-data-integration/checks/lego.setup.json)，以 pytest 退出状态判分。依赖以预装包替代在线安装。缺少依赖、镜像不可用和测试收集失败仍可能出现在未执行的实例中，须单列复核。

### 办公

- **AppWorld** 使用完整 train，30 个场景各 3 个任务。[88 个初态](../../abra-experiments/task-28-next-data-integration/checks/full/appworld.publisher.json)和[另 2 个初态](../../abra-experiments/task-28-next-data-integration/checks/full/appworld.payments.publisher.json)均通过官方应用引擎、标准解和空操作对照。后两项的敏感词仅出现在模拟支付元数据中，题面和测试复核通过，全部原始字节仍参与隔离。小批 2 题通过。
- **OfficeRL-500** 实取 525 道，Word 与 PowerPoint 的 350 道候选通过隔离 312 道。按[原生文件与规则组](../../abra-experiments/task-28-next-data-integration/checks/office_rl.controls.json)判分，LibreOffice 验证渲染。实跑调用 46 次工具，交付通过 1/1 组。按冻结的上下文预算复核请求后复判同一交付，无模型重采。整轨筛选标记 `GAME`，未入选。
- **SheetCopilot** 核对 [221 题、28 本初始工作簿、390 份 v2 参考稿](../../abra-experiments/task-28-next-data-integration/checks/sheetcopilot.inventory.json)。仅 1 题命中通用选择或歧义门禁，保留 220 题，包括单元格 149、透视表 41、图表 30。[三类对照](../../abra-experiments/task-28-next-data-integration/checks/sheetcopilot.controls.json)均能区分参考稿、原件和空交付。实跑使用 10 次工具，原生 XLSX 经两个参考稿判为 0，判分无错误。直接使用官方 Linux 评分器，保留其对原件、公式缓存和重算差异的判决，不增加公式或旁项检查。

### SWE

- **SWE-Gym-Verified** 从 419 道严格且 Clean 候选起筛。发布方允许回归清单为空，重新纳入 [35 道](../../abra-experiments/task-28-next-data-integration/checks/full/swe_gym_extra.screen.json)，另 2 道命中通用门禁。实跑目标测试 3/3、回归 315/315。
- **SWE-smith** 的 Procedural 和 LM Rewrite 共 19,814 条，14,550 条缺题干。经通用检查留 4,928 条。代表镜像原始 HEAD 与数据字段不同，按实际镜像摘要和注错后的干净提交固定基线。[反向修复、空补丁及改测试对照](../../abra-experiments/task-28-next-data-integration/checks/smith.controls.json)可区分。实跑目标测试 1/1、回归 918/918，整轨筛选标记 `GAME`，未入选。
- **FeatureBench** 从 200 条中排除 fastapi 同仓 2 条。其余 33 条缺构造故障所需的移除补丁和回归清单，另 18 条因通用检查排除，保留 147 条。实跑目标测试 0/1、回归 5/5。

三个来源均按单一干净提交提取已提交的修改，在独立客体中恢复测试并调用发布方判分函数。测试启动与结果采集适配离线 pytest 环境。镜像按选题同步。

**FeatureBench 的验证范围。** 两次使用原始镜像的环境检查都在创建时中断，模型调用为 0。仅对代表实例 Sphinx 制作[精简镜像](../../abra-experiments/task-28-next-data-integration/checks/images/feature.cpu.json)，保留工作树与 Python 测试环境，去除缓存、重复仓库和无关 GPU 依赖。压缩层合计 1.83 GB。[补丁核查](../../abra-experiments/task-28-next-data-integration/checks/feature.mask.json)发现 59 份功能移除补丁也修改了隐藏测试。作答前只对可见文件应用移除补丁，固定实际签出的受跟踪文件。[单提交检查](../../abra-experiments/task-28-next-data-integration/checks/feature.baseline.json)和[原解、空操作、改测试对照](../../abra-experiments/task-28-next-data-integration/checks/feature.controls.json)均通过。模型调用 170 次工具，首次交付判为 `tests_failed`。其他项目仍可能遇到大镜像和离线依赖问题。

## 证据与运行边界

**题源隔离。** [评测母表](../../abra-experiments/task-28-next-data-integration/checks/evaluation.json)含 6,351 条记录、91 个受保护仓库和 30 组长文材料，提取 826,207 个题文窗口和 6,439,218 个长文窗口。[旧池比对](../../abra-experiments/task-28-next-data-integration/checks/historical.json)覆盖 12 池、16 分项、588,766 条记录。规范化后按连续 13 词或中日韩 13 字及长文窗口筛查题面、参考、原图关联材料和环境，另查图像、仓库、改写、披露文件、原始代码及初态关系。分块复扫及历史预留对账后按材料摘要发布，逐源证据见[全量检查目录](../../abra-experiments/task-28-next-data-integration/checks/full/)。

**验证账本。** [28 份初始化记录](../../abra-experiments/task-28-next-data-integration/checks/full/validation.json)共 53 条，覆盖 48 道不同的验证题。Multi-IF 和 SEQUOR 在首次启动中被首轮结束事件提前关闭，保留原回执，用更正后的[外层提交](../../abra-experiments/task-28-next-data-integration/gateway/history.json)恢复同一题单。训练入选按 K3 监督边界、思考回传、工具配对和 whole-v1.1 单独审核。

**故障处理。** [AppWorld 首次请求](../../abra-experiments/task-28-next-data-integration/checks/7b7dc150-2d46-4553-a888-95d5d01389b7.incident.json)的所有 12 次 HTTP 尝试均返回 503，四轮错误占位，没有有效回答或工具动作。核对空回答摘要、终态和[网关恢复对照](../../abra-experiments/task-28-next-data-integration/checks/gateway-recovery.json)后，按同一清单续跑。原包保留，单独记录[失败归档释放](../../abra-experiments/task-28-next-data-integration/outage.py)。[OpenThoughts 首次初始化](../../abra-experiments/task-28-next-data-integration/checks/openthoughts.startup.json)在镜像用户 1001 创建工作区时权限不足，模型及工具调用均为 0。恢复时仅更改初始化身份，受限命令仍以 65534 执行。[前后对照](../../abra-experiments/task-28-next-data-integration/guest_recovery.py)验证输入差异，三题顺序和清单摘要保持原值。两次无效尝试均单列，未加到首份有效作答的耗时或分母中。

**正式题单。** [全量库存](../../abra-experiments/task-28-next-data-integration/checks/full/inventory.json)、[逐来源覆盖](../../abra-experiments/task-28-next-data-integration/checks/full/coverage.json)及[双索引核验](../../abra-experiments/task-28-next-data-integration/checks/full/selection.json)按材料摘要对账。使用临时账本核查初始化覆盖和二次正式预留拦截。样本来自验证教师和项目工具环境，统计只反映接入链路，不能用作公开榜单成绩。

**平台与资源核销。** [eval-pre 逐项回查](../../abra-experiments/task-28-next-data-integration/checks/operations-470eb6cf4aa5.json)截至 2026-12-21T19:30:56.247751+00:00 覆盖 207 个自有 Run，206 个 `COMPLETED`、1 个 `FAILED`。其中网关对照 6 个、环境和判分对照 134 个、验证作答 52 个、独立判分 15 个。失败的 1 个是基线网关请求头配置被拒。另有 3 个 UUID 查询确认未受理，拆包后完成对照。平台终态和题目判分分开核对。验证分片已退役，分配归零，7 个任务镜像标签回读摘要匹配。共享实例快照共 0 个。清除[已核实归属的临时镜像缓存](../../abra-experiments/task-28-next-data-integration/checks/images/feature.cache.json) 11.16 GB，未删除云端镜像标签或共享资源。

**并发观测。** 按各分片相邻观测的时长加权，作答与判分分别预留 802.9 和 235.8 槽秒，队列观测 695.5 槽秒，可见运行 890.4 槽秒。作答可派发余量中，尾批无后续题 1,319.6 槽秒，共享额度约束 0.0 槽秒，就绪待派 0.0 槽秒。观测间隔过长缺测 7,539.8 分片秒，队列缺测 343.2 分片秒，轨迹缺测 97.1 槽秒，另有 5.0 分片秒无轨迹采样。不同观测口径可能重叠。通用框架 152 项单元测试均通过。

### 实跑抽查

逐源表中的 25 份回执保留全部样本身份和复判记录。下表用 case 摘要前 12 位定位本轮追加及最后完成的验证样本。

| 来源 | case / sample | Session ID | Task ID | 判分 |
|---|---|---|---|---|
| [Terminal-Lego](../../abra-experiments/task-28-next-data-integration/checks/lego.outcomes.json) | `f7017783ba61` / 1 | `ses_01MACY2QJ8KQ0V7FQZ78ZZDHSA` | `run_01MACY2VRND0T90B5NRRTZ35KZ` | 1 |
| [Nemotron](../../abra-experiments/task-28-next-data-integration/checks/nemotron.outcomes.json) | `540e206de011` / 1 | `ses_01MACY2VNFDKCSK2Z429841KZH` | `run_01MACY3008Q66ETC85V4X8H6SA` | 0 |
| [SheetCopilot](../../abra-experiments/task-28-next-data-integration/checks/sheetcopilot.outcomes.json) | `b8e433f8de99` / 1 | `ses_01MACXM27HGDWG92KEFEJPF7A9` | `run_01MACXM6J22VZ5ANRJW01EKSQQ` | 0 |
| [FeatureBench](../../abra-experiments/task-28-next-data-integration/checks/feature.outcomes.json) | `ea15e894d07c` / 1 | `ses_01MAD08K2GH3KWNR27SKSQVTYM` | `run_01MAD08QC43DTM7GAS2Q1GGV1S` | 0 |

</details>
