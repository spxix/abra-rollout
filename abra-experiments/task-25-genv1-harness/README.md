# Task-25 实验入口

**旧 GenV1 批次已停止。** 下列脚本和结果对应首轮。原版 1214 + AGY 为 45/76（59.21%）。其余 37 题的旧配置补测已取消，未计入成绩。保留暂停标记，勿续跑旧账本。新模型的运行与结果独立记录。

[协议与运行身份](../../abra-tasks/task-25-genv1-harness/plan.md)说明基线、外层提交和各实验的固定分母。评测使用仓库的 general-rollout 环境，分析脚本以本目录为工作目录。只向 Git 导出脱敏证据，命令不输出题面、摘要正文或模型回答。

| 入口 | 功能 |
| --- | --- |
| [audit.py](audit.py)、[transfer.py](transfer.py) | 从原始会话重算 1,091 个切点，与 Task-21 的工具行为和 Task-22 的归档摘要逐条校验。后者追踪没有在新一段提及的修改文件 |
| [history.py](history.py)、[reconstruct.mjs](reconstruct.mjs) | 固定分层抽样，在内存重放 Pi 1.0.0 的上下文投影、摘要提示和请求序列化 |
| [replay.py](replay.py)、[review.py](review.py)、[dispatch_reviews.py](dispatch_reviews.py) | 同输入摘要对照和盲审，按候选和顺序锁定回执。合成定标见 [calibration.py](calibration.py) |
| [probe.py](probe.py)、[route-test.mjs](route-test.mjs)、[experiment.py](experiment.py) | 端点与模型校验、合成摘要测试、Pi 摘要替换组控制器 |
| [native.py](native.py)、[terminal.py](terminal.py)、[agy_probe.py](agy_probe.py) | 三套原生程序的模型接入与批次绑定。DSH 首题留在原账本，后续批次只含其余 112 题 |
| [gates.py](gates.py)、[coordinator.py](coordinator.py)、[extend.py](extend.py) | 首题归档、清理和独立复判，验收通过后切入单题验证队列 |
| [fleet.py](fleet.py)、[isolated.py](isolated.py)、[finish.py](finish.py)、[adjudicate.py](adjudicate.py)、[closeout.py](closeout.py) | 共享容量、原账本续连、判分复核与资源核销。保留提交前回执 |
| [windows.py](windows.py)、[single_review.py](single_review.py)、[cross_read.py](cross_read.py)、[synthesis.py](synthesis.py) | 等长重读窗口、逐份匿名复核、交换裁判及配对统计 |
| [after.py](after.py)、[compare.py](compare.py) | 换摘要组的实测切点与时序复核，同题成绩与差距分解 |
| [occupancy.py](occupancy.py)、[publish.py](publish.py) | 汇总分钟观测与调度快照，从脱敏结果重建离线报告数据 |

依赖原始数据、AgenticFS、受限配置和授权模型服务的步骤仅能在原评测环境执行。固定样本重放已保存的结果时先核对请求指纹。默认通用启动命令不带本实验的摘要路由或原生 Harness 绑定。

## 已核验结果

[离线交互报告](../../abra-tasks/task-25-genv1-harness/report.html)和[书面报告](../../abra-tasks/task-25-genv1-harness/report.md)共用以下脱敏结果。题目通过同一 `key` 关联，报告显示 `case` 的 SHA-256 前缀。所有列的 sample 均为 1。

| 用途 | 固定证据 |
| --- | --- |
| 五组历史与摘要质量 | [1,091 个切点](results/checkpoints.json)、[分组汇总](results/compact.json)、[原文数字时序核查](results/numeric-check.json) |
| 同历史生成与盲审 | [50 对候选](results/paired.json)、[1,560 次判读回执](results/reviews.json)、[分层清单](states.json) |
| Pi 基线 | [1214](results/pi-kd.json)、[GenV1](results/pi-gen.json) |
| 仅换摘要 | [113 题](results/swap.json)、[压缩记录](results/swapped-checkpoints.json)、[汇总](results/swapped-audit.json)、[请求时序](results/summary-time.json) |
| DSH | [1214](results/dsh-kd.json)、[GenV1](results/dsh-gen.json)，各 113 题，含原始首题 |
| mini-SWE-agent | [1214](results/mini-kd.json)、[GenV1](results/mini-gen.json)，各 113 题 |
| Antigravity CLI | [1214](results/agy-kd.json) 前 76 题、[GenV1](results/agy-gen.json) 113 题 |
| 跨程序配对 | [成绩与分差](results/comparisons.json)、[初始上下文对照](results/contexts.json)、[三题测试交集](results/test-overlap.json) |
| 首轮核销 | [时间加权并发](results/occupancy.json)、[去重 Run 账本](results/resources.json) |
| 旧配置补测 | [37 份回执](t25-agy/checks/kd/supplemental/receipts.json)、[取消前状态](t25-agy/checks/kd/supplemental/stop-request.json)、[逐项清理](t25-agy/checks/kd/supplemental/stop-readback.json)、[配额释放](t25-agy/checks/kd/supplemental/release.json)、[核销汇总](t25-agy/checks/kd/supplemental/settlement.json) |

## 离线复核

直接打开 HTML 即可筛选结果和定位会话。需要重建时，在仓库根目录使用 Python 3.12 运行以下命令。它只读本仓库的核心文件工具和本任务脱敏数据，校验切点、配对与跨程序统计，更新现有 HTML 中的内嵌数据，不发起模型请求。

```bash
PYTHONPATH="$PWD/general-rollout" python3 -S abra-experiments/task-25-genv1-harness/publish.py --seal
```

首轮的 1,432 个 Run 已冻结在资源账本中。AGY 原版的本地账本随后追加了 37 份已取消的回执，不能再以首轮全量判分流程处理该目录。旧批复核使用上面的离线入口、首轮判分记录及补测核销汇总。原始轨迹、归档与明文沿用受限存储。
