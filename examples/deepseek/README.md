# Suwen DeepSeek 的 Abra rollout 样例

按[快速开始](../../docs/rollout-quick-start.md)安装 CLI 并登录 `eval-pre`。受限启动脚本使用 `--repo abranext` 和固定提交，模型凭据通过 `--models` 传入。模型配置与多轮验收用例保存在本目录。[操作说明](../../.private/llm/README.md) · [模型配置](models.json) · [验收用例](cases.json)

## 基准评测配置

本目录的 `models.json` 保留 Suwen 公用样例。Infron Flash 和 Task-5 正式服务使用[完整配置](../../abra-experiments/task-7-kimi-k31-pro/infron-xhigh/models.json)，加载方式见[通用手册](../../docs/general-eval-mode.md#模型扩展参数与服务验收)。三者均启用多轮思考回传。Task-5 正式预算为 1,048,576 / 262,144，公用样例与 Infron Flash 为 262,144 / 65,536。Task-5 的原始回执和裁判配置保持冻结。

## 在指定分支上的实测

2026-11-30，按第一条命令在 `eval-pre` 运行（调高 `maxTokens` 前，当时值为 `32768`），Run `acc4addb-ba1a-4c6f-9c91-18769bbb4d6b` 已完成。case `deepseek-tool-roundtrip`，sample 1，Session `ses_01M8P906VVMPXPJ6FFE8PJHRVB`，Task `run_01M8P906W02PFG88Z4TZ139VWH`。轨迹记录 3 次模型调用和 2 次成功的 `bash`，调用错误为 0。

| 模型调用 | 同一 Task 中可以复查的记录 |
|---|---|
| 1 | `bash` 调用 `call_62688677b748424f8178d0a3` 生成并返回随机数 `82794980001059251300`。 |
| 2 | 响应 `3461e32cdf8942bf8a52926d36681817` 在 `call_3126469bbad6499eae32bace` 的参数中逐字使用该数。工具返回 SHA-256 `024b6c5edf20ff7998d07e35b7f2e016e4a46362463755a2b0dc749261fe72a8`。 |
| 3 | 响应 `a87ee5433cc5488a8eff027befa792d0` 与 Puck 最终 `ready` 回答均给出该数和摘要。提交机对这 20 个 ASCII 数字独立重算，结果一致。 |

三次 Pi 响应均为目标 DeepSeek，思考档位均为 `max`。第二次有非空、签名为 `reasoning_content` 的思考块，第三次请求成功。该运行的证据来自 Run profile、Pi 消息和 Puck 最终回答，未采集网关 HTTP 请求体。[Task 1 同分支独立验收](../../abra-tasks/task-1-easy-bench/report.md)
