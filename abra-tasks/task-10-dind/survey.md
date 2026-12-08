# General Eval 同时支持 FC 和 Sandbox v2 DinD 的可行性调研

**FC 和 DinD 长期作为两个正式后端维护，均可用于新评测。** 对需要独立沙箱的评测，DinD 通过该项验收后默认使用 DinD，仍可通过配置显式选择 FC。验收前继续默认使用 FC。每批记录实际选用的后端，续跑沿用原配置。

现有证据足以开始适配，当前没有必须先请平台同事答复的问题。优先用 DeepSWE 验证作答、补丁归档和独立判分，再覆盖 OfficeQA 与 AutomationBench。闭卷评测继续使用原路径。

当前由外层 AbraNext 调用模型，通过阿里云函数计算（FC）管理独立的题目沙箱。Docker in Docker（DinD）让 Harness 在同一台 Sandbox v2 微虚拟机内启动题目容器。两种方案都保留外层编排和内层作答的分工。

使用 DinD 的主要收益是直接运行题目镜像，省去 FC 模板构建、私有化、续租和批量核销。主要代价是内外层共享资源，会话结束后无法补取仅存于本地临时盘的产物，独立判分也会占用 Abra 的运行额度。核心调度策略可以复用，提交、归档、资源计数和判分入口需要适配。速度和成本尚无同条件对照。

调研截至 2026-12-06，范围为 `eval-pre`、Abra CLI 0.1.14、[general-eval](../../general-eval/README.md) 和 AbraNext 提交 `1bbb37a8e8c9afb0969af9a5d9118bbc43a1ba63`。下文区分平台说明、源码与历史实测、建议方案。**本次未提交 DinD Run。**

## 已确认的运行条件

### 当前评测属于平台单轮 Rollout

[提交入口](../../general-eval/evaluate) 已使用 Sandbox v2 和 `mode=rollout`。每个样本由外部给出一次任务，Agent 自主完成，单个 Run 可以包含多个样本。DeepSWE 最多 500 步、AutomationBench 最多 50 轮，均属于样本内部的模型和工具交互。[CLI 的 Interactive 模式](../../docs/cli-guide.md)允许外部向同一会话连续追加指令。平台所说的“交互模式多轮取消不自动清理内层容器”针对后者，不能据此推断单轮任务异常退出时的回收时点。

按 [DinD 平台说明](../../docs/dind.md)，默认模板关闭 DinD，提交时在配置顶层显式设置布尔值 `dind=true`。平台向外层 Harness 注入 Docker CLI 和 `DOCKER_HOST`，后者指向微虚拟机内的 Docker 服务。平台只提供 Docker 本体，当前设想不依赖 Compose 或 Buildx。`abra profile` 暂不展示 DinD 开关，验收时要核对实际容器运行结果。

### 无模型调用的独立 Run 已有先例

AbraNext 的 [会话入口](../../../AbraNext-infron/packages/pi/abra-core/general/session.ts) 已有 `initialization_probe` 分支，可执行指定工作并在模型请求前返回。历史上通过普通 Rollout 提交的 [A 组](../../abra-experiments/task-5-frontier-bench/g2/abra-creation/A/summary.json)和 [B 组](../../abra-experiments/task-5-frontier-bench/g2/abra-creation/B/summary.json)各完成 110 个 FC 初始化样本，合计 220 个，模型调用为零。

这验证了 Harness 可以自行决定是否调用模型。仍需新增纯判分分支，验证启动配置、文件传递、零模型请求和结果归档。无需等待平台提供专用判分命令。启动时是否仍需模型配置与运行时是否发起推理请求应分别核对。

### 镜像仓库与准备成本

[现有阿里云容器镜像服务（ACR）配置](../../general-eval/cloud/api.py)与平台说明中的上海内网仓库域名一致。DinD 对该仓库提供免登录只读拉取。优先按冻结摘要使用已保留的原版镜像，逐项确认仓库权限和摘要可用性。FC 专用派生层、入口和模板不再需要，原镜像的用户、环境变量、工作目录和初始仓库状态仍需保持。新增外部镜像仍可能需要同步到 ACR。

当前 DeepSWE、OfficeQA 和 AutomationBench 三项共 **108 个不同镜像摘要**。DeepSWE 113 题共 106 个，[OfficeQA](../../general-eval/cloud/office.json) 和 [AutomationBench](../../general-eval/cloud/automation.json) 各用一个。下表另列历史 SWE-bench Pro HARD-51 作容量参考，未计入 108 个。

| 样本范围 | 压缩大小中位数 | 最大值 | 依据 |
|---|---:|---:|---|
| DeepSWE，按 106 个摘要统计 | 0.79 GiB | 2.37 GiB | [题目锁定表](../../general-eval/cloud/deep.json)、[首批镜像](../../abra-experiments/task-5-frontier-bench/g2/images.json)、[补齐镜像](../../abra-experiments/task-5-frontier-bench/g2/formal/backfill-2/images.json) |
| SWE-bench Pro HARD-51，按 51 张统计 | 1.21 GiB | 5.39 GiB | [历史报告](../task-3-coding/report.md)、[末批镜像账本](../../abra-experiments/task-3-coding/batches/hard51-02/templates.manifest.json) |

HARD-51 中超过 4 GiB 的五张均为 ProtonMail，最大的是末批 case-017。该实验准备阶段占总耗时约 49%，包含跨仓同步和故障恢复。两批最后一次推送确认到全部模板可用分别为 2 分钟、3 分 25 秒，模板构建与传输有重叠。不能把 49% 当作使用 DinD 可节省的时间。

镜像层在同一实例内可复用，会话结束或 Pod 销毁后本地缓存清空。新 Run 按需拉取，不假定继承上一实例的缓存。平台同事表示可另行安排预缓存，默认覆盖范围尚未确认。先直接拉取，只有镜像加载显著影响吞吐时再讨论预热。平台给出的冷启动 P50 增量约 8.1 秒，具体题目拉取和解压另行计时。

## 建议保留的评测流程

| 评测 | 作答结束时保留 | 判分与隔离要求 |
|---|---|---|
| DeepSWE | 冻结基线到 HEAD 的已提交变更 `model.patch`、基线和摘要 | 单独提交无模型判分 Run，在同摘要的全新容器中应用补丁、注入官方测试，取回奖励、退出状态和逐测结果。未提交修改仅供诊断 |
| OfficeQA | 最终文本回答和运行回执 | 沿用外部评分，核对只读语料和两种数值容差 |
| AutomationBench | 实际导出的 `world_state.json` 和运行回执 | 沿用外部官方断言，作答只接触初态和允许的工具，隐藏断言留在判分侧 |

具体协议见 [Task-8 计划](../task-8-general-eval-framework/plan.md)。历史 SWE-bench Pro 的工作区补丁口径与 DeepSWE 不同，后续接入时按各自协议导出。

### 代码边界

| 位置 | 保留 | 适配 |
|---|---|---|
| AbraNext [沙箱](../../../AbraNext-infron/packages/pi/abra-core/general/sandbox.ts)和[工具](../../../AbraNext-infron/packages/pi/abra-core/general/tools.ts) | Agent 循环、工具语义、主子代理共享作答环境、限时和导出格式 | 新增 DinD 容器创建、命令与文件操作、取消、冻结、清理。工具始终绑定本题容器，失败不回退到外层 |
| [调度策略](../../general-eval/dispatch.py)和[控制器](../../general-eval/evaluate) | 优先级、首题验收、跨项补位、固定 UUID、配额暂停和重启接续 | 按后端准备输入和资源。DinD 取消 FC 密钥注入、模板就绪检查和存活查询。独立判分 Run 纳入共享并发、排队和重试账本，避免作答占满后判分长期积压 |
| [归档](../../general-eval/archive.py)和[判分](../../general-eval/cloud/answer.py) | 首次有效作答、哈希核验、计分与异常分类 | 解除对 FC 标识的硬编码。记录后端、镜像摘要、容器和作答／判分 Run、Session、Task 的对应关系。纯判分按结果文件验收，允许没有模型回答 |
| [DeepSWE 回放](../../general-eval/cloud/verify.py)和[资源核销](../../general-eval/cloud/retire.py) | 评分规则、独立回放、归属核验 | DinD 使用独立判分 Run，只清理本次拥有的资源，保留原版镜像。FC 继续支持新批次创建模板、独立判分、续连恢复和资源核销 |

## 产物持久化与异常恢复

### FC 当前行为

Abra 可以从[外层持久化工作目录](../../docs/view-rollout-trajectory.md)读取轨迹和已写出的文件。只有指定的挂载路径具有这一持久化能力。内层 FC 是独立云实例，其工作目录不会自动归档到 Abra。正常结束或作答预算到期时，[Harness](../../../AbraNext-infron/packages/pi/abra-core/general/sandbox.ts)尝试停止写入，经 FC SDK 主动取回指定产物，校验字节数和 SHA-256，保存到外层 `/workspace/work/outputs`，写回执后销毁实例。

运行时每 5 分钟将 FC 租期重置为 15 分钟。必要产物导出失败时，Harness 尝试另留 15 分钟。[恢复程序](../../general-eval/cloud/recovery.py)仅在归属明确、已停止写入且仍在租期内时续连补取。外层突然崩溃可能来不及留下这些证据。停止续租后由 FC 到期回收。

### DinD 的临时盘与持久化边界

按 [DinD 平台说明第 2 节](../../docs/dind.md)，会话结束或 Pod 销毁即清空本地临时盘。**需要保留的产物必须在清空前写入 AgenticFS。** FC 的独立续租和事后重连机制不能直接沿用。

| 存储位置 | 容量与生命周期 | 对评测的影响 |
|---|---|---|
| 微虚拟机本地临时盘 | 每 Pod 共 30 GiB，初始可用约 21 GiB。镜像层、容器可写层和本地 Docker 卷共享空间 | 默认的 `/app`、`/tmp`、编译缓存和未导出的补丁均随临时盘清空。评估容量须计入镜像拉取、解压及运行峰值 |
| 当前会话的 AgenticFS | 外层 `/workspace/work` 指向持久挂载点，支持绑定子目录和只读挂载。写入该目录不占上述临时盘 | Harness 可主动取回文件写入该目录，也可让内层直接写入绑定的子目录。只有已成功写入的内容可供事后回读 |

### 建议的产物保存方式

- **保留镜像原始工作目录。** 正常收尾时先停止作答写入，导出并核验产物，再删除容器。若需要保留异常中断前的进度，应在运行中主动保存快照。仅挂载空的交付目录不会自动同步 `/app` 中的修改。
- **按样本隔离写入。** 如需内层直接写出，只挂载该次尝试专用的子目录。最终回执、摘要和归档副本由外层写入内层不可访问的位置。禁止向内层暴露整个 workspace、Docker socket、管理凭据或其他样本。
- **分别处理作答身份和导出属主。** 挂载写出时按平台建议匹配外层 UID/GID（通常为 `1001:1001`），防止生成 Harness 无法修改或删除的文件。若题目依赖镜像原用户，保持其作答身份，由外层取回并落盘。
- **完整工作目录按需持久化。** 将空目录挂到 `/app` 会遮住镜像原文件。确有需求时可从临时容器先复制原目录，再挂回正式容器。需验证 Git 基线、权限、符号链接、初始差异和 AgenticFS 小文件性能。
- **区分中间状态与最终答案。** 周期快照只能辅助恢复。未经终态核验的补丁或世界状态不能直接作为正式结果。已完整归档而仅判分失败时重放原件。模型答错、长度截断或有效空补丁保留首次结果。缺件或证据冲突保留原分母并审计，仅确认基础设施故障后按上限补跑。

## 实现阶段的验证重点

| 项目 | 待确认事项与通过依据 |
|---|---|
| 运行身份与镜像 | 在 `eval-pre` 锁定已推送的 Harness SHA、配置和原版镜像摘要。回读实际运行身份，验证免密拉取、启动、文件往返、原用户和仓库初态。核对作答和导出各自的读写权限 |
| 网络和数据隔离 | 按协议显式禁网，实测外网、内部服务不可达，同时保留题目所需回环通信。验证内层看不到外层密钥、控制接口、隐藏测试和其他样本。默认 bridge 缺少外网与集群 DNS 这一点不足以验收隔离 |
| 内存和 CPU | 本次默认配置回读为 2 核、4 GiB。[现有 FC 模板](../../general-eval/cloud/resources.py)给内层 2 核、8 GiB。DinD 与 Harness 共用微虚拟机，应预留外层余量并限制内层内存和交换空间。验证超限时能保留诊断，区分内存耗尽、超时和其他强制终止 |
| 磁盘 | 压缩大小不能推导临时盘峰值。选当前较大的 DeepSWE 镜像，在拉取前后、启动及编译测试期间测量剩余空间，分别覆盖作答和独立判分。历史 [DeepSWE 首题](../../abra-experiments/task-5-frontier-bench/g2/pilot/calibration.json)启动后可用约 13.96 GiB，仅供参考。复测 HARD-51 时优先 case-017。遇到不足再确认扩容方式 |
| 退出与恢复 | 分别验证正常结束、作答预算到期、平台取消和 Harness 异常退出。核对 AgenticFS 产物的属主、完整性及会话结束后的可读性，区分最终结果、快照和缺失。仅存临时盘的文件清空后按缺件审计。可控退出主动清理本次容器，另记异常退出至平台回收的时点，无法观测时标为未知 |
| 独立判分与调度 | 核实作答和判分环境隔离、判分零模型调用、可从原补丁重判。验证重启不重复提交，判分与作答共享额度，归档或判分失败不会误记模型失分 |

**双后端验收。** 先做离线边界测试和隔离检查，再用已知正负对照校准。DeepSWE 用同一冻结补丁在 FC 与 DinD 上比较逐测结果，同时验证空补丁和未提交改动的处理。OfficeQA 核对同一答案的两列评分，AutomationBench 核对同一终态的断言结果。随后按项以并发 1 贯通 1～3 题，验证归档、重判、退出和核销后再分批扩大。比较耗时应分别记录镜像准备、排队、作答、导出和判分。验收还应覆盖默认选择和显式指定两条路径。将 DinD 设为某项默认后端后，核对新批次默认走 DinD，显式选择 FC 的新批次仍能独立完成作答、判分和核销。
