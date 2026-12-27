# General Eval v1（历史基线版：单轮 128K）

标准 11 项 2,679 题通用评测的历史基线配方，对应 **Task-17 / Task-23 / Task-30 / Task-31**。新评测默认使用 [general_eval_v2](../general_eval_v2/README.md)，本版本保留用于历史复现与同口径对照。

## 固定协议口径

| 维度 | 配置 |
|---|---|
| 题池索引 | `.data/pools/task-17-deepseek-1214/index.json`（SHA-256 `4a88705001c352846048a9654d4fc77e8c1c5ac4252034d8f62e162177588cde`） |
| 基准顺序与题量 | `deepswe (113) → office (133) → browsecomp (150) → automation (120) → apex (12) → arxivmath (151) → hle_diamond (1000) → mmmu_pro (300) → ifbench (300) → aa_lcr (100) → aa (300)`，共 2,679 题（DinD 516 + 闭卷 2,163） |
| 外层 Harness | `dfed971a449e83620d13d2982086f9894b70b789`（复用构建 `465f0306be7295d62e3494ab505f8c496539166c34c3a7c3d05416b4e4e93ed3`） |
| 单轮闭卷预算 | `contextWindow = 400,000`，`single_turn_max_tokens = 131,072`（128K） |
| 多轮工具预算 | `contextWindow = 320,000`，单次输出上限 `65,536`（64K） |
| 思考与采样 | `thinking_level = max`，`temperature = 1.0`，`top_p = 1.0`，流式输出 |
| 超时 | 整题作答 `10,800s`，独立验证 `1,800s` |
| 模型裁判 | `ds_flash_1214_gateway` / `deepseek-v4.1-flash-1214`（`minimal` 思考、`temperature = 0`、上限 `32,768`，共享 16 路） |

## 使用方式

复制 [template.json](template.json)，仅替换 `<CAMPAIGN_NAME>`、`<SERVICE>`、`<MODEL>` 三个占位符后，按 `general-rollout/rollout init → build → prepare → run` 流程执行。
