# 最小 CLI Rollout 样例

[脚本](run.sh)固定 `--repo abranext` 和完整提交 SHA，使用默认云沙箱 v2。[用例](cases.json)只含 `id` 和 `query`。按[快速开始](../../docs/rollout-quick-start.md)安装 CLI 后，从仓库根目录做本地预检。

```bash
bash examples/minimal/run.sh --dry-run
```

预检不会提交。按[登录说明](../../docs/abra-login.md)登录 `eval-pre` 后，执行 `bash examples/minimal/run.sh` 会实际启动样例。脚本仅接受可选的 `--dry-run`。需要调整规格时，直接用 `abra run --config`，见[沙箱规格](../../docs/resources-config.md)。正式评测使用 [general-rollout](../../general-rollout/README.md) 保留固定 UUID 和回执。自定义模型见 [DeepSeek 样例](../deepseek/README.md)。
