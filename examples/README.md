# Abra Rollout 参考样例

| 入口 | 用途 |
|---|---|
| [通用评测](../general-rollout/README.md) | 正式批量评测、独立模型与裁判配置、连续调度和扩展指南 |
| [minimal/](minimal/README.md) | 最小 CLI 提交命令与 `cases.json` 数组格式示例 |
| [deepseek/](deepseek/README.md) | Suwen 公用 `deepseek-v4.1-flash-1017`（开启 `max` 思考与多轮历史回传）标准配置与多轮工具验收样例 |

正式评测任务的幂等分批提交、回执留痕与离线判分规则见 [AGENTS.md](../AGENTS.md) 与 [快速开始](../docs/rollout-quick-start.md)。原生 CLI 的参数与沙箱规格见 [CLI Guide](../docs/cli-guide.md) 和[资源规格配置](../docs/resources-config.md)。
