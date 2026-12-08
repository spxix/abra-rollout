# Task-12 实验与复现

[结论与指标](../../abra-tasks/task-12-scalable-rollout/report.md) · [计划、版本和门禁](../../abra-tasks/task-12-scalable-rollout/plan.md) · [框架用法](../../general-rollout/README.md)

所有批次已结清。按实验名定位公开账本和 `.private/general-rollout/experiments/<实验名>/` 下的受限原件。各批 `runtime.json` 指向相对于该批父目录的冻结源码压缩包，`runs/<UUID>/receipt.json` 保存提交前身份及样本映射。只读汇总可用现框架的 `summary`。复现较早批次的写入型命令时应在工作区下独立目录解包对应快照，保持与 `.private/` 的相对路径，先核对文件摘要。

| 入口 | 内容 |
|---|---|
| [g0](g0/) | 历史复算、模拟控制器、规模压测、分页实测和外层测试 |
| [g1](g1/) | 默认镜像及 DeepSWE 正负对照，另见 task12-local、task12-dind、task12-fc |
| [g2](g2/) | 三档实测与冻结摘要，作答账本为 task12-off、task12-medium、task12-max |
| [混合批](task12-mixed/exercise/) | 模式切换、注入、隔离和恢复，独立目录在 [g3](g3/) |
| [多采样](task12-multi/checks/) | 136 条全包、76 条正方差筛选及 72 条通过对比筛选的回执 |
| [正式批](task12-formal/) | 2,309 题，逐轮观测、提交、评分、恢复、导出和核销 |
| [g5](g5/) | 两轮同口径统计、逐类抽查、资源回读 |

## 正式结果复核

在工作区根目录运行。下列操作不提交新 Run。最后一行通过 SSH 只读比对源文件，省略 `--source` 即可离线重建。需要本地授权材料及对应依赖。

```bash
umask 077
D=abra-experiments/task-12-scalable-rollout
R=$D/task12-formal
PY=$HOME/.cache/abra-leaderboard-official/venv/bin/python
"$PY" -B general-rollout/rollout summary "$R"
"$PY" -B "$D/compare.py"
"$PY" -B "$D/evidence.py"
F=$("$PY" -c 'import json,sys;print(json.load(open(sys.argv[1]))["file"])' "$R/checks/export.json")
"$PY" -B "$D/verify_export.py" "$R" "$F" --source
```

重新生成带基线报告时给 `rollout report` 传入 `--baseline abra-experiments/task-11-general-eval-refactor/comparison/report-samples.json`。复现正式导出用 `rollout export`，回执摘要应与 [export.json](task12-formal/checks/export.json) 一致。云端实时只读盘点使用云解释器运行 `inventory.py`，不带参数会另存时间戳快照。

## 执行脚本的适用阶段

`execute.py` 准备各批和独立对照，`advance.sh` 是当次 G2 后的调度入口。`drill.py` 与 `exercise.py` 仅用于受控演练。`measure.py` 记录休眠外轮次、联合并发和 SSH 批读取，`pipeline.py` 随评分流核验，`finish.py` 完成整包核验与核销。正式运行在步数上限边界暂停一次，按 [recovery](task12-formal/recovery/) 的原始清单和 [recover_trace.py](recover_trace.py) 迁移后直接用 `measure.py formal` 接续。上述调度、迁移和故障注入均已执行，不用于已结案批次的只读复核。

`checks/paired-inputs.json` 绑定迁移前清单。`evidence.py` 核对迁移前后除轨迹校验器之外的所有版本和输入一致。专项的原运行快照及最终正式快照均保留。完整轨迹、题库和凭据不得入库。
