# 通用训练数据 V5

`general_2026_12_31_v5` 含 13,711 条独立原轨，94,995,086 个有效监督 tokens。资产 `occ_716294bc9cc3defb` 已在 OSS 核验。

`oss://oss-spx-biodata-cnsh/training/occ/general_2026_12_31_v5/716294bc9cc3/`

训练只读这个目录下的 OCC JSONL，按 LF 分行，图片按相对路径解析。不要同时加载 V3.1、V4 或其基础资产。两版均全取，不调权，不重复采样。[分布与验收](../../abra-tasks/task-39-general-data-v4-rollout/v5/report.md) · [页面](../../abra-tasks/task-39-general-data-v4-rollout/v5/summary.html) · [归档回执](../../abra-experiments/task-39-general-data-v4-rollout/checks/v5/occ/archive.json)

## 离线复核

从仓库根目录加载 `abra-experiments/task-39-general-data-v4-rollout/env.sh`，设 `W=.data/processed/task-39-general-data-v4-rollout/2026-12-31-v5`。使用[合版程序](../../abra-experiments/task-39-general-data-v4-rollout/combine.py)的 `freeze` 入口核对父版和冻结清单，`verify` 入口重放[配方](recipe.yaml)并核对[统计](statistics.json)，`report` 入口生成独立页面。首次生成合版时在冻结后执行 `"$PY" general-rollout/occ mix "$W" --recipe data-recipes/general_2026_12_31_v5/recipe.yaml --offline`。复核不会重新采集或上传。

清单在受限工作目录下的 selection.jsonl，按原轨 ID 排序，绑定基础版本、资产 ID 和字节摘要。按种子 39 对完整原轨混排。父版保留原口径，报告与页面为跨版本比较统一将 DR Finance 归为跨文档计算。
