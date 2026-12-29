# Rollout 快速开始

本页使用 `eval-pre` 和 `@spxix/abra-cli` 0.1.21。原生 CLI 适合检查用例和配置。正式批量评测使用 [general-rollout](../general-rollout/README.md)，按[工作区规范](../AGENTS.md)在提交前加锁、保存脱敏回执并固定 UUID。

## DeepSeek benchmark

Suwen 公用 DeepSeek 使用[受限启动器](../.private/llm/README.md)和[标准模型配置](../examples/deepseek/models.json)。启动器指定 `--repo abranext`，在内存中组装模型配置。采样参数、思考档位和多轮回传见 [CLI Guide 第 4 节](cli-guide.md)与[验收记录](../examples/deepseek/README.md)。

## 1. 安装与登录

使用 Node.js 22.9 以上版本。按 [CLI Guide](cli-guide.md) 安装并核对实际命令路径，再按[登录说明](abra-login.md)登录。多套 Node 环境并存时，先确认提交进程的 `PATH`。

```bash
npm config set @spxix:registry https://npm.simplexfoundry.com/
npm install -g @spxix/abra-cli@0.1.21
command -v abra
abra run --help
```

从 0.1.15 起，`run` 和 `start` 必须用 `--repo` 或 TOML 的 `repo` 选择源码仓库。0.1.18 起默认使用云沙箱 v2。旧客户端即使能透传 JSON，`eval-pre` 仍要求请求顶层包含 `repo`。详见[提交记录](../lesson.md#cli-提交版本锁定与归档)。

## 2. 准备用例

用例文件是 JSON 或 JSON5 数组，每题有唯一 `id` 和文本 `query`。[最小样例](../examples/minimal/cases.json)无需附件。以下两种输入按需选用。

- 小文件放在 `cases[].files` 中。`src` 相对用例文件所在目录解析，`dest` 是相对 `/workspace/inputs/` 的路径。每题最多 10 个文件，单文件最多 50 MiB，总计最多 500 MiB。自定义模型需要直接看图时，先核对模型的 `input` 声明和 Harness 版本。
- 只读 OSS 数据集用 `--mount`、TOML 的 `mounts` 或 `cases[].mounts`。0.1.20 起默认挂到 `/workspace/work/data`，指定目标时挂到 `/workspace/work/<target>`。同一会话内路径不可重叠。使用前确认 `eval-pre` 已开放对应桶和前缀。

`--env` 设置 Run 默认值，`cases[].env` 可按题用字符串覆写、用 `null` 删除。模型配置和 `ABRA_SUBAGENT_DEPTH` 只在 Run 级设置。单题覆盖不会显示在 `profile --run` 中。格式与限制见 [CLI Guide 第 9 节](cli-guide.md)。

## 3. 核对提交配置

从仓库根目录执行以下任一命令做本地预检。第一条使用[最小脚本](../examples/minimal/README.md)固定的 AbraNext 提交，第二条使用[资源规格配置](resources-config.md)中的 TOML 格式，需先填入已验证的完整 SHA 和用例路径。

```bash
bash examples/minimal/run.sh --dry-run
abra run -f run.toml --dry-run
```

`--dry-run` 只解析本地配置，输出可能包含环境变量和模型凭据。示例使用无密钥输入。真实配置只在受限进程内提取必要字段，不把原文写入终端或日志。资源范围、后端限制和 OSS 权限还需由平台校验。

原生 CLI 已获授权的独立运行可去掉 `--dry-run`，加 `--no-wait` 只返回 Run ID。交互向导用 `abra run` 打开。使用 [FireWatcher 准入控流](cli-guide.md)时，`--deadline` 包含服务排队时间，`--episode-timeout` 从获得租约开始计算。

正式调度使用 `abra submit <run-id> <input-json>`。在请求顶层写 `repo`（`abranext` 或 `abralite`）与对应的 40 位小写 `commit`，沙箱规格写在 `config.resources`。提交状态不明先查原 UUID，禁止直接换号重投。

## 4. 查看进度与输出

```bash
abra list
abra status <run-id>
abra profile --run <run-id>
abra result <run-id>
```

`result` 会等待已有运行结束。用 Run ID 查看共享模板与实际资源，用 Session ID 通过 `abra fs` 查看允许访问的工作区产物。核对单题回答与完整轨迹时，按[回答与轨迹查看指南](view-rollout-trajectory.md)同时匹配 Session ID 和 Task ID。受限数据使用手册中的聚合读取方式。

关闭终端不会取消运行。需要停止已获授权的实验时，执行 `abra cancel <run-id>` 并确认资源已释放。
