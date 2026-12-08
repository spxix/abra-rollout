# Task-11 通用 rollout 框架的轻量化重构调研

**轻量化和最小职责是本次重构的首要原则。** `general-eval` 只需把一批任务可靠地派出去，跟踪执行，按需调用评测程序，再把轨迹、产物和分数对应起来。生成带分数的轨迹和运行基准评测共用这套流程，前者按样本取用结果，后者按协议汇总成绩。

[Task-10 已完成双后端验收和核销](../task-10-dind/report.md)，可以据此推进重构。新实验以[当前配置](../../general-eval/setup/config.json)锁定的 [AbraNext `25206b44`](https://github.com/spxix/AbraNext/blob/25206b440c85fa5d9efef6e7d2931bb6f2753028/packages/pi/abra-core/general/sandbox.ts) 和配套镜像为起点。三项沙盒基准默认使用 DinD（虚拟机内的 Docker 容器），仍可显式选择 FC（云函数沙盒），四项闭卷基准沿用 local。历史成绩按各批冻结版本复现。

建议一并精简 `general-eval` 和 AbraNext 的通用模式。先删除重复工作，再整理剩余代码。平台、运行时或评测程序已有的能力直接复用，只补有实证的缺口。

## 一、按职责决定保留哪些代码

| 组件 | 职责 |
|---|---|
| Abra 平台与 CLI | 提交和查询单次运行，提供会话、轨迹和运行结果 |
| AbraNext 通用模式 | 在隔离环境中执行单次任务，管理模型交互、工具和沙盒，导出产物并记录终止原因 |
| 基准与评测程序 | 提供题目、评测协议和评分规则，负责测试、判分及针对该任务的防作弊措施 |
| `general-eval` 基准适配代码 | 准备所选输入，声明环境和产物要求，接入已有评测程序及指标 |
| `general-eval` 通用代码 | 跨运行调度、恢复和资源核销，收集结果并按样本关联、汇总 |

**评测程序已经给出结果时，框架直接收集。** 需要独立判分时，框架负责把正确的产物交给指定程序。优先调用锁定的官方程序、评分库或既定公开实现。缺少可用实现时，才在对应基准内补写评分逻辑，并说明与公开口径的差异。

**每项校验都应能指出具体错误和处置方式。** 环境隔离、输入归属和产物传输由执行与编排侧保证。评测程序负责判断答案是否正确、测试是否通过以及是否存在针对评分规则的取巧。发现可疑结果时保留原分和证据，交由基准侧审查。通用层不另写一套判分或防作弊规则。

## 二、现有实现中可以删减的工作

### 七项基准的评分接入

| 基准 | 现状与取舍 |
|---|---|
| DeepSWE | 已调用随题提供的测试程序。[verify.py](../../general-eval/cloud/verify.py#L134)又按通过数推导奖励并要求与官方结果一致。建议直接读取官方奖励，删除重复判分。已发现的证据冲突单列审计 |
| OfficeQA Pro、AutomationBench | [scoring.py](../../general-eval/scoring.py)已调用官方答案评分函数和环境终态断言。保留输入转换、双容差和严格全通过等协议选择 |
| ArXivMath、MathArena Apex | [数学评分入口](../../general-eval/scoring.py#L12)为绕开可选依赖，运行时解析并改写上游 Python 源码。优先核实能否直接导入锁定版本的评分器，两个基准共用一份接入代码 |
| HLE-Diamond、AA-Omniscience-Public | [knowledge.py](../../general-eval/benchmarks/knowledge.py)复用公开裁判提示，自行发送请求、记录尝试并解析判定。逐项核对上游可用入口，保留指定裁判、预算和故障恢复所需的适配。尚未确认能整体替换 |

### DeepSWE 的额外检查与重复实现

- **完整日志影响了有效评分。** Task-10 有一次官方奖励和逐测结果已生成，两份约 47.7 MB 的日志超过当时的 32 MiB 上限，导致整次判分重放。[原异常证据](../../abra-experiments/task-10-dind/task10-regression/runs/e31fdb98-08b2-47c8-92c9-93e12d416679/replay-evidence.json)与[重放核对](../../abra-experiments/task-10-dind/task10-regression/runs/05984471-1510-4d6b-9c77-83fc9d8dca12/comparison.json)显示补丁、奖励和测试计数均未变化。建议先保存评分所需原件，诊断日志缺失单列。仅在必要证据缺失且符合重放条件时重判同一产物，禁止择优。
- **逐题 Git 差异白名单误报了等价环境。** FC 和 DinD 对五个符号链接的表示只差 `./`，解析目标相同。见 [Arktype](../../abra-experiments/task-10-dind/cross/deep/arktype-json-schema-refs-dependencies/baseline/links.json)、[Pebble](../../abra-experiments/task-10-dind/cross/deep/pebble-durability-wait-apis/baseline/links.json) 和 [Valibot](../../abra-experiments/task-10-dind/cross/deep/valibot-recursive-schema-composition/baseline/links.json)。建议移除[按镜像维护的特例](../../general-eval/cloud/cases.py#L211)和多处重复比对，保留镜像摘要、基线提交和初始环境证据。可能影响结果的真实差异送审。
- **两个后端重复维护同一判分流程。** [FC](../../general-eval/cloud/verify.py#L222) 和 [DinD 运行时](https://github.com/spxix/AbraNext/blob/25206b440c85fa5d9efef6e7d2931bb6f2753028/packages/pi/abra-core/general/sandbox.ts#L622)各自维护测试文件布局、启动命令和输出清单。由 DeepSWE 适配代码统一声明，后端只处理各自的执行、隔离和传输。运行时保留输入限制及纯判分零模型调用约束。

### AutomationBench 的工具兼容性

**精简工具适配时要核对模型实际收到的反馈。** [Task-10 两次修复](../task-10-dind/report.md#automationbench-参数误拒与剩余分差)分别涉及调用前的参数校验和调用后的异常回传。两处都可能改变后续动作，仅复算终态分数会漏检。可复用[离线验证程序](../../abra-experiments/task-10-dind/automation_audit.py)检查以下行为。

- [参数转换](https://github.com/spxix/AbraNext/blob/25206b440c85fa5d9efef6e7d2931bb6f2753028/packages/pi/abra-core/general/automation.ts)由两个后端共用。保留模型可见声明，在 Pi 校验前将官方工具接受的非空对象转为等价 JSON 字符串，保持已有字符串和空参数语义。用[历史误拒回放](../../abra-experiments/task-10-dind/feedback/automation-pi.json)核对两端共 1,437 次调用均通过校验且解码等价。
- [工具桥接](https://github.com/spxix/AbraNext/blob/25206b440c85fa5d9efef6e7d2931bb6f2753028/packages/pi/abra-core/general/automation.py)按发布方行为向模型返回异常文本，保留已发生的状态变更。后端区分命令退出、传输失败和超时。复用[读写对照](../../abra-experiments/task-10-dind/feedback/automation-fixtures.json)比对官方返回和终态，并验证第 50 轮停止边界。基准特有语义留在一处适配，避免在后端或通用归档中重新解释。

### 派发、归档与异常处置

[调度器](../../general-eval/dispatch.py)已经分开控制作答与 DinD 独立判分。单实验默认上限分别为 128 和 16，可另设沙盒总上限。本地归档判分线程单独配置，FC 独立测试使用这些线程和 FC 实例。[并发对照](../task-10-dind/report.md#平台容量与分开调度)验证了平台上作答和判分可以重叠，128 加 16 同时满载仅经控制器测试。

[归档程序](../../general-eval/archive.py)在返回产物前核对请求参数、思考回传、HTTP 状态和工具拒绝文案。[控制器](../../general-eval/evaluate#L1104)先同步提交，再安排归档，归档还与慢判分共用线程。建议优先保全原件，尤其要在 FC 租期内取回产物。请求与工具检查按协议单独审计，删除依赖错误文案逐字匹配的判断。

平台终态和得分分别记录。Task-10 中两道 AutomationBench 样本都在 50 步后显示失败，官方终态断言分别给出 [1 分](../../abra-experiments/task-10-dind/task10-regression/scores/sales-814.json)和 [0 分](../../abra-experiments/task-10-dind/task10-regression/scores/sales-1170.json)。由基准协议处理截断、步数和预算限制，避免在控制器中逐项追加例外。

确认停止写入、归属可信且原件完整后即可判分。若发生身份冲突、工具越权或模型路由偏离协议，保留原件，暂停受影响的派发和发布。清理未确认时继续追踪资源占用，直至核销。

## 三、让目录和依赖便于维护

当前[入口](../../general-eval/evaluate)约 1,500 行，混合了调度、基准选择、判分和恢复。数学材料放在根目录，知识基准在 `benchmarks/`，工具基准在 `cloud/`。修改一项协议需要跨目录查找，甚至改动 AbraNext。

建议按维护者查找代码的习惯组织目录。以下用候选名称 `general-rollout` 示意，历史快照保留原名和复现入口。

```text
general-rollout/
├── README.md
├── rollout          统一命令入口
├── configs/         模型和实验样例
├── core/            批量调度、账本、恢复和结果收集
├── backends/        各执行环境特有的资源与传输操作
├── benchmarks/      按基准放数据清单、协议和必要适配
└── tests/           回归用例和故障演练
```

- **实验按数据集分目录。** 输入、回答和评分沿用原题号，多次采样时加序号。受限材料在 `.private/` 下按同样方式组织。[调度](../../general-eval/evaluate#L1286)、恢复和汇总始终保留样本所属的数据集。
- **一项规则只维护一处。** 数据清单用全名和版本命名，如 `automationbench-v1.0.6.json`、`deepswe-v1.1.json`。无正式版本时用发布日期或修订号，文件内保留哈希。题数、步数、镜像、指标及分值范围由基准提供，移除[材料准备](../../general-eval/cloud/cases.py)、归档和[汇总](../../general-eval/summary.py)中的重复常量和名称分支。
- **只加载本次需要的材料和依赖。** 发布数据可整套核验，[作答输入](../../general-eval/cloud/prepare.py#L82)只为所选样本生成。固定样本断言移入测试。合并哈希、编码和冻结操作时核对历史字节兼容性，消除非数学任务对[数学模块](../../general-eval/math_cases.py)的依赖。正式模型配置解析也应由示例和[入口](../../general-eval/evaluate#L32)共同引用，避免生产入口反向依赖示例目录。
- **只在需要新执行能力时扩展 AbraNext。** 将 OfficeQA 语料要求等基准特判归入适配代码，将强杀和内存耗尽等演练移出生产路径。已有能力可覆盖的基准用普通模块和一处登记接入。

## 四、精简后仍须满足的验收条件

通用层应重点验证自身负责的环节。内存模拟已复现三种故障。缩小当前题集可使[汇总](../../general-eval/summary.py#L29)误报完成，混合实验中尚未派发的闭卷题可被[核销检查](../../general-eval/cloud/retire.py#L99)遗漏，裁判明确因额度耗尽返回 403 后，[重试](../../general-eval/benchmarks/knowledge.py#L140)会反复读取旧拒绝记录。建议将这些场景纳入回归。

| 场景 | 通过标准 |
|---|---|
| 批量采样与恢复 | 不同数据集的同号题互不覆盖。同题多次采样，重启后仍能逐次计分。轨迹、产物、分数和判分依据可互相定位。沿用平台原件，保留归档使用的 [Execution ID](../../general-eval/evaluate#L414)。未决样本单列，重试归入原样本，保留首次有效作答 |
| 实验账本 | 调度、恢复、汇总和核销共用冻结样本清单。未派发样本仍计入分母并阻止整批核销。完整快照用相对路径标识文件，续跑核对实际协议和依赖，无关测试改动不影响兼容性 |
| 派发与故障恢复 | 保留文件锁、提交前回执、固定 UUID 和局部故障隔离。按实际开放槽位统计预留率。慢提交或判分积压不耽误抢救产物。明确额度耗尽时暂停同额度新增请求，无模型判分和独立额度继续，实测恢复后接续原样本 |
| 并发与占用 | 复用[并发测试](../../general-eval/test_parallel.py)。作答满额且总预算有余量时仍能派发已归档补丁的独立判分，总上限生效时两类合计不超限。排队和未确认回执继续占位，调整作答上限或重启后不重复派发。分别报告预留和实测运行量 |
| 隔离与核销 | 作答端接触不到外层凭据、参考答案、隐藏测试或其他样本。独立判分使用干净环境。整批删除前核对归属和引用，任一候选不符或受保护时零删除，删后回读 |
| 扩展与可读性 | 用第八个小型基准验证，维护者可在该目录找到数据、协议和评分入口。只增加专属材料、必要适配、测试和一处登记，通用调度、汇总和 AbraNext 均无需修改。切换兼容模型或后端只改配置。报告可区分模型、基准版本、协议与后端 |
| 回归与可比性 | 用冻结原件及已有裁判回执逐题核对分母、分数、失败分类和未决项。评分协议变化单列。变更执行路径时补正负对照和小批贯通，覆盖默认 DinD、显式 FC 和闭卷 local，核对 DeepSWE 独立判分零模型调用、工具反馈与终态，验证 AbraNext 默认主线行为不变 |

正式成绩的分项主基线见[实施计划](plan.md)。后续双侧未超时比较见[更新结果](report.md)，与下述历史复算分列。历史复算以 [Task-8 七项报告](../task-8-general-eval-framework/report.md)和 [Task-10 逐题来源](../../abra-experiments/task-10-dind/feedback/official-pairs.json)为准。Task-10 共 846 个题位，保留 794 份首次结果，按事先冻结的名单替换 52 份，原记录仍可追溯。AutomationBench 单读首轮应得 332/600，按正式来源应得 335/600。后续参数修复仅做离线验证和零模型启动探针，没有重答，不能将任一成绩标为修复版成绩。这次替换只用于复现历史成绩，通用调度仍保留首次有效作答。

## 五、新会话独立复查提示词

请将下面的提示词单独发给新会话。

```text
请独立审查 /SPXvePFS/users/wndai/abra-rollout/general-eval 和 general-eval/setup/config.json 锁定提交对应的 AbraNext 代码。该框架用于通用 rollout，支持批量生成带分数的轨迹和运行基准评测。

遵守工作区 AGENTS.md，仅做只读审查。不要阅读 Task-11 调研文档或已有审查结论。请依据原始需求、源码和运行证据自行判断。

审查标准包括简洁性、模块化、职责分离、低耦合、可扩展性、可维护性和正确性。

按实际影响排序列出发现。每项注明代码位置、具体问题、判断依据、影响和改进建议。尚未验证的判断请明确标注。
```
