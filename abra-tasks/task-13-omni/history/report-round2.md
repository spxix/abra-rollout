# Task-13 第二轮验收档案

以下结论、去留建议、版本和资源状态仅适用于第二轮批次，文中“本轮”指第二轮。当前要求见[任务需求](../brief.md)。

## 第二轮历史结果

**G0–G3 代表验收通过。** 截至北京时间 2026 年 12 月 10 日 07:03，五项交付均通过。15 批共 47 条轨迹完成受限导出、AgenticFS 原件核对和批次核销。未做正式全量评测或大规模训练采样，以下分数仅用于验证链路。

| 判断项 | 结论与范围 |
|---|---|
| 预算与审计 | 两档窗口均实测下调、压缩、继续作答及逐轮输入回溯。单轮档的压缩由合成多轮对照触发。 |
| 数据质量 | [12 池](../../../abra-experiments/task-13-omni/checks/alignment-pools.json)保留 587,664 条，逐行来源一致，13-gram 复扫零命中。全部 30 条真实训练验收题均在最终池内。逐题容器仅同步入选镜像。 |
| 评分正确 | 七项历史共 2,309 条可复现。新版将其中 9 条 HLE 裁判故障转未决。Science 真实工具判分与独立加权复算一致。 |
| 真实贯通 | DeepSeek 固定代表集 40 条，含 11 项公开评测 12 条、10 组训练源 28 条。另列 Science 补验 2 条、Teacher 切换 2 条、合成窗口对照 3 条。各批分母独立，不替换失分。Terminal-Bench 2.1 按约定缺测，89 题仍参与防污染。 |
| 调度与收尾 | 跨项补位、原 UUID 续接、独立重判和生成模型切换通过。额度暂停用故障注入验证。[核销快照](../../../abra-experiments/task-13-omni/checks/alignment-closeout-2026-12-09T23-03-09.235767+00-00.json)显示本任务零在途、零待回收临时资源。 |

## 本轮运行与证据

主验收使用 `deepseek-v4.1-flash-1017`。与公开榜比较时，需考虑本轮按链路选题、每题单次作答、项目裁判、冻结检索语料和沙盒资源差异。各项抽样、工具和评分实现见[接入记录](datasets-round1-2.md)。历史部分保留首轮口径。

[默认构建](../../../abra-experiments/task-13-omni/g1/b6a7caeaa6c5/build.json)已完成。镜像版本标签匹配分支冻结提交，默认环境净化通过，AgenticFS 回源确认回答为 42。旧 CLI 的两次构建请求缺少新版要求的仓库名，均返回 400，按原 UUID 回查为 404。补齐 `repo=abranext` 后提交成功。两份拒绝记录不计入作答样本。

[公开评测](../../../abra-experiments/task-13-omni/alignment-eval/)与[训练源](../../../abra-experiments/task-13-omni/alignment-train/)已分别冻结代表样本和运行代码，各自从并发 1 开始。训练验收先使用独立核过的切片，最终按题号核对全池归属。DeepMath 在 88,696 条中解析成功 87,385 条，按未解析排除其余 1,311 条。本轮有一项范围差异。除约定的题型和来源条件，语义分类还要求排除高风险生物操作和武器实操请求。标签合并统计，无法单独拆出此项数量。

[TMax 包装镜像](../../../abra-experiments/task-13-omni/runtime/mirror/tmax-v11/)按发布方四行 Dockerfile 核对后，在内网基础镜像上直接追加等价文件层并设置用户和工作目录，未调用 Buildx。已回读两个入选镜像及一个独立定标镜像的层序、配置和摘要。

### 本轮线上实证

| 对照 | 实测结果 |
|---|---|
| [精简镜像](../../../abra-experiments/task-13-omni/g1/b6a7caeaa6c5/minimal-shell/result.json)与[近时限判分](../../../abra-experiments/task-13-omni/g1/b6a7caeaa6c5/near-timeout/result.json) | 无 Python 3 的客体完成归档。作答时限 65 秒的对照在第 95 秒取得原地判分产物。 |
| [320,000 窗口](../../../abra-experiments/task-13-omni/alignment-continuation-320000-137000/checks/acceptance.json) | 压缩前后相邻两轮实收输入从 299,129 降到 25,262 tokens，输出预算从 28,789 恢复到 65,536。 |
| [409,600 窗口](../../../abra-experiments/task-13-omni/alignment-continuation-409600-182000/checks/acceptance.json) | 相邻两轮从 389,249 降到 25,310 tokens，输出预算从 28,269 恢复到 262,144。仅合成对照启用工具以产生后续轮次。两个窗口各 1 条，均得 1、完整导出且回源一致。另有[仅下调对照](../../../abra-experiments/task-13-omni/alignment-continuation-320000-155000/checks/acceptance.json)。 |
| [TMax 定标](../../../abra-experiments/task-13-omni/g1/b6a7caeaa6c5/tmax-61ab8f04-oracle/result.json)与[真实验收](../../../abra-experiments/task-13-omni/alignment-tmax/checks/acceptance.json) | 独立定标题安装发布包中的可执行参考程序得 1，[空操作](../../../abra-experiments/task-13-omni/g1/b6a7caeaa6c5/tmax-61ab8f04-nop/result.json)得 0。另一题真实作答 1/1，导出与原件一致。 |
| [DeepCoder](../../../abra-experiments/task-13-omni/g1/b6a7caeaa6c5/rllm-cgroup/result.json) | 无网 DinD 三来源正负对照通过，第 16 点错误被检出。函数死循环触发上游超时异常，锁定版 TACO 在该路径返回 `-3`。2 GiB 硬限额下超额分配子进程被杀，峰值与 cgroup 限额一致。[判分中断重放](../../../abra-experiments/task-13-omni/alignment-deepcoder/checks/recovery-deepcoder.json)未发起新作答。 |
| [AA-LCR 与 BrowseComp 所在批次](../../../abra-experiments/task-13-omni/alignment-eval/) | AA-LCR 首题实收 93,961 tokens，输出上限 262,144，得 1。BrowseComp 首题到达 100 步上限时无终答，按[原件结算](../../../abra-experiments/task-13-omni/alignment-eval/checks/resolved/browsecomp/231/sample_1/resolution.json)计 0，保留原终止原因和隔离记录，未重采。[原查询回放](../../../abra-experiments/task-13-omni/g1/b6a7caeaa6c5/browse-replay-lucene/result.json)核对 101 次成功调用的 505 条有序结果，503 条按 512 tokens 截取、2 条保留短原文，文档 ID、分数和片段全部一致。 |
| [SWE 五语言定标](../../../abra-experiments/task-13-omni/checks/swe-alignment.json) | Go、JS、Python、Rust、TS 各一题，标准解均得 1，空解均得 0。Go 空解缺少官方测试引用的接口，编译阶段即失败，原归档判 0。故障仅留下占位零时进入审计。 |
| [DeepCoder 真实验收](../../../abra-experiments/task-13-omni/alignment-deepcoder/checks/acceptance.json) | 三来源各 1 题，3/3 得 1，全部导出并回源一致。恢复和核销曾把本地作答底座误用于独立判分。按 Run 阶段修正归属校验后，原 6 个 Run 已核销，保留[差异与摘要](../../../abra-experiments/task-13-omni/alignment-deepcoder/checks/ownership.json)。 |
| [Teacher 切换](../../../abra-experiments/task-13-omni/checks/alignment-switch.json) | 同一 AA 和 Automation 输入各 1 条，仅切换生成配置到 Kimi，原分分别为 −1 和 0。两条均导出并回源。DeepSeek 裁判配置与实际调用一致。两个 Run 在首条结束前均已提交，模型实际作答时段未重叠。 |
| [控制器中断](../../../abra-experiments/task-13-omni/alignment-eval/checks/interruption.json)与[判分中断](../../../abra-experiments/task-13-omni/alignment-train/checks/recovery-workplace.json) | 按 BrowseComp 原 UUID 续接，仍在运行时补入 ArxivMath。Workplace 在写分前中断后按同一原件恢复，得分文件逐字节一致，篡改对照被拒。 |

### 公开评测与调度

[完整导出和逐列回源](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json)覆盖 11 项、固定 12 条，均已判分。HLE-Diamond 两题均判错，原分 0、0。其余每项 1 题。AA-LCR、ArxivMath、APEX、Office、IFBench、MMMU-Pro 和 DeepSWE 各得 1，Automation 与 BrowseComp 各得 0，AA 按带符号口径得 −1。DeepSWE 未改写登录脚本。不同量纲不合并成平均分。各列 case、sample、Session 和 Task 见链接的 `samples`，次级指标和分母见 `groups`。

BrowseComp 结清隔离后遗留空目录，首次导出漏掉这条零分。回源核对检出 11/12，保留首次导出，移除空目录后用原快照重导得到 12/12。当前导出器与账本统一按实际隔离记录判断，已补回归用例。

[调度记录](../../../abra-experiments/task-13-omni/alignment-eval/events.jsonl)显示，北京时间 12 月 10 日 03:39:01 六项各保留 1 槽，平台排队标记 3，最近一次轨迹观测可见 3，可派发 0。排队与可见是不同来源，不能相加。按当时动态额度积分，已观测 1,072.3 秒内作答共 5,434.8 槽秒，保留 2,234.8，排队 2,187.7，轨迹可见 2,212.5，轨迹缺测 20.5。空闲中尾批不足 2,054.6，等待就绪 1,120.0，已有就绪任务 25.5 槽秒。另有 8,722.7 秒未纳入积分，不能外推全程利用率。共享额度耗尽、重启后保持暂停、普通 403 与独立额度继续派发由[故障注入](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/test_gates.py)验证，线上未耗尽额度。

### 训练综合批

[19 条原件核对](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json)全部通过。各行按冻结清单顺序列原分，每个数字对应一条样本。链接中的 `samples` 按来源给出 case、sample、Session 和 Task，`groups` 保留各指标分母。

| 来源 | 得分及核查 |
|---|---|
| Workplace、Arena | Workplace 两条为 0、1，同会话与归档动作重判一致。Arena 为 1，仅表示完成。 |
| 四项原始视觉问答 | ChartQA 0，DocVQA 0，InfographicVQA 0.928571，TextVQA 1。逐条核对原图摘要与完整标注，TextVQA 保留十份答案。 |
| DR Tulu 2 | Finance 和 Web 各得 1，回放两阶段裁判一致。Science 用满 3,600 秒，无终答，保留 0。[独立一小时补验](../../../abra-experiments/task-13-omni/alignment-science-supplement/checks/acceptance.json)另计 1 题，也用满时限，保留 0。 |
| 科学简答、DeepMath | 各 1 条，均未判等，记 0。 |
| IFEvalG、Nemotron 指令遵循 | 各 1 条，均得 1。[满分筛选导出](../../../abra-experiments/task-13-omni/alignment-train/checks/ifevalg-selection.json)与完整包对应记录逐字节一致。离线对照确认五项过四项记 0.8，完整导出保留，满分筛选排除。 |
| Structured | 五种格式各 1 条，依次为 0、1、0、1、1。两次失分分别为校验和解析失败，只衡量格式合规。 |

**Science 长答补验单列 1 题。** 两次独立补验均从未用题中按摘要顺序选取物理科学或计算类安全题，此选择仅用于验收。 两次一小时空答后，仅 Science 作答时限调为 14,400 秒。按[新题清单](../../../abra-experiments/task-13-omni/checks/science-extended.json)验收，未按分数挑题。[原答](../../../abra-experiments/task-13-omni/alignment-science-extended/checks/acceptance.json)正常结束，共 41,584 字符。裁判最初三次均在 8,192 tokens 截断，保持未决。仅将该裁判输出预算提高到 65,536，按[同一原件重判](../../../abra-experiments/task-13-omni/alignment-science-extended/checks/resolved/dr_tulu2/science-questions-78/sample_1/resolution.json)，首次仍截断，第二次收到一次真实工具调用。25 项齐全，带符号命中权重之和 122，正权重总和 135，原分约 **0.903704**。这条验证长答收分，预算不同，单列保留。

抽查 `science-questions-78` 的 sample 1，Session `ses_01M9EBGNW8N3GTGG98E755H18K`，Task `run_01M9EBGR8HBFE1Y7FX9DD9V2CY`。其他列按各批 `checks/acceptance.json` 的 `samples` 和同目录 `*-examples.json` 定位。

### SWE-rebench 分语言实测

五个独立批次各固定 1 题，均正常结束、得 1，导出与原件一致。表中耗时取作答起止时间，内存峰值和磁盘最低余量取客体回执。各行链接含样本、Session、Task 和原件核对结果。

| 语言 | 作答秒数 | 内存峰值 MiB | 最低磁盘余量 GiB |
|---|---:|---:|---:|
| [Go](../../../abra-experiments/task-13-omni/alignment-swe-go/checks/acceptance.json) | 125.7 | 317.5 | 18.58 |
| [JavaScript](../../../abra-experiments/task-13-omni/alignment-swe-js/checks/acceptance.json) | 567.2 | 1554.9 | 16.36 |
| [Python](../../../abra-experiments/task-13-omni/alignment-swe-python/checks/acceptance.json) | 1835.4 | 633.6 | 17.07 |
| [Rust](../../../abra-experiments/task-13-omni/alignment-swe-rust/checks/acceptance.json) | 703.1 | 1594.9 | 13.76 |
| [TypeScript](../../../abra-experiments/task-13-omni/alignment-swe-ts/checks/acceptance.json) | 193.9 | 649.7 | 17.27 |

[重放](../../../abra-experiments/task-13-omni/checks/swe-replay.json)复核十份正负对照原件。最终[SWE 候选池](../../../abra-experiments/task-13-omni/data/alignment/swe_rebench-verified.json)保留 18,187 条，逐行核对来源、仓库排除和 13-gram 复扫通过。

### 离线与数据证据

12 个最终池共 587,664 条。每池均从冻结来源逐行核对，按同一黑名单复扫 13-gram 零命中。SWE 整仓和 TMax 同源任务排除通过。以下“排除”仅统计语义分类，来源专项过滤与去重已在此前完成。逐池摘要和分项计数见各行链接。

| 来源 | 题型复核数（含复用） | 排除 | 最终池 |
|---|---:|---:|---:|
| [arena](../../../abra-experiments/task-13-omni/data/alignment/arena-verified.json) | 94,543 | 10,539 | 84,004 |
| [deepcoder](../../../abra-experiments/task-13-omni/data/alignment/deepcoder-verified.json) | 24,026 | 83 | 23,943 |
| [deepmath](../../../abra-experiments/task-13-omni/data/alignment/deepmath-verified.json) | 87,385 | 2,164 | 85,221 |
| [dr_tulu2](../../../abra-experiments/task-13-omni/data/alignment/dr_tulu2-verified.json) | 1,331 | 0 | 1,331 |
| [ifevalg](../../../abra-experiments/task-13-omni/data/alignment/ifevalg-verified.json) | 88,057 | 12,317 | 75,740 |
| [nemotron_if](../../../abra-experiments/task-13-omni/data/alignment/nemotron_if-verified.json) | 46,350 | 2,974 | 43,376 |
| [science_open](../../../abra-experiments/task-13-omni/data/alignment/science_open-verified.json) | 150,637 | 462 | 150,175 |
| [structured](../../../abra-experiments/task-13-omni/data/alignment/structured-verified.json) | 42,348 | 27 | 42,321 |
| [swe_rebench](../../../abra-experiments/task-13-omni/data/alignment/swe_rebench-verified.json) | 18,203 | 16 | 18,187 |
| [tmax](../../../abra-experiments/task-13-omni/data/alignment/tmax-verified.json) | 6,924 | 16 | 6,908 |
| [vqa](../../../abra-experiments/task-13-omni/data/alignment/vqa-verified.json) | 125,994 | 128 | 54,658 |
| [workplace](../../../abra-experiments/task-13-omni/data/alignment/workplace-verified.json) | 1,800 | 0 | 1,800 |

题型分类按实际请求和接口判断纯选择、交互式算法及合成拒答模板。批量返回数量或格式异常时缩小批次，仍未解析的转单条复判。IFEvalG 最后一条长输入通过限定标签的工具调用判定。分类来自模型，未逐条人工复审。Arena 按提示摘要复用 44,511 条历史保留记录。DR Tulu 2 Science 全部 100 条重新核过，包含此前隔离及疑似选择题。

视觉全池依据原问题和自由短答接口分类，代表样本另带原图复核。通过分类的题按原图字节摘要分组，组内取题号摘要最小者。最终 ChartQA 18,138 张（人工 3,179、增强 14,959），DocVQA 10,181 张，InfographicVQA 4,387 张，TextVQA 21,952 张。每图一道，保留所选题完整标注。

| 离线核验 | 结果 |
|---|---|
| [旧口径](../../../abra-experiments/task-13-omni/checks/alignment/frozen/)与[新口径](../../../abra-experiments/task-13-omni/checks/alignment/current/) | 固定 2,309 条。旧口径逐条一致，新口径 2,300 条一致，HLE 连续三次裁判解析失败的 9 条从零分转未决。HLE 分母 1,000，正确 228、其余已判零分 763。DeepSWE 的诊断字段顺序影响序列化摘要，逐条对象一致。 |
| [历史导出](../../../abra-experiments/task-13-omni/checks/replay-2026-12-09T180641.json) | 本地复核全部 2,309 条，与原归档一致。 |
| [预算与压缩回放](../../../abra-experiments/task-13-omni/checks/alignment-2026-12-09T181102.json) | AA-LCR 全部 100 题估算 60,179～137,205 tokens。BrowseComp 回源核对 26 次请求、一次压缩和完整终答，缺少平台 ready 事件仍可判分。旧模板查询返回 503，模型配置取自已验收的冻结版本。 |
| [离线测试](../../../abra-experiments/task-13-omni/checks/regression-2026-12-09T223747.json) | AbraNext 276 项通过，类型检查和 ESLint 通过。编排 71 项、调度 2 项、数据 12 项通过。 |
| [新增数据下载](../../../abra-experiments/task-13-omni/data/alignment-downloads.json)与[候选索引](../../../abra-experiments/task-13-omni/data/alignment/) | 7 仓 81 文件完成核验。SWE-rebench 专项条件后 18,227 条，去重余 18,203 条。TMax 从 6,926 条去重至 6,924 条。四项视觉训练集共 126,310 条，按原图字节识别 54,819 张，短边不足 256 像素剔除 316 条，其余 125,994 条保留完整标注。题型筛选后按原图摘要各取一题，保留 54,658 张。 |
| [Workplace](../../../abra-experiments/task-13-omni/checks/workplace-alignment.json)与[本地裁判对照](../../../general-rollout/tests/test_gym.py) | 同一 Gym 会话与动作重放在零步、正确动作上均得 0、1。五种结构化格式、指令逐约束、科学长标答与冲突标签通过合成对照。锁定版科学提取正则未命中时回退到非空原文。 |
| [BrowseComp](../../../abra-experiments/task-13-omni/images/alignment/browsecomp/checked.json)与[DeepCoder](../../../abra-experiments/task-13-omni/images/deepcoder/checked.json) | 前者通过 20 个长片段和合成短片段对照。后者三来源各一正一负，能检出第 16 点错误。离线只执行自编合成程序。 |
| [镜像归属](../../../abra-experiments/task-13-omni/images/alignment/retirement/receipt.json)与[回读](../../../abra-experiments/task-13-omni/images/alignment/retirement/result.json) | 两个共享镜像在上海 ACR 永久保留。传输临时目录已回收，开发机恢复 1 个原有镜像。 |

[本轮镜像核对](../../../abra-experiments/task-13-omni/checks/registry-audit-2026-12-09T23-02-51.851980+00-00.json)覆盖上海内网 ACR 的 13 个永久标签，包括共享 2 个、SWE 五语言 5 个和 TMax 基础及包装各 3 个。FC 仅保留两个既有模板，无活跃实例，开发机 Docker 仅有 1 个基线镜像。[平台回读](../../../abra-experiments/task-13-omni/checks/status-2026-12-09T23-03-09.235767+00-00.json)覆盖本任务历次回执，165 个已创建 Run 全部 COMPLETED，另有上述两次拒绝请求。平台终态包括定标和诊断，实际收分以各批证据为准。

**视觉数据使用范围**沿用原始来源声明。[DocVQA 和 InfographicVQA 镜像卡](https://huggingface.co/datasets/lmms-lab/DocVQA/blob/539088ef8a8ada01ac8e2e6d4e372586748a265e/README.md)标注 Apache-2.0，未核实其涵盖全部原图再分发权。[ChartQA 仓卡](https://huggingface.co/datasets/ahmed-masry/ChartQA/blob/af8b6f5c08c95085271561c2a3f9d15f2b5a9031/README.md)标注 GPL-3.0。[TextVQA 发布页](https://textvqa.org/dataset/)标注 CC BY 4.0，训练图像来自 OpenImages。本轮仅受限保存，用于内部训练筛选，不分发原图。
