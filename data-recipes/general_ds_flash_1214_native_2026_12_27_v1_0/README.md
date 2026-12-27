# 通用原生轨迹合版数据配方（原生 V1）

[recipe.yaml](recipe.yaml) 规定来源版本、选择方式和种子。[statistics.json](statistics.json) 记录各来源可用总量、目标与实际占比、条数、采样率、监督量、来源摘要和采样清单指纹。完整数据在[通用原生合版数据目录](/SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_ds_flash_1214_native_2026_12_27_v1_0)，按文件名顺序读取全部 JSONL。[数据说明](/SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_ds_flash_1214_native_2026_12_27_v1_0/README.md)随归档提供。用 `python general-rollout/occ extract-recipe "$MIXTURE" --output "$DEST"` 可从该说明恢复两个原始文件，目标目录须在数据目录外。

本合版为原版 `deepseek-v4.1-flash-1214` 对 V3 通用题集（`general_2026_12_23_v3`，37 个来源、13,165 题）执行共 8 轮早停采样（R1–R4 全量 + R5–R8 对 1,253 条缺失题补采）后，经独立判分、六项硬门槛、`post-rollout`（`whole-v1.1`）、上游 `traj-filter` 审计与 OCC 全量回读验收后的**原生 V1** 全量合版。`FeatureBench v1.1 Full`（3 题）8 轮均无通过样本，不产生基础资产，其余 36 个来源全部采用 `mode: all` 保留，种子 `20261227`，不放回、无过采样。实际包含 **12,301 条原轨（占 V3 93.44%）、12,301 段、整轨 115,859,661 tokens、有效监督 67,290,646 tokens、57,538 助手轮与 1,266 张图像**（按 `deepseek-v4.1-flash-1214` 分词器计量）。

## 复现命令

```bash
python general-rollout/occ mix "$WORK" --recipe data-recipes/general_ds_flash_1214_native_2026_12_27_v1_0/recipe.yaml --offline
python general-rollout/occ verify "$WORK" --recipe data-recipes/general_ds_flash_1214_native_2026_12_27_v1_0/recipe.yaml --offline
```

逐轨索引保存在受限工作目录 `mixtures/2026-12-27-v1.0/sample.jsonl`。操作流程与格式约定见[正式训练数据交付手册](../../docs/trajectory-delivery.md)，完整评估与与 Carbon V3 对比见[Task-33 任务报告](../../abra-tasks/task-33-deepseek-1214-v3-native-rollout/report.md)及[汇总页面](../../abra-tasks/task-33-deepseek-1214-v3-native-rollout/summary.html)。
