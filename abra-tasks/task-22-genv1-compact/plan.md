# Task-22 GenV1 压缩时机与思考档位实验计划

**四组按序完成，各 113 题。没有一组达到扩测标准，所有新增 Run 已结清。** [结果与建议](report.md) · [需求](brief.md) · [指标与前期诊断](diagnosis.md) · [指标复算](../../abra-experiments/task-22-genv1-compact/context_metrics.py)

## 实验顺序与固定对照

沿用 [Task-20 主批配置](../../abra-experiments/task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1.json) 和[验收协议](../task-20-deepseek-1214-genv1/plan.md)。取原始题池摘要 4a88705001c352846048a9654d4fc77e8c1c5ac4252034d8f62e162177588cde 对应的 DeepSWE v1.1 全部 113 题。各组单独建批，每题一次采样，按原序核对题目、输入、参考和环境摘要。原批不重跑，不按是否曾触发压缩筛题。

| 执行顺序与配置 | 名义触发线 | 多轮窗口 | DeepSWE 新增题次 | 独立测试 |
|---|---:|---:|---:|---|
| Task-20 GenV1 | 303,616 | 320,000 | 0 | 51/113 |
| 1 · max 提前压缩 | 200,000 | 320,000 | 113 | 46/113，不扩测 |
| 2 · max 推迟压缩 | 380,000 | 320,000，越过原触发线后按服务窗口检查 | 113 | 53/113，不扩测 |
| 3 · high 原版压缩 | 303,616 | 320,000 | 113 | 54/113，不扩测 |
| 4 · medium 原版压缩 | 303,616 | 320,000 | 113 | 52/113，不扩测 |

编排仓库 /SPXvePFS/users/wndai/abra-rollout 的 main 从 61b9325134b79111e40967053c27f7e77557a363 派生，适配提交 8e3ad77ba34eb7694322b37e811637a0ade38492，200K 实际冻结 c1bb6da7c920f0ca9d5e783d4315c13cd858544e，二者 general-rollout 内容一致，均已包含在本地回读的 origin/main 267f0c749533dbe2fbd2fdfa280c8358a71454ce。200K 外层 /SPXvePFS/users/wndai/.codex/worktrees/task-22-genv1-compact/AbraNext 的 codex/task-22-genv1-compact 从 Task-20 的 257a67623ee1cbf0bb98f15806075146bbacda28 派生，已推送并回读 f6f2fa9a0a43a54953c43b659b98803875344d85。high 和 medium 恢复 /SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext 的 wndai/task-13-omni 原提交与镜像。

## 明显改善与扩测决策

四组分别与原批 51/113 配对。只在全部 113 题判分、复核完成后作决定。令胜为原批失败而新组通过，负为原批通过而新组失败。扩测要求同时满足以下条件。

- 至少净增 6 题，即达到 57/113。对应增加 5.31 个百分点，相对原有 51 题增加约 12%，相当于每 20 道题多解决约 1 道。
- 在所有胜负题中做单侧精确 McNemar 检验，等胜率下取得至少当前胜数的概率不超过 0.05。这样可以区分稳定新增与大量得失相抵。另报按题配对重采样的 95% 区间、实际增减和超时差异。该检验用于分组扩测筛选，四次比较的探索性结果需结合效应大小解释。

该规则在 200K 已有部分判分、整组尚未结算时确定。成本下降、上下文缩短或首批样本高分都不能替代解决率门槛。样本未决先处理异常，禁止缩分母或重采模型错误。不达标直接转下一组，达标则先完成该组扩测并核销，再转下一组。禁止跨组补位。

达标的压缩组扩测另外三个会发生轮间压缩的多轮项 Office、BrowseComp、Automation，共 403 题。单轮没有可干预的下一轮，沿用原批，避免重跑相同配置。达标的思考组按原序扩测剩余 10 项共 2,566 题。扩测单独绑定题池子集，排除已计分的 113 题。保留原版 KD 裁判、固定分母和各项计分协议，AA 采用净分率。未扩测的项目不推算新成绩。

## 阈值可行性与配置一致性

锁定的 Pi 1.0.0 按窗口扣除估算上下文和 4,096 安全余量后裁剪请求。原批 DeepSWE 有 3,680/23,008 次主请求低于 65,536，下限实测 11,953。直接把窗口改为 216,384 会提前裁剪。200K 保留 320,000 窗口、16,384 预留、20,000 近期保留量和原输出策略，只在轮次边界把自动压缩条件从严格大于 303,616 改为严格大于 200,000。摘要和溢出恢复策略保留。构建时校验上游文件摘要与判定边界，归档时再校验沙盒回执。

保持 ds41_1214_genv1_tmp_router、deepseek-v4.1-flash-1214-genv1、max 思考、默认采样、历史回传、工具、摘要策略和每轮 65,536 输出上限。每题 10,800 秒，独立验证 1,800 秒。只对比脱敏请求配置和服务实际响应。本地模型登记窗口 400,000。GenV1 服务的模型元数据返回 1,048,576，开发端点对 380,000 和 445,536 的合成输入均接受 65,536 输出申请，实际输入数与预期一致。详见[长度验收](../../abra-experiments/task-22-genv1-compact/t22-380k/length.json)。

380K 沿用 320,000 工具窗口配置。Pi 估算不超过 303,616 时逐次使用原预算规则，越过原触发线后才按已验证的服务容量检查剩余空间，防止旧窗口把单轮申请降至 1 或将正常返回误判为溢出。保持调用方作答和摘要上限、4,096 安全余量、显式溢出处理不变。对新增区间单列实际请求上限和完成原因。工具返回与估算误差允许轮次边界波动。

## 启动与计分

按[登录说明](../../docs/abra-login.md)核验 eval-pre 身份、共享在途、额度、模板、镜像和云资源存量。继承环境净化，固定 UUID 和文件锁，提交前保存脱敏回执，状态不明先查原 UUID。每组并发 1 先跑 1 至 3 道计划内题，计入正式分母。核对配置差异、实际触发记录、压缩前后 usage、补丁归档和判分链路。首题未达阈值时用合成边界验收，不因未触发重采。组内并发不超过原 128 路作答、8 路验证和 136 个沙盒，以实际余量为准。

DeepSWE 每组固定 113 题，只在同版干净容器验证已提交补丁，隐藏测试隔离。首次有效作答保留，空补丁、补丁应用失败、长度截断等按原协议计零。仅已核实基础设施异常按原上限每阶段最多补两次，判分异常只重放原件。缺件与未判单列，不缩分母。判分审计完成、无在途和待补跑引用后整批核对资源归属并核销。

## high 与 medium 原版压缩

[high 配置](../../abra-experiments/task-22-genv1-compact/t22-high.json)作为主批对照模板保留，不直接启动全量。每组单独提取 DeepSWE，显式将作答档位映射到同名的 high 或 medium。保留 Task-20 原外层、原窗口和默认压缩，工具题每轮上限 65,536，单轮窗口 400,000、输出上限 131,072。裁判不改档。禁用 256K 补测设置。

2026-12-18 17:05–17:06 UTC，开发机同服务合成探针中 max 与 high 非流式均返回目标模型、思考、正文和正常停止，同题分别输出 139 和 168 tokens，无效枚举返回 400。high 流式也成功。medium 组已做同口径验证。首题和全组均核对实际 reasoning_effort 指纹、响应模型、思考回传及请求上限，禁止静默回退。服务未回显内部档位时，将请求证据和思考量、首轮生成、工具行为的同题变化分开报告。

## 分析与验收

分别与 Task-20 做同题胜平负、净增解决题数、百分点差和配对不确定性分析。历史基线与新批不同时运行，记录端点、等待和超时变化。逐组抽核得分反转案例，保留脱敏 sample、Session 和 Task 引用。检查首次分歧、重读内容是否已变、测试反馈、提交动作、补丁质量和独立测试，区分漏交与实现错误。

以[诊断口径](diagnosis.md)核对真实压缩位置、频次、保留长度、生成位置分布和总输出。另按原批首次到达 200K 与否分层，避免用新组压缩结果筛选对照。判断阈值的首要依据是独立测试解决率。若均值接近 KD 而解题无改善，不能据此推荐提前压缩。逐组比较生成和思考量、工具调用、截断、独立测试、有效交付与推理耗时。对 high、medium 检查成本下降是否伴随漏验证或提前结束。

## 执行记录

[实验入口](../../abra-experiments/task-22-genv1-compact/experiment.py)按组绑定原始主批，保留[指标复算](../../abra-experiments/task-22-genv1-compact/context_metrics.py)的逐轮用量口径。DeepSWE 子集摘要 ad3cf72f0229d794c172f1071408c2ff3e7fd1c94e05dba63473de9f05d77b19，原序 113 题。high 的独立配置与原始主批除批名和思考档位及其映射外一致。18:43 UTC 在 200K 运行期间固定四组扩测标准。按 0 至 16 道胜负题穷举核验了全部 153 种胜负组合，扩测判断与精确概率逐项相符。

2026-12-18 17:05 UTC，[构建预检](../../abra-experiments/task-22-genv1-compact/t22-200k/checks/build-preflight.json)确认 eval-pre 身份、共享余量和额度，清除 33 个普通变量及 25 个私密变量，上海 FC 有两个存量模板、零活跃沙盒。外层 49 项、编排 120 项离线测试通过。首次构建验证 Run 11c7dff1-d7e1-4be0-ba51-0402e2113766 在 CI 终止，未创建会话。已确认清理，本地完整测试 280/280 通过。17:10 按[原 SHA 重试](../../abra-experiments/task-22-genv1-compact/t22-200k/checks/build-2/preflight.json)，Run edc92c97-b442-48da-85a9-22d66417b0db，云效 592。

[原批复算](../../abra-experiments/task-22-genv1-compact/genv1.json)与原报告的 2,679 题、181,249,028 个生成 token 和 562 题截断一致。208 道压缩题的平台总输出比主响应多 1,469,360，其中 DeepSWE 多 565,074。未压缩题均一致。[指标脚本](../../abra-experiments/task-22-genv1-compact/context_metrics.py)用每轮主模型 response 与 assistant usage 交叉核对，另记平台总量。[同题分析](../../abra-experiments/task-22-genv1-compact/analyze.py)复用 Task-21 的 1214 分词器和重读定义，复现首次压缩附近三期分别 103、95、249 次重合读取。

### max 与 200K

17:29 UTC，[镜像](../../abra-experiments/task-22-genv1-compact/t22-200k/build.json)实测生成和版本回读通过。[清单核验](../../abra-experiments/task-22-genv1-compact/t22-200k/checks/alignment.json)确认与原批同题、同序、输入和参考一致，沿用原端点、思考、工具、采样和 65,536 上限。派发前盘点确认 Task-20 已无保留，FC 活跃为零。17:29:44 首题 Run 57c24045-5f2c-4367-9a2f-32e68eec5bd8 已受理。[调度核验](../../abra-experiments/task-22-genv1-compact/t22-200k/checks/operations.json)。

[首题核验](../../abra-experiments/task-22-genv1-compact/t22-200k/checks/pilot.json)通过，计入原分母。首轮请求与基线一致，全部 113 次主请求为 max、65,536。第 32 轮输入加输出 207,552，计入工具返回的运行时压缩记录 214,219，下一轮输入 28,526。工作区差异 52,270 字节，已提交补丁为空。验证 Run 9d7968d9-4d06-44ad-a626-b8f9f345120e 与归档复判均计零，未重采。复核两个构建和首题作答、验证四个 UUID 均终态且清理完成。17:50:06 UTC [恢复原额度](../../abra-experiments/task-22-genv1-compact/t22-200k/checks/expanded.json)，其余 112 题各自独立 Run。另有 4 个外部会话，未占满共享上限。

20:58:31 UTC 完成 113 题，21:02 完成归档复判。[同题比较](../../abra-experiments/task-22-genv1-compact/200k.json)为 18 胜、72 平、23 负，净减 5 题，单侧 p = 0.826，不扩测。首次压缩后五次读取中，与压缩移出的旧内容至少一半重合的读取为 383/535。生成位置均值 123.1K，≥200K 降至 2.78%，总输出增至 42,440,133。[核销](../../abra-experiments/task-22-genv1-compact/t22-200k/resources.json)于 21:04:24 UTC 确认 113 个作答、97 个验证及 2 个构建 Run 全部终态，零在途，模板无变化，零删除。

### max 与 380K

21:03–21:04 UTC，[合成探针](../../abra-experiments/task-22-genv1-compact/probe.py)在同一服务开发端点回读了首部标记，三次流式请求均有思考并正常停止。该检查验证可接受的输入与申请上限，未强制作满输出。开发机不能直连沙盒私网入口，正式沙盒另核实际请求。沿用 200K worktree 和分支，基于 f6f2fa9a0a43a54953c43b659b98803875344d85 修改 Pi 的旧窗口检查，已推送并回读 c5ba46731714a60a9a53cad0b32046b62ce3f7f5。边界、摘要预算和溢出控制检查及 280 项外层测试通过。

21:07 UTC，[预检](../../abra-experiments/task-22-genv1-compact/t22-380k/checks/build-preflight.json)确认无活跃会话、FC 无活跃沙盒。首次构建 da05c036-e645-44bc-b563-48ed545cd601 收到 CI 400，未调用模型，已清理。[同提交重试](../../abra-experiments/task-22-genv1-compact/t22-380k/checks/build-2/preflight.json)为 f02caaa7-2133-41fa-9ece-5b7483ec3e79，云效 593。

21:18 UTC，[镜像回读](../../abra-experiments/task-22-genv1-compact/t22-380k/build.json)和合成作答通过。编排冻结 f9fc55b3ab6fcc70e2d4bf73af49e71882d97def，派发前恢复按原批实际存在的资源绑定逐项比对。DeepSWE 不需要额外绑定。[核验结果](../../abra-experiments/task-22-genv1-compact/t22-380k/checks/alignment.json)与 200K 的题序、材料摘要和作答端点一致。21:19:24 盘点无在途，会话和 FC 沙盒均为零。21:19:26 首题 Run b2535413-2dd9-4f0f-a66a-a33bc6332161 已受理。

[首题](../../abra-experiments/task-22-genv1-compact/t22-380k/checks/pilot.json)在 21:38:56 UTC 完成独立验证，提交 59,386 字节，得分和复判均为 1。100 次主请求的思考档位均为 max，原窗口内最小申请 16,698。超过 320,000 的 6 次请求全部申请 65,536，末轮输入 327,267，未触发压缩。21:40:23 UTC 复核所有已提交 Run 均终态、清理完成，FC 无在途。[恢复额度](../../abra-experiments/task-22-genv1-compact/t22-380k/checks/expanded.json)后按原序派发 112 题。

2026-12-19 00:42:52 UTC 判完 113 题，00:45 完成复判，00:47:07 [核销](../../abra-experiments/task-22-genv1-compact/t22-380k/resources.json)确认 210 个 Run 全部终态，无活跃沙盒和模板变更。[124 次压缩](../../abra-experiments/task-22-genv1-compact/cuts-380k.json)的运行时计数最小 380,008，中位 381,700。81 题共 2,955 次输入超过 320K 的主请求[全部申请 65,536](../../abra-experiments/task-22-genv1-compact/study-380k.json)。[同题比较](../../abra-experiments/task-22-genv1-compact/380k.json)为 24 胜、67 平、22 负，净增 2 题，单侧 p = 0.441，不扩测。

### high 与原版压缩

00:49 UTC 在开发端点对 high 补做两种长度的流式、非流式合成探针，四次均正常返回目标模型和思考，均未回显内部档位。51 token 输入的两次回答均准确，1,052 token 输入的流式回答未精确匹配合成标记，非流式匹配。档位以实际发出参数和正式题行为联合判断。

[配置核验](../../abra-experiments/task-22-genv1-compact/t22-high/checks/alignment.json)确认原始镜像、题序和输入材料一致，编排冻结 ad07a4bb88e5d83bb9bc1abadc3793efbad5dfdb。00:51:01 UTC 共享在途和 FC 活跃沙盒均为零，00:51:02 以 [DeepSWE 子集](../../abra-experiments/task-22-genv1-compact/t22-high-deepswe.json)启动首题 3217a46c-f415-4676-8fc8-bfab3c4dd88b。

[首题验收](../../abra-experiments/task-22-genv1-compact/t22-high/checks/pilot.json)通过，137 次请求均为 high，均有思考内容。第 87 轮运行时计数 305,295，下一轮输入 29,088。已提交补丁 55,461 字节，独立测试失败，复判计零，保留首次结果。01:16:47 UTC 复核在途已清，[恢复原额度](../../abra-experiments/task-22-genv1-compact/t22-high/checks/expanded.json)派发其余 112 题。

04:02:45 UTC 完成判分，04:04 完成复判，04:07:24 [核销](../../abra-experiments/task-22-genv1-compact/t22-high/resources.json)确认 113 个作答、99 个验证 Run 和复用的原构建均终态。22,484 次请求均匹配 high 且响应包含思考，169 次压缩。[配对结果](../../abra-experiments/task-22-genv1-compact/high.json)为 25 胜、66 平、22 负，净增 3 题，单侧 p = 0.385，不扩测。

### medium 与原版压缩

04:09 UTC [合成探针](../../abra-experiments/task-22-genv1-compact/effort-probes.json)使用和 high 相同的 51 和 1,052 token 输入。流式和非流式共四次均正常返回目标模型、思考和正确标记，无内部档位回显。

04:11:13 UTC 共享在途与 FC 活跃沙盒均为零。[配置核验](../../abra-experiments/task-22-genv1-compact/t22-medium/checks/alignment.json)和两份 DeepSWE 配置逐字段比对通过，批名、作答思考档位及映射以外完全一致，编排冻结 2ebb74e34a1e97d188e19c06d627a90f78f2ff80。04:11:14 启动首题 550fe6f6-a62d-4a4c-8837-8f929368b4d4。

[首题](../../abra-experiments/task-22-genv1-compact/t22-medium/checks/pilot.json)95 次请求全部为 medium，响应均有思考，正常结束未达压缩阈值。已提交补丁 48,776 字节，独立测试失败，复判计零。04:28:47 UTC 共享在途与 FC 活跃沙盒均为零，[恢复原额度](../../abra-experiments/task-22-genv1-compact/t22-medium/checks/expanded.json)派发其余 112 题。

07:31:28 UTC 完成 113 题，07:34 完成复判，07:36:14 [核销](../../abra-experiments/task-22-genv1-compact/t22-medium/resources.json)确认 113 个作答、95 个验证 Run 和复用构建均终态。24,081 次请求均匹配 medium，均有思考，压缩 187 次。[配对结果](../../abra-experiments/task-22-genv1-compact/medium.json)为 20 胜、74 平、19 负，净增 1 题，单侧 p = 0.500，不扩测。

### 批次结清与复现

07:40:32 UTC 按固定 UUID [全量回读](../../abra-experiments/task-22-genv1-compact/settlement.json)，核对各组上次核销早于下一组首题、452 个原始作答和 386 个验证 Run 全部完成、4 个构建 Run 终态。无待审计样本、在途或待回收资源。四批均为直接派发，未创建临时模板或镜像同步标签。两个预存模板保留。

在工作区固定的 general-rollout 运行环境中，[实验入口](../../abra-experiments/task-22-genv1-compact/experiment.py)的 prepare、inventory、pilot、accept、expand 分别负责组配置、盘点、首题派发、验收和放量。200K 使用早期入口及等价独立盘点和放量操作，后续三组合入同一入口。已完成批次无需再次派发。各组运行身份以对应的 checks/alignment.json 与账本为准。

离线检查使用 [analyze.py](../../abra-experiments/task-22-genv1-compact/analyze.py) 和 [study.py](../../abra-experiments/task-22-genv1-compact/study.py)，参数按 genv1、200k、380k、high、medium 顺序复用已核验的结果。study.py 的 compare 和 chart 分别生成配对区间、实例索引与分布图。分析沿用 Task-21 固定分词器和分析机轨迹，受限数据不复制。逐组 [context_metrics.py](../../abra-experiments/task-22-genv1-compact/context_metrics.py) 独立复算与汇总一致。
