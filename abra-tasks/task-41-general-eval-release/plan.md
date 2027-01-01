# Task-41 通用评测独立发布与验收

**AbraLite 全套 11 项已完成判分、封存和资源核销。** 2,679 题各作答一次，未决为零。 [需求](brief.md) · [结果](report.md)

## AbraLite 完整在线评测

2026-12-31 在独立仓 /SPXvePFS/users/wndai/general-rollout 的 general-eval-v2 分支使用 50c4fad5801cc36c588f29b6cacc669739ab24bf，按[配方](../../../general-rollout/recipes/general_eval_v2/README.md)锁定 AbraLite c3532280db9ecc7c5e259faed59a33feb907f58c。沿用网关模型与配方裁判，使用 AgenticFS 原件及本地数学判分。交接中的新版本已替代下文历史文件下载方案。

eval-pre 账号与[预检](../../../general-rollout/runs/abralite-gateway-ds-v2/preflight.json)通过，外部在途为零。13:10 UTC 按 400 路作答、16 路裁判、16 路独立验证启动 abralite-gateway-ds-v2，首个 Run 为 f2fbd2d5-a06a-46b3-bf5e-2db653f59bfc。15:27 判分完成，15:53 [核销](../../../general-rollout/runs/abralite-gateway-ds-v2/retirement.json)完成。[状态](../../../general-rollout/runs/abralite-gateway-ds-v2/status.json)与[封存摘要](../../../general-rollout/runs/abralite-gateway-ds-v2/decisions.sha256)可复核。

## 历史版本与边界

| 对象 | 实际版本 |
|---|---|
| 原仓 | `/SPXvePFS/users/wndai/abra-rollout`，`main`。规划核查基线 `7ebfe48860a58956ec02dfd58ce5860e6c2d2d60`，抽取时基线 `ced921b37d1373f8c7db201f15dfda67aabe9f50`。两者间的训练池增量不涉及首版 11 项 |
| 评测分支 | `/SPXvePFS/users/wndai/general-rollout`，分支 `general-eval-v2`，本轮基线 `4770c7a43aaaee0ae6b00cd50fccaaf98842e0f6`，本地候选 `704ed2eef987afb0a9c1d4fe5662bcaa9f56be2c`。[公开分支](https://github.com/spxix/abra-rollout/tree/general-eval-v2)实测仍为 `667bc087238fd8e760150f48724fb882a60816a5`，本轮未推送 |
| 外层运行 | AbraNext `dfed971a449e83620d13d2982086f9894b70b789`，绑定[构建凭证](../../../general-rollout/recipes/general_eval_v2/build.json)和镜像摘要，未修改 Harness 源码 |

## 仓库结构与替换关系

[首页](../../../general-rollout/README.md)列出安装方式、运行入口和各基准导航。[维护说明](../../../general-rollout/docs/development.md)约定新增基准、配方升级和配方检查。原仓保留在途批次、训练题池、轨迹采集、OCC 和历史任务，新仓不导入原仓模块，不复用历史运行账本。

| 原有依赖 | 独立仓处理 |
|---|---|
| Task-5、Task-13 下载脚本及 Task-17 私有索引 | 各基准保留来源锁、准备脚本、适配器和文档。共用[数据模块](../../../general-rollout/src/general_rollout/data/)按授权获取或导入，固定子集、题序和逐题材料对照。旧池摘要只标识版本 |
| 原始轨迹复核与独立评分环境 | [共用评分](../../../general-rollout/src/general_rollout/grading/)使用 Python 标准库核验原始轨迹，输出长度取自被测模型的逐轮用量。主环境及两种评分环境用 Python 3.12，AutomationBench 使用独立 Python 3.13。 |
| 本地 Harness 检出、云管理 SDK | [预检](../../../general-rollout/src/general_rollout/abra/checks.py)核验构建凭证、镜像版本锁、原生账号和模板。平台拉取镜像。开发者用[镜像维护命令](../../../general-rollout/docs/development.md#镜像维护)按需核对和同步 |
| Task-34 启动器、跨任务监控和页面模板 | [运行入口](../../../general-rollout/src/general_rollout/engine/run.py)使用统一命令和单批账本。[报告模块](../../../general-rollout/src/general_rollout/reporting/)从同一份封存裁决生成机器数据、页面、分析和群发草稿，不自动外发 |

## 首版 11 项数据准备

每行对应一个基准目录。准备程序支持按锁定版本获取或从用户获准访问的原始快照导入，两条路径执行同一组校验。访问条件和快照格式见[数据准备](../../../general-rollout/README.md#单独校验数据)。禁止用已有加工结果充当唯一输入，禁止静默换版本或减少分母。

| 基准目录 | 计分题数（抽样项另列总量） | 从原始来源准备的材料与关键核验 |
|---|---:|---|
| [deepswe](../../../general-rollout/src/general_rollout/benchmarks/deepswe/) | 113 | 按 v1.1 归档提取任务和独立测试，核对基线、逐题文件与 106 个不同镜像摘要。作答只接收题面，提交补丁交独立环境验证 |
| [office](../../../general-rollout/src/general_rollout/benchmarks/office/) | 133 | 固定 Pro v1 表格、697 份公报、只读语料镜像和官方评分器，保留 1% 容差与精确两列 |
| [browsecomp](../../../general-rollout/src/general_rollout/benchmarks/browsecomp/) | 150 / 830 | 按发布方流程准备题集、语料、BM25 检索索引、官方模板和检索镜像。核对加工摘要、断网检索工具和全局抽样 |
| [automation](../../../general-rollout/src/general_rollout/benchmarks/automation/) | 120 / 600 | 锁定 v1.0.6 上游树、六域数据、隔离解释器和工具镜像。各域 20 题，初态与隐藏断言分开 |
| [apex](../../../general-rollout/src/general_rollout/benchmarks/apex/) | 12 | 准备 2025 数据分片、赛事 YAML 和锁定的 MathArena 解析器，验证本地隔离判等环境 |
| [arxivmath](../../../general-rollout/src/general_rollout/benchmarks/arxivmath/) | 151 | 两版分片及各自 YAML 依次装配 103 和 48 题，复用数学判等 |
| [hle_diamond](../../../general-rollout/src/general_rollout/benchmarks/hle_diamond/) | 1,000 | 核对原始分片、官方作答与裁判模板，保留 728 道文字题和 272 道图文题 |
| [mmmu_pro](../../../general-rollout/src/general_rollout/benchmarks/mmmu_pro/) | 300 / 1,730 | 核对视觉版与标准版映射、原图、视觉提示及官方提取器。30 学科各 10 题，选中后按视觉分片原序输出 |
| [ifbench](../../../general-rollout/src/general_rollout/benchmarks/ifbench/) | 300 | 取发布方测试集的 train 分片，安装锁定的官方检查器与语言资源，保留宽松主分、严格副分 |
| [aa_lcr](../../../general-rollout/src/general_rollout/benchmarks/aa_lcr/) | 100 | 核对 CSV、文档包与官方模板。按原序拼接 30 组文档，使用修订参考答案 |
| [aa](../../../general-rollout/src/general_rollout/benchmarks/aa/) | 300 | 准备 Public v1.1 表格和 README 模板。按四类裁决计算净分，规则零分与未决单列 |

## 协议与运行约束

[配方](../../../general-rollout/recipes/general_eval_v2/README.md)锁定模型请求、样本顺序、工具、裁判和各项指标。闭卷窗口与输出上限为 400,000 / 262,144，工具题为 320,000 / 65,536。旧网关模型档案可能把工具题输出覆盖到 262,144，独立仓以配方预算装配并逐项检查。历史结果按其实际设置保留。各项与公开实现的差异见基准说明。

复用 `eval-pre` 原生登录并校验批次归属，按 Run、Session、Task 和执行 ID 获取轨迹。共享服务和沙盒按已分配净额度使用，作答最多 700 并发，独立验证与裁判各最多 16。提交前确认在途余量、仓库与提交、模板环境净化、镜像、挂载、资源和超时，按配方顺序直接派满可用额度。固定 UUID 和回执在提交前落盘。异常按样本隔离，明确额度耗尽仅暂停共享该额度的新增请求。接续方式见[中断恢复](../../../general-rollout/README.md#中断恢复)。

保留首次有效作答。错答、截断和无效补丁按原规则计分，基础设施故障才允许按证据受控重试。判分环境异常优先重放原件。保留固定分母，未决项暂缓公布主分。批次封存、报告生成与资源核销分开记录。

## 独立运行验收

| 检查 | 结果 |
|---|---|
| 干净检出 | 通过本地 Git 独立克隆评测分支。仅填写数据和原生模型配置。无镜像 SDK 的普通安装通过 44 项测试。模型按唯一原始 ID 匹配，三个运行参数均必填，独立测试不带模型凭据。缺 CLI、无登录、环境错误时拒绝，过期及切换账号使用模拟响应验证 |
| 数据与判分环境 | 从授权原始快照重建 11 项、2,679 题的题单、顺序和材料并逐一核对摘要。数学判分器通过本地合成正反例。预检只核验环境与版本锁，不发题 |
| [平台只读复核](../../../general-rollout/runs/review-gateway-ds-v2/native-session-read.json) | 10 路读取 1,381 个 Run。全部 2,679 份作答及 111 份验证在会话、任务、运行镜像和用量上与原批次一致。所有会话根目录与回执请求均为 404。分页、重试、续传、篡改拒绝及原始属主缺失通过合成测试 |
| [本地原件与摘要](../../../general-rollout/runs/review-gateway-ds-v2/local-evidence.json) | 校验 2,679 份归档摘要和请求参数，逐轮重计有效输出 2,677 题共 70,380,813 token，另 2 题缺测。对 120 份 AutomationBench 世界状态、111 份 DeepSWE 测试归档重新判分，并按原规则判定 51 条未完整作答记录，去重后 281 份计分一致。历史 51 条另有非计分训练标志，未引入评测分支 |
| [裁判与报告](../../../general-rollout/runs/review-gateway-ds-v2/judge-reparse.json) | 1,511 条封存调用中，6 条传输异常、1 条解析重试，重新解析出的 1,504 个裁决均一致。未重新生成裁判输入。以独立副本离线重建的五个报告文件与原版逐字节相同 |
| [镜像维护](../../../general-rollout/runs/review-gateway-ds-v2/registry-check.json) | 管理接口能签发临时授权并核对 109 个工具镜像摘要。外层运行镜像锁定摘要在当前可用标签中未匹配。本机无法解析内网仓库地址，须在可达环境直接核对原始清单。未同步或修改镜像 |

**发布条件。** 需要平台恢复批量 Run 结束后的只读会话目录及原始文件下载，覆盖状态日志、事件、回执、补丁、验证输出和工具文件原始 UID/GID，或提供具备同等证据的批量归档接口。[复核摘要](../../../general-rollout/runs/review-gateway-ds-v2/acceptance.json)列出了 894 题缺少直接复判材料的分布。其余题的局部判分仍需与原始回答和完整轨迹逐项绑定。恢复后用原始标识与摘要复核，重放评分并与已封存裁决和报告对照。不得通过摘要反推回答或用历史分数代替重放。完成全部验收后才更新公开分支。

## 已封存的网关 DeepSeek 端到端评测

**正式批次 `gateway-ds-v2`。** 评测专用分支 `general-eval-v2`，运行冻结提交 `268fbf84c423c0cfe98c7fe493c32cde9f411d84`，从独立仓根提交派生。[冻结源码](../../../general-rollout/runs/gateway-ds-v2/source/)保存在批次目录，工作目录为独立仓根。安装依赖后通过 22 项测试。由冻结检出中安装的 rollout 运行，HOME 指向独立空目录，平台会话、SSH、网关、ACR 和 Hugging Face 授权来自工作目录的 Git 忽略区。外层源码、镜像与直接派发选项沿用已验证的构建。批次账本见[批次目录](../../../general-rollout/runs/gateway-ds-v2/)。

- 按[标准横评 v2](../../eval-recipes/general_eval_v2/README.md)连续派发 11 项共 2,679 题，每题一次正式作答。沿用 [Task-33 的独立作答入口](../task-33-deepseek-1214-v3-native-rollout/plan.md) `ds_flash_1214_gateway_rollout`，模型 `deepseek-v4.1-flash-1214`。裁判使用 `ds_flash_1214_gateway`，共享额度。沿用 v2 预算、系统提示与工具协议，禁用无关工具和子代理。闭卷作答的最大输出相对 Task-33 为 256K。
- 同网关近期实测 500 路。2026-12-30 16:23 UTC [提交前扫描](../../../general-rollout/runs/gateway-ds-v2/preflight.json)观察到本账号其他任务 220 个在途 Run，当前 Carbon 任务分配 256 路作答及 32 路独立验证。按对方保留上限而非平台瞬时数扣减，本批采用 400 路作答、16 路验证和 16 路裁判。双方沙盒上限合计 704。若遇持续断流或限流按影响调整，保持同一账本。
- 预检使用 Node 24.22.3 和实际入口的 Abra CLI 0.1.21。eval-pre 登录身份、任务所有者和分析机 sessions 目录已核对，清空共享模板 31 个环境变量与 24 个密钥变量。分析机 Python 3.11 与数学评分环境可用。ACR 临时凭据经 SSH 供内网分析机只读核对内容摘要，1 个外层与 109 个不同内层 manifest 的内容摘要全部匹配。无新建 FC 资源。作答沙盒 CPU 4、内存 12 GiB，内层工具题 CPU 2、内存 8 GiB，按配方覆盖。[材料核对](../../../general-rollout/runs/gateway-ds-v2/alignment.json)后 16:23 UTC 开始按固定 UUID 派发，首个作答 Run 为 `866b6d69-5d53-4f42-88b9-9f4c65e5eaed`。按[进度](../../../general-rollout/runs/gateway-ds-v2/status.json)与[事件](../../../general-rollout/runs/gateway-ds-v2/events.jsonl)区分在途、实际执行和归档。
- 核对提交 UUID 与实际操作身份映射、会话和工具原件、判分结果、复判一致性、未决及核销结果。报告按既定固定分母出具。派发代码与配置保持冻结。核验阶段用 `89fc61bd82a30b1612fe2a7d9509cc865727c2d0` 核实网关断流和首轮长输入，用 `db18f5feee3244cec94992bf2c4cc417e09cad97` 及后续版回查未执行的工具调用。只处理原件可核实的异常，不改评分协议和既有有效答案。
