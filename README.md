# Abra Rollout

本仓库用于在 Abra 上批量运行基准评测、归档带分轨迹、复算成绩和追踪实验。新实验和功能开发统一使用 [general-rollout](general-rollout/README.md)。旧版 [general-eval](general-eval/README.md) 已停止开发，保留原路径供历史实验复现。

## 使用入口

- 首次使用先阅读[工作区规范](AGENTS.md)和[登录说明](docs/abra-login.md)，在 `eval-pre` 核对运行身份。原生 CLI 从[快速开始](docs/rollout-quick-start.md)进入，参数和模板覆盖见 [CLI Guide](docs/cli-guide.md) 与[沙箱资源规格配置](docs/resources-config.md)。
- 按[框架指南](general-rollout/README.md)准备 Python 环境、基准来源、私有凭据和实验配置。最小调用示例见 [examples](examples/README.md)。
- 从[目录索引](index.md)查找任务、报告和操作手册。常见问题见[实验经验](lesson.md)。

## 版本管理范围

Git 保存框架、测试、操作手册、任务文档、交接快照，以及选定的实验脚本、配置、摘要和汇总。仓库包含内部环境信息，按私有仓库管理。新增实验文件时检查 [.gitignore](.gitignore) 和暂存差异，按需放行可复用文件。

凭据和受限题库放在工作区根目录的 `.private/`，目录权限为 `0700`，文件权限为 `0600`。克隆后需从授权来源另行准备。不要强制提交被忽略的私密文件。

运行账本 `abra-ops/state.json`、逐题产物、回执和历史运行包保留在原环境，需单独备份。文档中指向这些材料的链接依赖原工作区。接续实验时先核对原账本、冻结版本和平台实时状态。仅凭克隆副本或交接快照无法判断是否可以重提或回收资源。
