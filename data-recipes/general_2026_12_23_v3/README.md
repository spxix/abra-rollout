# 通用合版数据配方

[recipe.yaml](recipe.yaml) 规定来源版本、选择方式和种子。[statistics.json](statistics.json) 记录各来源可用总量、目标与实际占比、条数、采样率、监督量、来源摘要和采样清单指纹。完整数据在[通用合版数据目录](/SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_2026_12_23_v3)，按文件名顺序读取全部 JSONL。[数据说明](/SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_2026_12_23_v3/README.md)随归档提供。用 `python general-rollout/occ extract-recipe "$MIXTURE" --output "$DEST"` 可从该说明恢复两个原始文件，目标目录须在数据目录外。

按 80M 有效监督 tokens 规划。保留全部合格 V2，并保留 V1.1 的 Arena 在内的十个来源。旧版四个视觉来源排除。剩余额度按 360 比 400 分配给旧 SWE-rebench 与 TMax。种子 20261223，在来源内按整轨确定性排序，选最接近预算的前缀，等距选短前缀，不放回。保留所有分段并单独混排序列。实际 13,165 条原轨、80,016,673 个有效监督 tokens。

## 配方字段

- `total` 以 `unit` 计量，可选 `tracks`、`full_tokens`、`supervision_tokens`。用 `seed` 固定顺序，`name` 和 `version` 决定输出数据 ID，须与 `data_id` 一致。跨目录读取时，可用 `catalogs` 将来源版本映射到其受限 catalog 父目录。
- 每项指定 `version`、正式 `data_id` 和 `mode`。`all` 全取，`exclude` 排除，`count` 按指定条数，`target` 按指定预算，`weight` 分配余额。先结算固定量，再分权重，避免固定量超过总预算。
- `shortage` 可取 `error`、`cap` 或 `redistribute`。分别表示不足时报错、截到可用量、将余额转给其他仍有供给的加权来源。整轨边界可能使 token 总量略有差异。`oversample` 可全局或逐源开启，默认关闭。
- 执行 `python general-rollout/occ mix "$WORK" --recipe "$RECIPE"`。逐轨索引在受限工作目录的 `mixtures/<版本>/sample.jsonl`。同配方复跑核对清单，调整配方时保留原产物并指定独立输出。操作见[交付手册](../../docs/trajectory-delivery.md)。
