# Abra Rollout

本仓库是运行基准评测、采集训练轨迹和复算成绩的实验工作区。新实验使用根目录的 [`./rollout`](rollout)，框架开发和测试在独立仓库 [general-rollout](../general-rollout/README.md) 进行。历史和在途实验沿用各自冻结的 [general-rollout](general-rollout/README.md) 或 [general-eval](general-eval/README.md) 及原账本。

## 使用入口

- 首次使用先阅读[工作区规范](AGENTS.md)和[登录说明](docs/abra-login.md)。在根目录用 `XDG_CONFIG_HOME="$PWD/.private" abra profile` 核对工作区的 `eval-pre` 登录态。需要登录时对 `abra login` 使用相同设置。
- 按[工作区说明](../general-rollout/docs/workspace.md)准备根目录的 `workspace.json`、`models.json`、私有配置和依赖。启动器使用 `.local/main/bin/python`（Python 3.12）和本工作区的附加包。两份本地配置均由实验方维护，保持活动批次的配置不变。
- 默认使用同级目录 `../general-rollout` 的干净检出。可将 `ROLLOUT_FRAMEWORK` 设为指定检出的绝对路径。按[评测和训练示例](../general-rollout/README.md#单批实验)准备显式题单，实验目录放在 `abra-experiments/<task>/` 下。用 `./rollout --help` 查看命令，恢复时使用原提交。独立工作区直接使用框架入口。
- 从[目录索引](index.md)查找任务、报告和操作手册。常见问题见[实验经验](lesson.md)。

## 版本管理范围

Git 保存框架、测试、操作手册、任务文档、交接快照，以及选定的实验脚本、配置、摘要和汇总。仓库包含内部环境信息，按私有仓库管理。新增实验文件时检查 [.gitignore](.gitignore) 和暂存差异，按需放行可复用文件。

凭据放在 `.private/`，受限题库和加工材料放在 `.data/`。目录权限为 `0700`，文件权限为 `0600`。克隆后需从授权来源另行准备。不要强制提交被忽略的私密文件。

运行账本 `abra-ops/state.json`、逐题产物、回执和历史运行包保留在原环境，需单独备份。文档中指向这些材料的链接依赖原工作区。接续实验时先核对原账本、冻结版本和平台实时状态。仅凭克隆副本或交接快照无法判断是否可以重提或回收资源。
