# Task-28 接入验证入口

可用范围、固定分母及正式可用索引见[验证报告](../../abra-tasks/task-28-next-data-integration/report.md)。[执行方案](../../abra-tasks/task-28-next-data-integration/plan.md)固定发布版本、运行提交、三种模型调用和验收条件。这里只提供复用入口。所有命令从 abra-rollout 工作区根目录执行。

## 只读核验与后续选题

使用本机现有环境，先按[登录说明](../../docs/abra-login.md)核对 eval-pre 租户和 owner。运行目录须保留受限数据、旧池、版本索引、原始账本和分析机挂载。仓库中只有摘要。不要打印原始回答、题号清单或私密配置。

```bash
umask 077
E=abra-experiments/task-28-next-data-integration
PY="$HOME/.cache/abra-leaderboard-official/venv/bin/python"
export PYTHONPATH="$PWD/.local/omni/main-extra:$PWD/general-rollout:$HOME/.cache/abra-coding-eval/venv/lib/python3.12/site-packages:$PWD/$E:$PWD/.local/omni/runtime/env/lib/python3.12/site-packages"
export PYTHONPATH="$PYTHONPATH:$HOME/.cache/abra-easy-bench-official/venv/lib/python3.12/site-packages:$PWD/.local/general-rollout/dialogue"
"$PY" -B "$E/results.py"
"$PY" -B "$E/trace_audit.py"
"$PY" -B "$E/readback.py" --catalog
"$PY" -B "$E/operations.py"
```

- [results.py](results.py) 按已交付的批次读取每题决策，要求原件验证、复判及训练计数一致。[trace_audit.py](trace_audit.py) 复核实际模型、会话隔离、思考回传、工具配对和图像。[operations.py](operations.py) 复核核销、提交、最终分片配置及调度计时。加 `close` 会查询所有自有 UUID 并冻结新的带时点快照。
- [available.py](available.py) 在[通过来源验收的 25 项](checks/full/catalog.json)中按指定顺序生成题单，只排除先前正式批次预留的题。接入验证的题单、作答结果和筛选结果均不影响正式选题。仅生成索引不会占用题额，也不会提交作答。以下示例分别选取 FinQA 与 HotpotQA 的全部可用题目，以及 AppWorld 的全部可用初态。

```bash
"$PY" -B "$E/available.py" finqa hotpot
"$PY" -B "$E/available.py" appworld
```

全量索引的摘要与数量见[选题回执](checks/full/selection.json)，对应的 [available 目录](available/)中以摘要为文件名。使用回执内的 `relative_path` 读取同机受限索引。Terminal-Lego 优先编译、Git 和 SQLite，Nemotron 优先混合工程与分析任务，再排两个 medium 分片和 easy，均不限制数量。

正式采集使用[统一入口](../../general-rollout/README.md#跨批采集入口)，另设批次名和正式教师。初始化后再选下一批，按当时的正式账本重新生成。只排除正式账本内已预留的具体题号。只有调用者指定 `分项名=数量` 才限量。正式初始化会再次检查题号冲突。

## 全量建池与证据

Git 保留[逐源汇总](checks/full/coverage.json)、[验证回执](verification/)和各来源的定标摘要。旧版定标的逐题判决留在原机，文件位置和哈希见 `checks/full/*.controls.json` 的 `proofs`。当前选题和索引复核不依赖这些明细。[编程题分片复验](test_all.py)从原验证归档读取结果，核对回执中的输入与输出摘要，遇到缺失或不一致时停止复用。

- [full_pool.py](full_pool.py) 逐条筛选，输入、输出与评测母表均核对摘要。[初次排查](checks/full/recheck/)只对应当时的实现，当前结论以[逐源对账](checks/full/coverage.json)为准。
- [rebuild.py](rebuild.py) 使用锁定的发布版本及原有通用门禁，按完整题目和输入材料去重。无参数时提取候选，`publish` 写入全量索引和来源绑定。
- [qualify.py](qualify.py) 复核[25 项覆盖范围](checks/full/coverage.json)及[题池对账](checks/full/inventory.json)，以首次正式采集前的零预留状态为基准。它在临时账本中调用正式初始化入口，比对全部题号和材料摘要，并确认第二个正式批次无法重复占用。复验结果见[选题检查](checks/full/selection.json)。后续有正式预留时，直接用 `available.py` 查询当前可用题。
- [independent/](checks/full/independent/) 保存补入同题变体前的建池与回读摘要。对含历史前缀的来源，重放时使用原提交的材料文件和不可变前缀索引。已有池可在保留这些索引的情况下校验前缀，无须重跑教师。ScienceWorld 的原材料文件保留一条复验不稳定的旧记录。新索引已跳过该位置，按索引可见记录复核题池摘要，另用 `storage_sha256` 核对完整文件。
- [验证账本](checks/full/validation.json)包含 25 个来源的 28 次初始化。OpenThoughts、Multi-IF、SEQUOR 各有一次同题恢复。`pilot.py --label-validation` 核对已存在的用途、归属与索引标记，不改变预留。

## 数据和定标

1. [sources.py](sources.py) 按 `hub`、`git`、`pypi`、`data` 分别核对版本元数据、代码包、ScienceWorld 和选定发布文件。[attachments.py](attachments.py) 补原始 SWE 任务和 AppWorld 官方数据。[contests.py](contests.py)、[contest_runtime.py](contest_runtime.py) 与 [checkers.py](checkers.py) 对大分片做列级与运行条件核查。详见 [sources/](sources/)。
2. [isolation.py](isolation.py) 依次使用 `old`、`eval`、`upload` 构建旧池、评测材料与分析机摘要索引。[publish.py](publish.py) 的 `controls` 运行注入对照。[admit.py](admit.py) 负责分组去重、受限记录与两次独立建池。[figures.py](figures.py) 另查原图和近似图。
3. [compatibility.py](compatibility.py)、[structure.py](structure.py)、[overlap.py](overlap.py) 分别核对来源结构、隐含版本和材料出处。[software.py](software.py)、[patch_contract.mjs](patch_contract.mjs)、[images.py](images.py)、[terminal_audit.py](terminal_audit.py) 负责仓库、补丁、镜像与终端任务。[office_environment.py](office_environment.py) 和 [render.py](render.py) 负责办公环境。
4. 下表各组按顺序使用。调用 [probe.py](probe.py) 的脚本会使用 eval-pre 的独立禁网验证分片。网关对照与语义定标会调用模型。历史回执保持原位，遇到输入或检查器摘要漂移应停止复用该回执。

| 分项 | 取材、对照和冻结入口 |
|---|---|
| sand_math | `admit.py`、`math_checks.py`，后者使用现有 Math-Verify 0.9.0 环境 |
| finqa、hotpot | `retrieval.py`、`reference_checks.py`、`page_checks.py`，分别使用分项名，页面检查附加 `full`。另对 `hotpot_literal` 验证原文证据。历史 HotpotQA 的连续指标回读另见 [hotpot_summary.py](hotpot_summary.py) |
| mechanics | `mechanics.py`、`mechanics_checks.py` |
| collie | `collie.py`、`validator_checks.py collie` |
| bigcode、kodcode | `functions.py scope` 和 `full_pool.py` 处理分项与对应的 `_extra`。用 `test_all.py`、`function_checks.py`、`scientific.py` 执行隔离对照。`kod_origins.py` 复核原始指令、实现及接口 |
| scienceworld | `simulator.py`、`world.py prepare`、`world.py check` |
| mathconstruct | `construction.py` 重放原始对象。用 `construct_scope.py` 核对适用的发布方配置，`construct_parameters.py` 的 0 至 6 分片和 `parser` 对照检查生成实例，再执行 `full_pool.py mathconstruct_parameters`。发布后 `construct_parameters.py audit` 和 `replay` 分别复核分组及三种依赖包的实测判决。读取封存的官方大整数对照时，仅为该条命令设置 `PYTHONINTMAXSTRDIGITS=0`，模型作答解析保持原有边界 |
| geometry | `geometry.py` 按原图谓词复算直角三角形边长、角度和三角函数比例，检查点名、等式与数值 |
| appworld | `app_engine.py`、`apps.py`、`business.py train`、`business.py payments`。引擎、每题初态、答后注入的测试包分别封存 |
| openthoughts | `commands.py full`、`check_capture.py` |
| orbit、phys | `evidence.py web physics`、`visual_controls.py`、`judged.py` 按来源执行，`physics_extra.py` 补齐无图与多图，`judge_close.py` 核对判决。扩大定标样本时按摘要重用 [首轮记录](checks/panel/) |

## 追加来源与运行环境

- [candidates.py](candidates.py) 和 [retrieval.py](retrieval.py) 读取指定划分。[extend.py](extend.py) 对新增来源两次有序建池，写入材料和索引。FinQA 新视图由 [expand.py](expand.py) 按问题处理。SWE-Gym 的补充流只处理发布方回归列表为空的任务，`--publish-gym` 保留原材料前缀。
- [dialogue.py](dialogue.py) 验证多轮检查器。[gateway/history.json](gateway/history.json) 锁定支持连续用户轮和预置提交基线的外层，后续采集使用其 `commit`。中断归档及同题恢复记录分目录保留。
- [images.py](images.py) 绑定通用编译、文档及代表项目环境。[software_checks.py](software_checks.py) 在发布方镜像执行环境和正反补丁对照。[mounts.py](mounts.py) 校验外置测试材料。[office_checks.py](office_checks.py) 和 [contest_runtime.py](contest_runtime.py) 分别检查原生交付与特判。[compact.py](compact.py) 按原镜像摘要重组 Sphinx 环境。正式批次按选题同步项目镜像，竞赛完整分片按需在分析机验哈希。
- [replacements.py](replacements.py) 绑定三项替代数据集。[terminals.py](terminals.py) 流式核查全部归档，`parallel()` 合并 Nemotron 九包，`wrappers()` 生成受限的原始判分脚本索引。[terminal_checks.py](terminal_checks.py) 运行终端对照，`publish_setup()` 更新离线准备步骤的绑定。[sheets.py](sheets.py) 核对工作簿和多参考，`controls()` 固定评分器。三项共用 [Ubuntu 镜像](checks/images/ubuntu.bound.json)，[构建入口](ubuntu.py) 与 [配方](Ubuntu.Dockerfile) 只含通用软件依赖。
- 按来源核对 [checks](checks/) 与 [checks/full](checks/full/) 中的同名凭证。存在完整发布版时优先使用后者。构建阶段的固定 SHA 和运行中的目录不能更换，验证结束后再发布新增绑定。

## 冻结与复验

首轮的 [publish.py](publish.py) 在无在途批次时按分项核验材料、控制结果、交叉去重和准备入口。需要客体的分项使用对应 [适配器](../../general-rollout/benchmarks/) 的 `source.json` 所绑定的镜像。登记会更新全局目录并写入受限记录，只在建池时执行。目录、源码和输入都要在派发前冻结。

[gateway.py](gateway.py) 的 `build`、`plain`、`tool`、`controls` 分别负责外层构建、无工具作答、有工具作答及裁判和整轨筛选对照。[pilot.py](pilot.py) 仅用于验证。每个分项最多 3 题，按已冻结的题号、分片和回执接续，每题单独提交及复判。历史重放须使用对应编排提交及该提交的题池目录。仅判分失败时保留同一份作答，禁止因失分重采。每个分项的 `checks/<分项>.json` 记录建池，`.controls.json` 记录定标，`.audit.json` 记录去重，`.prepared.json` 记录换题与漂移测试，`.outcomes.json` 和 `.trace.json` 记录逐题身份、结果和轨迹核验。

## 故障证据与换题验证

[readback.py](readback.py) 用真实适配器再生成各源一题，在私有临时目录调用锁定版 AbraNext 的输入解析器，检查材料和隔离摘要。余题充足时采用未派发题。AppWorld 与 ORBIT 初次冻结时没有余题，保留首次记录。AppWorld 后续用 `business.py persist` 和 `business.py recover` 按真实执行器的保存路径重校验已取场景，[追加视图](checks/expanded/)保留原记录前缀、旧索引和小批分母。追加仅在核销后执行一次，入口为 `publish.py appworld '{"image":"science_python","expanded":true}'`。

`readback.py --catalog` 核对本次交付版本的旧池绑定、25 个新增池的定标与复扫摘要、各批冻结题及 AppWorld 原两题的旧视图。换用后续版本时切回对应提交和索引核查。

[网关故障复核](outage.py) 专用于已有失败归档、平台全为 503、无任何模型输出或工具动作且有恢复实测的首题。[客体初始化复核](guest_recovery.py) 保留零请求的首次启动证据及清理快照。OpenThoughts 的恢复批次沿用首次保留的三个样本及顺序，输入变化仅限创建工作目录的运行身份。两项均保留首次 Run，补跑结果计入原分母。恢复脚本涉及派发或账本变更，查结果时只读[事件证据](checks/)和[各批汇总](pilots/)。
