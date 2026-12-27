# General Eval v2（当前默认版：单轮 256K）

标准 11 项 2,679 题通用横向评测的**当前默认配方**。相较历史基线 [general_eval_v1](../general_eval_v1/README.md)（单轮 128K），本版本将单轮闭卷输出上限提升至 **256K（`262,144`）**，多轮工具口径保持不变。

实测表明：从 128K 放宽到 256K 可回收高难数学与科学推理题的有效涨分；继续放开到 1M 几乎零正向收益，反而因长尾死循环推高推理节点 KV Cache 压力并诱发高并发下的 SSE 断流。因此统一以 256K 作为默认单轮上限。

## 固定协议口径

| 维度 | 配置 |
|---|---|
| 题池索引 | `.data/pools/task-17-deepseek-1214/index.json`（SHA-256 `4a88705001c352846048a9654d4fc77e8c1c5ac4252034d8f62e162177588cde`） |
| 基准顺序与题量 | `deepswe (113) → office (133) → browsecomp (150) → automation (120) → apex (12) → arxivmath (151) → hle_diamond (1000) → mmmu_pro (300) → ifbench (300) → aa_lcr (100) → aa (300)`，共 2,679 题（DinD 516 + 闭卷 2,163） |
| 外层 Harness | `dfed971a449e83620d13d2982086f9894b70b789`（复用构建 `465f0306be7295d62e3494ab505f8c496539166c34c3a7c3d05416b4e4e93ed3`） |
| 单轮闭卷预算 | `contextWindow = 400,000`，`single_turn_max_tokens = 262,144`（256K） |
| 多轮工具预算 | `contextWindow = 320,000`，单次输出上限 `65,536`（64K，与 v1 一致） |
| 思考与采样 | `thinking_level = max`，`temperature = 1.0`，`top_p = 1.0`，流式输出 |
| 超时与并发 | 整题作答 `10,800s`，独立验证 `1,800s`；批次上限 `700` 路（验证与裁判各 16 路），建议初始授额 `256–512` 路并按排队/断流情况用 `rollout allocate` 在线调节 |
| 模型裁判 | `ds_flash_1214_gateway` / `deepseek-v4.1-flash-1214`（`minimal` 思考、`temperature = 0`、上限 `32,768`，共享 16 路） |

## 使用方式

1. 在 `general-rollout/configs/models.json` 与 `general-rollout/configs/service.py` 登记目标服务与模型并完成合成探针验证；
2. 复制 [template.json](template.json)，仅替换 `<CAMPAIGN_NAME>`、`<SERVICE>`、`<MODEL>` 三个占位符；
3. 按 `general-rollout/rollout init → build → prepare → run → certify → report → retire → settle` 执行全流程；
4. 验收与核销后，遵循[公开基准评测报告写作 SOP](../../docs/evaluation-report.md)默认交付“三件套”：`abra-tasks/<task>/summary.html`、`analysis.md` 与 `feishu.md`。
