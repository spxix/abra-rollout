# Task-25 实验入口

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
