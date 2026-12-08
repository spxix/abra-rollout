# 数学与知识问答模型排行榜

| 模型 | AIME 2026（I、II） | HMMT Feb 2026 | GPQA Diamond（零样本） |
|---|---:|---:|---:|
| Suwen 公用 `deepseek-v4.1-flash-1017` | 100.00%（30/30） | 96.97%（32/33）<br>沙盒原分 100.00%（33/33） | 88.38%（175/198）<br>沙盒原分 91.41%（181/198） |

主榜为闭卷防污染分。2026-11-30 至 2026-12-02（北京时间）在 Abra `eval-pre` 的 v2 默认沙盒评测，每题采样一次。固定题集共 261 题，全部提交，**261 题均取得 ready 回答**。[批次与回执](plan.md#首行批次记录)

## 计分与覆盖

| 题集 | 固定题数 | 提交 / 平台完成 / ready | 闭卷防污染分 | 沙盒原分 | 选错或数值不符 | 提取失败 | length | 平台失败 | 平均轮次（Pi 主轨迹 / 平台） | 零工具 / 仅本地 / 外部 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| AIME 2026 | 30 | 30 / 30 / 30 | 100.00%（30/30） | 100.00%（30/30） | 0 | 0 | 0 | 0 | 1.93 / 1.93 | 19 / 11 / 0 |
| HMMT Feb 2026 | 33 | 33 / 33 / 33 | 96.97%（32/33） | 100.00%（33/33） | 0 | 0 | 0 | 0 | 3.52 / 3.79 | 14 / 18 / 1 |
| GPQA Diamond | 198 | 198 / 198 / 198 | 88.38%（175/198） | 91.41%（181/198） | 17 | 0 | 0 | 0 | 2.75 / 3.46 | 161 / 30 / 7 |

平台归档记录了 8 个命中外部检索或联网规则的样本，其中 7 个原本判对。Pi 轮次按主轨迹去重后的 assistant 消息数统计。平台轮次取模型调用计数，各自按有记录的样本求平均。工具分布按有 Pi 轨迹的样本计算。提取失败只统计有 ready 正文却未提取到答案的情形。length 由 Pi 的 stopReason 统计，可与其他列重合。[逐题计分](../../abra-experiments/task-2-math-knowledge/results/grades.json) · [离线汇总](../../abra-experiments/task-2-math-knowledge/results/summary.json)

GPQA 有 7 道作答命中工具规则，6 道在沙盒原分中判对。按命中特征统计，`bash/pip install` 3 题、`tool/subagent` 5 题、`tool/subagent_get` 1 题、`tool/subagent_wait` 1 题，同一题可命中多个特征。安装命令或工具名触发扣分时，计分依据是可见调用记录。[GPQA 逐题证据](../../abra-experiments/task-2-math-knowledge/results/grades.json)

## 三列衡量什么

- **AIME 2026** 取 2026 年 2 月 AIME I、II 合计 30 道整数题，考查竞赛数学推理。DeepInfer 为 V4.1 报告 AIME 2026 参考成绩 99.9%，采用每题 32 次采样的平均正确率。本榜每答对一题增加 3.33 个百分点。[DeepInfer 评测说明及参考成绩](https://github.com/deepseek-ai/DeepInfer/blob/main/eval/README.md)
- **HMMT Feb 2026** 取 2026 年 2 月 14 日赛事的 33 道题，包含代数、数论、几何和组合题。分式、根式等答案用 MathArena 判等。MathArena 公开总表中 GPT-5.4（xhigh）在该列约为 98%，Gemini 3.1 Pro Preview 约为 95%。本榜每题占 3.03 个百分点。[MathArena 论文](https://arxiv.org/abs/2605.00674) · [MathArena 公开榜](https://matharena.ai/?comp=overall--final_answer_comps)
- **GPQA Diamond** 收录 198 道专家复核的物理、化学和生物难题，考查研究生水平的科学知识及推理。OpenAI 发布报告给出 GPT-5.4 的 92.8% 和 GPT-5.6 Sol 的 94.6%，DeepInfer 为 V4.1 报告 93.4%，后者每题采样 8 次。采样次数、提示、工具和评分实现影响跨榜比较。[GPQA 论文](https://arxiv.org/abs/2311.12022) · [GPT-5.4 发布报告](https://openai.com/index/introducing-gpt-5-4/) · [GPT-5.6 发布报告](https://openai.com/index/gpt-5-6/) · [DeepInfer 评测说明](https://github.com/deepseek-ai/DeepInfer/blob/main/eval/README.md)

## 逐列抽查

下表均来自验收批次 `e3ce6747-e143-4d88-bd17-7c8786564894` 的 sample 1。每题均按 Session 和 Task 找到最后一条 ready 事件（localSeq 2），Pi 题面哈希与冻结清单一致。三题工具调用均为零，每题两种口径均得 1 分。脱敏记录给出了完整的输入 SHA-256、回答 SHA-256 和判分字段。[逐题证据](../../abra-experiments/task-2-math-knowledge/results/pilot.grades.json)

| Case | Session | Task | 提取值 / 参考值 | 输入 SHA-256 前 12 位 |
|---|---|---|---|---|
| `aime_2026-001` | `ses_01M8PBPYBBFJTNK0D19JZVN5N2` | `run_01M8PBPYC89NAYBRS034GPQVKD` | 277 / 277 | `f2606cf1ca1f` |
| `hmmt_feb_2026-001` | `ses_01M8PBQNRQEGCQKJBS58ZNQ7HN` | `run_01M8PBQNRYE63746EKG8SSV53E` | −1/21 / −1/21 | `feb5d174aec2` |
| `gpqa_diamond-001` | `ses_01M8PBS1BXTK67MDNDT6SF8QP7` | `run_01M8PBS1C4GRFZXD80KDQPPG09` | C / C | `3fceb03ebf76` |

## 如何解释两种分数

每个样本由同一份 Puck 最终 ready 回答计算两次成绩。数学题使用固定版 MathArena 的官方提取与等价判定，保留解析警告。GPQA 从固定版 simple-evals 的正则首次匹配结果取答案字母，与按 CSV 原序和种子 0 生成的参考字母比较。两种口径使用同一分母。[数据与源码锁定](../../abra-experiments/task-2-math-knowledge/sources.json) · [评分实现](../../abra-experiments/task-2-math-knowledge/score.py)

默认沙盒保留原有 system prompt、运行时指令与工具。模型可用本地 Python 验算、化简表达式或排除选项。这些操作在主榜上正常计分。主榜根据 Pi 轨迹识别调用，工作区工具以外的工具名、带网络特征的 bash 命令均触发计零。由此得到的是运行时工具使用口径。训练语料中是否包含公开赛题仍未知。[工具判定实现](../../abra-experiments/task-2-math-knowledge/archive.py)

例如 `hmmt_feb_2026-017`（sample 1，Session `ses_01M8PC27Y5Q8FYE1A6Z5VJKWJW`，Task `run_01M8PC27YF2BX26JX3WWD94HK1`）的答案为 1574，与参考值相同。主轨迹含 12 次 `bash`、2 次 `subagent`。该题唯一命中特征为 `tool/subagent`，故沙盒原分 1、闭卷防污染分 0。这个标签说明工具名命中规则，单凭该标签无法确定子任务是否访问了网络。[数学逐题记录](../../abra-experiments/task-2-math-knowledge/results/math.grades.json)

## 配置与复核

首行固定 AbraNext 提交 `ff27eb4d386e38758c741aa6fae94750afba7985`，构建参数为 `disable-dag-filter=true`。样例配置指定 Suwen 模型、唯一的 `max → max` 档位和多轮思考历史回传，单次输出上限 65,536 token，单题超时 10,800 秒。每份提交回执均保存用例顺序、输入与配置哈希、Run ID 和 Run profile。[模型配置](../../abra-experiments/task-2-math-knowledge/models.json) · [批次记录](plan.md#首行批次记录)

独立运行固定版 simple-evals 的 `GPQAEval(n_repeats=1)` 初始化逻辑，生成了全部 198 行的选项排列，全部 198 题的输入文本、排列和参考字母逐题一致。GPQA 的明文输入、完整选项参考表及原始回答保存在 `.private/task-2-math-knowledge/` 受限目录。公开的逐题结果保留核验所需的标识、字母、哈希与工具分类。[冻结清单](../../abra-experiments/task-2-math-knowledge/manifest.json)

7 个 Run 均已完成资源清理，261 个样本各对应唯一的 Session 和 Task。261 条 Pi 题面均与冻结输入哈希匹配，实际模型均为 `deepseek-v4.1-flash-1017`，思考档位均为 `max`，且 261 条均含非空思考块。前 6 批 Run profile revision 为 `887b2b909d13a546`，第 7 批（`gpqa-5`）为 `febc7a4d6241d920`，全部 7 批运行镜像摘要一致为 `sha256:a3cb8a6d578b5b5893dbca1d919c2e7bc3df7a2ae8df7ada022ad260f7ae24ec`。平台统计的模型调用错误为 1 次，工具调用错误为 59 次。样本级平台失败及补跑均为 0。

已从受限目录的 ready 原文重新判分，再从脱敏逐题文件重建汇总。七批逐题结果、合并文件及汇总的 SHA-256 在复算前后一致。[结果与代码校验清单](../../abra-experiments/task-2-math-knowledge/results/checksums.sha256) · [复算步骤](plan.md#本次复算)
