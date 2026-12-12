# Task-13 实验入口

**第六轮两组各覆盖 27 个分项。** DeepSeek 主批 1,312 题，[Gemini 4 Carbon 接入与小规模验证](../../abra-tasks/task-13-omni/plan.md#gemini-接入与验收)每项 10 题，共 270 题。 按[实施方案](../../abra-tasks/task-13-omni/plan.md#5-批量实跑)直接复用 [general-rollout](../../general-rollout/README.md#环境档位与并发)，作答并发合计 128，独立实验并行推进。[数据集与协议](../../abra-tasks/task-13-omni/datasets.md) · [有效池](data/active.json) · [第五轮质检](../../abra-tasks/task-13-omni/history/traj-audit-round5.md)

**后续批次统一执行[Rollout 前后固定筛选规则](../../abra-tasks/task-13-omni/brief.md#rollout-前后固定筛选规则)。** 沿用已筛好的题池，题单确定后直接派发，作答后仅按六项条件选样。旧脚本中的提交前分类、MMMU 例外放行、SWE 镜像探针、Git 历史核查和重复得分检查均待移除。以下旧入口用于定位历史运行与证据，不直接用于第六轮派发。

## 环境与离线核验

在工作区根目录执行以下命令。主环境运行编排、材料预检、归档和复判。数据环境位于 `.private/task-13-omni/data/venv`，云环境位于 `~/.cache/abra-coding-eval/venv`。凭据留在 `.private/`。题库数据尚未迁入 `.data/`，下文沿用历史批次的受限路径，见[迁移计划](../../abra-tasks/task-13-omni/plan.md#4-迁移数据和源码)。

```bash
umask 077
export PYTHONPATH="$PWD/.private/task-13-omni/main-extra"
P="$HOME/.cache/abra-leaderboard-official/venv/bin/python"
C="$HOME/.cache/abra-coding-eval/venv/bin/python"
cd abra-experiments/task-13-omni
"$P" -B check.py regression
"$P" -B check.py scope
```

- `regression` 运行框架、任务和数据测试，记录源码摘要，核对七项历史重放计数。测试中的裁判使用本地模拟。
- `scope` 复核有效范围与 32K 配置。检查冻结池、代表选题、批快照和复判身份，在临时受限目录分别重建历史和新批材料。历史须逐项匹配原摘要，新批只允许整题时限和对应元数据变化。两项都不提交作答或调用模型。输出为 `checks/` 下带时间的记录。保留各次核验记录。
- [数据入口](data/README.md)说明来源、筛选与绑定。只核对有效池时用 `data/active.py`。旧轮次的 clean、alignment 和 round3 清单分别用于历史复现。

## 第五轮入口

第五轮共 27 项、1,312 题。[分项清单摘要](data/round5.json)固定样本身份和分母。各批 `selection.json` 记录分配，`schedule.json` 和 `runtime.json` 用于追溯实跑配置与源码。`round5.py` 管理批次准备和共用链路验收，`round5_capacity.py` 通过[跨批槽位账本](checks/round5/capacity/events.jsonl)对账。[第五轮实施记录](../../abra-tasks/task-13-omni/history/plan-round5.md#第五轮实施记录)

`round5_analysis.py` 汇总逐题原件、独立判分、逐轮思考字段、K3 分词和平台账单。`finish.py --ready --round5` 导出就绪批次的轻量索引并核对来源。`status.py --round5 --resources` 按原 UUID 回读运行与清理状态。最终证据入口见[第五轮验收报告](../../abra-tasks/task-13-omni/history/report-round5.md)。

## 第四轮入口

**SWE-rebench 接续批绑定冻结余量。** 前批已有 23 道运行记录，接续 27 道沿用原镜像和联网设置。审计从原批和逐题证据回读，保留历史隔离事件和正负对照。覆盖授权、固定清单和镜像证据见[接续绑定](checks/round4/swe-coverage-resume.json)。

[抽样程序](round4_sample.py)使用数据环境运行。两次重建一致后固定受限清单，公开摘要保存在 `data/round4.json`。复用题不进入新批。以下入口从本目录执行，批名以 `round4-` 开头。

| 环节 | 入口与核对依据 |
|---|---|
| 准备 | 主环境 `round4.py prepare 批名 分项名… --capacity 净预算JSON`。按清单顺序保留尚未分派的新增题。各批 selection.json 绑定总清单和分项，checks 下保存材料摘要，runtime.json 绑定运行快照。准备中断按原批接续 |
| 运行 | 主环境 `live.py run 批名`。各批按实际可用额度分配作答、共享服务、独立验证、裁判、总沙盒和工具沙盒。批内 capacity.json 可原子更新净预算。转移额度前先从 status.json 核实原批已缩容并释放占用 |
| 首题 | 按 status.json 的 unit_status 检查各项。主环境 `round4.py approve 批名 分项名` 回读已判首题，核对请求、原件、判分和轨迹后写放量证据。失败保留原位，按原因隔离 |
| 逐题镜像 | 主环境 `round4.py images` 按清单查询源摘要。云环境用 runtime/mirror.py 按记录和索引同步，同入口加 `--bind` 绑定映射。主环境 `guest_gate.py round4 索引` 运行独立对照。索引从零开始，SWE-rebench 在前，TMax 在后。常规扩跑取已通过对应对照的题，本次运行覆盖例外见下一行 |
| 隔离 | 云环境 `guest_gate.py round4-summary` 汇总镜像对照与本地隔离探针。作答前还要看全局暂停。本次 `prepare --run-coverage` 与运行、恢复入口核对批名及已授权的 27 题顺序摘要。按原协议进行准备、归档与评分 |
| 导出 | 主环境 `finish.py --ready --round4` 复核已结束批次。含隔离记录的批次保留部分导出与原账本。逐批检查输出和证据，某批失败时其他批次仍会继续 |
| 对账 | 主环境 `accept.py --round4` 核对固定分母和独立复判。在覆盖摘要中取 index_sha256，对应工作区根目录下的 `.private/task-13-omni/round4/index/<摘要>.jsonl`。先核对文件摘要和总行数，再按样本摘要定位运行身份。批内原始计数不含后续独立恢复。用 `execution.py` 生成 27 项按不同题数统计的运行覆盖和脱敏逐题阶段索引，用 `status.py --round4` 回查平台 |
| 分析 | 主环境 `round4.py utilization` 合并各批时间区间。用 `round4_analysis.py` 生成绑定覆盖、抽查和分词版本的统计，`--table 分析文件` 查看汇总。轨迹与 K3 分词分别见 [回源程序](round4_trace.py)和[模板计数](round4_tokens.py)。原文留在受限位置，公开抽查只导出已核对的脱敏结论 |
| 核销 | 全部控制和批次停稳后，云环境依次运行 `cloud.py`、`cloud.py --reconcile --round4`。主环境 `status.py --round4 --resources` 逐 UUID 核查清理并更新机器状态。核销与满分母结清分开，仍有未决时不用 `--close` |

**分词复现。** 使用本机 `/SPXvePFS/model/Kimi-K3.1-Pro` 的模板和词表。在分词环境设置 `TASK13_K3_TEST=1`，运行 `python -B -m unittest test_round4_analysis` 核对原生模板。分词对照记录了依赖版本。主环境 `round4_tokens.py 分析文件 wheel目录` 读取与远端解释器兼容的 tiktoken、regex 各一个 wheel，按摘要接续。再运行分项分析并核对 tokenizer 摘要、样本覆盖及缺测。抽查索引和本轮使用的版本见[验收报告](../../abra-tasks/task-13-omni/history/report-round4.md#第四轮扩测)。

## 历史批次与通用入口

以下记录历史批次的准备、运行与核销方式。脚本名均相对本目录，用主解释器加 `-B` 执行，云端查询另列。

| 阶段 | 操作与输出 |
|---|---|
| 配置 | [live.py](live.py)读取[基础配置](../../general-rollout/configs/config.json)、[模型](../../general-rollout/configs/models.json)和[裁判日程](../../general-rollout/configs/schedule.json)，用实际清单覆盖顺序和题号。显式传入[已验证提交](g1/880da4b73c5b/build.json)的完整 SHA |
| 选题 | 从有效池和冻结公开子集另存受限清单，按适配器名映射到题号数组。[select_cases.py](select_cases.py)的第三轮选择只覆盖最小代表集，按 `round3-` 前缀进入该逻辑。早期入口使用旧池，不能直接用于扩测。SWE-rebench 和 TMax 先按选题补齐[逐题镜像](runtime/)与正负对照，核对[共享镜像](images/) |
| 预检 | 将清单保存到工作区 `.private/task-13-omni/清单名.json`。运行 `preflight.py 清单名` 核对材料、工具、附件和隐藏测试边界。再用 `live.py prepare 完整SHA 新批名 清单路径` 冻结配置、清单和快照。新批使用独立名称，避免混入按历史轮次前缀汇总的脚本 |
| 运行 | `live.py run 批名` 才会启动或续接。实际代码取自批内 `runtime.json` 指向的快照。状态不明先按原 UUID 查询。不要恢复已拆分的 round3-eval，也不要直接派发含暂缓子集的旧批 |
| 结算 | `live.py summary 批名` 读取汇总。`finish.py 批名` 报告、导出、核对索引，全部已判时执行批次退役。按需用 `accept.py 批名` 核查逐列结果。缺测单列，原始轨迹留在 AgenticFS |
| 核销 | 云解释器依次运行 `cloud.py` 和 `cloud.py --reconcile` 回读 FC、镜像标签与本机存量。主解释器 `status.py --round3 --close` 复核第三轮固定分母、原 UUID 和清理状态并更新交接。该核销入口绑定第三轮，不能直接当作以后批次的验收分母 |

## 作答时限统计

[Task-13 批配置](live.py)在第四、五轮的批次 config.json 中冻结 `solve_timeout_sec=10800`。[材料生成](../../general-rollout/core/prepare.py)向每题显式写入时限，原时限更短时在清单保留 `previous_timeout_sec`。未指定覆盖值的早期批次沿用当时的时限。独立验证及原地验证另计。平台预算见[实施方案](../../abra-tasks/task-13-omni/plan.md#作答时限轮数与工具调用次数)。

[归档](../../general-rollout/core/archive.py)核对回执时限，保留初始化结束时间。[诊断汇总](../../general-rollout/core/diagnostics.py)随原报告生成。SWE-rebench 和 TMax 分项读取以下字段。

- `report-samples.json` 中的 `solve_extension` 给出原时限、估计作答秒数和超出秒数，最终得分见同一行的 `scores.score`。按初始化结束到作答结束计时，含启动计时器前写回执的短暂间隔。缺时标不以整次运行耗时代替。
- `report.json` 的 `diagnostics.<数据集>.solve_extension` 仅统计放宽时限的样本。列出严格超过原时限的数量、占有效计时题的比例及按计划分母计算的下界、超出组得分及额外耗时分布。缺计时和缺分分别列出。跨批按逐题行合并，不平均各批比例。

## 独立复判

第四轮显式指定批名。只按归档规则、终态或原判日志复核时用 `rescore.py replay 批名…`，不会新调模型或重执行现场测试。工作流动作与中断奖励的特例分别见 `rescore.py workplace` 和 `recovery.py security-replay`。独立结果保留版本、输入及旧判绑定。

模型和路由在裁判日程的 `judge`，请求参数由[共用客户端](../../general-rollout/benchmarks/_llm_judge.py)统一设置。每次调整后先用 `rescore.py check-rejudge 批名…` 核对原件、参考、首次请求摘要和绑定。该命令可能回读远端原件、写本地绑定，不请求模型。确认需要真实判分后用 `rescore.py rejudge 批名…`，无需重新作答。

两种入口均支持多批。省略批名时使用历史 20 份对照清单。跳过确定性项目，暂缓子集记 suspended，无有效判分输入单列。按配置摘要、批名和样本隔离账本，同配置复用并接续。公开摘要在 [checks/rejudge](checks/rejudge/)，原始响应在受限账本。新汇总单独保存，不覆盖原批成绩和历史 comparison.json。汇总时按批、样本及运行身份关联，保留原分母。

## 历史证据

| 范围 | 位置与复现边界 |
|---|---|
| 第三轮 | [原池](checks/round3-pools.json)、[代表清单](checks/round3/representatives-2026-12-10T16-23-08.425188+00-00.json)、[索引摘要](checks/round3/index.json)。两份受限 JSONL 在工作区 `.private/task-13-omni/round3-index/`。原索引 35 条带分、1 条未决。各批的 checks 保存验收、分项和身份。合成窗口、工具和恢复对照另列 |
| DR Science | 原批 round3-tools 的隔离和补验保留。[简化准入](checks/round3/science-admission/)与 [64K 量表](checks/round3/science-minimal-65536/)仅供追溯，不作为运行配置 |
| 前两轮 | omni-*、alignment-* 和 g1 保留回执、构建及对照。[首轮报告](../../abra-tasks/task-13-omni/history/report-round1.md)、[第二轮报告](../../abra-tasks/task-13-omni/history/report-round2.md)与[历史协议](../../abra-tasks/task-13-omni/history/datasets-round1-2.md)定位旧配置、清洗、切换和核销。shelved_datasets.json 仅记录首轮。历史脚本和运行时按原批复现 |
