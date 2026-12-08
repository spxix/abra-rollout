# 五维未饱和前沿基准评测体系实施计划

## 执行状态

G0 至 G3、两道 DeepSWE 补跑和结项终检均通过。按[需求](brief.md)固定 2,309 个位置，全部 **2,309/2,309** 题均已实测计分（零排除）。原排除的两道 DeepSWE 题（`bandit-interprocedural-taint-checks`、`pwntools-tube-multiplexing`）已沿用正式提交 `ac43ccd3004f74e4364d658a1df271417274339b` 经 Run `c42c2b8f-be7e-43cc-b21f-ec75779c912f` 补齐（0/2，合并后 DeepSWE 85/113 = 75.22%），统一复跑代码（`deep.py`、`suite.py` 及 32 项单测）已默认切回全量 113 题。成绩、外部对照、故障归因和分段耗时见[报告](report.md)。完整身份见[机器账本](../../abra-ops/state.json)，运行、查询与恢复见[操作说明](../../abra-experiments/task-5-frontier-bench/README.md)。

后续独立实验冻结 `8ce797f1813320b41c15a6f1bbb107ae06637622`，CI 462，镜像 `sha256:935cdf587684d9e7675f607352261661a3802dce2e1a8367b26714753b4a6eff`。本地五步检查 265/151/54，UID 1001 契约 35 项，Task-4 回归 6 组。无 Key 探针 `1f2f322a-281c-485f-ae3a-3a48d86dbaad` 和真实 Abra 合成导出 `9916601c-35e7-4329-810b-8ac4eafa6b74` 均通过。四项 FC 导出演练及一次缺 Git 的前置探针全部核销。[验收与复用证据](../../abra-experiments/task-5-frontier-bench/g2/formal/export-runtime/)

七项复跑复用现有入口和评分器，模型配置独立于固定裁判。各项先验收首题，再按用户给定顺序滚动扩跑。已提交但仍在平台排队的题占用全局额度。前项待提交题耗尽即向后补位，判分和资源核销独立进行。每个新实验独立冻结身份、回执、私有归档和结果，禁止读入旧成绩或触发首行专属密钥轮换。

上海时间 2026-12-03 22:15 复查无在途 Run、无上海 FC 沙盒，保留两个白名单模板及 167 个原版标签（`52 / 113 / 1 / 1`）。开发机镜像与基线一致。补跑收尾后再次完成 FC 密钥轮换，核实旧值 401、新值 200。七项输入、两类真实探针与 32 项编排回归已全部通过。独立入口未另跑第二模型全量。[终检](../../abra-experiments/task-5-frontier-bench/g2/formal/backfill-2/final-inventory.json) · [轮换核验](../../abra-experiments/task-5-frontier-bench/g2/formal/backfill-2/rotation/verified.json)

## 门禁与计分

首行按 G0、G1、G2、G3 顺序验收。允许无依赖的构建、导入和离线准备并行。每次提交先核验账号、容量、冻结镜像与环境净化，在锁内写脱敏回执和固定 UUID。未确认受理时先查询原 UUID。模型首个有效输出固定。答错、提取失败、长度截断、空提交和补丁应用失败均禁止重采。判分异常仅重放核验过的原件。外层基础设施补跑和判分重放分别限每题两次，超限单列。合成探针、创建层尝试与正式样本分账。

闭卷只接受零工具轨迹，核验原图摘要、首轮截断与系统提示互斥。DeepSWE 只收已提交差异，工作区补丁仅供诊断。OfficeQA 同报 1% 和零容差。AutomationBench 在第 50 轮结束时禁止继续调用工具，按实际导出的终态执行断言。受限数据和原回答仅在指定私有目录及平台受控归档中处理。批量清理前全量核实归属、原版摘要及引用，任何候选异常均不删除。

**必需产物丢失按基础设施异常处理。** `operations-1203` 原件丢失且实例已核销。异常首答和两次重建仅作诊断。沿用 G3 冻结版本与相同输入，正式补跑一次，Run `731b0801-861f-4310-b752-89ac8b8922f0`。真实状态经摘要核验，官方断言得 1，实例回读 404。[补跑归档](../../abra-experiments/task-5-frontier-bench/g3/automation/scale/answers/operations-1203.json)

锁定 SDK 的创建路径每次调用发一次 POST。Harness 每个 Session 最多三次创建，逐次持久化意图，分类后指数退避并加入随机抖动。结果不明时先查归属，只重连唯一匹配实例。状态未解、归属冲突、鉴权或硬配额异常阻断新提交。外层仅对已核实内部重试耗尽、无实例且零作答的故障补跑，每题最多两次。最坏为三次外层尝试、共九次创建请求。独立判分重放另计，最多两次，仅使用同一归档哈希。重启优先取已验证结果和原实例终态，严禁因失分重采。

作答总槽位 128，创建窗口初始 110。单次偶发失败由创建层处理。单组至少两题受影响、至少两次 429 或相邻两组持续限流时才切换到实测 B 窗口 22，组间隔至少 1.1 秒。累计一个完整小窗口的连续无故障样本后恢复 110。这是可回放的调度规则，服务硬上限未知。所有调整保留触发 Run、样本、前后值和恢复依据。

## 正式运行验收记录

<!-- automation-runtime -->
**runtime 验收通过。** 2026-12-03T07:32:45+00:00，冻结提交 `ac43ccd3004f74e4364d658a1df271417274339b`，镜像 `sha256:47b8597e9761d1c1326dba40a15608665ca88e6deaf696160a5951338d452bcc`。[验收证据](../../abra-experiments/task-5-frontier-bench/g2/formal/recovery-runtime/smoke/verified.json)。累计 Run `48c5d4a6-ff61-4a47-86bb-37089a9fd0e2`、`cfd8d5fd-1671-4c37-bbdb-c55d76a14350`。

<!-- automation-pilot -->
**pilot 验收通过。** 2026-12-03T08:05:28+00:00，冻结提交 `ac43ccd3004f74e4364d658a1df271417274339b`，镜像 `sha256:47b8597e9761d1c1326dba40a15608665ca88e6deaf696160a5951338d452bcc`。[验收证据](../../abra-experiments/task-5-frontier-bench/g2/formal/pilot/verified.json)。累计 Run `f81b3c0a-1d85-43db-9911-47472b19b8b8`。

<!-- automation-G2 -->
**G2 验收通过。** 2026-12-03T09:15:55+00:00，冻结提交 `ac43ccd3004f74e4364d658a1df271417274339b`，镜像 `sha256:47b8597e9761d1c1326dba40a15608665ca88e6deaf696160a5951338d452bcc`。[验收证据](../../abra-experiments/task-5-frontier-bench/g2/gate.json)。累计 Run `f81b3c0a-1d85-43db-9911-47472b19b8b8`、`5cc6363a-ba98-4978-802f-104fdef4b175`。

<!-- automation-G3 -->
**G3 验收通过。** 2026-12-03T12:37:58+00:00，冻结提交 `ac43ccd3004f74e4364d658a1df271417274339b`，镜像 `sha256:47b8597e9761d1c1326dba40a15608665ca88e6deaf696160a5951338d452bcc`。[验收证据](../../abra-experiments/task-5-frontier-bench/g3/gate.json)。累计 Run 见[机器账本](../../abra-ops/state.json)。

<!-- automation-closeout -->
**closeout 验收通过。** 2026-12-03T12:38:55+00:00，冻结提交 `ac43ccd3004f74e4364d658a1df271417274339b`，镜像 `sha256:47b8597e9761d1c1326dba40a15608665ca88e6deaf696160a5951338d452bcc`。[验收证据](../../abra-experiments/task-5-frontier-bench/g3/rotation/verified.json)。累计 Run 见[机器账本](../../abra-ops/state.json)。

### 启动盘点与闭卷门禁

上海时间 2026-12-03 05:33 的启动盘点通过。指定账号 55 条保留 Run 均终态，上海 FC 活跃及暂停沙盒共 0 个，模板仅有 2 个白名单项。上海 ACR 既有仓 52 个标签全部匹配保留摘要，三个目标仓均尚未创建。开发机基线为 1 个镜像 ID。已在 `/SPXvePFS/users/wndai/AbraNext` 从 `c5d487e09b55a568a82e8203ba45fe0554d763a4` 建立本地分支 `wndai/frontier-bench-eval`。[启动盘点](../../abra-experiments/task-5-frontier-bench/inventory-start.json)

首版 Harness `1b4da0908e0935bf8d1c5cb5930ebe1295709789` 通过五步 CI（257 / 151 / 54 项）、UID 1001 契约 28 项、Task-4 实验回归 6 组及 HR 5059 官方允许与拒绝对照。云端 CI 451 产出 `linux/amd64` 镜像 `sha256:427f8c0c710c5822b4d5756e0763952f8441fc5fb49250d8223720b619104531`，OCI revision 与提交一致。[本地验收](../../abra-experiments/task-5-frontier-bench/g0/local.json) · [镜像与有效配置](../../abra-experiments/task-5-frontier-bench/g0/profile-input/profile-check.json)

首个探针 Run `f0ba272b-1623-451d-88c5-2269c902b129` 因 v2 解析器拒绝模型文件中的 `input`，在创建会话前结束。第二个 Run `c4a114c0-bc25-44bc-8505-6bf64772b75b` 的专享模型配置覆盖了模板补丁中的 `input`。视觉探针在模型调用前拦截。匿名 FC 探针返回 HTTP 401，算术回答正确，模型调用 1 次，工具调用 0 次，两次 Run 均已完成平台清理。G0 修订为在专享模型配置之外传入无密钥的 `ABRA_GENERAL_IMAGE_MODEL`，仅在绑定模型 ID 匹配并且平台模态字段缺失时为 Pi 配置显式写入 `input=["text","image"]`，显式纯文本与 ID 冲突均须拒绝。[首次拒绝回执](../../abra-experiments/task-5-frontier-bench/g0/platform.json) · [第二次逐题验收](../../abra-experiments/task-5-frontier-bench/g0/profile-input/platform.json)

最终冻结提交 `caa0010a69126ca1e39b20ca7428b41a8b0381d0` 本地五步 CI 通过（258 / 151 / 54 项），UID 1001 契约 28 项、Task-4 实验回归 6 组通过。Run `f768641e-3f20-4ad1-b209-3d248df002b2` 在创建 CI 运行时收到 HTTP 400、`SYSTEM_NOT_FOUND_ERROR`，两题均未创建 Session 或 Task。上游回执未标识缺失对象。按授权使用同一 SHA 和相同请求摘要重试，Run `19dd57a4-7576-4f45-9209-4dee65cd6531` 已获云效流水线 1410261 的运行号 452。四个 G0 合成探针 Run 独立留痕，正式样本基础设施补跑 0 次。[本地验收](../../abra-experiments/task-5-frontier-bench/g0/bound-model/local.json) · [CI 失败回执](../../abra-experiments/task-5-frontier-bench/g0/bound-model/platform.json) · [CI 受理复核](../../abra-experiments/task-5-frontier-bench/g0/ci-retry/ci.json)

云效 452 交付 `linux/amd64` 镜像 `sha256:f970697826449ce7e9f9214591edff40bf9a0ec3c24eb948381e92090dcf76a3`，OCI revision 与冻结提交一致。两题均为 UID 1001、单次模型调用、零工具调用，2400 像素合成图的轨迹 SHA-256 与输入完全一致，视觉答案正确，匿名 FC 返回 HTTP 401。53 项默认环境配置已净化，运行档案和平台清理均已验收。[两题 Session / Task 及哈希](../../abra-experiments/task-5-frontier-bench/g0/ci-retry/verified.json) · [镜像核验](../../abra-experiments/task-5-frontier-bench/g0/ci-retry/image.json) · [容器测试](../../abra-experiments/task-5-frontier-bench/g0/bound-model/uid-container.json)

G1 已冻结 1,463 题和 11 份发布方文件。HLE 三类已知真值判为 yes/no/no，AA 四类对应 +1/−1/0/0，四题指数为 0。专享网关拒绝上游严格 JSON Schema 参数（HTTP 400），HLE 保留官方裁判提示并用 JSON 对象模式和类型说明约束输出。Pilot Run `4b3f9cb0-b84a-49c0-8762-0a2e98ed673b` 并发 1，含 3584 × 2240 原图。[定标证据](../../abra-experiments/task-5-frontier-bench/g1/calibration.json) · [Pilot 回执](../../abra-experiments/task-5-frontier-bench/g1/pilot/receipt.json)

Pilot 六题的首次作答均已归档，每题模型调用 1 次、工具调用 0 次。受限宽幅图的轨迹 SHA-256 与原图相符。数学两道失分和 HLE 失分均保留首答；所有逐题分数及原因见[脱敏结果](../../abra-experiments/task-5-frontier-bench/g1/pilot/results.json)。正式扩跑余量为数学 160、AA 299、HLE 248/250/250/250，单 Run 并发 128。[Pilot 验收](../../abra-experiments/task-5-frontier-bench/g1/pilot/verified.json)

数学固定分母已结算：ArXivMath 86/151（56.95%），Apex 8/12（66.67%）。主 Run `ece086c7-dac3-4c4f-9380-bee6a3288c2f` 的 160 题均为一次模型调用、零工具调用，其余 3 题计入 Pilot 原始记录。[数学逐题结果](../../abra-experiments/task-5-frontier-bench/g1/math/results.json)

AA-Omniscience v1.1 共 300 题，正确 123、错误 110、部分回答 9、未作答 58，指数 4.33。逐题核验零工具。1 题在服务调用层出现一次失败，Pi 和 Puck 均仅有一次有效回答。正式样本补跑 0。[AA 逐题结果](../../abra-experiments/task-5-frontier-bench/g1/aa/results.json) · [服务重试回执](../../abra-experiments/task-5-frontier-bench/g1/aa/provider-retry.json)

G1 已核验全部 1,463 份首答及 7 个 Run 的清理终态。平台共记录 1,464 次服务请求，其中 1 次失败。有效作答每题 1 次，工具调用与外层补跑均为 0。HLE-Diamond 正确 254/1,000，推理 172/500、知识 82/500、纯文本 208/728、含图 46/272。204 道选择题全部成功提取，规则与裁判一致。45 项校验和通过，受限目录权限异常 0，验收时 `eval-pre` 在途 Run 0。[门禁核验](../../abra-experiments/task-5-frontier-bench/g1/gate.json) · [分数及抽查](../../abra-experiments/task-5-frontier-bench/g1/summary.json) · [逐题结果](../../abra-experiments/task-5-frontier-bench/g1/results.jsonl) · [校验和](../../abra-experiments/task-5-frontier-bench/g1/checksums.sha256)

HLE 四批 Run 按顺序为 `b5405695-b86c-4fa9-a211-3a08a286ec33`、`9ce894ac-d320-46d8-af2d-b72b2c2e2bec`、`e0511331-ecd6-4871-9837-1ac1d492993b`、`82b183c7-b0e0-4951-bd29-80b6a0790e29`。17 份首答共重放裁判 20 次，全部获得有效判定。首批 4 次未取得有效判定的原裁判正文缺失，回放起逐题留存异常证据。对无有效判定的裁判 `length`，回放预算从 4,096 提高至 32,768，固定原答案哈希、服务、模型、提示、`medium` 与零温度，每题至多两次判分回放。[首批回放](../../abra-experiments/task-5-frontier-bench/g1/hle-1/judge-replays.json) · [判分版本](../../abra-experiments/task-5-frontier-bench/g1/grading-provenance.json)

### DeepSWE 工程轮与并发对照

镜像导入和首题使用独立锁。首题原版摘要确认后即可定标、作答、独立回放和核销。余下 110 题须等全部 111 个原版摘要和首题闭环。首轮首题环境验证禁网、IPv6 回环及磁盘余量，提交前、提交后、空操作依次为 0、1、0。工程轮成绩和 51 题初始化补跑均独立封存。正式轮重新定标，通过首题后单波提交余下 110 题。

开发机直连仅供选取初始参数。突发和错峰各 110/110 返回 201，逐个回读 404，均有请求 ID。创建峰值分别为 110 和 22，P50 为 1.68 和 1.39 秒，P95 为 11.62 和 2.02 秒。背景实例分别为 43 和 26。错峰每组 22，创建返回后间隔 1.1 秒。首波 51 次初始化失败的原始 HTTP 信息缺失，服务端日志查询未获授权。[直连对照](../../abra-experiments/task-5-frontier-bench/g2/creation-probes/)

旧判分环境存在登录 Shell 覆盖原镜像 PATH 的问题。修复后校验直接命令及嵌套登录 Shell，按冻结清单复核受影响的 38 份补丁，原记录保留。删除请求偶发 503，按实例标识和归属回查，以 404 为准。上述复核不改变正式轮计分。

新提交 `be9724b9565a820770e15caa04c4e69a2ce5daed` 已推送至同一分支，父提交为 G1 冻结版本。五步检查通过，三组测试 261、151、54 项，UID 1001 容器 31 项，Task-4 六组回归通过。首次构建请求 `f6038601-6817-40b7-ba36-64ef9e8e78b2` 返回与旧轮相同的 CI 对象未找到错误，零会话且清理完成。等摘要探针 `96161e0f-0113-430e-b0fb-a3fe6ea9514e` 由云效 455 交付 `linux/amd64` 镜像 `sha256:c46facd6032cc7c6607b2dce15aa914d03f409c6a3fb80f79ebe9ce3781c85f1`，OCI revision 与推送提交一致。[新运行时](../../abra-experiments/task-5-frontier-bench/g2/formal/runtime/)

**新运行时验收通过，沿用 G1。** 新旧差异限于通用模式的 FC 初始化、命令环境、合成探针及相应测试。闭卷求解仍走本地分支，提示、模型设置、零工具、图像传递、轮次和裁判未变。新镜像 2400 像素原图哈希、视觉答案、匿名 FC 401、两题各一次模型调用且零工具和配置净化均已核验。[回执](../../abra-experiments/task-5-frontier-bench/g2/formal/runtime/verified.json)

**真实链路对照通过，正式采用 A。** 同一组 110 个私有模板、2 vCPU、8 GiB、禁网、相同合成初始化后保持 360 秒。两组背景实例均为零，均无模型或工具调用，110/110 完成初始化并逐个确认 404。A 同步请求跨度 209 毫秒，创建 P95 为 2.249 秒。B 每组上限 22，上一组创建完成后等 1.1 秒再提交，平台分配时间计入实际跨度 346.481 秒，创建 P95 为 3.232 秒。常驻峰值均为 110。旧轮故障未复现，原因未知。[A 回执](../../abra-experiments/task-5-frontier-bench/g2/abra-creation/A/summary.json) · [B 回执](../../abra-experiments/task-5-frontier-bench/g2/abra-creation/B/summary.json)

A Run `d7995562-6898-4a5d-9563-bc8e1c67a2b8`。B 依次为 `a39c1081-80f5-445d-b137-48ccf9fa2b3d`、`a3467ee0-b81a-4402-81aa-5a0d30c3a565`、`f159c500-f16c-40c8-b9c6-e8a86833307d`、`14f73633-6582-4a99-bef7-373fedcd8c1b`、`614039dd-b470-4909-9b9c-53308582dbe6`。正式作答总目标 128，每次最多准入 110，确认已创建后可补其余槽位。达到上述集中失败或持续限流条件时后续放行改用 B，鉴权、配额或创建归属不明时先核查。上海时间 15:08:31 已核验并移交旧批全部模板和临时标签。[移交账本](../../abra-experiments/task-5-frontier-bench/g2/scale/transfer.json)

最终提交上另做一次故障注入。首个 429 由本地模拟，退避后仅发出一次真实创建，故意丢弃成功响应，按标识找回并连接同一实例，核销 404。19 项编排回归和 Task-4 六组测试通过。新版本首次 CI 请求未创建会话，按相同请求自动恢复至云效 456。[故障演练](../../abra-experiments/task-5-frontier-bench/g2/formal/recovery-runtime/drill/)

### G3 共享环境

AutomationBench 使用锁定版 CLI 默认的 `toolset="api"`。工具集转发官方 `api_search`、`api_fetch`，并保留其无状态编码工具 `base64_encode`；内层调用官方函数，由 `api_fetch` 原生执行预计算的逐题服务白名单。DeepSeek 模型卡给出的 60.5% 作为外部参考，该行的工具集未披露。[冻结源码核验](../../abra-experiments/task-5-frontier-bench/g0-protocol-check.json)

OfficeQA 双容差对照依次为 1/0、0/0、1/1。AutomationBench 终态正负对照为 1/0，发布镜像 `sha256:d4ea9f44e4a90de668508a2579b37d4723c13bf00b2d8836d003a74007f0acc1` 已核验，本机任务镜像和分析机临时包已移除。OfficeQA 发布镜像 `sha256:a7ccaae7ac676a4823da3a7282b672f5f78ff5932cd09ebb472411726d39968d` 已核验。两张镜像独立加锁，均使用锁定的 amd64 Python 基础镜像和带哈希的离线包。两项发布后本机任务镜像、共用基础镜像、分析机临时包均已清理，开发机恢复原有 1 个镜像 ID。[OfficeQA 发布回执](../../abra-experiments/task-5-frontier-bench/g3/office/image.json) · [OfficeQA 定标](../../abra-experiments/task-5-frontier-bench/g3/office/calibration.json) · [终态判分](../../abra-experiments/task-5-frontier-bench/g3/automation/rubric-controls.json) · [发布回执](../../abra-experiments/task-5-frontier-bench/g3/automation/image.json)

两项各以一题、并发 1 验收后共享 128 路。扩跑按空槽滚动提交，末尾不足一组时立即放行。已提交的会话保持原 UUID。两项均沿用 G2 正式提交。

## 锁定版本、基准协议与模型资源基线

| 类别 / 阶段 | 固定标识与锁定快照 | 已核实规模、协议参数与安全边界 |
|---|---|---|
| 被测模型与全榜固定离线裁判 | 被测模型：`deepseek-v4.1-flash-1017`<br>主力服务：`ds41_metagross_tmp_router`（PAI-EAS，670 并发）<br>备选服务：`deepseek-v41-flash-v6-four`（480）/ `v6-six`（360） | 凭据沿用 `.private/llm/*.env`（`0700`/`0600`）。**被测配置**：`input=["text","image"]`、`contextWindow=1048576`、`maxTokens=262144`、`reasoning=true`、`thinkingLevelMap={"max":"max"}`、`compat.requiresReasoningContentOnAssistantMessages=true`、`samplesPerCase=1`，保持现有默认采样参数不额外覆写，对齐 [DeepSeek-V4.1-Flash-1017 官方卡](https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1017/blob/08c8657f02291e11b6f6b63e0e16014f8e748518/README.md)。**第五领域固定离线裁判**：统一锁定 `ds41_metagross_tmp_router` 的 `deepseek-v4.1-flash-1017`（固定 `reasoning_effort="medium"`、`temperature=0`） |
| 阶段一 · 数学（163 题） | `eth-sri/matharena`：`d98156fa67822629b7554faabeeea5682f4ad0ca`<br>`MathArena/arxivmath`：`f0a9cf83259855c31b37168eca646ec6f0e2598c`（103 题）<br>`MathArena/arxivmath-0626`：`dca0d771ab20c1b8e8c50d0921bf693f7bfe663d`（48 题）<br>`MathArena/apex_2025`：`ac8a641db12cc87be39e61ea89f2e04c80c5f2e7`（12 题） | 已核实 `arxivmath` 与 `arxivmath-0626` 题面及论文源重合数均为 `0`（合计 **151** 题，避开 `0826` 起引入容器与裁判的配置），对应 `configs/competitions/arxiv/{all,june}.yaml`；`Apex` 对应 `configs/competitions/apex/apex_2025.yaml`（**12** 题）。统一经 `.format(problem=...)` 转义 `\boxed{}`，单容器纯闭卷无工具、空 `system` 提示词，复用锁定版 `extract_and_grade`（`strict_parsing: false`）确定性判分 |
| 阶段一 · 知识与科学（1,300 题） | `cais/hle-diamond`：`04eeb7efa7e3e4f83a00cbd5ce436a38fd5dda23`（1,000 题）<br>`centerforaisafety/hle`：`22ed3074b1e7b134bcbc09028d0ba320839b0655`<br>`ArtificialAnalysis/AA-Omniscience-Public-v1.1`：`1f9cbcec472000b28f9782205f1ef9498b45bd21`（300 题） | `HLE-Diamond` 实测含 **728** 道纯文本题与 **272** 道含图题（最大 Data URI `2.61 MiB`，`26` 张宽高超 `2000px`；推理/知识各 500 题，`exactMatch` 796 / `multipleChoice` 204），题面、图像、答案、Canary 与原始回答严格隔离于 `.private/task-5-frontier-bench/hle_diamond/`。`AA-Omniscience` 锁定 `2026-10` 新版 `v1.1` 仓（300 题跨六大领域：理工数学 60、软件工程 60、金融/医疗/人文社科/法律各 45，区别于旧版 `v1.0` 的 600 题仓）。外层均单容器纯闭卷无工具并挂载各自官方 `system` 提示词，归档后由固定离线裁判判分 |
| 阶段二 · Coding（113 题） | `datacurve-ai/deep-swe`：`0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea`（113 题）<br>源镜像：`public.ecr.aws/d3j8x8q7/swe-bench-202605:<ext_id>-v1.1`<br>上海私有仓：`spx-sandbox/deep-swe-v1.1` | 全量 113 题 `task.toml` 统一声明 `2 CPU / 8192 MiB / 20480 MiB`、禁网作答限时 `10,800s`（3 小时）、独立禁网判分限时 `1,800s`（30 分钟），交互上限 `500` 步，沿用 `AbraNext` 内置 `Pi` 脚手架与原生 `system` 提示词。原版 `linux/amd64` 镜像按 `<task_id>` 长期保留于带精确版本号的上海内网不可变私有仓；`tests/` 与 `solution/` 严禁进入作答镜像或作答容器，正式计分补丁严格按上游 `[[verifier.collect]]` 仅收取 `<base_sha>..HEAD` 已提交差异，在同模板全新干净 FC 实例内注入 `/tests/` 执行官方 `test.sh` + `grader.py` |
| 阶段三 · Search 与通用 Agent（733 题） | `databricks/officeqa`（HF）：`763a8366abf2a3605c381d53586d844dc60fa756`（Pro 133 题 + 697 份解析文本及 1 个压缩包 `458.1 MiB`）<br>`databricks/officeqa`（GH）：`7b9a3c154ef9fb40215bb67934afc43e6799de16`<br>`zapier/AutomationBench`：`4a8e1061254004d9dac807054eed33fad7d1ff14`（`v1.0.6`，公开核心集 600 题）<br>上海私有仓：`spx-sandbox/officeqa-pro-v1`、`spx-sandbox/automation-bench-v1.0.6` | 两项基准均采用上海 FC **单共享私有禁网模板**隔离运行（仓库名携带精确版本以区分 `OfficeQA Pro V2` 及后续迭代）：`OfficeQA Pro` 133 道 `hard` 题、受限语料缓存与原始回答存入 `.private/task-5-frontier-bench/officeqa_pro/`，内层以非 root 运行用户配合 `root:root 0444` 实现内核级真只读公报库保护，沿用 `Pi` 原生提示词与检索/执行工具，由官方 `reward.py` 纯规则判分；`AutomationBench v1.0.6` 取 6 个正式业务域共 600 题（排除不计分的 200 题 `simple` 域），内层镜像从锁定 Git 提交安装 Python 3.13 运行时并物理删除 `domains/` 与 `rubric/` 题库断言模块，开发机离线预算 `allowed_services` 白名单随 `initial_state.json` 传入（零 `assertions` 暴露），外层禁用全部 Pi 内置工具并替换为基准官方 `SYSTEM_PROMPT`，按官方 50 轮助手回复边界转发 API 工具集并取回 `world_state.json` 离线执行确定性断言判分 |
