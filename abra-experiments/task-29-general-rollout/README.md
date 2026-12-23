# Task-29 采集、重判与训练数据交付复现

**正式结果见[报告](../../abra-tasks/task-29-general-rollout/report.md)和[通用合版数据](../../abra-tasks/task-29-general-rollout/summary.html)。** 本目录保留历史采集、替换、重判和交付所用程序及脱敏证据。新任务使用[正式交付手册](../../docs/trajectory-delivery.md)和[框架入口](../../general-rollout/occ)。历史脚本绑定原批次、版本和账本，部分会实际提交任务或写入目录，不应按文件顺序重新执行。

## 离线复核入口

在仓库根目录使用 Bash，按[手册](../../docs/trajectory-delivery.md#确认交付输入)初始化锁定的上游子模块。本机的 [env.sh](env.sh) 设置 Python 3.12、项目模块与缓存依赖。完整框架回归还依赖 `.local/omni/` 和 `.local/general-rollout/omni/` 中的冻结评分器与解释器，以及 [SWE-Gym 版本锁](swe-gym-replay/version.json)对应的发布方源码包 `.data/raw/task-28-next-data-integration/swe_gym/ecb39c8a.tar.gz`。这些依赖单独部署。以下检查使用合成样例及脱敏汇总，不提交任务、不发送裁判请求、不上传数据。

```bash
source abra-experiments/task-29-general-rollout/env.sh
(cd general-rollout && "${py[@]}" -m unittest discover -s tests)
(cd general-rollout && PYTHONPATH=.:tests ~/.cache/abra-coding-eval/venv/bin/python -B -m unittest fc_contracts)
"${py[@]}" -m unittest discover -s "$D" -p 'test_*.py'
```

单独生成 HTML 见[报告与页面规范](../../docs/trajectory-report.md#生成与验收)。[页面脚本](summary.py)读取已验收的[版本统计](checks/occ/versions.json)、[长度统计](checks/occ/lengths.json)、[资产摘要](checks/occ/assets.json)及[实际来源统计](../../data-recipes/general_2026_12_23_v3/statistics.json)。[汇总脚本](occ_report.py)需要受限工作目录，只有交付结果变化时才重建汇总。

## 冻结输入与证据

| 环节 | 复现程序 | 核对依据 |
| --- | --- | --- |
| 原十批 | [正式预留](batch.py)、[跨批调度](flow.py)、[接续](advance.py)、[派发核查](dispatch_metrics.py)、[结算](settlement.py) | [历史采集](checks/collection.json)、[终态审计](checks/terminal-audit.json)、[并发统计](checks/pace.json) |
| SWE 增补、服务补跑及替换 | [增补预留](supplement.py)、[调度](swe_dispatch.py)、[服务重试](service_retry.py)、[生效题单](effective.py) | [服务结果](checks/service-retry/resolution.json)、[固定分母与替换映射](checks/effective/replacements.json) |
| SWE-Gym | [三组对照](swe-gym-diagnosis/compare.py)、[锁定验证](swe-gym-replay/regrade.py)、[结算](swe-gym-replay/gym_resolution.py) | [诊断](swe-gym-diagnosis/comparison.json)、[版本](swe-gym-replay/version.json)、[正式重判](swe-gym-replay/checks/resolution.json) |
| JSON 回答 | [四来源重判](json-replay/json_scores.py)、[几何证书](json-replay/diagram.py)、[增量筛选](json-replay/increment.py)、[结果核对](json-replay/delta.py) | [版本](checks/json-replay/framework.json)、[修正映射](checks/json-replay/corrections.json)、[生效汇总](checks/json-replay/collection.json) |
| 历史 Parquet | [独立回读](readback.py)、[重交付](json-replay/redeliver.py)、[分词计量](flash_measure.py) | [修订前](checks/before-json/versions.json)、[修订后](checks/json-replay/releases.json)。仅用于历史核对 |
| OCC 审计与交付 | [历史导入](occ_inputs.py)、[分歧对照](occ_judge_check.py)、[交付汇总](occ_report.py) | [风险覆盖](checks/occ/findings.json)、[原审阅](checks/occ/judge.json)、[后续策略比较](checks/occ/paired.json)、[合版配方](../../data-recipes/general_2026_12_23_v3/recipe.yaml) |
| 目录与归档 | [正式来源](../../general-rollout/training/occ/sources.json)、[独立归档](../../general-rollout/training/occ/publish.py) | [目录迁移](checks/occ/layout.json)、[归档核对](checks/occ/archive.json)。本地清单中的实际资产 ID 和 OSS 地址不入库 |

## 复现边界

原采集在 `2a9e0f97e21bad70a5c497730169ab78a6bfd943` 冻结。历史脚本使用仓库内的 `.local/task-29-source`、`.local/task-29-gym` 及 `.local/task-29-json` 独立工作树，后两者分别绑定两个版本文件中的提交。按[方案](../../abra-tasks/task-29-general-rollout/plan.md)核实已有工作树和原件权限后才能追溯原判。正式适配器已随 `main` 集成，无需这些历史目录。

Git 只保存可复用代码、聚合统计、脱敏摘要和必要的哈希映射。`checks/global.jsonl`、逐 Run 目录、验证容器原件、裁判缓存、逐轨采样索引和令牌材料留在原受限位置。`checks/occ/assets.json` 只描述内容校验，和交付根目录的 `reports/assets.json` 用途不同。训练侧直接读取 `mixtures/general_2026_12_23_v3/`，归档与发卡单独授权。
