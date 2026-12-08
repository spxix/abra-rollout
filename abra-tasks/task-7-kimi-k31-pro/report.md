# Task-7 结项报告

**Task-7 于 2026 年 12 月 4 日结束，不再提交、续跑或重跑。** Suwen 留存 513 份历史分数。Infron 完成兼容性小批，正式提交为零。样本覆盖不足，无法给出七项完整成绩、跨模型排名或对官方成绩的复现结论。通用框架重构与正式评测分别另立任务。

[评测结项快照](../../abra-experiments/task-7-kimi-k31-pro/infron-xhigh/closeout.json)记录源码摘要、镜像、Run 和费用。资源状态以文末核销记录为准。[实施记录](plan.md)保留协议偏差、调度时间线及历史依赖。

## 正式评测留存范围

原批次按固定分母 2,309，每题独立采样一次。共提交 535 题，已判 513 题，19 题服务异常、3 题主动取消，另有 1,774 题未提交。未决和未提交项均不补零。已判记录含 3 次经核实的内容过滤失分。原批次无外层补跑。

| 基准 | 已判 / 固定分母 | 抽查记录（均为 sample 1，含 Run、Session、Task ID） |
|---|---:|---|
| ArXivMath | 151 / 151 | [arxiv-0001](../../abra-experiments/task-7-kimi-k31-pro/arxivmath/scores/arxiv-0001.json) |
| Apex | 12 / 12 | [apex-0001](../../abra-experiments/task-7-kimi-k31-pro/apex/scores/apex-0001.json) |
| HLE-Diamond | 346 / 1,000 | [hle-diamond-0001](../../abra-experiments/task-7-kimi-k31-pro/hle/scores/hle-diamond-0001.json) |
| AA-Omniscience | 1 / 300 | [aa-0001](../../abra-experiments/task-7-kimi-k31-pro/aa/scores/aa-0001.json) |
| DeepSWE | 1 / 113 | [abs-module-cache-flags](../../abra-experiments/task-7-kimi-k31-pro/deepswe/scores/abs-module-cache-flags.json) |
| OfficeQA Pro | 1 / 133 | [office-1](../../abra-experiments/task-7-kimi-k31-pro/office/scores/office-1.json) |
| AutomationBench | 1 / 600 | [sales-501](../../abra-experiments/task-7-kimi-k31-pro/automation/scores/sales-501.json) |

逐项抽查了样本身份和回执定位，未重新判分。[原清单、回执、分数和模板账本摘要](../../abra-experiments/task-7-kimi-k31-pro/infron-xhigh/validation/baseline.json)复核一致。[94 个原 Run](../../abra-experiments/task-7-kimi-k31-pro/infron-xhigh/validation/historical-runs.json)中 91 个完成、3 个取消，平台均完成清理。原调度日志和暂停项保留为历史快照。

## 实现及实测结论

- **配置统一。** 通用入口和小批使用同一加载器。完整 Pi 模型条目与私有服务分离，原生参数优先，扩展字段只在请求顶层展开一次。身份校验绑定配置、端点、提交、镜像、协议与验收证据。旧入口仍可复现。最终七项只读预检通过，没有创建正式实验清单。
- **Kimi 通过真实链路。** [最终图像与工具样例](../../abra-experiments/task-7-kimi-k31-pro/infron-xhigh/validation/1bbb37a8/kimi-k31-pro-infron/verified.json)核对了平台配置、沙盒安装文件、逐轮请求摘要、思考回传和用量。两轮均命中 Moonshot 官方标准路由。温度 1、top-p 0.95、输出预算 262,144，仅发送统一档位 xhigh。上游与官方 max 的对应关系、百万上下文及实际输出硬上限仍未证实。
- **DeepSeek 分版本留证。** [前一镜像](../../abra-experiments/task-7-kimi-k31-pro/infron-xhigh/validation/deepseek-v41-flash-1017-infron/verified.json)实测非空思考回传一致。[最终镜像](../../abra-experiments/task-7-kimi-k31-pro/infron-xhigh/validation/1bbb37a8/deepseek-v41-flash-1017-infron/observed.json)读图、工具、答案、参数和用量核对通过，但未返回非空思考，严格验收未通过，未重采。Suwen 公用配置做加载检查，Task-5 正式参数按原回执核对。HLE 和 AA 原裁判分别通过合成正例。未重跑 Task-5。
- **FC 验收完成。** [最终镜像的合成样例](../../abra-experiments/task-7-kimi-k31-pro/infron-xhigh/validation/1bbb37a8/fc/verified.json)通过创建、官方路由、状态导出、归档和释放核验。另在锁定源码上使用真实 FC 分别演练补丁与世界状态的正常导出和故障后原实例恢复。未运行正式题集的整批核销。
- **调度有小批证据。** 历史回放确认旧入口有可避免空闲。改造后有跨项补位、单题隔离和原产物重放记录。新增用量观测按响应结束时间累计，SDK 内部重试、归档延迟和长流式请求会影响计数。未验证 128 并发、200 万 TPM 下的持续吞吐、限流调整效果及整套正式判分。详见[调度实测](plan.md#调度实测)。

最终 AbraNext 提交为 `1bbb37a8e8c9afb0969af9a5d9118bbc43a1ba63`，保留工作目录兼容性修复。Harness 267 项、通用调度 27 项、原套件 10 项、专项入口 4 项测试通过。新镜像首次 CI 请求失败已核实零会话、零模型调用，受控重提后完成。统一配置阶段 Infron 回报费用 0.010581 美元，早期直连与沙盒验证为 0.047515 美元，合计 0.058096 美元。统计不含云资源及其他服务。

## 资源与交接

**Task-7 临时资源已全部核销。** 北京时间 12 月 04 日 16:03:14，平台零在途，上海 FC 零活跃沙盒，仅余两个受保护的内置模板。原有 19 个已记录沙盒均已确认释放。共享存储、凭据和历史结果保持原样。

| 批次 | 删除模板 | 删除派生标签 | 核对保留原版标签 |
|---|---:|---:|---:|
| DeepSWE | 113 | 226 | 113 |
| OfficeQA | 1 | 2 | 1 |
| AutomationBench | 1 | 2 | 1 |
| 合计 | 115 | 230 | 115 |

用户确认永久终止并清理后，逐一核实三个 FC 批次实际提交的 3 题均已判分，其余 843 题永久关闭，无待恢复或补跑引用。资源核销独立留证，原评测分母和完成状态不变。全部派生标签逐个回读为 `IMAGE_NOT_EXIST`，全部原版摘要一致。

[最终核销记录](../../abra-experiments/task-7-kimi-k31-pro/operations/retirement/final.json)包含各批账本和回读文件位置。原始模板清单与评测结项快照保留删除前状态，不能据此复用模板。另见[机器状态](../../abra-ops/state.json)和[依赖清单](plan.md#统一入口与历史依赖)。
