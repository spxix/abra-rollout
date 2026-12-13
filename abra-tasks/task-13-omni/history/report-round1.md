# Task-13 首轮验收档案

以下结论、挂起清单、版本和资源状态仅适用于首轮批次。当前要求见[任务需求](../brief.md)。

## 首轮历史验收


[逐数据集人工核验清单](datasets-round1.md)按来源说明清洗、适配、实测困难、处理经过和恢复条件。

**兼容范围通过 G0–G4 验收。** 12 项公开评测中 11 项贯通，10 组训练源中 9 组至少一条路径贯通。Terminal-Bench、DeepCoder 及部分语言和切分挂起。全量清洗后保留 576,846 条候选。DeepSeek 评测 12 题、训练 24 题，另用 Kimi 切换验证 2 题。38/38 条均按固定分母结算、导出并与 AgenticFS 原件核对。其中 HLE 文本截断和 dr-tulu2 Science 空答直接计零，未调用对应内容裁判。

建议下一轮仅使用已准入的路径。逐题容器的通过范围限于完成定标的代表环境。候选池还需逐题满足镜像、测试与隔离条件。此次只验证链路，样本按覆盖需求选取，分数不用于模型排名。未启动正式 Teacher 刷轨、事后轨迹清洗或 SFT 合版。

### 公开评测

主模型为 `deepseek-v4.1-flash-1017`，使用 max 思考。需要模型裁判时另发温度 0 的请求。每题一次有效作答，11 项共 12 题，均已判分和导出。各行固定分母见表，AA 使用有符号净分。不同协议的分数不相加。

| 评测 | 固定题数 | 首次结果 |
|---|---:|---|
| ArXivMath、Apex | 各 1 | 均正确 |
| HLE-Diamond | 2 | 0/2，一题判错，一题长度截断。覆盖文本和原图 |
| AA-OmniScience | 1 | A/B/C/D 分别为 0/1/0/0，净分 −1 |
| IFBench | 1 | Loose 和 Strict 均为 1/1 |
| AA-LCR v1.1 | 1 | 1/1，按原序拼接全部文档，实发输入 93,961 token |
| MMMU-Pro | 1 | 1/1，原图字节核对一致 |
| OfficeQA | 1 | 容差 1% 和零容差均为 0/1 |
| AutomationBench | 1 | 0/1，达到 50 步上限后按状态产物判错 |
| DeepSWE | 1 | 1/1，原补丁在独立环境通过测试 |
| BrowseComp-Plus | 1 | 1/1，保留中途上下文超限及平台子任务失败记录 |

BrowseComp 首个 Run 在模型调用前拒绝空系统附件。改用单换行占位，题面、工具、参考和镜像不变。修正批第 14 轮超出上下文，Pi 压缩历史后继续至第 26 轮。平台仍将子任务标为失败。[逐轮复核](../../../abra-experiments/task-13-omni/checks/context-replay.json)用锁定 Pi 重建实际预算、上下文和历史思考回传，确认唯一完整终答，沿原归档判分。消费轨迹时保留压缩边界和中间错误。常规审计仍隔离此类差异。

与公开榜比较时需考虑单次选样、模型裁判、沙盒工具与资源限制。BrowseComp 使用冻结语料和本地索引。MMMU-Pro 使用逐题实际选项范围，无法提取时计零，取消上游随机猜测。OfficeQA 和 Automation 的多轮输入峰值分别为 277,995 和 208,354 token。[首轮协议、锁定版本和偏差](datasets-round1.md)列出各项依据。

### 训练路径与挂起建议

| 训练路径 | 固定题数 | 首次结果与适用范围 |
|---|---:|---|
| DeepMath、开放科学简答 | 各 1 | 分别通过符号等价与绑定参考的裁判 |
| SWE-smith | 4 | Go、JavaScript、Python、Rust 各 1/1。对照验证历史清除、隐藏测试恢复及干扰隔离 |
| UltraTerminal hard 的 mimo_code | 1 | 0/1，补丁未通过官方测试。独立回放的标准解和空解分别得 1 和 0 |
| Workplace | 2 | 训练、验证各 1/1。核对允许的工具、动作重放和官方状态比较 |
| dr-tulu2 | 3 | Web 和 Finance 均正确。Science 用尽作答预算，空答计零。科学量表另有正负对照，未获得可评分的真实长答 |
| Nemotron 指令、IFEvalG | 各 1 | 前者约束未通过，后者通过 |
| Structured | 5 | JSON、TOML 通过，XML、YAML、CSV 校验失败。五格式各一次 |
| Arena | 1 | 1/1，按开放写作协议检查正常结束和非空正文，分数只表示完成 |
| FineVision | 4 | 四切分各 1/1。源图、作答附件与客户端构造的裁判请求图像一致 |

建议保留正常失分，按首次结果计入分母。以下项目不进入当前可执行清单。[挂起清单](../../../abra-experiments/task-13-omni/shelved_datasets.json)逐项链接实测证据。

- Terminal-Bench 和 UltraTerminal 的 331 条原地判分候选缺少可靠隔离。现场探针显示 root 可改判分依赖，降权后工作目录不可写。无通过门禁的原地环境，未实测容器存续期复判。
- UltraTerminal 另有 232 条需交接非补丁产物。当前只验证了 215 条补丁类候选中的代表题。knowledge_work、cyber 均未获明确训练准入，未进入候选池。
- SWE-smith 的 C++ 三个候选仓缺少目标测试文件映射，Java 两仓均无法离线解析 Gradle 依赖。
- DeepCoder 两类接口已验材料。本机 Docker 接受 2 GiB 限额后仍允许 3 GiB 分配，暂停不受信任代码执行。恢复前需在可执行限额的环境重做资源对照。
- Structured 按 o200k_base 对原始输入和留存池计数，均无 32K–128K 样本。保留五种格式，长文档覆盖缺口单列。

### 冻结与去重

[公开及内部母表](../../../abra-experiments/task-13-omni/data/blacklist.json)全部参与屏蔽。固定种子 20261208 从 MMMU-Pro、BrowseComp、Automation 分别抽 300、150、120 题，供本次冒烟选题和后续评测。去重仍使用完整的 1,730、830、600 题。内部另含 GPQA、AIME、HMMT、SWE-bench Pro 和 OfficeQA Pro v2。

[数据交付核验](../../../abra-experiments/task-13-omni/data/delivery.json)记录源文件、计数、各轮剔除与摘要。统一规整文本，比较连续 13 词及含中日韩文字的连续 13 字窗口，额外复扫 AA-LCR 保序全文。跨模态检查使用文字题干和选项。零命中按这些规则解释，不覆盖图像语义相似。补筛剔除了 LaTeX 等异构选项、歧义标答及敏感主题，可能同时排除可用题。最终池针对全部母表和保序文档复扫零命中，选择题及桶 4 工具定义按规则复查零残留。SWE-smith 与 DeepSWE 的 91 仓、UltraTerminal 与 Terminal-Bench 的 89 个任务 ID 分别零交集。初筛池保留供历史批复现，后续使用 `.private/task-13-omni/pools/clean/`。

27 个上游仓库共 1,482 个文件、43,147,603,112 字节已按摘要核验。24 道训练样本与最终池逐行一致。十组训练源按实际适配器列为十二行。初筛含事前准入、全量黑名单和 AA-LCR 全文剔除，Arena 另含模型预筛。最终列是补筛后可供选题的母题数，执行门禁另按上表及挂起清单判断。

| 来源 | 原始 | 初筛留存 | 最终留存 |
|---|---:|---:|---:|
| Arena | 135,634 | 44,511 | 44,461 |
| DeepCoder | 24,287 | 22,938 | 22,860 |
| DeepMath | 103,022 | 86,892 | 84,792 |
| dr-tulu2 | 1,331 | 1,232 | 1,231 |
| FineVision | 54,791 | 54,251 | 54,231 |
| IFEvalG | 95,373 | 86,045 | 82,987 |
| Nemotron 指令 | 46,391 | 44,637 | 44,551 |
| 开放科学简答 | 150,644 | 144,582 | 144,291 |
| Structured | 62,696 | 36,175 | 35,220 |
| SWE-smith | 83,097 | 59,904 | 59,644 |
| UltraTerminal | 4,038 | 784 | 778 |
| Workplace | 1,800 | 1,800 | 1,800 |
| 合计 | 763,104 | 583,751 | 576,846 |

Arena 的 92,020 条预筛输入中，全文重合 19 条，模型明确淘汰 47,413 条、保留 44,511 条。另有 49 条判定异常及服务重启时未确认的 28 条，全部排除。补筛再剔除 50 条。筛查只做母题分类。[逐请求摘要核验](../../../abra-experiments/task-13-omni/checks/screen-final.json)

### 轨迹与逐列核验

15 个受限导出包存于 `.private/general-rollout/experiments/<批名>/exports/`。文件名含 SHA-256。逐列核对覆盖所有样本，按批名查 `samples` 中的 case、sample、Run、Session、Task 和各列得分，按 `source.file` 定位导出。汇总同时保留终止原因、工具数量、原图数和耗时异常。[逐样本验收账本](../../../abra-experiments/task-13-omni/checks/acceptance.json)

原始轨迹含 489 条助手消息、771 次工具返回和 6 张输入图。思考字段中 477 条可用、11 条源端缺失、1 条截断。导出按原始状态保留。15 个 DinD 作答样本的最低可用临时盘约 12.1 GiB，记录的最高内存峰值约 661 MiB。独立判分容器的资源记录见各自回执。

### 恢复、并发与切换

[多源停机](../../../abra-experiments/task-13-omni/omni-evaluation/checks/interrupted.json)时已有 2 项结算、7 个 Run 在途。按原 UUID 恢复后，[10 次提交](../../../abra-experiments/task-13-omni/omni-evaluation/checks/resumed.json)分别对应 10 个样本，原回执和分数未变。另在隔离副本模拟评分写入前中断，AA 和 SWE 原归档均可重放，破坏摘要后保持未决。

北京时间 12 月 9 日 05:17:08，评测批 8 槽由 8 项占用。05:18:20，AA 释放后 MMMU-Pro 已补位，仍保留 8 槽，可派发 0，平台标记排队 7，轨迹可见 6。排队标签与可见会话有重叠。[该批计时](../../../abra-experiments/task-13-omni/omni-evaluation/report.json)有效观测 1,099 秒，缺测 9,573 秒。可观测区间内，保留、排队、轨迹可见分别累计 2,602、2,531、2,479 槽秒。空闲中尾批占 3,824 槽秒，等待准入占 2,335，可派未派占 31。各小批上限共享预算，不能相加推算全局利用率。

[切换演练](../../../abra-experiments/task-13-omni/checks/switch.json)另计 2 题。两侧复用同一运行包、输入和参考，只改生成配置。Kimi Infron 将 max 映射为 xhigh，AA 的 DeepSeek 裁判配置不变。两题实际作答窗口重叠 2.268 秒。AA 首答 B，净分 −1。Automation 23 次请求、162 次工具调用，得 1。两条轨迹均已回源。演练时冻结的是原批 58 文件运行包。结项时另冻结 118 文件全树，逐项核对两题依赖的 40 个文件在原批、切换批和结项树中逐字节一致。已准入训练适配器仅执行 DeepSeek 冒烟。[源码对照](../../../abra-experiments/task-13-omni/checks/switch-tree.json)

[历史回归](../../../abra-experiments/task-13-omni/checks/replay-2026-12-08T223825.json)重建 Task-12 七项 2,309 条，原参考、裁判回复与测试产物复算全部一致。框架 54 项、共享额度与调度 2 项、数据 12 项测试均通过。[测试与全树摘要](../../../abra-experiments/task-13-omni/checks/regression-2026-12-09T023156.json) · [复现入口](../../../abra-experiments/task-13-omni/README.md)

### 资源核销与交接

北京时间 2026-12-09 14:35 回读，`eval-pre` 本任务 95 个 Run 全部结束，零在途。Run 终态包含定标、启动失败和已审计的子任务异常。计分以各样本原件为准。开发机已移除归属核验通过的 5 个构建及基础镜像标签，Docker 恢复到原有 1 个镜像，摘要与基线一致。FC 保留两份预存模板，零活跃沙盒，零待核销临时资源。[终态与资源回读](../../../abra-experiments/task-13-omni/checks/closeout.json)

上海 ACR 保留 15 个逐题镜像标签和 4 个共享镜像标签，含 Workplace 原件及增加日志目录的派生镜像。六个相关仓库的标签均与基线及发布账本吻合。外层两版镜像已按摘要回读架构和源码版本。独立分支 `wndai/task-13-omni` 已推送，保留供复现，未合并上游。[镜像核对](../../../abra-experiments/task-13-omni/checks/registry-cloud-2026-12-09T06-34-59.877786+00-00.json) · [交接](../../../abra-ops/HANDOFF-20261211.md)
