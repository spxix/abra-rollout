# Task-25 实验入口

[协议与运行身份](../../abra-tasks/task-25-genv1-harness/plan.md)说明基线、外层提交和各实验的固定分母。评测使用仓库的 general-rollout 环境，分析脚本以本目录为工作目录。只向 Git 导出脱敏证据，命令不输出题面、摘要正文或模型回答。

| 入口 | 功能 |
| --- | --- |
| [audit.py](audit.py)、[transfer.py](transfer.py) | 从原始会话重算 1,091 个切点，与 Task-21 的工具行为和 Task-22 的归档摘要逐条校验。后者追踪没有在新一段提及的修改文件 |
| [history.py](history.py)、[reconstruct.mjs](reconstruct.mjs) | 固定分层抽样，在内存重放 Pi 1.0.0 的上下文投影、摘要提示和请求序列化 |
| [replay.py](replay.py)、[review.py](review.py)、[dispatch_reviews.py](dispatch_reviews.py) | 同输入摘要对照和盲审，按候选和顺序锁定回执。合成定标见 [calibration.py](calibration.py) |
| [probe.py](probe.py)、[route-test.mjs](route-test.mjs)、[experiment.py](experiment.py) | 端点与模型校验、合成摘要测试、Pi 摘要替换组控制器 |
| [native.py](native.py)、[gates.py](gates.py)、[coordinator.py](coordinator.py) | 原生 SDK 批次、逐列验收、共享容量与保留额度。续连必须用原控制器和同一根目录，保留提交前回执 |

依赖原始数据、AgenticFS、受限配置和授权模型服务的步骤仅能在原评测环境执行。固定样本重放已保存的结果时先核对请求指纹。默认通用启动命令不带本实验的摘要路由或原生 Harness 绑定。
