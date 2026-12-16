# Task-17 双服务评测执行计划

**首轮与 [Suwen 限定补跑](#suwen-限定补跑utc)均已复判和核销。** 两路分母各为 2,679 题。KD 全部可判分，Suwen 合并后 2,678 题可判分，1 题因原图超出服务尺寸限制保留未决。见[成绩和轨迹长度汇总](summary.html)及[双服务对比报告](report.md)。按[需求](brief.md)使用 [general-rollout 跨批入口](../../general-rollout/README.md#跨批采集入口)，两路独立运行、合计核算资源。

## 题单与派发顺序

从 [Task-13 正式协议](../task-13-omni/datasets.md#公开评测速查)和[取题规则](../../abra-experiments/task-13-omni/sample.py)生成一份受限索引，保留项内原题序。三项固定子集沿用原样，不重抽。第七轮的 512 道公开回归题和 800 道训练题不适用于本次评测。两路均关闭训练，按[版本目录](../../general-rollout/configs/pools.json)校验来源、材料、各项计数与有序索引 SHA-256。只输出摘要。

| 优先级 | 分项 | 框架标识 | 每路题数 |
|---:|---|---|---:|
| 1 | DeepSWE | `deepswe` | 113 |
| 2 | OfficeQA Pro | `office` | 133 |
| 3 | BrowseComp-Plus | `browsecomp` | 150 |
| 4 | AutomationBench | `automation` | 120 |
| 5 | Apex 2025 | `apex` | 12 |
| 6 | ArXivMath | `arxivmath` | 151 |
| 7 | HLE-Diamond | `hle_diamond` | 1,000 |
| 8 | MMMU-Pro Vision-only | `mmmu_pro` | 300 |
| 9 | IFBench | `ifbench` | 300 |
| 10 | AA-LCR | `aa_lcr` | 100 |
| 11 | AA-OmniScience Public | `aa` | 300 |

主批优先派发耗时长的工具题，让独立验证和其他作答重叠。分项首题验收、镜像准备、工具槽或限流阻塞时，立即扫描后项补位，解除后恢复优先级。不要等整项结束再启动下一项。

## 版本与服务

工作区 `/SPXvePFS/users/wndai/abra-rollout` 的 `main` 登记基线为 `d73cc21e53b7bb5aa3db9a12177baed8023113df`。实跑版本见[启动记录](#2026-12-16-启动记录utc)。外层使用 `/SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext` 的 `wndai/task-13-omni`，核验远端后在请求顶层固定 `257a67623ee1cbf0bb98f15806075146bbacda28`。两路先完成构建对照，核对镜像摘要一致，再启动评测。历史[构建记录](../../abra-experiments/task-16-general-rollout/t16-b05/build.json)仅供核对。

两路均从[模型配置](../../general-rollout/configs/models.json)指定服务，请求 `deepseek-v4.1-flash-1214`，思考档位 `max`，使用相同的默认采样策略。凭据由框架从对应私有配置加载。

| 服务 | 开发机 | 沙盒 | 实验目录名 |
|---|---|---|---|
| `ds_flash_1214_kd` | `url` | `sandbox_url` | `t17-kd` |
| `ds_flash_1214_suwen` | `url` | `url` | `t17-suwen` |

HLE-Diamond、AA-OmniScience、AA-LCR 和 BrowseComp-Plus 沿用 `ds41_metagross_tmp_router` 的 `deepseek-v4.1-flash-1017` 和[原裁判配置](../../general-rollout/benchmarks/_llm_judge.py)。保留独立 DeepSeek 裁判与发布方裁判的差异，其余项目沿用原评分器。Suwen 开发机响应名为 `deepseek-flash`。首题分别核对请求模型、归档模型、响应别名和思考回传。保留原模型校验，若归档身份不符，隔离该路核查。别名本身无法确认后端版本。

## 并行启动与恢复

1. 按[登录说明](../../docs/abra-login.md)核对账号、租户、owner、实际在途、沙盒余量、服务额度、模板环境净化和超时。先查已有回执和资源归属。实验放在 `abra-experiments/task-17-deepseek-1214/` 下，各自使用上表目录、独立锁、固定 UUID 回执、配额账本和结果。批名用各自目录名加 `-pilot` 或 `-main`。重启从原目录接续，提交状态不明先查原 UUID。
2. 两路并行，各以并发 1 跑同一道 IFBench 首题。独立完成提交、归档、评分与复判，验收合格即放行本路。正常零分也可通过。首题计入分母，主批各余 2,678 题。工具、图像和独立测试链路在相应分项首批核实。
3. 使用 `allocate` 与 `run` 分路调额。两个实验的账本不会自动合计，统一核算平台余量、在途保留和实际共享额度。两路调额后均设作答 128、独立验证 8、沙盒 136、裁判 8、工具 144。合计工具上限 288，实际同时在途受 272 个沙盒上限约束。验证占工具和沙盒，满配需容纳 256 作答及最多 16 验证。容量不足时等分可用余量，释放确认后再转配。服务和裁判按真实额度关系配置，密钥不同不能证明配额独立。
4. 按[工作区规则](../../AGENTS.md#连续派发与故障隔离)隔离异常。额度耗尽暂停共用该额度的新增提交，独立服务继续。模型失分不重采，仅判分故障重放归档原件。核实为基础设施故障才按框架上限补跑。未决保留在原分母。

## 执行与复核

按分项核验题集一致，报告同题差异、分数、未决、耗时、实际并发、每分钟输入和输出量及缓存命中。按每百万 tokens 未命中输入 0.30 美元、缓存读取 0.006 美元、输出 1.20 美元估算作答费用。缓存命中从总输入扣除，缺测单列，裁判另计。

### 2026-12-16 启动记录（UTC）

**两路共用[题单摘要](../../abra-experiments/task-17-deepseek-1214/coverage.json)。** 依次使用 Task-13 的公开取题规则和当前目录校验器，11 项来源与冻结子集均吻合。受限索引 `.data/pools/task-17-deepseek-1214/index.json` 的 SHA-256 为 `4a88705001c352846048a9654d4fc77e8c1c5ac4252034d8f62e162177588cde`。每路 1 题首批、2,678 题主批，训练项为零。逐项采样、工具、执行环境与外部榜的差异沿用[公开协议](../task-13-omni/datasets.md#公开评测速查)。

框架实跑提交为 `002a4031654dc12e7e85a9ded93bfaa061ba2546`，外层远端与本地均为上述锁定提交。CLI 0.1.14、Node 24.22.3。账号、owner、租户挂载与默认模板修订 `8566430955a7def9` 已核实。构建时清空 29 个普通变量和 24 个私密变量，核实两个 linux/amd64 镜像摘要均为 `sha256:b39d67ac8187afc236d0be25e19a5c5d2094daae7bb3713095eda0a753e24851`。启动前全量扫描的两条在途 Run 于 07:31:32 回读均终态，07:32:47 近页复核无在途。批前快照无活动 FC 沙盒，无需新增逐题镜像。整题预算 10,800 秒，独立验证另计。

| 实验 | 构建与镜像 | IFBench 首题 Run ID | 配额账本 |
|---|---|---|---|
| [KD](../../abra-experiments/task-17-deepseek-1214/t17-kd.json) | [构建](../../abra-experiments/task-17-deepseek-1214/t17-kd/build.json) | `c2213fb3-e1df-4d51-a72b-ab5e82f406e7` | [KD 配额](../../abra-experiments/task-17-deepseek-1214/t17-kd/allocation.json) |
| [Suwen](../../abra-experiments/task-17-deepseek-1214/t17-suwen.json) | [构建](../../abra-experiments/task-17-deepseek-1214/t17-suwen/build.json) | `2550b173-f698-43c7-9a54-920604713457` | [Suwen 配额](../../abra-experiments/task-17-deepseek-1214/t17-suwen/allocation.json) |

两路开发机探针与 1017 裁判均成功生成。KD 与裁判的开发机及沙盒网关主机、服务档位均相同，按共用额度配置暂停规则，Suwen 1214 使用独立服务入口与配额记录。实际计费池关系未获平台确认。本轮未触发额度耗尽。账户硬上限未公开，按本任务合计最多 256 作答、16 验证、16 裁判执行，分别核对旁路占用与限流。07:38:26 两路首题均已受理，各保留 1、排队 1，可见会话均为 0。

**两路首题均通过。** [KD 首题](../../abra-experiments/task-17-deepseek-1214/t17-kd/t17-kd-pilot/decisions.json)与 [Suwen 首题](../../abra-experiments/task-17-deepseek-1214/t17-suwen/t17-suwen-pilot/decisions.json)请求参数指纹和归档身份均匹配 1214、max，非空思考各一次。IFBench 宽松、严格及复判均得 1 分。模型调用耗时分别为 116.125 秒、7.279 秒。两批 07:42:11 核销，删除调用为零。沙盒流式审计未保留响应模型别名，开发机 Suwen 探针的短名不能独立确认后端版本。

**主批材料逐题一致。** 每路 2,678 题中 516 题使用独立容器，2,162 题使用单轮环境。两份清单有序材料摘要均为 `26ab5235746fa33d8f33bac4048d29106c432be9b5f9e376effad224a3877242`。Suwen 于 07:43:42、KD 于 07:43:48 各分配作答 64、工具 24、验证 8、裁判 8。首波各派 DeepSWE 24、Apex 12、ArXivMath 28。[KD 首个主批 Run](../../abra-experiments/task-17-deepseek-1214/t17-kd/t17-kd-main/runs/fde3b22c-02d1-47a1-86cd-0e767b984d9b/receipt.json)和 [Suwen 首个主批 Run](../../abra-experiments/task-17-deepseek-1214/t17-suwen/t17-suwen-main/runs/de6bd8e7-cb2c-4068-b171-0615b097be64/receipt.json)各含 4 题。其余 Run 按各批 `runs/` 回执定位，合计容量见[共享盘点](../../abra-experiments/task-17-deepseek-1214/shared.jsonl)。

### 扩跑与异常复核（UTC）

07:46:53 两路均应用 128 作答、48 工具的分配，07:50:14 KD 可见 128 个会话。平台排队标签会覆盖已生成的会话，分别记录保留、平台标记、AgenticFS 可见量和缺测，不能将三者相加。07:53:42 读取在途会话时，Suwen 118 个会话中 51 个出现空内容连接错误，KD 128 个会话未见同类错误。07:53:51 将 Suwen 作答上限降到 64，原有请求自然排空。07:58:35 检查时在途记录中最后一次此类错误在 07:54，07:58:47 恢复到 96。两路的调额记录见 [KD](../../abra-experiments/task-17-deepseek-1214/t17-kd/allocations.jsonl) 和 [Suwen](../../abra-experiments/task-17-deepseek-1214/t17-suwen/allocations.jsonl)。

**连接错误的原件复核。** Pi 在后续请求中省略失败的空回合。部分连接错误未被冻结版采集器归入空传输，导致原回放校验隔离整题。使用[任务内复核程序](../../abra-experiments/task-17-deepseek-1214/transport.py)按原始日志哈希、运行身份、空内容、错误指纹、零用量和无有效响应逐回合验证。只在内存中标记核实的中断回合，重新执行原模型、工具、思考回传和逐请求校验，核实已完成的原件后在原账本接续。复判时重新取证，保留批内 `transport/` 的事件和摘要。带有效结束原因、未知错误、非零用量及篡改思考回放的反例均被拒绝，已抽查 ArXivMath 和 DeepSWE 评分可重放。框架、裁判、作答与原始归档保持冻结，未增加作答次数。

08:01:59 Suwen 恢复 128 作答。08:03:01 和 08:03:05 按在途 Run 与会话交叉检查，KD 与 Suwen 各保留 128 作答，分别可观察到 127 与 77 个活跃作答会话。平台对两路都标记 128 个排队。

**共享模板修订变更。** 08:03 发现默认模板从 `8566430955a7def9` 变为 `9029aa6a0a35151b`。默认镜像已变，两个控制器的提交均显式指定外层 SHA。逐组比对[变更前后工具、单轮及验证 Run](../../abra-experiments/task-17-deepseek-1214/profile-9029aa6a0a35151b.json)，实际镜像、资源、模型及其他运行配置一致。旧版框架在启动时要求共享修订号完全相等，直接重启会失败。接续和核销通过[模板核验入口](../../abra-experiments/task-17-deepseek-1214/profile_guard.py)调用原框架，独立固定当前共享修订号并核验身份、净化键集合、模板实效和逐 Run 镜像。原配置与回执保留启动时修订号。08:05:04 Suwen 复用原账本接续。

**服务波动和计分边界。** Suwen 在 08:05 至 08:10 及 08:32 至 08:38 出现成批连接错误。08:09:49 降至 96 槽，08:27:52 试升 112 槽，08:36:54 回调 96 槽。08:50 至 08:51 出现流式中断和上游终止，08:51:44 暂停新增作答，保留收集和判分。[开发机流式探针](../../abra-experiments/task-17-deepseek-1214/service-probes.jsonl)与在途实际调用恢复后，08:53:04 从 64 槽接续，08:56:37、08:59:52、09:26:02 分别调到 80、96、112 槽，09:27:02 恢复至 128 槽。KD 作答上限保持 128。

对仅返回思考片段后断流的中间回合，单独验证原始日志只有思考片段、片段哈希与响应一致、无有效结束原因、零用量、无工具调用和文本交付。核对 Pi 在下一次请求中实际省略该失败回合，保留片段哈希，拒绝未匹配的片段。遇本地轮数上限，核对最后一条无请求的本地错误与真实响应数，仍按原评分器处理上限。完成原件复核后按[框架操作手册](../../general-rollout/README.md)解开对应分项的作答暂停。原件无交付的事件留在隔离账本，触发暂停的样本另存批内 `hold-audit/`，不因解除暂停重采。框架的[受控补跑入口](../../general-rollout/core/reconcile.py)不放行已形成作答归档的服务端中断。此类记录按 `no_delivery` 复核，保留在固定分母，单列未决。

**KD 控制器接续。** 控制器两次以 143 退出，分别于 09:25:52 和 09:35:52 复用原账本接续。对提交未确认的 [Run](../../abra-experiments/task-17-deepseek-1214/t17-kd/t17-kd-main/runs/c2b857b2-2c34-4a54-8173-743f41e92c54/receipt.json)按原 UUID 回读，确认在途后沿用原回执，未重复提交。

### 2026-12-16 在线调整 DIND 并发（UTC）

**09:37:38 两路各将工具上限从 48 提到 144，其他分配不变。** DIND 指作答或独立验证在沙盒内使用隔离容器。调整前，框架在工具槽紧张时优先保障一个验证，剩余槽位优先派发作答。KD 长期只有 1 个在途验证。09:37:43 Suwen、09:37:45 KD 的快照均确认采用新上限，KD 的在途验证增至 8 个。Suwen 调额前已完成作答，核实其剩余验证即可。按[共享盘点](../../abra-experiments/task-17-deepseek-1214/shared.jsonl)分开核算工具上限 288 和物理沙盒上限 272，按[并发观测](../../abra-experiments/task-17-deepseek-1214/capacity-observations.jsonl)区分保留、排队、准备、实际运行和未知状态。

原始配置、协议和题单清单哈希保持不变。[调额和恢复校验](../../abra-experiments/task-17-deepseek-1214/capacity.py)在分配锁内保存 [KD 变更证据](../../abra-experiments/task-17-deepseek-1214/t17-kd/capacity-change.json)与 [Suwen 变更证据](../../abra-experiments/task-17-deepseek-1214/t17-suwen/capacity-change.json)，原地更新各自运行上限并通过框架分配接口仅修改工具槽。此次调额未暂停控制器。两路原批次、清单及各 11 项放行证据均复核通过。原版裸入口要求运行上限和初始配置全等，接续及核销用 `profile_guard.py`，主批复判用 `transport.py`，汇总用 `compare.py`。这些任务入口将运行上限与变更证据逐项比对，保留原模型与批次校验。

### 首轮复判与核销（UTC）

**首轮两路 5,358 份记录均已归档复核，5,313 题有复判分数，45 题未交付。** Suwen 于 09:31:53 结束作答、09:42:05 结束主批调度，KD 于 11:43:13 结束作答、11:43:34 结束主批调度。全部配额归零。每路 113 份独立验证均有原件，未重新采样。

在实验目录使用 `capacity.py check` 核对调额和批次身份，按服务使用 `transport.py` 的 `certify` 复核主批。[配对汇总程序](../../abra-experiments/task-17-deepseek-1214/compare.py)校验 11 项题序、材料摘要、服务身份、首次作答及复判，生成[配对结果](../../abra-experiments/task-17-deepseek-1214/comparison.json)。[终止审计](../../abra-experiments/task-17-deepseek-1214/audit.json)另按会话和任务身份回读 45 个未交付样本，核对末次错误摘要与交付事件。两路有独立的 Run 集合，5,358 个 Session 和 Task 均各自唯一。

每路通过 `profile_guard.py` 调用原框架的 `report`、`retire`、`report`、`settle`，核对归档、DIND 终止回执、平台终态和云端存量。见 [KD 主批](../../abra-experiments/task-17-deepseek-1214/t17-kd/t17-kd-main/report.json)、[Suwen 主批](../../abra-experiments/task-17-deepseek-1214/t17-suwen/t17-suwen-main/report.json)及[资源核销](report.md#资源核销)。首轮批次均已封存，补跑使用独立批次。

### Suwen 限定补跑（UTC）

**本次授权仅覆盖首轮 45 题未交付记录。** [筛选与复核程序](../../abra-experiments/task-17-deepseek-1214/retry_scope.py)将[原审计](../../abra-experiments/task-17-deepseek-1214/audit.json)的样本摘要与 Suwen 首轮判定、交付事件及原索引求交，要求恰好匹配 33 题 BrowseComp-Plus 和 12 题 HLE-Diamond。44 题末次错误为上游错误，1 题首轮原因未明。保持原项内题序，45 个样本排序后集合摘要为 `64d94c95d86caab3df4e387683867240e50a14afcf2ef482cc03d1400410cd14`，受限索引、分项及原证据摘要见[补跑范围](../../abra-experiments/task-17-deepseek-1214/t17-suwen-retry/scope.json)。

独立实验 [t17-suwen-retry](../../abra-experiments/task-17-deepseek-1214/t17-suwen-retry.json) 仅设一批 `t17-suwen-45`。12:06:20 全账号核对原 2,745 个 Run 均终态，无其他在途。复用原 Suwen 构建回执，未新增构建请求。重新核对账号、额度、沙盒存量及默认模板 `9029aa6a0a35151b`，净化 29 个普通变量和 24 个私密变量。框架提交 `7cddd615d5190f7ce181d12d6952f6ef0a5c3846` 与首轮的 `general-rollout` 树相同。沿用原外层提交和镜像，逐题材料、提示、工具及参考哈希相同。服务、max 思考、采样、裁判和评分配置不变。作答、工具、验证、沙盒和裁判分别为 128、144、8、136、8。整题预算 10,800 秒。未改框架或裁判。

12:07:18 启动分项验收。[BrowseComp-Plus 首题](../../abra-experiments/task-17-deepseek-1214/t17-suwen-retry/t17-suwen-45/runs/735c7fd2-0e84-44e4-b8a1-180680979f79/receipt.json)与 [HLE-Diamond 首题](../../abra-experiments/task-17-deepseek-1214/t17-suwen-retry/t17-suwen-45/runs/5b503334-6e07-4691-a517-f8deb3d8b476/receipt.json)均计入补跑。HLE 首题未交付，转到下一道授权题。首轮与本批服务、材料和协议一致，复用原验收可避免其余 42 题继续等待。

**12:11:40 批量派发剩余 42 题。** 12:11:22 暂停新增派发，原沙盒继续运行。[补跑接续入口](../../abra-experiments/task-17-deepseek-1214/retry_run.py)在原批次锁内重新核对 45 个样本、两项首轮验收、成功复判及工具调用证据，仅对本次清单沿用[原验收](../../abra-experiments/task-17-deepseek-1214/t17-suwen-retry/approval.json)。保留原控制器的所有限额、隔离规则和在途回执。12:11:52 确认全部受理。14 个作答 Run 共 45 题，无重复，后续[实际并发](../../abra-experiments/task-17-deepseek-1214/t17-suwen-retry/observations.jsonl)另按会话和归档核对。原始失败留存，只有首次可复判分数进入合并成绩。

**12:44:33 补跑调度结束，12:45:42 整批核销。** 峰值 37 题作答、33 个 DIND、0 个独立验证。原 [1017 裁判](../../general-rollout/benchmarks/_llm_judge.py)代码的 SHA-256 为 `370d220beefcd16651b7ac2fa5519b73ab7374a5f51207579f9a51ef414a1377`。[复判记录](../../abra-experiments/task-17-deepseek-1214/t17-suwen-retry/t17-suwen-45/decisions.json)中 44 题有分数，1 题两次均因[图片尺寸限制](../../abra-experiments/task-17-deepseek-1214/t17-suwen-retry/image-limit.json)未交付。未改图或改用其他服务。[分片终止回执](../../abra-experiments/task-17-deepseek-1214/t17-suwen-retry/t17-suwen-45/retirement.json)核实所有实例释放，[整批资源](../../abra-experiments/task-17-deepseek-1214/t17-suwen-retry/resources.json)回读 15 个 Run，其中 1 个复用首轮构建。新增 14 个作答 Run，全任务去重后合计 2,759 个，新增云端删除调用为零。

[合并程序](../../abra-experiments/task-17-deepseek-1214/retry_compare.py)先按旧账本复算[首轮结果](../../abra-experiments/task-17-deepseek-1214/comparison.json)，验证完整文件摘要一致，再校验 45 份补跑记录与原未决集合完全相等。按首次有效记录合并后重算 11 项、主次指标、同题分歧和费用。新增用量与累计用量单列，计时累加各批作答时段。对[补跑后结果](../../abra-experiments/task-17-deepseek-1214/comparison-after-retry.json)另从原先两路及补跑判定文件逐项核对，确认 5,403 个作答 Session 和 Task 分别唯一，5,358 个计划样本中共 5,357 个有复判分数，KD 及其他 9 项结果不变。

### 评测汇总交付

[HTML 汇总](summary.html)按[评测报告写作 SOP](../../docs/evaluation-report.md)呈现合并成绩与[输出长度统计](../../abra-experiments/task-17-deepseek-1214/output-lengths.json)。沿用合并程序选定的首次有效作答，从已判分且有计量的记录按题汇总各轮作答输出，使用框架分布函数计算中位数与 P95。KD 计入 2,679 题，Suwen 计入 2,677 题。核对分项输出合计、各项成绩和两表均值，离线检查桌面、手机和 A4 打印版。逐题回执和运行账本沿用本机归档。
