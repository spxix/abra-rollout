# Kimi-K3.1-Pro 七项评测与连续调度验证

**Task-7 到此结束。** [结项报告](report.md)记录实际验证、结果边界和资源状态。原 Suwen 批次只读，Infron 仅完成工程验证。此前拟定的全量重评取消。不得从本任务继续提交。通用框架重构与正式评测由后续独立任务负责。

## 永久终止后的资源核销

用户确认清理后，按原 UUID 核对三个 FC 批次全部已提交样本的终态、判分和沙盒释放。未提交样本永久关闭，原分母和成绩保持不变。单独复制完整资源账本，按实际提交集合记录判分结清证明，沿用 Task-5 整批归属校验、零引用检查、删除日志与回读。按创建逆序核销，已删除全部 115 个临时模板和 230 个派生标签。

[最终账本](../../abra-experiments/task-7-kimi-k31-pro/operations/retirement/final.json)是当前资源状态依据。原目录中的 `templates.json` 和早期 `closeout.json` 是清理前快照，哈希保持不变。依赖原模板的历史演练无法直接重放，后续独立任务需准备自己的资源。

## 统一入口与历史依赖

[通用入口](../../abra-experiments/general-eval/evaluate)使用 [service.py](../../examples/deepseek/service.py) 选择模型并注入私有服务配置。[模型清单](../../abra-experiments/task-7-kimi-k31-pro/infron-xhigh/models.json)是验收和新入口共用的参数来源。模型配置、服务与端点、验收文件、提交、镜像、题集和评分协议进入身份校验。原六字段配置仅供历史入口复现。

| 依赖 | 当前职责与复用边界 |
|---|---|
| [通用调度目录](../../abra-experiments/general-eval/) | 入口、身份适配、按序补位、异常审计、用量观测与归档校验。运行时依赖工作区相对路径、专用 Python 环境、eval-pre 登录和指定 owner 的 AgenticFS 挂载。 |
| [Task-5 套件](../../abra-experiments/task-5-frontier-bench/suite.py) | 通用入口继承其执行器。题集、提示、评分、模板、安全核销、锁和部分提交骨架仍从该目录及其冻结回执加载。受限数据、裁判模板和按输出路径哈希隔离的归档仍在 Task-5 私有目录。移动文件会影响身份和定位。 |
| [Task-4](../../abra-experiments/task-4-general-eval/) 与更早工具 | 沿用平台、轨迹提取、镜像和资源归属检查，间接依赖 Task-3 等工具。不可只拷贝通用调度目录独立运行。 |
| [Task-6](../task-6-eval-calibration/plan.md) | 提供 AutomationBench 严格口径校准。OfficeQA 沿用 Task-5 的静态文本版。Task-6 暂停状态及长期存储资源独立保留。 |
| [Task-7 验收脚本](../../abra-experiments/task-7-kimi-k31-pro/infron-xhigh/validate.py) | 复用早期 Infron 合成题、提交骨架和轨迹读取。FC 演练依赖原模板账本、独立工作树和锁文件对应依赖。验收脚本仍带任务路径和提交绑定。 |

后续重构应明确这些依赖的版本、数据归属、配置与验收接口。历史目录、冻结证据和清理约束保持原样。新评测使用独立任务、实验身份与资源账本，重新判断验收适用性。

## Infron 统一参数验证

[Moonshot 发布说明](https://huggingface.co/moonshotai/Kimi-K3.1-Pro)默认使用温度 1.0、top-p 0.95 和最高档。本轮显式采用相同采样参数。模型为 `moonshotai/kimi-k3.1-pro`，固定 `moonshotai/standard`，关闭供应商回退。Pi 逻辑档 max 通过原生 openrouter 格式生成唯一的 `reasoning.effort=xhigh`。上游映射至官方 max 尚无证明，报告注明限制，继续执行。上下文 1,048,576，单次输出预算 262,144。

AbraNext 仓库位于 `/SPXvePFS/users/wndai/AbraNext-infron`，分支 `wndai/infron-extra-body` 从原批次 `8ce797f1813320b41c15a6f1bbb107ae06637622` 派生。已推送 `1bbb37a8e8c9afb0969af9a5d9118bbc43a1ba63`，保留沙盒工作目录兼容性修复，增加模型文件回读及 HTTP 状态审计。267 项 Harness 测试通过。镜像为云效 475 的 `sha256:0d7bac3fe50fad0479335bb552609c08b897f2fe552bd4271b68000e1848df3b`。

DeepSeek 的 Suwen 标准样例、Infron Flash 与 Task-5 正式参数分别保留各自预算，均开启思考回传。Task-5 正式服务为独立路由，按原回执保留百万上下文和 262,144 输出预算。图像输入继续由通用运行时绑定。HLE 和 AA 固定使用原 DeepSeek 裁判，温度 0、推理档 medium。两种裁判均已通过合成正例。

在 [验收目录](../../abra-experiments/task-7-kimi-k31-pro/infron-xhigh/validation/) 按提交区分证据。合成图像和工具题独立于正式题集。真实 FC 分别验证补丁和世界状态的正常导出、故障后原实例恢复及实例终止回读。首个新镜像构建请求在会话创建前失败，核实零模型调用后保留回执并受控重提。

原定全局上限 128，服务限制每分钟 200 万 token。以下观测逻辑未在正式批次验证。按可观测响应结束时间汇总最近 60 秒用量，分别记录 HTTP 429、错误消息中的 429、可见重试、外层重试和每分钟已判题数。归档延迟、流式生成和 SDK 内部重试会造成观测偏差。持续限流时下调实际并发。额度耗尽时持久暂停共用额度的新增提交，继续收集。

## Suwen 历史批次的锁定版本与资源边界

| 类别 | 固定标识与锁定快照 | 协议参数与边界 |
|---|---|---|
| 外层 Harness 与运行镜像 | 仓库：`/SPXvePFS/users/wndai/AbraNext`（分支 `wndai/frontier-bench-eval`，零新增改动）<br>冻结提交：`8ce797f1813320b41c15a6f1bbb107ae06637622`<br>成品镜像：`sha256:935cdf587684d9e7675f607352261661a3802dce2e1a8367b26714753b4a6eff` | 复用 Task-5 经 CI 462 验收并带导出恢复的稳定版本；提交时由统一入口清空 `eval-pre` 53 项默认环境变量，并按模型 ID 自动绑定原生视觉输入。 |
| 被测模型与受限配置 | 服务：`.private/llm/kimi-k31-pro-official.env`（`0600`）<br>模型配置：`.private/models/kimi-k31-pro-official.env`（`0600`）<br>模型 ID：`kimi-k3.1-pro` | `samplesPerCase=1`，逻辑思考档与请求档位均为 `max`，开启 `requiresReasoningContentOnAssistantMessages`，`contextWindow=1048576`、`maxTokens=262144`，保持网关默认采样参数不额外覆写；全局并发上限不超过服务声明容量 `128` 与 `eval-pre` 槽位上限 `128`。 |
| 固定离线裁判（HLE / AA） | 服务：`ds41_metagross_tmp_router`<br>模型：`deepseek-v4.1-flash-1017` | 思考档 `medium`、温度 `0`，与 Task-5 首行完全一致；更换被测模型不更换裁判，确保 `HLE-Diamond` 与 `AA-Omniscience-Public v1.1` 跨模型可比。 |
| 独立输出与受限隔离 | 公开实验目录：`abra-experiments/task-7-kimi-k31-pro/`<br>受限产物隔离：`.private/task-5-frontier-bench/experiments/<output_sha256>/` | 由统一入口按输出路径哈希自动隔离明文回答与受限附件，Task-5 首行与 Task-6 目录全程只读。 |
| 云端资源保护范围 | 环境：`eval-pre`（`rollout-01@pre.internal.simplex.co`）<br>上海地域：`cn-shanghai`（ACR `cri-mpl1ccvmfkrbw3wp`） | 保护 2 个内置 FC 模板（`o38uplumsgfnfxn7i33g`、`tl5tej2fd6hhdz0xiwsb`）、上海存量 22 个业务 OSS 桶、OfficeQA v2 长期专用桶与只读角色及既有原版镜像标签；本轮为 `deepswe`、`office`、`automation` 按需新建的临时 FC 模板与派生标签在各项完结且确认全部实例 `HTTP 404` 后按账本核销，不触碰 Task-6 存量资源，不轮换 `.private/direct-e2b.key`。 |

## 历史协议与公开标准差异

- **与首行 `deepseek-v4.1-flash-1017` 的对齐项与运行差异**：题集（2,309 题）、提示词、工具集、步数/限时预算、确定性评分器、`HLE`/`AA` 固定裁判、输出预算（`262,144`）与最高思考档全部一致。运行时版本有差异。 Task-5 首行闭卷使用提交 `caa0010a`，FC 正式轮使用提交 `ac43ccd3`，而本轮全程使用仅增强导出恢复与可观测性的独立验收提交 `8ce797f1813320b41c15a6f1bbb107ae06637622`（模型调用与提示逻辑零变化），报告中显式标注。
- **与 `Kimi-K3.1-Pro` 官方模型卡的协议差异**：`DeepSWE v1.1` 官方采用 Claude Code 脚手架（75.5%），本轮采用 `AbraNext` 原生 Pi；`OfficeQA Pro` 官方采用无文本层原始 PDF 页面图像（67.4%），本轮沿用 Task-5 的 133 题预解析文本语料（双报 1% 与零容差）；`AutomationBench` 官方模型卡引用 Artificial Analysis 风格（73.3%），本轮按 Task-6 校准结论统一报告 Zapier v1.0.6 严格全通过率；`HLE-Diamond`（39.4%）与 `AA-Omniscience-Public v1.1` 存在裁判模型差异（本轮固定为 `deepseek-v4.1-flash-1017` `medium`）。
- **固定分母与异常分流**：七项固定分母依次为 `ArXivMath` 151、`Apex` 12、`HLE-Diamond` 1,000、`AA-Omniscience-Public v1.1` 300、`DeepSWE v1.1` 113、`OfficeQA Pro` 133、`AutomationBench v1.0.6` 600（合计 **2,309**）。模型答错、拒答、格式提取失败、`stopReason == "length"` 截断、合法空补丁、测试不通过或达到任务限时/步数上限均保留首次有效作答如实计零（`AA` 按净分规则计分），严禁重采；仅经核实的零会话特定 CI 拒绝、FC 创建重试耗尽且无作答或必需导出文件确认丢失且无法在租期内从原实例恢复的样本，允许按原输入最多受控补跑 `2` 次；已校验归档产物仅重放判分，超限未恢复项单列 `excluded.json`。

## 历史调度与审计

七项按清单顺序共享 128 个槽位。每项先通过一道计划内样本验证归档和判分，正常失分也可放量。孤立异常挂起后可用下一道未采样题验证。前项尚未就绪、首题待判或 FC 创建窗口受限时继续扫描后项。恢复后按原顺序补位。FC 模板账本变更串行执行，与作答、导出和判分并行。创建窗口沿用 Task-5 实测策略，默认 110，集中受限时降至 22 并按策略控制间隔。

提交先落固定 UUID 回执。排队、提交未确认、创建中、在途及仍存活的作答沙盒去重占槽，终态且已释放的样本进入收集队列。按原 UUID 恢复和对账。模板归属、输入身份、提交幂等性等全局不变量失效时暂停新增派发。每批 FC 核销仍要求全批归属核验、零在途及待恢复引用、完整判分和删后回读。

单题异常按尝试、阶段、运行身份和证据进入[审计账本](../../abra-experiments/task-7-kimi-k31-pro/operations/audit/)，重启延续处置状态。闭卷服务明确返回 `content_filter`、轨迹一致且无最终回答时按拒答单列计零。未知终止结合原产物核验，冲突保持待审计。FC 优先在租期内恢复原产物。归档完整时重放原产物。服务异常和用户取消造成的无答案样本暂列待处置，原批次不再补跑。

## Suwen 历史运行身份

实验脚本位于工作区 `abra-experiments/general-eval`，本目录以文件摘要管理版本。外层源码、模型和题集身份沿用[原清单](../../abra-experiments/task-7-kimi-k31-pro/experiment.json)。各代调度版本、前序摘要、适用脚本和切换时刻保存在[决策账本](../../abra-experiments/task-7-kimi-k31-pro/operations/decisions/)。下表时间为北京时间 2026-12-04。

| 时间 | 生效入口与证据 |
|---|---|
| 02:22 | Task-6 在途和临时模板已清零，启动七项。原 Task-5 入口完成首题，03:16 因闭卷内容过滤退出。 |
| 10:54 | Task-7 专项入口沿原账本恢复，0026、0057 按首次记录计零。后续 0232 同样自动计零。 |
| 11:11:52 | 原进程因另一归档异常退出后，通用入口 `820310ad` 持锁接管 92 个原 UUID 和 391 份分数。新增两批 HLE 共 15 题。单题异常已隔离。 |
| 11:12 | 最小请求确认 Suwen 返回 HTTP 401。暂停共用服务派发，继续收集在途结果。 |
| 11:17:17 | 旧进程排空本地工作并释放锁后，`7fd7a7f9` 接管 94 个原 UUID，加入服务停用记录和独立小批验证。 |
| 11:19:47 | `6b507e07` 接管 94 个原 UUID 和 445 份分数。核验前置空错误与唯一最终回答后，重放 HLE-0333 成功。 |
| 11:33:51 | `2c3d3189` 接管归档和判分，保留前置网关错误诊断，重放 HLE-0352 成功。 |
| 11:35:12 | [`65181c44`](../../abra-experiments/task-7-kimi-k31-pro/operations/decisions/scheduler-0005.json) 接管 94 个原 UUID。FC 创建间隔生效时先排除受限项，再分配空槽。服务暂停记录持续生效。 |

HLE-0333 前两次限流，HLE-0352 前两次网关返回 503。逐条核验前置事件均无输出、同一根轨迹只有一份最终回答且与回执一致后，两题按原答案各得 1 分，外层补跑次数均为零。[0333 记录](../../abra-experiments/task-7-kimi-k31-pro/hle/scores/hle-diamond-0333.json) · [0352 记录](../../abra-experiments/task-7-kimi-k31-pro/hle/scores/hle-diamond-0352.json)

另有 19 题的根轨迹仅含空错误事件，18 题最后一次返回凭据停用，HLE-0343 返回请求过多。保持待审计。[原会话核查](../../abra-experiments/task-7-kimi-k31-pro/operations/decisions/auth-review.json) · [服务探针](../../abra-experiments/task-7-kimi-k31-pro/operations/decisions/provider-401.json)

北京时间 11:49:53，侧会话使用同一配置的最小请求返回 HTTP 403，明确报告额度耗尽，累计 212.18 美元，限额 200 美元。该额度阻塞仅适用于旧服务。此前 401 和各题原始诊断按当时证据保留。正式采样共用一份额度，两个暂停记录均持久化。独立 DeepSeek 验证继续。[额度证据](../../abra-experiments/task-7-kimi-k31-pro/operations/decisions/provider-quota.json)

## Suwen 停止依据

北京时间 11:50:01 本地调度退出，最后运行版本为 `65181c44`。按用户要求取消 HLE-0254、0278、0324，保留同批 0255 和 0256 的完整分数。11:52:32 逐个核对 94 个 UUID，平台完成 510 题、失败 22 题、取消 3 题。失败中 3 题为已计零的内容过滤，另 19 题与取消的 3 题分别挂起。停止后的平台结果以[停机对账](../../abra-experiments/task-7-kimi-k31-pro/operations/decisions/paused.json)为准，调度进度文件停留在取消前。

原调度脚本按摘要归档于[版本目录](../../abra-experiments/task-7-kimi-k31-pro/operations/versions/)。

## 调度实测

**旧入口存在可避免空闲。** 02:34:55 AA 首题已判，尚有 299 题可提交。02:42:04 预留 128 槽，02:42:48 降至 126，03:12:29 降至 8，03:13:42 HLE 首题才判完。02:42:48 至 03:12:29 共 1,781 秒，始终有 2,141 题待派发。旧入口因 HLE 首题停在队首。AA 余量足以覆盖空槽，按调度资格估算可补 34.47 槽时，预留利用率 45.57%，无会话排队另占 0.071 槽时。实际模型执行并发不可观测。

统计按相邻快照左端值乘间隔。预留利用率分母为上限乘有效观察秒数。为避免跨停机外推，选择 30 秒为分析间隔上限，超过时整段计缺测，旧窗口缺测为零。新入口同时记录可派发数量、预留、会话、排队和空闲原因。区分正常提交耗时、可避免等待、必要验收、资源约束与自然尾部。[事件](../../abra-experiments/task-7-kimi-k31-pro/operations/events.jsonl) · [时间加权统计](../../abra-experiments/general-eval/utilization.py)

对 158 个历史快照逐一重放选题。旧入口每次均停止扫描，新入口每次均可用 AA 填满当时的空槽。这是按当时可派发题数计算的反事实上限。平台接纳和模型耗时会影响实际收益。

| Kimi 阶段（北京时间） | 有效秒数 | 预留利用率 | 空闲槽时 | 无会话排队槽时 |
|---|---:|---:|---:|---:|
| 旧入口等待 HLE 首题，02:42:48–03:12:29 | 1,781 | 45.57% | 34.4661 | 0.0711 |
| 旧入口 HLE 扩量，10:56:21–11:11:18 | 897 | 99.48% | 0.1672 | 9.5997 |
| 旧入口 HLE 扩量末段，等长对照 | 20.30 | 98.73% | 0.0092 | 0.0592 |
| 新入口 HLE 扩量，11:12:04–11:12:24 | 20.30 | 99.85% | 0.0011 | 0.0360 |

四个窗口均无缺测。新入口在预留 114 槽时补 14 题，随后在 127 槽时再补 1 题。约 4 槽秒空闲出现在发现余量至记录预留之间。鉴权故障截短了可比窗口，长期吞吐增益未验证。[统计明细](../../abra-experiments/task-7-kimi-k31-pro/validation/dispatch-history.json)

[离线回归](../../abra-experiments/general-eval/test_scheduler.py)覆盖 128 槽中 100 在途、后两项补 12 和 16、首题慢尾、局部限流、未知提交、隔离、恢复和审计收尾。DeepSeek 验证沿用首行服务与冻结协议，选取历史耗时不同的三项共 9 题，并发 4，按原题序在独立目录核验实际跨项派发、归档和判分。[验证选题](../../abra-experiments/task-7-kimi-k31-pro/validation/cases.json)

### DeepSeek 独立验证

**跨项补位、恢复优先级及原答案判分重放均已实测。** 北京时间 11:52:00 至 12:05:37，版本 `26095eeb` 完成 6 个 Run、9 道独立题，外层重采为零。逐题核对平台终态、Run、Session、Task、原答案哈希、分数和封存清单。结果仅用于工程验证。[时间线与核验](../../abra-experiments/task-7-kimi-k31-pro/validation/verification.json) · [封存清单](../../abra-experiments/task-7-kimi-k31-pro/validation/deepseek/checksums.sha256)

| 北京时间 | 观察 |
|---|---|
| 11:52:02–06 | 按 ArXivMath、AA、HLE 顺序各提交一道首题。 |
| 11:53:14–16 | 前两项首题尚未判完，HLE 首题正常失分后放量 3 题，预留达到 4/4。 |
| 11:58:24 | ArXivMath 验收后补入剩余 1 题。此时 AA 仍待判。 |
| 12:00:10–12:03:13 | AA 首题裁判请求超时，重放相同哈希的答案成功，随后提交余下 2 题。 |

从首个容量快照到最后一批预留，672.61 秒内预留利用率 34.46%，无缺测。全程有效观测 816.40 秒，启动缺测 0.84 秒，预留利用率 34.65%，无会话排队 0.1126 槽时。空闲共 0.5928 槽时，主要来自首题验收 0.4806 和自然收尾 0.1030。可派发时的空闲合计 7.69 槽秒，含提交准备耗时，作为可避免部分的观测上界。实际推理并发不可观测。未取得 Kimi 在 128 槽跨项交界和 FC 扩量时的观测。

验证进程退出后安装额度阻塞规则。通用入口 23 项、原套件 10 项、专项入口 4 项回归全部通过。用实际两份受限配置做隔离检查，同凭据命中阻塞，独立 DeepSeek 可用。额度规则经离线回归和本地账本检查，线上验证批使用安装前冻结版本。正式 Kimi 已停，候选入口只读核验通过。

## Infron 服务兼容性

**两种模型均通过读图、工具调用、思考回传和用量核验。Kimi 暂缺上游实际采用最高推理档的证据，该阶段使用原生档位，仅作兼容性对照。** 使用独立合成图片、算术工具和短文本做直连与沙盒对照。配置容量仍为 128，单次验证并发 1。原题、回执、服务身份和 513 份分数按原批次保留。[验证目录](../../abra-experiments/task-7-kimi-k31-pro/infron/) · [模型配置](../../abra-experiments/task-7-kimi-k31-pro/infron/models.json)

AbraNext 独立工作树 `/SPXvePFS/users/wndai/AbraNext-infron`，分支 `wndai/infron-extra-body`，派生自正式批次冻结提交 `8ce797f1813320b41c15a6f1bbb107ae06637622`。首个推送提交 `f7d093523ce80291ff7bed4c2a53827ace941f02` 在本地工具初始化时遇到工作目录边界检查错误，模型调用为零。修正路径比较后推送 `b84dfed3254fc444173d61b16fb891ede82e0b03`，267 项测试通过，包括工作目录别名和外部链接边界。[首次回执](../../abra-experiments/task-7-kimi-k31-pro/infron/runs/ds/failure.json)

模型扩展在 ACP 校验后交由 Pi 合并。合成验收开启摘要记录，逐轮对比请求参数、流式思考、工具后回传、终态与用量。常规评测默认关闭该记录。本地复验时，在独立工作树按锁文件安装依赖，用 Node 运行验证目录的 `replay.mjs`，依次传入工作树路径和受限响应目录 `.private/task-7-kimi-k31-pro/infron`。

直连实测固定 Moonshot 路由时，原生 `reasoning_effort=max`、省略、无效档位以及统一 `reasoning.effort=xhigh` 均可返回思考。要求路由支持参数后，无效档位仍成功。两种 `none` 对照仍返回思考。当前证据只支持请求字段已发送，实际推理档位待供应商提供上游请求或生效参数证明。[原生对照](../../abra-experiments/task-7-kimi-k31-pro/infron/direct/kimi-strict-invalid.json) · [Infron 推理规范](https://infron.ai/docs/features/reasoning-and-thinking)

Kimi 目录含 7 条标准路由。仅指定标准档时本次落到 `alibaba/hk`。若目标是对齐官方服务，应限定 `only=["moonshotai"]`、关闭回退并逐次核验实际路由。供应商一致仍需确认模型修订、量化和推理配置。直连错误供应商对照返回 404。[路由目录快照](../../abra-experiments/task-7-kimi-k31-pro/infron/kimi-catalog.json) · [接口说明](https://infron.ai/models/moonshotai/kimi-k3.1-pro/api-reference)

### 直连和离线边界

两种模型均从合成图片读出六位数，按指定参数调用工具，再根据工具返回值生成正确答案。实际流式思考字段为 `reasoning_content`。逐轮核对首轮拼接摘要与第二轮请求中的思考摘要。另用锁定 Pi 做离线 SSE 回放，覆盖单独的 `reasoning`、`reasoning_content`、同内容双字段、结构化 `reasoning_details` 和文本与结构化内容并存。五种样例均只回传一份非空思考。另将 20 份真实 SSE 回放到锁定版 Pi，核对思考摘要、工具后回传、停止原因、输入输出、缓存读写及总 token 均一致。仅有结构化详情时，Pi 保留回传元数据，可见思考文本为空。[直连回执](../../abra-experiments/task-7-kimi-k31-pro/infron/direct/) · [离线回放](../../abra-experiments/task-7-kimi-k31-pro/infron/replay.mjs)

| 模型 | 上下文配置 / 输出预算 | 直连观察 |
|---|---|---|
| DeepSeek Flash | 262,144 / 65,536 | 腾讯云标准路由在 250,053 个输入 token 中找回开头数字。输出限制设为 1 时返回 `length`，记录 1 个输出 token。 |
| Kimi K3.1 Pro | 1,048,576 / 262,144 | Moonshot 接受正式预算。设为 1 时返回 `length`，用量记录 4 个输出 token。请求 1,048,577 的短回答也成功，服务可能调整预算。 |

目录中的上下文和输出上限是服务声明。为控制费用，本次未填满 Kimi 百万上下文或生成数十万输出 token。计费按响应中实际返回的费用汇总。共享余额还受其他调用影响。

### 真实沙盒与费用

云效 474 交付镜像 `sha256:584abc2fdc025e1394583aea311364b2e4d4981b75dd008ca9efd8772aa7f808`。两次成功运行均在 `eval-pre` 使用该镜像，识别图片后各调用一次 Bash，第二轮均返回正确整数。逐轮核对顶层参数摘要、路由、思考流与 Pi 记录、下一轮回传及用量。平台会调整 JSON 键顺序，先比较对象内容，再按平台配置顺序复算摘要。

| 模型与回执 | 两轮实际路由 | 两轮总 token | 返回费用（美元） |
|---|---|---:|---:|
| [DeepSeek Flash](../../abra-experiments/task-7-kimi-k31-pro/infron/runs/ds-workspace/verified.json) | tencentcloud / standard | 2,262 | 0.000198 |
| [Kimi K3.1 Pro](../../abra-experiments/task-7-kimi-k31-pro/infron/runs/kimi/verified.json) | moonshotai / standard | 2,019 | 0.003893 |

**已报告费用合计 0.047515 美元。** 直连 20 次成功响应共 0.043424，沙盒 4 次模型响应共 0.004091。另有一次直连无效路由返回 404，无费用字段。首个沙盒在模型调用前退出。统计限于可归属的 Infron 响应，云资源费用另计。[费用明细](../../abra-experiments/task-7-kimi-k31-pro/infron/cost.json)

通用入口已对两个新服务通过只读预检。正式实验换入 Infron 配置时实测触发身份拒绝。新入口绑定通过验收的模型配置、请求扩展、镜像、提交及验证文件摘要。旧入口的源码归档与原清单可追溯。[版本与验证清单](../../abra-experiments/task-7-kimi-k31-pro/infron/verification.json) · [操作手册](../../docs/general-eval-mode.md#模型扩展参数与服务验收)
