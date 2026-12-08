# DeepSeek 在 Abra 上的 18 题评测计划

使用原定 18 个 ID。GSM8K 取测试集 6 题；MATH-500 取 Level 4、5 各 3 道整数答案题；MMLU-Pro 取历史、哲学、心理学各 2 题。每题采样一次，各组分母为 6。提交的 case 只含 `id` 和 `query`，目标题参考答案在提交机保存。[冻结题面](../../abra-experiments/task-1-easy-bench/cases.json) · [发布方参考与示例 ID](../../abra-experiments/task-1-easy-bench/references.json) · [协议与内容哈希](../../abra-experiments/task-1-easy-bench/hashes.json)

## 各列采用的公开实现

**GSM8K 采用 EleutherAI lm-evaluation-harness 的 `gsm8k_cot` v3。** Huginn 发布团队给出了任务名、八示例设置和提取规则的具体提交。固定该提交 `52df63b7b30da53c481ed9090598d9189fab1d91`。以 `exact_match,flexible-extract` 为主分，同时保留配置内的 `strict-match` 对照。两者在生成前固定。Abra 接收一个 user 消息，因此使用该任务原生的单文本 `fewshot_context`，将 YAML 中 `first_n` 的八组 Q/A 原序排列后追加目标题。Huginn 的聊天实验还使用过多条历史消息和自定义 system，本次保持 Abra 的默认 system。[发布团队答复](https://huggingface.co/tomg-group-umd/huginn-0125/discussions/7) · [Huginn 论文](https://proceedings.neurips.cc/paper_files/paper/2025/file/3b01972cf31e6fa0fe29e4b8b5c2a0a1-Paper-Conference.pdf) · [原生任务 YAML](https://github.com/EleutherAI/lm-evaluation-harness/blob/52df63b7b30da53c481ed9090598d9189fab1d91/lm_eval/tasks/gsm8k/gsm8k-cot.yaml)

每个目标题和带 `####` 的参考解来自 OpenAI 测试集 `3101c7d5072418e28b9008a6636bde82a006892c`。对已归档原文按 `generate_until` 的停止串 `Q:`、`</s>`、`<|im_end|>` 取首次命中前的文本，再调用原生 filter pipeline、`take_first` 与 `ConfigurableTask.process_results`。主过滤器取最后一次数值匹配，严格过滤器找 `The answer is …`；exact match 按 YAML 规范化参考和提取值。实际停止串、进入 verifier 的字符数和哈希均入逐题评分。[源数据](https://github.com/openai/grade-school-math/blob/3101c7d5072418e28b9008a6636bde82a006892c/grade_school_math/data/test.jsonl) · [生成后停止串处理](https://github.com/EleutherAI/lm-evaluation-harness/blob/52df63b7b30da53c481ed9090598d9189fab1d91/lm_eval/models/huggingface.py#L1374)

**MATH-500 采用 Open-R1 复现 DeepSeek-R1 蒸馏模型时使用的 LightEval `math_500` v2。** Open-R1 的复现命令明确使用 `lighteval|math_500|0|0`，依赖清单将 LightEval 固定为 `d3da6b9bbf38104c8b5e1acc86f83541f9a502d1`。该配置零示例，用原生 `prompt.math_500` 构造要求 boxed 结论的 user 输入。每题一次采样，直接调用任务自带的 `math_pass@1:1_samples`。参考使用 `solution` 全文；对参考和预测均按英文 `ExprExtractionConfig`、`LatexExtractionConfig` 提取，再由 `compare_gold_target` 判定数学等价。全程确定性评分，无模型 judge。[Open-R1 复现命令与结果](https://github.com/huggingface/open-r1/blob/5b6ff22b3fb7aa069c54866e517f39dfc3160e09/README.md#math-500) · [依赖提交](https://github.com/huggingface/open-r1/blob/5b6ff22b3fb7aa069c54866e517f39dfc3160e09/setup.py) · [LightEval 任务](https://github.com/huggingface/lighteval/blob/d3da6b9bbf38104c8b5e1acc86f83541f9a502d1/src/lighteval/tasks/default_tasks.py#L9692) · [指标定义](https://github.com/huggingface/lighteval/blob/d3da6b9bbf38104c8b5e1acc86f83541f9a502d1/src/lighteval/metrics/metrics.py#L373)

按 `unique_id` 核对 OpenAI PRM800K 划分与 LightEval 使用的 HuggingFaceH4 镜像，六题的题面、解答全文及最终答案逐字一致。数据提交分别固定为 `7ecc794703b2877f63226f2477a49b34f9b25163` 和 `6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be`。[发布方划分](https://github.com/openai/prm800k/tree/7ecc794703b2877f63226f2477a49b34f9b25163/prm800k/math_splits) · [评测镜像](https://huggingface.co/datasets/HuggingFaceH4/MATH-500/tree/6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be)

**MMLU-Pro 采用 TIGER 发布方的生成式五示例 CoT。** 主流实现间存在实质差异，例如 SmolLM2 发布代码对各选项算归一化对数概率，无法从一条 Abra 最终回答还原。也有研究明确说明其生成式实现改编自 TIGER 仓库。针对本列的生成式评分，未查到更通行且能核实提示、提取和计分均相同的第三方协议，故固定发布方 `evaluate_from_local.py` 提交 `f418b116db00b065c2aea046518d8fcf74d39872` 及原始数据 `b189ec765aa7ed75c8acfea42df31fdae71f97be`。[SmolLM2 的实际指标](https://github.com/huggingface/smollm/blob/438be18dae658a638f3a6976fdf5190bb6d68619/text/evaluation/smollm2/tasks.py) · [生成式复用依据，附录 A.2](https://aclanthology.org/2025.emnlp-main.727.pdf) · [固定评测脚本](https://github.com/TIGER-AI-Lab/MMLU-Pro/blob/f418b116db00b065c2aea046518d8fcf74d39872/evaluate_from_local.py) · [数据版本](https://huggingface.co/datasets/TIGER-Lab/MMLU-Pro/tree/b189ec765aa7ed75c8acfea42df31fdae71f97be)

保留 `preprocess` 后的选项顺序。`generate_cot_prompt` 使用作者初始模板和同学科 validation 的前 5 条示例，每题参考表列出对应 ID。对照作者生成器的停止串后，用 `extract_answer` 和 `save_res` 计分；按固定题序复现同学科两次 `save_res`，保留种子 12345 和空预测的随机回退。作者的生成器设置停止串 `Question:`、2,048 新 token，并在 4,096 上下文不足时逐步减少示例。此处使用 DeepSeek 上下文，每题实际保留 5 例。

## 生成环境、复用判断与验收

固定 `feat/rollout-light-harness` 的 `ff27eb4d386e38758c741aa6fae94750afba7985`，在 `eval-pre` 用 CLI 0.1.14、v2 ACP 和该提交配套的 `buildFlags={"disable-dag-filter":true}`。该 SHA 的 CI 脚本校验构建参数的键和值，命令清单中无 DAG 构建／测试步骤。该参数随提交留在回执中，ACP 运行时不读取它。轮次由 Pi 的模型／工具循环决定，`samplesPerCase=1` 表示每题一条轨迹。镜像内的 ACP 将默认 prompt 和 AGENTS 配置写入 Pi 目录，加载镜像中的 Pi 扩展。系统指令和平台追加的运行时说明保持默认。[该 SHA 的 ACP 入口](https://github.com/spxix/AbraNext/blob/ff27eb4d386e38758c741aa6fae94750afba7985/acp/main.ts) · [镜像构建](https://github.com/spxix/AbraNext/blob/ff27eb4d386e38758c741aa6fae94750afba7985/Dockerfile) · [分支 CI 命令](https://github.com/spxix/AbraNext/blob/ff27eb4d386e38758c741aa6fae94750afba7985/.flow/scripts/check.sh)

Suwen `deepseek-v4.1-flash-1017` 的公用配置启用 `reasoning`、`supportsReasoningEffort`、唯一的 `max → max` 映射，并在模型条目启用 `compat.requiresReasoningContentOnAssistantMessages`。原始提交体省略 `config`。每题超时 10,800 秒，单次输出上限 32,768 token。生成统一由 Abra 完成，未重设上游推理引擎的采样参数。GSM8K 上游请求为贪心，Open-R1 复现示例为 temperature 0.6、top_p 0.95，TIGER 本地脚本为 temperature 0。本报告评估在此 Abra 配置下的单次作答。[本轮模型文件](../../abra-experiments/task-1-easy-bench/models.json)

逐题比较同分支既有归档的 user 原文与新协议输入，分别记录 benchmark 文本和 harness 附加部分的 SHA-256。GSM8K 与 MATH-500 共 12 条文本变化。MMLU-Pro 6 条文本相同，但既有同分支 Run 未配置本次的思考历史回传。因此全部 18 条重新生成。先在指定 SHA 上验证随机数跨工具调用传递，再验收正式首题的模型、max、ready 及原生评分，主批并发 17。定向验收和额外的工作区基础工具检查分别记录，均排除在分母外。

## 复现

在实验目录执行。已有回执会先与原提交参数比对，恢复时复用其 UUID。全新运行可用 `--results-dir <新目录>` 隔离；之后查询、续跑与复算均指向同一目录。`run.py` 文件哈希已被 `task-2` 校验清单锁定，原默认密钥 `.private/suwen.key` 现已合并迁入 `.private/llm/deepseek-v41-flash-1017-public.env` 的 `token` 字段（离线 `prepare` / `score` 无需密钥；如需重跑 `start` / `harness`，提取该 `token` 至临时 `0600` 单行文件并通过环境变量 `SUWEN_API_KEY_FILE` 传入即可）。[执行入口](../../abra-experiments/task-1-easy-bench/run.py) · [数据与软件源码哈希](../../abra-experiments/task-1-easy-bench/sources.json) · [依赖版本](../../abra-experiments/task-1-easy-bench/requirements.txt) · [评分入口](../../abra-experiments/task-1-easy-bench/official.py)

```bash
cd /SPXvePFS/users/wndai/abra-rollout/abra-experiments/task-1-easy-bench
python3 run.py prepare
python3 run.py start
python3 run.py score
```

本机使用已配置的 Python 3.12.1 虚拟环境。新提交机可用以下命令安装相同的 CPU 评分环境。首次 `prepare` 会校验固定数据和源码，从原生模板重新生成输入并核对冻结哈希。之后可离线 `score`。补充工具检查使用 `python3 run.py harness`。

```bash
venv_dir="${XDG_CACHE_HOME:-$HOME/.cache}/abra-easy-bench-official/venv"
python3 -m venv "$venv_dir"
"$venv_dir/bin/pip" install --index-url https://download.pytorch.org/whl/cpu torch==2.6.0+cpu
"$venv_dir/bin/pip" install -r requirements.txt
```

## 本次批次

| 用途 | 题数 / 并发 | Run ID 与回执 |
|---|---:|---|
| 多轮工具验收，单列 | 1 / 1 | [`516bd751-442c-4ef7-817f-f03fbbe94dc9`](../../abra-experiments/task-1-easy-bench/results/probe.receipt.json) |
| 工作区工具补查，单列 | 1 / 1 | [`3bdc7ea3-4e2f-4a6d-8948-1cc10703be1e`](../../abra-experiments/task-1-easy-bench/results/harness.receipt.json) |
| 正式首题 | 1 / 1 | [`cb68b0c9-8dce-43cd-bb9d-9d8c12c35971`](../../abra-experiments/task-1-easy-bench/results/pilot.receipt.json) |
| 正式主批 | 17 / 17 | [`b772afe8-3717-4c48-8399-b9263418d139`](../../abra-experiments/task-1-easy-bench/results/main.receipt.json) |

上述 Run 均已完成。正式首题和主批的 18 条回答全部归档，每列已抽查 1 题，离线复算的逐题与汇总哈希均一致。[评测报告](report.md) · [逐题重跑依据](../../abra-experiments/task-1-easy-bench/results/input-audit.json)
