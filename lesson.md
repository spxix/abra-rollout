# Abra Rollout 实验经验

## 模型配置与多轮思考回传

**AbraLite 回放 Carbon 时，按请求里的 `reasoning_details` 还原历史思考。** Pi 回传的是分块文本，直接取 `reasoning_content` 会把正常工具往返误切成多段，上一段随即触发 OCC 的末轮角色检查。先核对请求与响应摘要，再按顺序拼接实际回传的 `reasoning.text`。空工具结果只在轮次、调用 ID 和原始空值一致时识别 Pi 的占位符。缺图或真实历史改写仍须切段，逐段校验。[Task-40 核查](abra-tasks/task-40-traj2task-rollout/report.md#整轨筛选与质量审计)和[回归测试](general-rollout/tests/test_lite.py)覆盖这两类情况。

**核对 Time Guard 续答时的实际系统提示。** Pi 1.0.0 中断后清除本轮提示配置，提醒触发的自定义消息会跳过 `before_agent_start`。在 general 的请求上下文中恢复原任务提示，比较中断前后的系统消息和工具，并确认续答结束后才回收原容器。见 [Task-36 的 guard 用例](abra-experiments/task-36-abralite-general/check.py)。

**单轮闭卷评测优先采用 256K 输出上限（`general_eval_v2`），不建议高并发直接放开到 1M。** [Task-34](abra-tasks/task-34-deepseek-1214-11source1226/plan.md) 主批以单轮 1M 上下文（`contextWindow=1,000,000`、`maxTokens=1,000,000`）启动实测表明：① 输出落于 `128K–256K` 的 93 题回收 18 个满分（`apex 2/2`、`arxivmath 9/12`、`hle_diamond 6/74`、`mmmu_pro 1/2`），吃满有效涨分；② 超过 `256K` 仅 21 题（`arxivmath 4`、`hle_diamond 17`），仅 3 题答对，几乎零收益；③ 512 路高并发叠加长尾 1M 死循环推高推理节点 KV Cache 压力，在 `07:25–07:42 UTC` 诱发集中 SSE 中途断流（单分钟最高 39 次，140 题 4 轮重试耗尽），降至 256 路与补测子批 256K + 96 路后均实现零断流隔离。后续标准横向评测默认复用 [eval-recipes/general_eval_v2/](eval-recipes/general_eval_v2/README.md)（单轮 256K、多轮保持 320K / 64K）。

**多轮评测要区分一轮回答结束和整段对话结束。** 若首轮后就释放沙盒，平台可显示完成，实际只交付了首轮。按冻结题单逐次发送用户消息，在最后一轮后再关闭，归档时核对每次请求的前缀、当前用户轮和前轮助手消息。[Task-28 的首轮中断](abra-experiments/task-28-next-data-integration/checks/sequor.startup.json)与[修复后回读](abra-experiments/task-28-next-data-integration/checks/sequor.trace.json)记录了同题恢复。

**网关会话亲和要从实际请求头验证。** eval-pre 在 provider 配置阶段拒绝直接指定自定义请求头。通过运行时扩展给同一 Pi 会话的请求绑定同一个 `X-Digest-Session-ID`，在网关发送处核对其摘要，并检查后续请求中的历史思考逐条匹配。模型判分和整轨筛选每次另建会话。[工具往返](abra-experiments/task-28-next-data-integration/gateway/t28-affinity-tool/verified.json)及[三路对照](abra-experiments/task-28-next-data-integration/gateway/controls.json)覆盖流式返回和会话分离。

**单独调整 Pi 自动压缩阈值时，要同时核对请求上限和溢出判断。** Pi 1.0.0 的默认阈值等于窗口减去预留量。直接改窗口还会改变逐轮输出申请，单独抬高阈值则可能在旧窗口边缘把申请压到 1。先用合成输入确认服务长度，再检查共享区间的原裁剪规则、延长区间的实际申请和运行时压缩计数。Task-22 的 380K 组有 2,955 次输入超过 320K，均保留 65,536 申请，124 次压缩均超过 380,000。[延长窗口验证](abra-tasks/task-22-genv1-compact/report.md#上下文分布与触发时机)

**复现历史预算要核对实际请求。** 当前默认日程可能已覆盖服务模型表中的输出上限。逐基准对照历史和新首请求的参数摘要，单列缺失记录，再解释长度截断和分差。若已有目标上限下的逐题离线模拟，按其重建得分与翻转，并区分模拟截断和实际按限额作答。[Task-11 请求对账](abra-experiments/task-11-general-eval-refactor/comparison/protocol.json)

**排查作答超时要同时看逐请求和逐题分布。** 少数会话持续等不到响应头时，全批请求 P95 仍可能很短。用[默认异常报告](general-rollout/README.md#默认报告中的异常)核对长等待题数、到期组等待占比和同题分差。多次调用的累计首字节时间不能当成单次等待。作答和裁判共用服务时，对齐客户端在途区间，并区分负载竞争与慢请求造成的积压。[Task-11 同题证据](abra-experiments/task-11-general-eval-refactor/comparison/analysis.md#双侧作答超时专项)

**排查裁判超时要分开测量发送、首包和完整返回。** 流式请求在首事件前也可能长时间无数据。用未决原件比较同期请求，保持协议和总尝试次数，分别统计客户端读取超时与网关 504。若主要等待在首包前，应结合负载和服务端排队时间定位。[Task-11 小批与分段计时](abra-experiments/task-11-general-eval-refactor/comparison/analysis.md#裁判超时)

**上游 429 可能只出现在助手错误字段。** 面板按 HTTP 状态统计时会漏报。按会话和请求核对助手错误、响应时间及用量，区分重试恢复、持续中断和明确额度耗尽。降低新增并发后，观察新错误、成功响应与异常终止是否同步改善。工具题还要分别核查作答终态与实际产物，已有通过测试的补丁也可能来自中断会话。[Task-9 实测](abra-tasks/task-9-kimi-k31-pro/report.md#多轮阶段的上游-429)

**平台排队数不能直接换算成实际运行并发。** [Task-29 同一窗口](abra-tasks/task-29-general-rollout/plan.md#首批暂结与后续派发)的 256 个作答槽中，平台显示 247 题排队，同时能观测到 190 个会话。两种状态有重叠，不能从占槽数中直接扣除排队数。按路由分窗观察成功请求数、作答完成数和 429、异常终止情况，结合剩余预算调整并发。按发起时刻统计每分钟请求数（RPM，含重试），按返回用量分别估算每分钟输入和输出 token（TPM）。多轮重发历史会推高输入，短时重试会推高 RPM。持续观察到长上下文阶段，吞吐恶化时先限制新增，让在途自然回落。

[Task-9 的分窗实测](abra-tasks/task-9-kimi-k31-pro/report.md#并发设置与限流证据)中，普通版单轮闭卷用过 128 槽，DeepSWE 和 OfficeQA 降至 32 后仍再次集中限流，后续使用 16 槽。相似多轮负载可从 16 保守试起。HighSpeed 在两个五路重叠窗口均拒绝第六路。EAS 高并发下生成变慢，11 槽补测明显提速。更换供应商、时段或任务后应重新观测，不能据此推定固定并发上限或具体 TPM 配额。

**流式请求返回 HTTP 200 和 `stop` 时仍须检查最终正文。** 遇到只有思考的空答，分别按末次请求耗时和响应绝对时间分组，核对原始结束标记、用量和工具产物。固定耗时聚集与不同时间发起却同时结束的请求应分开排查。可用自拟非评测题绕过客户端直连，记录逐块时间、长度、路由及结束信号。Task-9 在三家普通版路由均复现约 1,801 秒空答，具体责任层仍未确定。[直连证据与判分影响](abra-tasks/task-9-kimi-k31-pro/report.md#独立直连复现)

**Suwen DeepSeek 多轮工具调用须显式开启 `requiresReasoningContentOnAssistantMessages`。** 在 `AbraNext` 的 Pi OpenAI-completions 适配器中，若未在模型条目的 `compat` 下设置 `requiresReasoningContentOnAssistantMessages: true`，第二轮带工具返回请求时不会回填历史 `reasoning_content` 签名块，会导致多轮推理异常或退化。单模型仅启用最大思考档位时固定 `thinkingLevelMap={"max": "max"}` 即可。[验证证据](abra-tasks/task-1-easy-bench/report.md#同分支的工具与思考历史验收) · [标准模型配置](examples/deepseek/models.json)

**接入 Gemini Wrapper 时分开核验上游地址和沙盒内代理。** 在 `eval-pre`，提交端使用 HTTPS `/onerouter/v2`，沙盒内的 agentd 可将地址改写为本地 `/v1`。在提交端核验上游路由，运行时按模型 ID 校验生效的超时和重试设置。用本地 503 模拟确认 Provider 和 Agent 均未重发，再用清单内的多轮样本核对每个历史回合的 `reasoning_details` 摘要。[路由复现](abra-tasks/task-13-omni/history/plan-round6.md#执行进展) · [请求与回传验收](abra-tasks/task-13-omni/history/report-round6.md#模型配置用量与费用)

**在 `eval-pre` v2 提交自定义视觉模型时，按模型 ID 绑定输入模态。** 模型文件的 `models[].input` 会触发 `config_invalid`，专享模型配置也会覆盖模板补丁中的同一字段。在已验收的 Task-5 通用 Harness 上，用 `ABRA_GENERAL_IMAGE_MODEL` 声明实际模型 ID，绑定时校验 ID 与宿主声明相容。验收需同时核对 OCI revision、图像原始字节的轨迹哈希及视觉回答。[平台字段核查](abra-experiments/task-5-frontier-bench/g0/profile-input/profile-check.json) · [最终镜像双探针](abra-experiments/task-5-frontier-bench/g0/ci-retry/verified.json)

**验收推理参数时，逐层比较有效配置。** Pi 的逻辑档位、实际请求格式和供应商生效档位应分别记录。平台可能调整 JSON 键顺序并把 1.0 写为 1。核对对象内容后再比较请求摘要，保持布尔类型独立。沙盒配置可能随实例释放而消失，需在安装时回读并只保留非凭据字段摘要。[统一配置验证](abra-tasks/task-7-kimi-k31-pro/plan.md#infron-统一参数验证)

**核实思考回传要检查实际轨迹。** Gemini 作答的服务端推理计数可能缺失，SDK 也可能将缺值记为零。放量前核对单题真实思考、归档和训练投影的一致性。对账时用平台输出衡量调用量，用训练分词器重建的助手监督区间衡量交付量，分别计算保留率。[Task-15 计量对照](abra-tasks/task-15-general-rollout/report.md#派发与判分)和[推理计数核查](abra-tasks/task-15-general-rollout/infron-reconciliation.md#推理计数的限制)记录了两种计量的覆盖差异。

## CLI 提交、版本锁定与归档

**OCC 归档须使用 `spx-foundry-internal >= 0.6.12` 并登录 `data-pre` 网关。** 自 `spx-foundry-cli` 0.6.12（`#77`）起 BioInfra OCC 接口迁至 `https://data-pre.simplexfoundry.com/bioinfra`，旧 `0.6.11` 默认的 `data.simplexfoundry.com/bioinfra` 对 `/v1/training/occ` 返回 `HTTP 404`（即使 `spx whoami` 与 `spx asset ls` 正常）。归档前须先用 `OCC_SPX=/root/.local/share/spx-occ-0.6.12/bin/spx` 执行 `spx asset occ ls --limit 1` 验证；遇 `401` 或 `404` 时直接提醒用户运行 `/root/.local/share/spx-occ-0.6.12/bin/spx login --no-browser --gateway https://data-pre.simplexfoundry.com/bioinfra`（显式 `--gateway` 覆盖本地缓存的旧 `default_gateway`），见[交付手册](docs/trajectory-delivery.md#独立归档与发卡)。

**OCC 归档超时先查原数据 ID 和内容摘要。** 图片较多的目录可能在网关返回 504 后才完成后台提交。先用同一客户端的本地扫描结果核对目录指纹，再以 `asset occ ls --data-id` 查询相符的记录。用 `asset occ get` 核对资产 ID、OSS 地址和逐文件路径、大小及 MD5 后登记清单。尚无结果时保留未确认状态，避免重复上传。Task-29 的三个超时目录均在后续只读查询中确认成功，见[归档验收](abra-tasks/task-29-general-rollout/report.md#资产目录与验收)。

**合版配方随 OCC 目录交付时用 README 携带原文件。** 上游只接收规定的数据文件、说明、基准 ID 和图片。把配方、统计按字节长度和摘要写入 README，提取到目录外并逐字节比对。来源名称或路径变化会更新索引指纹，迁移时还要逐条核对原轨身份、顺序、父版引用和数据文件摘要。见[操作手册](docs/trajectory-delivery.md#目录与正式标识)和[迁移证据](abra-experiments/task-29-general-rollout/checks/occ/layout.json)。

**独立判分和作答可以使用不同底座。** 恢复和核销时按 Run 阶段核对回执。DeepCoder 本地作答、无网 DinD 判分，若两阶段都与作答底座比较，会在已收分且导出成功后误报归属冲突。复用派发时的底座选择规则，按冻结输入回读两阶段原件及终态，不重跑模型。[实测核销](abra-experiments/task-13-omni/alignment-deepcoder/checks/ownership.json)与[回归用例](general-rollout/tests/test_run.py)。

**eval-pre 要求显式指定源码仓库，旧客户端也受此约束。** 0.1.14 的 `abra run` 没有 `--repo`，但 `abra submit` 可以透传含 `repo` 的请求。Task-13 只传提交 SHA 时两次收到 `400 bad_request`，补齐 `repo=abranext` 后获受理。0.1.15 起 `run` 和 `start` 使用 `--repo` 或 TOML 的 `repo`。原始请求仍由调用方写入匹配的 `repo` 与 `commit`，当前[框架](general-rollout/backends/abra.py)按 Harness 自动填写。见[缺少字段时的拒绝记录](abra-experiments/task-13-omni/g1/b6a7caeaa6c5/default/runs/cf5a1dc5-9888-4f5b-a014-dc1482557367/)和[补齐后的受理记录](abra-experiments/task-13-omni/g1/b6a7caeaa6c5/default-abranext/runs/81dbdae6-28a3-43db-8443-1fa33bc7e66b/)。

**同账号并行时，用实验回执识别在途 Run，并按资源归属核销。** [跨批采集](general-rollout/README.md#跨批采集入口)默认只按本实验账本占用并发，外部 Run 不阻塞构建或派发。需要独占账号时，在初始化前设置 `exclusive_account=true`。本实验未确认的提交继续占槽，涉及云端删除时仍须核对全账号及资源归属。以下是[通用评测框架](general-eval/)的并行核销约定。两个控制器放在同一父目录，各自保存唯一 Run 回执和云资源账本。后启动的实验可能将前者的临时标签记入创建前快照。先结束的一方核销后，以仓库、归属、摘要及删除意图解释这些标签的消失，原始镜像仍须逐一核对。双边核销前保留目录。[双实验验证](abra-experiments/task-8-general-eval-framework/validation/parallel/README.md)记录另一方仍在途时的派发和核销。

**推理档位须分开核对发出值和上游生效值。** Infron 的标准档可路由到不同供应商。固定 Moonshot 后，原生最高档和无效档位都能生成思考。先核对逐轮请求、路由和思考回传，再向供应商核实实际档位。比较对象参数时先核对结构，按平台回读的键序计算请求摘要。[直连对照与沙盒证据](abra-tasks/task-7-kimi-k31-pro/plan.md#infron-服务兼容性)

**共享并发时按题放行，优先启动耗时长的题源。** [Task-7](abra-tasks/task-7-kimi-k31-pro/plan.md) 等待 HLE 首题时，已就绪的 AA 未获派发，近 30 分钟累计空闲 34.47 槽时。保留来源内部题序，逐题核验镜像摘要和环境，只暂缓依赖未就绪的题。上批进入长尾后，用下一批在所有未决结果下都能入选的题池前缀补位，结算后再补动态差额。[Task-29](abra-tasks/task-29-general-rollout/plan.md#首批暂结与后续派发) 第二批提前确定 736 题，保留 264 题待调整。用就绪、派发和完成时间核对跨批重叠及全程空闲槽时。

**独立验证有积压却长期只有一个在途时，先核对沙盒余量。** [调度器](general-rollout/core/dispatch.py)在总量紧张时先为验证留一个位置，再优先补作答。要让两侧同时满载，沙盒总量须容纳作答与独立验证之和。若裁判与作答共享服务，还要为两者之和预留服务额度。当前工具作答只占作答和沙盒额度，`tool_reserved` 用于观测。复现旧批次时另查共用的工具槽。[Task-17 的 KD 验证](abra-tasks/task-17-deepseek-1214/report.md#并发与调度)在工具槽从 48 提至 144 后由 1 个在途增到 8 个，按回执起止时间统计的实际运行峰值为 7 个。

**单题终止异常先核对产物和服务状态。** Task-7 的三题 `content_filter` 无最终答案，按确认口径计零。共用服务鉴权失败也可能显示 `harness_error`，最小请求确认 HTTP 401 后暂停相关新增提交并继续收集。保留原 UUID，按实际证据判分或挂起审计。[过滤判定](abra-experiments/task-7-kimi-k31-pro/operations/decisions/content-filter.json) · [服务核查](abra-experiments/task-7-kimi-k31-pro/operations/decisions/provider-401.json)

**明确额度耗尽时暂停共享该额度的新增提交。** Task-7 先观察到 401，随后最小请求返回 403，错误类型和代码分别为 `quota_exceeded` 和 `insufficient_quota`。根据服务错误语义持久记录阻塞，继续收集并允许独立额度运行。普通 403 和短期限流需单独判断。补足额度或换凭据后先实测恢复，再解除暂停。[额度证据](abra-experiments/task-7-kimi-k31-pro/operations/decisions/provider-quota.json)

**整段轨迹的网关报错可能早于有效回答。** 逐条核验前置错误均无输出、同一会话仅有一份完整最终答案、终止状态和回执一致后，可保留错误诊断并重放原答案。证据冲突时挂起该题。Task-7 两题由此恢复判分。[核验结果](abra-tasks/task-7-kimi-k31-pro/plan.md#suwen-历史运行身份)

**步数上限可能在末轮多工具调用中途终止会话。** Pi 可在最后一条中止返回后追加空错误消息。核对外层终止回执、工具阻断逻辑与原始会话，只把已证实未执行的末尾调用单列，保留真实返回和终态文件。较早轮次缺返回仍须审计。见 [Task-12 原件重放](abra-experiments/task-12-scalable-rollout/task12-formal/recovery/)和[边界测试](general-rollout/tests/test_scale.py)。

**作答终止、产物归档和实例核销要分别验收。** 平台完成时仍可能缺少必需文件。先核对原件大小与摘要，按归属和有效租期从原实例恢复，确认落盘后核销。合法空补丁保留零分。原答已完整归档且核验通过，仅独立判分环境故障时，保留原答和首次判分证据，修复环境后只重放判分，不计模型失分、不重采。[Task-29 OfficeRL](abra-tasks/task-29-general-rollout/plan.md#实施进展) 补齐评分器漏打包的资源后，3 份原答均获满分，新增模型调用为零。原件不可恢复且符合补跑条件时排除异常尝试，按同一输入受控补跑。轨迹重建可能改变时间戳或生成标识，只能用于诊断。[导出恢复与核销](abra-experiments/task-5-frontier-bench/README.md#导出失败的恢复顺序)

**平台失败状态需要和任务预算一起核对。** AutomationBench 第 50 轮终止可能显示失败。核对截止轮未继续执行工具、终止原因、工具白名单和原始状态摘要后，按官方断言判分，禁止因预算耗尽重采。未注册调用只有能逐一配对到调度器拒绝记录时才可判为未执行。[首行证据](abra-tasks/task-5-frontier-bench/report.md#失败归因与协议差异)

**固定 UUID 和请求摘要后再提交。** 使用 `abra submit <run-id> <input-json>` 时，UUID 是命令参数。按 [CLI Guide](docs/cli-guide.md) 准备请求体，在文件锁内先落盘脱敏 `receipt.json`。状态不明先按原 UUID 查 `abra status`。保持原请求和 UUID 重试，变更请求前先确认未受理并另存回执。此外，通过 `/proc/self/fd/<fd>` 匿名描述符传入请求体时，`cases[].files[].src` 必须写为普通文件的绝对路径（否则 CLI 相对 `/proc/self/fd` 解析附件路径会失败）。第五轮有两个独立验证样本的同一提交回执为 `accepted=false`，且一直没有平台观测。原 UUID 返回 404、账号分页清单无此 Run 后，按归档原件重建相同请求并验明摘要，以原 UUID 恢复提交，保留了两道题的首次作答。[Task-2 批次实现](abra-experiments/task-2-math-knowledge/run.py) · [第五轮同 UUID 的查询与两次提交回执](abra-experiments/task-13-omni/round5-deepswe/runs/82728d24-e12f-40a5-8e78-8d0b8a018111/)

**核对 `abra profile --run` 时严禁直接打印原始 `env` 字典。** 顶层注入的自定义环境变量（如模型配置 JSON 或沙盒凭据）在任务保留期内会原样出现在 `abra profile --run <id> --json` 返回体中；验收脚本只能在进程内存比对键名集合或做脱敏断言，禁止向终端或日志回显值。

**区分 `eval-pre` 默认沙盒的预置外部工具与闭卷防污染计分。** `eval-pre` 默认模板预置了 29 项 `agentConfig.env` 与 24 项 `agentConfig.secretEnv`（含外部检索与内部服务凭据），且 `AbraNext` 默认挂载 `subagent`。在不屏蔽默认工具的闭卷榜单中，须离线扫描 Pi `state/*.jsonl` 的工具名与 `bash` 联网特征，将触发外部检索/联网的样本与纯本地计算分开统计；在要求严格隔离的 coding 评测中，则须在提交配置通过 RFC 7396 Merge Patch 将上述双字典显式置 `null`。[Task-2 双口径证据](abra-tasks/task-2-math-knowledge/report.md#计分与覆盖)

**单样本出现多次服务请求时，以回执和轨迹区分失败请求与有效回答。** 在 `eval-pre` 的一条 AA 样本中，平台记录两次请求和一次错误，Pi 只有一轮以 `stop` 正常结束，Puck 也仅生成一个回答。以原 UUID 归档这次回答，服务请求错误数与正式补跑次数分别记账。[逐项回执](abra-experiments/task-5-frontier-bench/g1/aa/provider-retry.json)

**跨批调度要同时核对就绪标记和容量账本。** 第五轮有一批 177 道已通过预检的题，控制器保持零容量，调度器仅扫描容量文件导致整批未进入需求统计。发现就绪批未登记时，先核对冻结清单、初始零配额、零回执和零占用，再补初始登记；已有在途或非零历史占用时按原账本恢复。用下一调度周期的实际保留量确认补位。本例从首次登记到占用 44 个槽用了约 10 秒。[补登记回执](abra-experiments/task-13-omni/round5-science/checks/capacity-initialized.json) · [调度记录](abra-experiments/task-13-omni/checks/round5/capacity/events.jsonl)

**派发和记账要使用同一个服务共享判断。** 作答与裁判的服务名和额度标识都不同时，作答占作答槽和物理槽，裁判占裁判槽。若账本仍把两者计入共享槽，首个回执写出后就可能确认失败。用共享槽为零的[双模式对照](abra-tasks/task-13-omni/traj-audit.md#独立额度专项复验)验证共用模式零新增、独立模式可派发且共享占用为零，再核对缩容和重启时旧占用未被提前转让。

## 基准提示构造与评分器

**轨迹告警需要定位实质缺陷，首轮优先展示过程。** 摘要式开头可能紧接第一人称推导，工具失败后也可能恢复。只发风险名称容易误排，单看截断片段又容易漏掉循环和协议损坏。按完整原轨合并命中，去掉 Compact 重放，首轮查看脱敏位置、恢复与结果。仅对疑似淘汰或无法判断的原轨再做一次独立定点复核。仍有争议就单列未决。保留原投机三次和新增质量两次的独立上限，按原轨核对缓存和请求摘要。比较方案时同时对照误排、漏放和未决，见[同样本对照](abra-experiments/task-29-general-rollout/checks/occ/paired.json)与[余留风险](abra-tasks/task-29-general-rollout/report.md#后续质量审阅策略与剩余风险)。

**Compact 可正确还原仍可能不符合 OCC 段界。** 前段以真实工具反馈结尾时，上游会拒绝该段。先核对转换前的最后角色、原始思考与图片标记，再确定责任。转换问题统一修复，真实格式问题整轨隔离，保留原件和排除原因。用目标区间重建原轨，验证指纹和每个助手轮恰好计损一次，见[格式与命中记录](abra-experiments/task-29-general-rollout/checks/occ/findings.json)。Lite 的历史工具折叠也可能产生这种边界，见 [Task-36 的 compact 和 fold 用例](abra-experiments/task-36-abralite-general/check.py)。

**结构化回答大面积判零时，先核对适配器实际送入评分器的内容。** 最终回答非空，格式或结构错误却集中出现，或裁判收到空提交时，分别统计原文可解析、仅去掉完整 Markdown 代码块后可解析、仍不可解析的数量。原始答案只读，按摘要确认模型回复和裁判请求对应。Task-29 在四个已知来源之外，还从 Geometry3K 的 170 条结构错误中识别出 163 条完整代码块，恢复 122 个满分。[审计证据](abra-experiments/task-29-general-rollout/checks/json-replay/audit.json)与[重判差异](abra-experiments/task-29-general-rollout/checks/json-replay/corrections.json)可复核。

**把答案提取和正确性验证分开。** 优先复用官方或权威公开实现。仅移除能无损识别的外层包装，原值直接交给既有验证器。用同一提交的裸 JSON、代码块、缺字段、错误单位、缺证据和多块歧义做回归。对已归档答案重放确定性评分，原裁判载荷失真才重送裁判，只筛新增合格轨迹。零星复杂差异保留原判或未决，不按题目补规则。[标准流程](docs/benchmark-eval-architecture.md#结构化回答提取与判分恢复)

**SWE-Gym 的参数化测试要同时保留发布方短名和完整节点。** 测试已经运行，目标却大批缺失时，先检查空白截断。锁定版内置 pytest 解析器按空白提取键，完整节点直接匹配会漏掉带空格的参数。只保留同键最后一个结果又会遮住失败。用同版本镜像在独立容器分别运行原版、官方修复和归档补丁，按缺失键、完整成员集合、目标和回归失败数核对。三组重复缺失同一集合时先核查解析。按完整名去重，再按短名分组，组内成员必须全部为 PASSED 或 XFAIL。有失败就保留，缺测、无法归属或同一节点状态相冲突时保留未决。[三组对照](abra-experiments/task-29-general-rollout/swe-gym-diagnosis/comparison.json)中 1,657 个缺失名有 1,351 个一对多。

**官方测试补丁应用失败时要核对补丁全部路径。** 若原版和官方修复均能启动测试，只有模型组在应用官方测试补丁时中断，先区分模型补丁自身失败和后续测试恢复冲突。对照改动路径、恢复清单及冲突阶段。仅按测试节点所在文件恢复会遗漏辅助文件、新建目标和重命名。依据发布方路径规则复原基线，隔离模型占用的新增文件及阻挡父目录，恢复测试配置后完整应用官方与追加测试。保持原镜像、原测试和原判定条件，从已归档补丁独立复判，检查同来源已判结果。诊断对照只定位偏差，正式分数取自独立验证。[五例冲突证据](abra-experiments/task-29-general-rollout/swe-gym-diagnosis/cases.csv)与[修复版本](abra-experiments/task-29-general-rollout/swe-gym-replay/version.json)。

**重复的同类异常先检查共用评测链路。** 对照冻结的发布方实现，证实系统性偏差后独立修复、加入自动回归并按同一版本重放同源原件。单题专用改动不能作为结算依据。对已核实的偶发服务中断才受控重试。规模性环境故障可在保留原证据和分母的前提下按授权换源。

**离线终端的 Git 测试应使用工作树属主执行。** 非特权作答后改用其他身份判分会触发 Git 的目录归属检查。准备好只读测试后，切回作答身份执行原版测试，用参考交付和空操作核对结果。见 [Task-28 的判分入口](general-rollout/benchmarks/_terminal/runner.py)与[三类对照](abra-experiments/task-28-next-data-integration/checks/full/lego.controls.json)。

**AppWorld 离线回放标准解后需要保存状态。** 0.2.0 引擎的正式 Python 工具会在 execute 后保存数据库，直接调用标准解函数会跳过这一步。判分前通过 execute 执行空语句触发同一保存路径，其他条件保持固定。7 个场景中标准解全通过数从 [2](abra-experiments/task-28-next-data-integration/checks/appworld.publisher.json) 恢复至 [7](abra-experiments/task-28-next-data-integration/checks/appworld.persist.json)，空操作仍全部失败。

**离线验证启动时也可能写入静态传输配置。** Task-14 的 DeepCoder 验证有两条因 `abra.transport` 事件被隔离。仅在离线路由下接受唯一一条字段、类型和值均匹配的启动配置，仍须核对零请求、零 HTTP 尝试、无助手或工具活动且测试导出成功。[按原件复验](abra-experiments/task-14-general-rollout/checks/verification.json)覆盖 72 个 Run 的 90 份归档，未重提模型请求。[边界用例](general-rollout/tests/test_run.py)覆盖额外事件、参数变更和实际通信。

**验证器在模型调用前报 `Invalid verifier path` 时，先核对发布方的隐藏文件名。** TMax 一题的测试文件名以点号开头，外层在作答前拒绝了该路径。仅在验证阶段通过安全别名传输，再恢复原名并执行原测试命令。用[材料重建对照](abra-experiments/task-13-omni/checks/round7/transport.json)核实文件内容和影响范围。按[零调用故障凭证](abra-experiments/task-13-omni/round7/r7-tmax/checks/verifier-path-release.json)确认无模型请求、作答或产物，保留原回执后才可恢复派发。

**断网环境里的依赖缓存也可能含参考修复。** 仅凭工作树回到题目起点、网络关闭或正负对照通过，无法判断作答时可见的内容。按已归档工具调用顺序比对首次编辑前的读取、返回差异段和后续修改，区分单行重合、确实看到和实际采用。[第四轮联网暴露](abra-tasks/task-13-omni/history/traj-audit-round4.md)和[第七轮离线缓存](abra-tasks/task-13-omni/traj-audit.md#污染泄漏和串样)的路径不同。按当轮协议和用户决定处理样本，保留原始证据。

**服务中断后按交付物分别对账。** Task-13 的 HTTP 405 在办公问答中留下无末答的未决题，在原地验证中仍可能留下可核验的奖励。保留服务异常标签，核对动作、补丁、测试和奖励身份再判分。已判题的中断率另报，避免把服务故障解释为模型能力。[第四轮验收](abra-tasks/task-13-omni/history/report-round4.md#第四轮扩测)

**MathArena 竞赛 YAML 模板必须经 `.format(problem=...)` 转义双花括号。** MathArena 的 `aime_2026.yaml` 与 `hmmt_feb_2026.yaml` 中 `instruction` 原文写为 `\\boxed{{}}`；准备脚本必须按上游 `runner.py` 调用 `.format(problem=...)` 还原为单花括号 `\boxed{}`，直接字符串拼接会把双花括号原样发给模型。[Task-2 协议说明](abra-tasks/task-2-math-knowledge/plan.md#各列如何出题评分)

**SWE-bench Pro V2 的 `PatchReplayAgent` 按首个命中文件名匹配且空补丁不含 `apply_rc` 键。** 上游 `patch_replay.py` 在 `source_job` 下按题目名查找首个 `model.patch` 即返回，因此金标阳性对照必须放入独立 `controls/gold/` 目录，多采样或重跑样本必须按 `<run_id>/<attempt>/sample_<s>/` 分目录隔离；当补丁为空时 `agent/replay.json` 仅写出 `{"task": ..., "patch": null}`（无 `apply_rc` 字段），判分脚本须先判 `patch is None` 并结合外层 `export_ok` 与字节数区分真实空补丁与导出缺失故障。

**Go verifier 返回 0 且测试列表为空时，先核对模块下载错误。** 上海 FC 上的 HARD-51 有三题连不上题目脚本指定的 `proxy.golang.org`。保留原补丁，按模块版本从官方代理取件并核对 Go 校验和，仅在判分实例预置对应依赖。用禁网 `go list -deps -test` 检查官方目标包后再重放。首批 case-018 和 case-024 都据此恢复了有效测试与官方判分。[网络探针](abra-experiments/task-3-coding/batches/hard51-01/verifier-go-network.json) · [依赖及校验记录](abra-experiments/task-3-coding/batches/hard51-01/verifier-go-modules/) · [原始判分与重放](abra-experiments/task-3-coding/runs/hard51-01/grades.json)

**离线裁判返回空正文时，先分别核对裁判和外层首答的终止原因。** Task-5 两道 HLE 首答归档完整，外层为 `stop`，固定裁判在 4,096 token 时以 `length` 结束且未给出分类。保留原答案哈希、服务、模型、提示、思考档和温度，将裁判回放预算提高到 32,768 后，两题均获得五字段有效判定。按题记录裁判请求次数、预算和终止原因，可复核判分恢复全过程。[脱敏逐次记录](abra-experiments/task-5-frontier-bench/g1/hle-1/judge-replays.json)。对工具型裁判还要逐次核对工具调用和量表覆盖。[Task-13 Science](abra-experiments/task-13-omni/alignment-science-extended/checks/acceptance.json) 提高裁判预算后第一次仍截断，第二次才返回全部 25 项。复算时跳过截断回复，保留原件和各次请求摘要。

**整轨筛选修正要回查历史淘汰项。** 凭据规则命中公开样例时，只在源端核对完整字节摘要，避免把局部相似的真实凭据一并放行。保留旧规则和决定，核对所有受影响批次的新旧差集，再更新生效索引。复用裁判判断时还要核实完整请求摘要。[Task-15 复核](abra-tasks/task-15-general-rollout/report.md#独立质检与整轨筛选)对 3,161 条候选回溯，仅恢复 1 条。

**学生模型原生轨迹调用未声明工具名会绕过 `unpaired==0` 并在 OCC `validate_pairing` 阶段被拦截。** `reader.project` 仅检查工具调用与返回的一一配对，不校验调用名是否属于已声明的 `tools` 列表；模型调用未声明工具并从报错恢复后仍可拿满分与通过 `post-rollout`，直到 `segments.validate_pairing` 才因 `f["name"] not in names` 报错。遇此类结构异常须整轨排除并登记原件证据，禁止改写助手输出或放宽校验器。Task-33 全量 12,259 条入选轨中检出 3 条（`dr_tulu2_finance` 调用 `browse`、`dr_tulu2_web` 调用 `websearch`），见[结构审计清单](abra-experiments/task-33-deepseek-1214-v3-native-rollout/checks/capture-integrity-audit.json)。

**`multi_if` 的 `langdetect` 在多线程 `certify` 下存在非确定性竞争，且 `post-rollout` 的 `focus` 裁判偶发输出显式 `"N"` 键。** `langdetect` 共享模块级全局状态，并行复判同一批 `multi_if` 时可能与单线程结果不一致，须对 `multi_if` 复判加线程锁并将与首判不一致的样本保守置为未决；`post-rollout` 复核 `focus` 词典若显式包含 `"N"`（正常项），在不改动任何 `K`/`C`/`V` 标签的前提下剥离 `"N"` 并审计留痕，3 次 180s 超时耗尽项统一标为 `REVIEW_UNRESOLVED` 隔离，禁止入训。见 [Task-33 复判封装](abra-experiments/task-33-deepseek-1214-v3-native-rollout/certify_native.py)与[筛选封装](abra-experiments/task-33-deepseek-1214-v3-native-rollout/deliver_native.py)。

## 阿里云上海云沙盒与跨机镜像同步

**eval-pre 的 DinD 守护进程会改写绑定挂载的源路径。** 按外层真实路径创建挂载，在 `docker inspect` 核对唯一绑定、目标路径和读写属性。模型启动前，外层在样本目录写入一次性随机值，内层以实际执行用户核对真实路径、读值并回写，外层复核后删除探针。仅比较两端的源路径字符串会误拒绝有效挂载。见 [Task-36 两项 DinD 证据](abra-experiments/task-36-abralite-general/evidence.json)。

**项目镜像的判分对照通过后，还要复验实际作答的初始化脚本。** FeatureBench 代表镜像在重置后仍有两个受跟踪文件出现编码差异，独立判分能运行，重建单提交基线却会中断。核对镜像和基准提交后，按实际签出内容固定受跟踪文件，再用作答时的脚本检查干净状态、单一提交、隐藏测试和备份目录。见 [Task-28 初始化对照](abra-experiments/task-28-next-data-integration/checks/feature.baseline.json)。

**密钥重置成功后要复查旧值失效。** 上海 FC 曾短暂同时接受新旧值。先核对原请求、团队与当前值，受限落盘新值后有界等待旧值 401、新值 200。中断后按原回执接续，避免再次重置，也避免用已经失效的旧值做前置盘点。[轮换验收](abra-experiments/task-5-frontier-bench/g3/rotation/verified.json)

**定位 FC 初始化失败时，分别记录创建请求、实例初始化与回收。** SDK 可能先把 HTTP 错误转换成异常，外层统一捕获后只剩通用失败信息。在请求作用域内采集 HTTP 状态、服务码、请求 ID 和阶段计时，只保留白名单字段。无响应的字段留空。开发机直连与实际 Abra 链路分别定标，分别统计每秒发起数、在途创建和常驻实例。复测成功时仍须保留原始故障的证据边界。[真实链路回执](abra-experiments/task-5-frontier-bench/g2/abra-creation/)

**回放前实测 Shell 生效的 PATH，并核对镜像原始工作区。** SDK 传入环境后，登录脚本仍可能覆盖搜索路径。核对直接命令和嵌套登录 Shell，再比较作答及判分的路径哈希。原版镜像若自带 Git 差异，先在两个独立实例确认基线和差异字节一致，锁定镜像摘要与差异哈希，保留初始状态。未登记差异须暂停核查。判分环境修复仅重放原归档。[镜像差异证据](abra-experiments/task-5-frontier-bench/g2/image-baselines.json)

**上海 FC 模板列表超过 100 项时必须翻页。** 本轮首屏漏掉两个白名单模板，调整 limit、offset 或页码仍只返回前 100 项。读取响应头 `X-Next-Token`，以 `nextToken` 查询下一页，直到游标为空。实查合并得到 112 项。盘点、活跃沙盒别名映射和删除前验收须共用完整列表。[分页实现](abra-experiments/task-5-frontier-bench/fc_inventory.py)

**FC 中测试进程长时间无输出时，先核对进程状态和终端前台进程组。** DeepSWE 首题负对照中，验证进程组与控制终端前台组不同，整组处于 `T` 状态，测试自身超时也未按时结束。保留诊断并核销原实例后，用 `setsid --wait` 隔离控制终端、标准输入接 `/dev/null`，在干净实例重放同一空补丁得到预期 0 分，提交后对照得到 1 分。具体暂停信号未直接观测。[进程证据](abra-experiments/task-5-frontier-bench/g2/pilot/controls/before/infrastructure.json) · [定标结果](abra-experiments/task-5-frontier-bench/g2/pilot/calibration.json)

**Docker Hub 原版镜像入上海企业版 ACR，先查已有摘要，缺失时优先用加速制品订阅。** 分析机的公网下载带宽会限制多镜像同步。按 `linux/amd64` 清单完整 digest 去重，源标签同为 `latest` 时用独立中转仓隔离。核验订阅结果后在同一 ACR 实例内挂载到正式仓，回读不可变标签的完整 digest 后再放行或复用订阅槽。这样镜像层无需经过分析机。见[导入手册](docs/aliyun-fc-e2b-sandbox.md#32-批量导入原版镜像)和 [Task-29 实测](abra-tasks/task-29-general-rollout/plan.md#swe-逐题派发与原生订阅)。

**分析机流式传输适用于无法原样订阅的来源，FC 模板派生另行处理。** 上海分析机禁用 `ssh -R`，`/dev/shm` 仅 64 MiB。历史 GHCR 导入使用远端 `crane copy` 流式传输，避免暂存整包镜像。需要捕获环境变量的 Harbor FC 模板才对已保留的原版另做 `crane mutate --append`，派生层不写入原版。见[模板构建手册](docs/aliyun-fc-e2b-sandbox.md#33-评测期临时模板构建与私有化)。

**上海 FC 模板构建要求零 `steps`，但不可省去镜像 `OCI Config.Env` 捕获层。** 阿里云 FC 暂不支持 `e2b@2.51.0+` 的创建连接，且模板构建不支持 `.set_user` / `.set_workdir` / `.run_cmd` 内联 `steps`；同时 E2B `commands.run` 不会继承原容器镜像 `OCI Config` 的 `Env` 与 `User`（省去捕获层会导致 Go 题丢失 `GOPATH`/`PATH`、Node/Qt 题丢失测试服务与无头显示配置而静默失败）。必须在推入 ACR 时追加 `/var/lib/harbor/image-{env,user}` 轻量层，再以零 `steps` 构建模板。[上海云沙盒手册](docs/aliyun-fc-e2b-sandbox.md#2-已核实的平台与-sdk-兼容约束)

**ACR 标签分页重复时应丢弃整次快照。** Task-9 并行建模板时实测跨页重复，并发写入造成分页漂移是推测。遇到重复、总数变化、数量超出或提前空页时，从首页重新读取，最多三次。无法得到完整且唯一的快照时停止依赖该存量的操作。不得拼接不同轮次或只去重后删除。[实现](general-eval/cloud/api.py)与[零删除测试](general-eval/cloud/test_resources.py)

**上海 ACR 的标签查询可能晚于镜像推送成功回执。** HARD-51 首批有 3 个不可变标签在 `crane mutate` 成功后未立即通过 `GetRepoTag` 验证。推送前记录标签原状，命令成功后立即保存回执；随后对同一标签限时回读，把 ACR 的十六进制摘要统一为 `sha256:` 形式。核对完整原镜像层列表、追加层的未压缩摘要与平台架构后即可续建模板。[首批索引恢复记录](abra-experiments/task-3-coding/batches/hard51-01/registry-index-recovery.json)

**上海 FC 经 E2B 创建的模板须回读可见性。** 首题的新建模板默认为公开。根据创建前清单、别名、账号、模板 ID 和构建 ID 确认本批归属后，将模板设为私有并分别回读列表与详情。批量删除前再次核实私有状态和在途引用。[首题可见性回执](abra-experiments/task-3-coding/batches/openlibrary-pilot/visibility.json)

**FC 实例的删除请求可能返回 `503: failed to delete FC session; retry`。** 首批独立判分（`hard51-01/case-021`）实测发现，此时实例可能尚未销毁（立即反查仍存活，几秒后重试 `kill()` 即可成功），也可能已结束返回 404；同时未显式传 `timeout=0` 时，E2B SDK 默认短超时会提前打断长耗时 verifier。现已在 [fc_environment.py](abra-experiments/task-3-coding/fc_environment.py) 中固化两项修复：① `stop()` 遇 `SandboxException` 按 `(0, 2, 4, 8, 16)s` 退避重试 `kill()`，且每次报错反查 `get_info()` 确认 404 即正常完成 Harbor 评分；② `exec()` 显式传 `timeout=timeout_sec or 0`，由 Harbor 接管题目声明的 verifier 限时。该修复已在 `case-021` 归档补丁补判中实测验证通过。[补判回执](abra-experiments/task-3-coding/batches/hard51-01-case021-replay/replay-result.json) · [离线单测](abra-experiments/task-3-coding/test_gates.py)

**上海 ACR 的临时仓库凭据可能在单个大层上传期间到期。** 一次 2,065,420,935 字节层传输在请求重试后 3,639 秒收到 401，重新签发的仓库凭据剩余 3,599 秒。续传时分组签发凭据，经 OCI 上传会话回读已提交区间并从该偏移继续，结束时核对目标层摘要、长度、完整镜像层列表及不可变标签。同一 GitHub CDN 域名的四个 IPv4 地址在分析机上有明显速度差异，可用相同范围的响应状态、字节数、内容哈希及耗时选择当前 DNS 中的地址，继续校验原域名 TLS。地址随 DNS 变化，按当次探针选择。[网络与凭据取证](abra-experiments/task-3-coding/batches/hard51-02/transfer-reconciliation.json) · [最终分段回执](abra-experiments/task-3-coding/batches/hard51-02/case-017-registry-upload.json)

**永久终止的实验要分别记录评测覆盖和资源核销。** 若用户确认清理，核对所有实际提交的终态、判分和零引用，明确关闭未提交部分。在独立核销账本中保留完整资源范围，执行全批归属预检及删后回读。评测仍保留原分母和未完成状态。任务暂停时保留仍有引用的资源。[Task-7 核销证据](abra-experiments/task-7-kimi-k31-pro/operations/retirement/final.json)

**上海 FC 建模板会向源 ACR 仓回写 `latest-fce2b-*` 标签，收尾须先保留原题名 `<instance_id>` 再清理临时构建产物。** 调用 `Template().from_image(...)` 时，FC 平台会将注入 `/.fce2b/entrypoint` 后的镜像以 `latest-fce2b-<build_id[:8]>-<build_id[9:12]>` 回写到同一 ACR 仓库，删除 FC 模板时不会自动移除该标签。正确流程是：先将发布方未改动原版镜像按原题名 `<instance_id>` 写入上海仓并核对摘要，评测期在内网由 `<instance_id>` 临时追加 10 KiB 环境捕获层建模板；收尾时先确认 `<instance_id>` 原版镜像完好可拉取，再一并核销 FC 模板、临时派生标签与 `latest-fce2b-*` 标签并回读确认清空。[镜像保留与清理回执](abra-experiments/task-3-coding/batches/acr-image-retention.json) · [同步与核销脚本](abra-experiments/task-3-coding/sync_and_build.py)

**原生轨迹多轮续跑复用首轮 ACR 镜像绑定可避免续轮重复查询触发限流。** 同题单第 2–4 轮子批的镜像仅 `manifest_sha256` 随轮次清单变化，其余仓库、标签与完整镜像摘要均与首轮一致。核对首轮 `images/bindings/<group>/<case_sha256>/{source.json,bound.json}` 中除 `manifest_sha256` 外的全部身份字段完全一致后，仅回写新轮次 `manifest_sha256` 即可在 5 秒内完成零 ACR API 调用的续轮绑定，避免多批并行时触发 ACR QPS 限流或 TLS 瞬断。见 [Task-33 调度脚本](abra-experiments/task-33-deepseek-1214-v3-native-rollout/run.py#L106-L152)。
