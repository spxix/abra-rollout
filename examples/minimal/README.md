# 最小 CLI Rollout 样例

展示 `abra run` 最小命令行写法与 `cases.json` 输入结构（每条元素仅含 `id` 与 `query`）。在已按[登录说明](../../docs/abra-login.md)登录 `eval-pre` 的提交机上运行：

```bash
bash examples/minimal/run.sh
```

正式评测需要指定自定义模型（如 Suwen DeepSeek）或需要固定 UUID 幂等分批提交时，请参考 [DeepSeek 样例](../deepseek/README.md) 与 [CLI Guide](../../docs/cli-guide.md)。[最小脚本](run.sh) · [示例用例](cases.json)
