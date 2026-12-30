# Task-36 AbraLite 通用 Harness 迁移与持续同步

从 [AbraLite `release-bio-kd/v6.0`](https://github.com/spxix/AbraLite/tree/795abf30e0ae4e435435dcb0decbdecb6c707c16) 派生长期维护的 general 分支，让通用评测和训练轨迹采集持续受益于上游的 Agent 与上下文管理能力。近期正式任务只使用 Local 和 Docker 双容器（DinD），本次仅迁移这两个后端。FC 仅保留编排侧历史兼容及仍在使用的公共能力。

优先直接复用 Lite 原生实现、现有 general 和[同事的 DinD 适配](https://github.com/spxix/AbraLite/commit/cd89323d9b66b53284a8c01bb9cc27096f228d1a)。只补实际缺口，集中维护必要差异，尽量少增代码、少改上游公共模块。保留生物模式原有行为，general 隔离生物提示、工具和 Skills。

## 行为与交付要求

单轮和多轮均继承 Lite 的原生默认策略和参数，实验可显式覆盖。支持按配置启停上下文压缩、历史工具结果与图片折叠（Microcompact）、缓存压缩（Warm Cache Compaction）、工具输出落盘（Tool Spill）、压缩失败兜底、会话记忆（Memory）、子代理和时间提醒（Time Guard）。

评测协议优先。严格闭卷保持原提示、零工具和规定轮次。保留图文输入、多轮对话、自定义工具、独立验证和产物交付。工具和子代理不得越权。协议允许且功能开启时，自定义提示须保留记忆指南，DinD 内外层能读写同一份记忆、取回完整落盘输出，压缩后仍可使用。内部文件不得跨样本可见或混入交付产物。

General 默认使用通用编程助手身份，保留题目提供的项目说明。内置工具限定为 `bash`、`read`、`write` 和 `edit`。不同作答用户应能按权限使用记忆和落盘输出，关闭记忆后仍可取回全文。读取超过 64 MiB 的文本时须能按行取页，超长单行返回有限预览。相同响应协议的模型和路由别名应获得一致的思考回传与费用审计。

训练轨迹必须逐轮还原模型实际看到的上下文，完整保留压缩摘要及生成依据。摘要是否参与监督留给后续数据配方决定。交付可用的 general、配套 [general-rollout](../../general-rollout/README.md) 适配、关键链路验收证据和可复用的上游同步方法。正式实验固定已验收的提交，历史批次可复现。
