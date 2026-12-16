# Abra Rollout 目录索引

工作区规范见 [AGENTS.md](AGENTS.md)，跨任务实验经验见 [lesson.md](lesson.md)。本页仅维护目录用途和固定入口。

| 目录 | 用途 | 固定入口 |
|---|---|---|
| [abra-tasks/](abra-tasks/) | 任务文档；按任务存放 brief、plan、report | [Task-18 通用 rollout 框架独立迁移](abra-tasks/task-18-standalone-rollout/brief.md) · [Task-12 通用 rollout 规模化与解耦](abra-tasks/task-12-scalable-rollout/brief.md) · [Task-11 通用评测框架重构调研](abra-tasks/task-11-general-eval-refactor/survey.md) · [Task-10 FC 与 DinD 双后端调研](abra-tasks/task-10-dind/survey.md) · [Task-9 Kimi 双服务评测](abra-tasks/task-9-kimi-k31-pro/brief.md) · [Task-8 通用评测框架](abra-tasks/task-8-general-eval-framework/plan.md) · [默认沙盒 benchmark 试跑](abra-tasks/task-1-easy-bench/brief.md) · [DeepSeek 试跑报告](abra-tasks/task-1-easy-bench/report.md) · [数学与知识问答模型排行榜](abra-tasks/task-2-math-knowledge/brief.md) · [排行榜实施计划](abra-tasks/task-2-math-knowledge/plan.md) · [首行评测与榜单](abra-tasks/task-2-math-knowledge/report.md) · [Coding 任务 rollout 与评测](abra-tasks/task-3-coding/brief.md) · [Coding 评测实施计划](abra-tasks/task-3-coding/plan.md) · [通用评测模式重构与回归](abra-tasks/task-4-general-eval/brief.md) · [五维前沿基准评测](abra-tasks/task-5-frontier-bench/brief.md) · [前沿基准口径校准](abra-tasks/task-6-eval-calibration/brief.md) · [Kimi-K3.1-Pro 横向评测](abra-tasks/task-7-kimi-k31-pro/brief.md) |
| [rollout](rollout) | 新实验入口，调用同级独立框架仓库 | [工作区用法](README.md#使用入口) · [独立框架](../general-rollout/README.md) |
| [general-rollout/](general-rollout/) | 保留的嵌入式框架，供在途与历史实验按冻结版本接续 | [原指南](general-rollout/README.md) · [原入口](general-rollout/rollout) |
| [general-eval/](general-eval/) | 旧版评测框架，**已停止开发**，保留用于历史实验复现 | [复现指南](general-eval/README.md) · [命令入口](general-eval/evaluate) · [验收报告](abra-tasks/task-8-general-eval-framework/report.md) |
| [abra-experiments/](abra-experiments/) | 实验文件；使用与任务文档相同的任务标识 | [默认沙盒 benchmark 实验](abra-experiments/task-1-easy-bench/) · [数学与知识问答榜单实验](abra-experiments/task-2-math-knowledge/) · [历史七项连续调度入口](abra-experiments/general-eval/evaluate) · [通用模式单批配置入口](abra-experiments/task-4-general-eval/evaluate.py) |
| [abra-ops/](abra-ops/README.md) | 交接与机器可读运行状态 | [当前交接入口](abra-ops/active.md) · [机器可读状态](abra-ops/state.json) |
| [docs/](docs/) | CLI、登录、沙盒与轨迹操作手册及平台说明 | [CLI Guide](docs/cli-guide.md) · [登录与网络](docs/abra-login.md) · [Rollout 快速开始](docs/rollout-quick-start.md) · [通用评测模式指南](docs/general-eval-mode.md) · [Agentic-bind rollout 与并发](docs/agentic-bind-rollout.md) · [阿里云上海 FC/E2B 云沙盒与镜像同步](docs/aliyun-fc-e2b-sandbox.md) · [Sandbox v2 DinD 平台说明](docs/dind.md) · [回答与轨迹查看](docs/view-rollout-trajectory.md) · [Kimi-K3.1-Pro H20 部署与启停](docs/kimi-k31-pro-pai.md) |
| [examples/](examples/README.md) | 复用公用 DeepSeek 模型配置，参考最小命令与用例格式 | [DeepSeek 参考样例](examples/deepseek/README.md) · [受限启动入口](.private/llm/README.md) · [DeepSeek 模型配置](examples/deepseek/models.json) · [最小 CLI 样例](examples/minimal/README.md) |
