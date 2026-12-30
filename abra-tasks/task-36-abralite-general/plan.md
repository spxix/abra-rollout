# Task-36 AbraLite general 迁移与持续同步方案

[任务需求](brief.md)　[验收报告](report.md)　[执行入口](../../abra-experiments/task-36-abralite-general/README.md)

沿用 Lite 的 ACP V2 会话与原生扩展，复用现有 general 的 Local、DinD 执行和交付流程。能直接使用的代码保持原样，只有实际缺口才做局部适配。不为未来合并抽取共享层、重构后端或新增服务。

## 基线与复用范围

| 来源 | 版本与用途 |
|---|---|
| `/SPXvePFS/users/wndai/AbraLite` | 从 [release-bio-kd/v6.0](https://github.com/spxix/AbraLite/tree/795abf30e0ae4e435435dcb0decbdecb6c707c16) 的 `795abf30e0ae4e435435dcb0decbdecb6c707c16` 派生 `wndai/general`。沿用 Pi 1.0.0、ACP SDK 2.2.0 和 Lite 模型请求补丁 |
| `sjshe/v60-dind-bridge` | 同一基线上的 [5cdaa7f 桥接](https://github.com/spxix/AbraLite/commit/5cdaa7f50321019c21919facc188633c946ed7e7)及 [cd89323 修复](https://github.com/spxix/AbraLite/commit/cd89323d9b66b53284a8c01bb9cc27096f228d1a)。以包含修复的后者为准 |
| `/SPXvePFS/users/wndai/.codex/worktrees/task-28-next-data-integration/AbraNext` | `codex/task-28-next-data-integration`，复用 [dfed971a 的 general](https://github.com/spxix/AbraNext/tree/dfed971a449e83620d13d2982086f9894b70b789/packages/pi/abra-core/general) 和现有测试，[本地同树证明](../../abra-experiments/task-28-next-data-integration/gateway/history.json) |
| `/SPXvePFS/users/wndai/abra-rollout` | `main`，开发基线 `bcca980c3740970fd8a43f9872ccd2d78110d4ea`。沿用 [general-rollout](../../general-rollout/README.md) 的调度、判分和数据交付流程 |

Lite 首次迁移在原仓库 `wndai/general` 完成，首版验收提交为 [eb3fd812e5328b5016725fd8948f62ab79bb9513](https://github.com/spxix/AbraLite/commit/eb3fd812e5328b5016725fd8948f62ab79bb9513)。复核同事分支及 AbraNext 本地同树提交 `41d9432f4976e9dd39f33bdd6d149004f0352dd5`，复用任务协议、沙盒生命周期、产物导出与测试。保留一个容器管理入口，移植同事的完整输出流和同路径挂载方法。

编排仓库 `main` 的[实现提交](https://github.com/spxix/abra-rollout/commit/5ae0e84b201154ac4ddbdac2c1db4f4785dd76f8)为 `5ae0e84b201154ac4ddbdac2c1db4f4785dd76f8`，验收记录见 [281f50f](https://github.com/spxix/abra-rollout/commit/281f50f54b85f62543448fd05ca77e1f8b8d65f8)。

历史工具图片补验沿用上述 Lite 提交。编排仓库 `main` 在 `e41bad90ae49338e9b7e15f112f287bdcd478c55` 上补充了[图片分段修正与验收用例](https://github.com/spxix/abra-rollout/commit/fdf0628beacaaeb24ac54432f314a456f96ccb61)，提交为 `fdf0628beacaaeb24ac54432f314a456f96ccb61`。

| 验收项 | 冻结版本 |
|---|---|
| 当前 Lite 提交 | [`c3532280db9ecc7c5e259faed59a33feb907f58c`](https://github.com/spxix/AbraLite/commit/c3532280db9ecc7c5e259faed59a33feb907f58c) |
| 当前 Lite 构建 | `acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com/spx-sandbox/abralite@sha256:558c22f070bc854e92e84272fb98035384521d9096594d85d8a4c1f24617895c` |
| 构建回执 | Run `f4b099e4-802f-4ec8-8a5c-dab2e949cce8`，`build.json` SHA-256 为 `fe1e2fc4730cadf36687b9ad45e501f4e78445b0e710750aae76b83135820e15` |

[本次验收证据](../../abra-experiments/task-36-abralite-general/c3532280db/evidence.json)记录镜像、运行身份和逐项检查结果。保留 [a01a058 验收](../../abra-experiments/task-36-abralite-general/a01a0588fd/evidence.json)和[首版验收及图片折叠证据](../../abra-experiments/task-36-abralite-general/evidence.json)。

## 会话与任务执行

**Lite 负责会话。** 复用 [ACP 入口](https://github.com/spxix/AbraLite/blob/795abf30e0ae4e435435dcb0decbdecb6c707c16/acp/main.ts) 的 Agent 循环、模型请求、思考回传、重试和终止处理。默认生物模式保持原样。general 显式选择原生扩展和任务提示，隔离默认生物资源及同名内置工具。沿用上游开关，缺少独立开关时只补必要控制。压缩与 Microcompact 共用扩展，分别核实启停效果。Time Guard 为发送提醒主动中断作答时，续答沿用原沙盒和原截止时间。只有整题作答最终结束后，才可封存产物、执行验证和回收沙盒。

**任务协议决定权限。** Local 沿用[闭卷限制](../../general-rollout/core/prepare.py)，只提供规定的文本、图片和用户轮次，不注入工具、记忆指南、提醒或额外交互。DinD 默认注册 `read`、`bash`、`edit`、`write`。任务声明进一步收窄权限，自定义工具保留独立的参数约束。仅在协议允许时启用子代理，复用 Lite 的预算与权限控制，子会话重载资源后仍受父授权和本次委派范围限制。

**DinD 复用已有实现。** 同事的扩展固定启用四个工具并自行创建容器。优先复用其中的 Pi 工具委托、命令输出流和上下文目录映射。工具选择、容器创建与回收统一由现有 general 管理，避免重复注册或启动。保留附件摘要、镜像、执行用户、网络和资源校验，失败时禁止回落外层执行。

- **Memory 与 Spill。** 按任务实际授权的文件访问能力启用。仅在可读写记忆时，才在自定义提示中保留 [Lite 记忆指南](https://github.com/spxix/AbraLite/blob/795abf30e0ae4e435435dcb0decbdecb6c707c16/acp/memory-prompt.ts)。Bash 向 Pi 传递完整输出流，由 Lite 生成预览并落盘。跨 UID 时先核验挂载路径与随机探针，再在新会话目录按属组分别赋予外层读取记忆、内层读取落盘输出的权限。作答进程沿用指定身份。BrowseComp 等无文件访问能力的自定义工具任务不注入记忆指南，不将工具结果替换为无法回读的文件引用，也不额外开放工具。
- [现有挂载检查](https://github.com/spxix/AbraNext/blob/dfed971a449e83620d13d2982086f9894b70b789/packages/pi/abra-core/general/dind.ts)仅允许 Docker 卷。按[平台挂载约定](../../docs/dind.md)只为当前样本的上下文目录允许同路径绑定，核对真实路径和读写权限，隔离输入、凭据及验证材料。补丁和文件导出排除内部内容。
- 多轮与子任务结束后封存回答、补丁、文件和执行回执，再按原协议引入验证材料。验证阶段不调用模型。判分环境异常只重放已核验的作答产物。

## 编排与版本兼容

在现有[构建](../../general-rollout/core/build.py)和[提交](../../general-rollout/backends/abra.py)入口按 Harness 类型和版本处理差异。Lite 显式指定 `abralite`，核对提交、镜像、模板与实际配置。旧配方和账本的兼容逻辑留在编排侧。FC 仅保留历史兼容及仍有用途的公共功能，沙盒管理和跨环境文件同步均不迁入 Lite。

评测协议优先，其次是实验显式覆盖，其余由 [Lite 原生配置](https://github.com/spxix/AbraLite/blob/795abf30e0ae4e435435dcb0decbdecb6c707c16/acp/config.ts)决定。单轮和多轮都应排除[模型配置](../../general-rollout/configs/models.json)与请求构造中隐含的旧预算。将[归档](../../general-rollout/core/archive.py)固定的压缩预留检查和[审计](../../general-rollout/backends/audit.py)中的旧传输假设限定在对应版本。Lite 对照原生解析结果与实际请求核验默认值和覆盖值，避免重复硬编码或改写请求。

## 轨迹还原与训练交付

**以每次实际模型请求为验收依据。** 先用锁定版本 Pi 的会话投影、Lite 原生日志和现有[收集](../../general-rollout/backends/collect.py)与[读取](../../general-rollout/training/reader.py)流程还原。按请求当时的会话分支、压缩边界和 `context_edit` 处理可见历史，后续折叠不得改写先前请求。父子会话分别还原，父轨只包含实际返回的子任务结果。

关联 `compaction` 与 [Lite 私有摘要记录](https://github.com/spxix/AbraLite/blob/795abf30e0ae4e435435dcb0decbdecb6c707c16/packages/pi/abra-core/extensions/compaction.ts) `abra_compaction_trace`，保留生成依据、原始输出、最终生效摘要、用量与降级标记。区分摘要、重试和作答。仅对实际请求中无法从原轨推导的提示、工具、临时消息或模型转换结果补记必要信息，原文限于受限会话存储，不另建回放系统。

复用[分段](../../general-rollout/training/segments.py)、[前置筛选](../../general-rollout/training/occ_gate.py)和 [OCC 转换](../../general-rollout/training/occ/ingest.py)。仅在原分段无法表达历史编辑或工具变化时调整边界。核对目标轮次无遗漏、无重复监督，摘要监督留待后续配方。无法准确还原的轨迹单列审计，不进入训练集。

## 关键验收与升级

| 验收范围 | 通过条件 |
|---|---|
| 离线回归 | 复用 Lite、同事和[现有测试](../../general-rollout/tests/)。核对默认生物模式及旧批次复现。用合成会话覆盖配置开关、子代理权限、折叠、缓存压缩、失败兜底和时间提醒，核对后继请求与终止原因 |
| 真实执行 | 在 `eval-pre` 选取代表性 Local 闭卷和 DinD 工具任务。核对闭卷实际提示与零工具，验证 DinD 自定义提示保留记忆指南、内外层交叉读写、长输出全文取回和压缩后续用。检查跨样本隔离、产物纯净、独立验证与回收 |
| 训练回读 | 复用上述样本，对照独立捕获的请求逐轮核对角色、内容与图片、工具调用和结果、思考回传及有效参数。跑通筛选、OCC 转换和回读，缺失编辑或错配摘要必须检出 |

只为未覆盖的关键差异补用例，不做全组合测试、正式榜单重跑或数据发布。开发机仅做轻量检查，平台验收沿用[环境规范](../../docs/abra-login.md)和现有幂等提交、额度管理及资源核销流程。保留原评分器、固定分母与首次有效作答，基础设施异常按原规则处理，未决项单列。

跟踪 `rollout-bio-kd` 和 `release-bio-kd/v*`。用 Git 比较新旧标签与本方改动，核实版本关系，重点检查重叠改动及行为变化。合入候选标签后复跑核心回归，仅追加受影响的真实链路。新批次固定验收通过的 general 完整 SHA 和镜像摘要，升级失败沿用上一已验收版本，在途和历史实验保持冻结。

## 实施与版本核对

- 在 eval-pre 使用 rollout-01 和 `ds_flash_1214_gateway_rollout` 运行三条自造样本。Local 核对指定的两轮和零工具。DinD 在同一固定内层镜像、禁网、2 核、4 GiB 环境分别核对隔离和长上下文。两个样本均在封存后引入独立检查文件，只导出判定结果。
- 单轮和多轮均由锁定版本的配置解析器给出默认窗口 360,000、输出上限 65,536 和压缩预留 32,768。仅长输出样本分别覆盖为 40,000、4,096、16,384，并关闭 Microcompact，以便在有限调用内观察压缩。折叠与压缩分开在本地核验。
- 用启用图像输入的合成 ACP 会话连续读取 9 张不同的图片，关闭摘要压缩，保留关闭 Microcompact 的对照。关闭会话后对照 JSONL 与独立捕获的每轮请求，核验编辑目标、替换内容、近期图片和缺失编辑检测。仅在分段时将 Pi 的纯图片工具占位与匹配的附件按原调用配对，保留实际请求，分别核验 K3 监督目标与 OCC 结构及回读。见[历史工具图片验收](report.md#历史工具图片折叠)。
- Pi 的会话消息缺少最终请求的序列化顺序、部分临时提示与模型转换细节。在受限会话复用原条目和相邻请求的公共前缀，补存差异。实际发送前独立对消息、工具和参数计算摘要。摘要生成请求与回答分开核验，保留原生压缩记录和降级标志。
- 复用固定版本的 OCC 结构检查。历史折叠和压缩若使上一段止于工具反馈，保留整轨与请求证据，按现行格式隔离，不补造助手轮。复查入口见[验收脚本](../../abra-experiments/task-36-abralite-general/README.md)。
- 2026-12-28 只读核对 `origin/rollout-bio-kd` 的 [869d8994a073a96b92641e105cfcdc7b31f893a1](https://github.com/spxix/AbraLite/commit/869d8994a073a96b92641e105cfcdc7b31f893a1)，相对 v6.0 领先 8 个提交。与本方重叠的是 `Dockerfile` 和 `extensions/subagent.ts`。下次升级须复核镜像依赖与路径、子代理超时收尾和权限交集，重测顺序执行及图片折叠阈值。未合并上游。后续按[同步步骤](../../abra-experiments/task-36-abralite-general/README.md#上游同步)选择候选。
- 2026-12-29，`abra-rollout` 的 `main` 从 `5d1402ad8e454f3948868329aaddcd3b9116e4ec` 更新至 [`a557ae7`](https://github.com/spxix/abra-rollout/commit/a557ae7970a69c7bb099cc92ebd695c209876525)，支持[显式设置 DinD 临时盘](../../general-rollout/README.md#沙箱资源与提交参数)。84 项离线测试通过，21 组未配置临时盘的请求与基线逐字节一致。自定义容量仅做 CLI 0.1.21 本地预检。

## 2026-12-30 General 提示词与记忆配置

`/SPXvePFS/users/wndai/AbraLite` 的 `wndai/general` 从 `eb3fd812e5328b5016725fd8948f62ab79bb9513` 更新至 [a01a0588fd805f8e295cc1c104e314a9282fe54f](https://github.com/spxix/AbraLite/commit/a01a0588fd805f8e295cc1c104e314a9282fe54f)。General 从 Pi 默认提示中移除沙盒外的 SDK 文档及环境变量说明，按权限附加记忆指南，再加载题目提供的项目说明。Bash 参数说明列出会话默认秒数、单次覆盖方式和整题截止限制。读取超长单行时返回预览，避免重复请求同一偏移量。

`/SPXvePFS/users/wndai/abra-rollout` 的 `main` 从 `ddafe122388d86efa7c0c7d627a3e60d9f6d479c` 更新至 [df85b246b7c975f91e99374d7e1484f52e03cf81](https://github.com/spxix/abra-rollout/commit/df85b246b7c975f91e99374d7e1484f52e03cf81)。[Task-39](../../abra-experiments/task-39-general-data-v4-rollout/operate.py) 与 [Task-40](../../abra-experiments/task-40-traj2task-rollout/collect.py) 新建实验时沿用 [Lite 按工具权限启用记忆的默认策略](../../general-rollout/README.md#abralite-运行配置)。六种工具配置的合成请求与基线相比仅移除了记忆覆盖，六个已有批次保留冻结值。

Lite 本地检查通过，Node 248 项通过、1 项跳过，Python 97 项通过、12 项跳过。编排侧相关单元测试 91 项通过。[回环验收](../../abra-experiments/task-36-abralite-general/README.md#本机复现)覆盖 11 组原有场景及 4 组默认 Pi 场景，核对工具、压缩、折叠、只读子会话和时间提醒后的实际请求。

### a01a058 云端接入验收

`abra-rollout` 的 `main` 基线为 `d368241526ee20bc7a0a61588c6b112735e173fc`。[验收脚本](../../abra-experiments/task-36-abralite-general/README.md#eval-pre-验收与回读)使用 CLI 0.1.21、`eval-pre` 账号 `rollout-01` 和 `ds_flash_1214_gateway_rollout` 的 DeepSeek 1214。实查模板版本为 `f328217135248226`，清除 31 个普通变量及 24 个私密变量。构建前全账号 63,544 个 Run 无在途。编排侧验收提交为 [b41e205](https://github.com/spxix/abra-rollout/commit/b41e2053bb23599b0354c30fd8405c517cfa440f)。云效第 334 次构建完成，镜像 OCI 标签与完整提交 SHA 一致，默认模式回答正确。

构建后复用三条合成样本。Local 核对闭卷双轮回答，DinD 隔离用例以默认 Pi 提示核对 Bash 默认值、单次覆盖和 60,000 字节单行预览，长上下文用例以自定义提示核对压缩后的记忆索引与全文取回。三项并发，各采一次，执行验收全部通过。四个 Run 均已完成清理，长上下文样本的训练格式限制见[验收报告](report.md#eval-pre-实测)。Task-39 和 Task-40 的原脚本及冻结实验仍引用 `eb3fd81`。

## 2026-12-30 四工具与跨 UID 验收

| 仓库 | 分支 | 本轮基线 | 已推送实现 |
|---|---|---|---|
| `/SPXvePFS/users/wndai/AbraLite` | `wndai/general` | `a01a0588fd805f8e295cc1c104e314a9282fe54f` | [c3532280db9ecc7c5e259faed59a33feb907f58c](https://github.com/spxix/AbraLite/commit/c3532280db9ecc7c5e259faed59a33feb907f58c) |
| `/SPXvePFS/users/wndai/abra-rollout` | `main` | `b41e2053bb23599b0354c30fd8405c517cfa440f` | [a80085a9b07f81ca16133354313afde46700aa9a](https://github.com/spxix/abra-rollout/commit/a80085a9b07f81ca16133354313afde46700aa9a) |

复核现有评测配方，未发现单独授权 `ls`、`find`、`grep` 的任务。移除这三种内置工具，保留有 Bash 权限时的同名命令。按同事桥接方式复用四个 Pi 工具。原生读取接口只接收路径，大文本在内层按行定位并按字节限流，普通文本和图片沿用原生结果结构。图片统一由 Pi 在进入历史时处理。

用回环服务核对不同模型的思考和费用字段、真实出站请求、原轨还原与图片附件顺序。再按[验收入口](../../abra-experiments/task-36-abralite-general/README.md#eval-pre-验收与回读)运行默认模式、Local 闭卷和三项 DinD。外层 UID 固定为 1001，内层使用 1000 和 10001。独立核对实际身份、挂载探针、压缩后记忆和落盘全文、只启用落盘的限制，以及 65 MiB 文件指定行。保留原有结构校验和历史批次冻结配置。

本轮沿用 CLI 0.1.21、`eval-pre` 的 `rollout-01` 账号和模板 `f328217135248226`，提交前全量核对 63,548 个 Run，未发现占用。云效 337 构建通过，增量复核后可用 128 个槽位，四项并发各占一个。三项 DinD 外层各用 4 核、12 GiB，内层各限 2 核、4 GiB，关闭联网。四项执行均通过，训练回读限制与核销结果见[报告](report.md)。
