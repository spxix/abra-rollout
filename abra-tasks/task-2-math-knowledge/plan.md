# 数学与知识问答模型排行榜实施计划

首版用 **AIME 2026、HMMT Feb 2026、GPQA Diamond** 建榜。三列分别为 30 题、33 题、198 题，共 **261 题 / 模型**，每题采样一次（`samples=1`）。首行用 Suwen 公用 `deepseek-v4.1-flash-1017` 在 `eval-pre` 默认沙盒实测。[任务 brief](brief.md) · [DeepSeek 标准样例](../../docs/rollout-quick-start.md#deepseek-benchmark)

## 榜单列与参照

| 榜单列 | 首版分母 | 衡量什么，有哪些公开参照 |
|---|---:|---|
| AIME 2026 | 30 | 2026 年 2 月举行的 AIME I、II 各 15 题，以 `0–999` 的整数作答。截至 2026-11-30 为最新已举行的一届，2027 届安排在次年 2 月。MathArena 和 DeepSeek DeepInfer 均用这 30 题评测模型；单次采样每题占 3.33 个百分点。[MAA 2026 赛程](https://maa.org/news/2025-26-aime-thresholds-are-now-available/) · [MAA 2027 公告](https://maa.org/news/maa-announces-official-testing-centers-for-the-2027-american-invitational-mathematics-examination/) · [MathArena 论文](https://arxiv.org/abs/2605.00674) · [DeepInfer 评测](https://github.com/deepseek-ai/DeepInfer/blob/main/eval/README.md) |
| HMMT Feb 2026 | 33 | 2026 年 2 月 14 日举行的哈佛-麻省理工数学锦标赛（2 月场），覆盖代数与数论、组合、几何等高难度竞赛题，答案包含整数、分数、根式与代数表达式。MathArena 收录全部 33 题用于前沿模型横向评测；单次采样每题约占 3.03 个百分点。[MathArena 论文](https://arxiv.org/abs/2605.00674) · [HMMT Feb 2026 数据集](https://huggingface.co/datasets/MathArena/hmmt_feb_2026/tree/589a53fe152febc0f4f99f3e561007bf8da8e664) |
| GPQA Diamond · 零样本闭卷提示 | 198 | 专家复核的物理、化学、生物四选一难题，检验研究生级科学推理。题面不提供外部参考资料，运行于默认沙盒。GPT-5.4 与 GPT-5.6 发布报告、DeepInfer 均列有 GPQA Diamond 成绩可作公开参照。[GPQA 论文表 2](https://arxiv.org/pdf/2311.12022) · [GPT-5.4 发布报告](https://openai.com/index/introducing-gpt-5-4/) · [GPT-5.6 发布报告](https://openai.com/index/gpt-5-6/) |

公开报告的采样次数、工具权限和提示模板可能不同。例如 DeepInfer 的 AIME 2026 和 GPQA Diamond 成绩分别为每题 32 次和 8 次采样的平均正确率，裸 API 榜单通常也不带本地代码执行环境。本榜保留单次采样的整数分子和固定分母，在列注说明单次采样方差与默认沙盒工具边界。[DeepInfer 计分说明](https://github.com/deepseek-ai/DeepInfer/blob/main/eval/README.md)

## 各列如何出题、评分

**AIME 2026 与 HMMT Feb 2026。** 两列统一复用固定版本的 MathArena（提交 `d98156fa67822629b7554faabeeea5682f4ad0ca`）：
- **AIME 2026**：冻结 `MathArena/aime_2026`（快照 `d61f486805306e6e6b5913504c07763a99e1b112`）`train` split 全部 30 条。数据含 `problem_idx`（`1..30`）、`problem`、`answer` 三列（无显式 I/II 卷字段），按 `problem_idx` 1–30 原序固定，使用 `configs/competitions/aime/aime_2026.yaml`。
- **HMMT Feb 2026**：冻结 `MathArena/hmmt_feb_2026`（快照 `589a53fe152febc0f4f99f3e561007bf8da8e664`）`train` split 全部 33 条，含 `problem_idx`（`1..33`）、`problem`、`answer`、`problem_type` 四列，按 `problem_idx` 1–33 原序固定，使用 `configs/competitions/hmmt/hmmt_feb_2026.yaml`。
- **提示构造与判分**：两份竞赛 YAML 的 `instruction` 原文均含双花括号 `\\boxed{{}}`，准备脚本必须按上游 `runner.py` 调用 `(cfg["instruction"] + "\n\n{problem}").format(problem=...)` 转义为 `\boxed{}`，禁止直接字符串拼接。最终回答统一送入同版本 `grader.py:extract_and_grade`（沿用两项配置的 `strict_parsing: false`），保留提取值与 `WarningType` 解析警告。本任务建立独立缓存虚拟环境 `${XDG_CACHE_HOME:-$HOME/.cache}/abra-leaderboard-official/venv`（避免 MathArena 的 `sympy.parsing.latex` / `antlr4` 依赖与 `task-1` 虚拟环境冲突），准备阶段离线自检含前导零整数、缺少答案框及 HMMT 分式/根式符号表达式的实际判定。[AIME 快照](https://huggingface.co/datasets/MathArena/aime_2026/tree/d61f486805306e6e6b5913504c07763a99e1b112) · [AIME 配置](https://github.com/eth-sri/matharena/blob/d98156fa67822629b7554faabeeea5682f4ad0ca/configs/competitions/aime/aime_2026.yaml) · [HMMT 配置](https://github.com/eth-sri/matharena/blob/d98156fa67822629b7554faabeeea5682f4ad0ca/configs/competitions/hmmt/hmmt_feb_2026.yaml) · [模板组装](https://github.com/eth-sri/matharena/blob/d98156fa67822629b7554faabeeea5682f4ad0ca/src/matharena/runner.py) · [评分入口](https://github.com/eth-sri/matharena/blob/d98156fa67822629b7554faabeeea5682f4ad0ca/src/matharena/grader.py)

**GPQA Diamond。** 数据取自发布方 `idavidrein/gpqa` 固定提交 `56686c06f5e19865c153de0fdb11be3890014df7` 的加密 `dataset.zip`，用上游 `README.md` 密码解压出 `dataset/gpqa_diamond.csv` 并锁定文件 SHA-256（避开 `openaipublic.blob.core.windows.net` 直连超时）。提示与评分复用 OpenAI `simple-evals` 固定提交 `652c89d0ca9df547706735883097e9537d40dc47` 的 `gpqa_eval.py` 与 `common.py`：按 CSV 原序用单个 `random.Random(0)` 依次为每题生成 `rng.sample(range(4), 4)` 固定 `A–D` 选项排列，采用 `QUERY_TEMPLATE_MULTICHOICE` 生成不带外部参考资料的 user 输入，对最终回答调用 `re.search(ANSWER_PATTERN_MULTICHOICE, response_text)` 提取字母判分，未匹配计 `0` 分（附表单列 `no_extraction` 与选错题数）。按作者防训练抓取要求，GPQA 的明文题面输入、选项参考表和逐题原始回答存放在受限目录 `.private/task-2-math-knowledge/`；实验目录只存脚本、版本与内容哈希及不含题面/回答正文的评分结果。[数据归档](https://github.com/idavidrein/gpqa/blob/56686c06f5e19865c153de0fdb11be3890014df7/dataset.zip) · [作者数据说明](https://huggingface.co/datasets/Idavidrein/gpqa) · [simple-evals GPQA](https://github.com/openai/simple-evals/blob/652c89d0ca9df547706735883097e9537d40dc47/gpqa_eval.py) · [模板与匹配式](https://github.com/openai/simple-evals/blob/652c89d0ca9df547706735883097e9537d40dc47/common.py)

## 默认沙盒与双口径计分

线上固定使用 `feat/rollout-light-harness` 的提交 `ff27eb4d386e38758c741aa6fae94750afba7985`（`buildFlags={"disable-dag-filter":true}`）和 `eval-pre` 默认沙盒，不额外传 `--env` 屏蔽默认环境变量或限制工具，由模型自行决定是否调用工具。

归档阶段按同一环境和 owner 将每个 case/sample 对齐 Session、Task，读取最后一条 `ready` 的 Puck `answer` 正文，并从 Pi `state/*.jsonl` 提取实际模型、思考档位、非空思考块数、`stopReason`、模型调用轮次、工具调用计数及参数特征。按以下两条确定性规则自动标记样本是否触发**外部检索或联网**：
1. **工具名命中**：调用了工作区本地工具（`bash`、`read`、`write`、`edit`、`ls`、`find`、`grep`）以外的工具（如 `tavily*`、`arcanine*`、`web*`、`search*`、`fetch*` 等检索或外部服务工具）。
2. **`bash` 命令命中**：调用 `bash` 时命令参数出现网络访问特征（如 `curl`、`wget`、`http://`、`https://`、`urllib`、`requests`、`httpx`、`aiohttp`、`socket` 等），并在脱敏诊断字段记录命中的工具名与特征词供复核。

离线 `score` 对同一批归档轨迹同时计算两套口径（分母均为各列固定总题数）：
- **闭卷防污染分（禁外部检索，主榜默认口径）**：零工具或仅使用沙盒本地工具（如本地 Python 验算、读写临时文件）正常按 verifier 计分；凡命中上述外部检索/联网规则的样本在此口径下计 `0` 分。
- **沙盒原分（不限工具，对照口径）**：不论调用何种工具，均按最终 `ready` 回答的 verifier 判定计分。

## 首行执行与验收

1. **冻结清单与配置。** 在 `abra-experiments/task-2-math-knowledge/` 保存源码哈希清单、题目 ID 与原序、AIME/HMMT 冻结输入及全部题目的输入/模板 SHA-256；GPQA 明文 cases 与三列参考答案分层保存（GPQA 明文入 `.private/task-2-math-knowledge/`）。首行复用[公用 DeepSeek 模型配置](../../examples/deepseek/models.json)（`deepseek-v4.1-flash-1017`、v2、`max → max`、`compat.requiresReasoningContentOnAssistantMessages=true` 已在 [task-1 报告](../task-1-easy-bench/report.md) 验收多轮工具调用），单次输出上限 `maxTokens` 设为 `65536`，单题超时 `10,800` 秒。提交脚本沿用 `task-1` 的幂等 `abra submit <固定UUID>` + 提交前落盘 `receipt.json` + 文件锁机制（原始提交体省略 `config`，不使用随机生成 UUID 的 `examples/deepseek/run.py` 作为分批调度入口）。
2. **小批贯通。** 三列各取第 1 题（共 3 题），以并发 1 按正式配置运行，验收样本计入各自分母。核对 Suwen 服务端接受 `maxTokens=65536`（若服务端硬限报错则退回支持上限并更新配置）、AIME 整数判分、HMMT 表达式判分、GPQA 选项顺序与行尾 `Answer: $LETTER` 提取，以及工具分类与双口径计分链。[回答与轨迹查看](../../docs/view-rollout-trajectory.md)
3. **估算与扩量。** 3 题小批验收通过后，余下 **258 题**先按小批实测 token、耗时与截断率分批提交，每批最多 64 题，生成总并发最多 16。每次在 `eval-pre` 提交前保存批次清单、配置哈希及固定 Run ID。[登录说明](../../docs/abra-login.md) · [CLI 参数](../../docs/cli-guide.md)
4. **回收与补跑。** 仅对确认的平台故障在核实 cleanup 后补跑原样本；提交状态不明时先用原 UUID 查 `abra status`。模型已生成回答的样本保留首次有效结果，答错、拒答、提取失败和 `stopReason == "length"` 长度截断均如实留档计分，不因模型失分重采。[轨迹定位](../../docs/view-rollout-trajectory.md)

## 出榜与追加模型

执行后在本任务 `report.md` 维护一行一模型、三列成绩的主榜：单元格默认展示**闭卷防污染分**（正确率及“答对数 / 固定题数”）；当某模型两套口径不一致时，同格或列注并列标出**沙盒原分**。附表固定并列列出闭卷防污染分、沙盒原分，以及计划、平台完成、`ready` 作答、提取失败（`no_extraction`）、输出截断（`length`）、基础设施失败、平均调用轮次和样本工具分布（`零工具 / 仅本地工具 / 触发外部检索`）。批次未完成时显示当前状态与覆盖数；已结束批次如仍有个别缺答，保留原分母、该题记 `0` 并标明缺口。每列抽查至少一个 case/sample 到 Session/Task 的完整计分链（GPQA 抽查仅展示题目 ID、哈希、选项字母与得分，不公开题面或回答原文），汇总由已保存的脱敏逐题判分文件离线复算。

追加模型时复用冻结题集、提示模板、默认沙盒环境、工具判定规则和评分版本，记录实际模型、生成预算与评测日期。新一届 AIME 或 HMMT 发布时另开新列，保留 `AIME 2026`、`HMMT Feb 2026` 历史列成绩。

## 首行批次记录

执行环境为 `eval-pre`，已通过账号接口核对任务 owner。提交机使用 Abra CLI 0.1.14、Node v24.22.3 和独立 Python 3.12 环境。初次提交前账号保留的 24 个 Run 均已结束。冻结清单覆盖全部 261 个输入哈希，GPQA 原 CSV 的 SHA-256 为 `41d1213cd7a4998605a26c2798500652572007161b3a92817ba46b35befcd305`。全部 261 题均已提交，各批复用样例模型配置，单题 10,800 秒，批次 deadline 为并发波数乘以单题超时再加 3,600 秒。[冻结清单](../../abra-experiments/task-2-math-knowledge/manifest.json) · [评分器自检](../../abra-experiments/task-2-math-knowledge/grader-checks.json)

小批三列各 1 题，实际输入 token 依次为 6,245、6,147、6,211，输出为 522、515、301，执行时间约 3.04、2.89、2.83 秒，3/3 正常停止。Run profile 中输出上限为 65,536，三题均有非空 thinking 和可提取的正确答案。数学余下 61 题合为一批，GPQA 余下 197 题按 64、64、64、4、1 题拆分（第 5 批单跑第 75 题以保持前 4 批历史回执不变），各批共享 16 个 case/sample 生成名额。并发按平台样本占位统计，沙盒内部的子任务调用保留在样本轨迹中。数学批只剩 2 道未完成题时，GPQA 第 1 批以并发 14 启动。每次提交在同一文件锁下核对平台已完成的 case/sample 和所有在途批次的最大剩余名额。GPQA 第 4 批先使用空余的 2 个名额提交，故早于第 3 批启动。[小批验收](../../abra-experiments/task-2-math-knowledge/results/pilot.verified.json)

| 批次 | 题数 / 并发 | 提交时间（北京时间） | Run ID 与回执 | 平台完成 / ready |
|---|---:|---|---|---:|
| 三列首题 | 3 / 1 | 11-30 21:53 | [e3ce6747-e143-4d88-bd17-7c8786564894](../../abra-experiments/task-2-math-knowledge/results/pilot.receipt.json) | 3 / 3 |
| 数学余题 | 61 / 16 | 11-30 21:56 | [a2e20c1c-dc6b-449e-ae8b-d4db865f1215](../../abra-experiments/task-2-math-knowledge/results/math.receipt.json) | 61 / 61 |
| GPQA 第 1 批 | 64 / 14 | 11-30 22:07 | [3a8b9f78-2e71-4fcf-892c-d1b42b5af572](../../abra-experiments/task-2-math-knowledge/results/gpqa-1.receipt.json) | 64 / 64 |
| GPQA 第 2 批 | 64 / 12 | 11-30 22:14 | [fdf58146-b135-450a-8cb5-ea9ff96edae3](../../abra-experiments/task-2-math-knowledge/results/gpqa-2.receipt.json) | 64 / 64 |
| GPQA 第 3 批 | 64 / 12 | 11-30 22:30 | [00130f38-c184-479d-ab37-6cbf236e9888](../../abra-experiments/task-2-math-knowledge/results/gpqa-3.receipt.json) | 64 / 64 |
| GPQA 第 4 批 | 4 / 2 | 11-30 22:19 | [df69c421-7aa9-4f3e-aa4b-d1938cdff747](../../abra-experiments/task-2-math-knowledge/results/gpqa-4.receipt.json) | 4 / 4 |
| GPQA 第 5 批 | 1 / 1 | 12-02 13:59 | [b690521f-cd88-4c86-86f1-7d365f69e910](../../abra-experiments/task-2-math-knowledge/results/gpqa-5.receipt.json) | 1 / 1 |

各批均已收尾，Run 级终态为 COMPLETED。每批清理状态均为 completed。按平台 runMs 汇总全部 261 个样本，单题执行时间中位数为 26.8 秒，P95 为 638.6 秒，最长为 4976.1 秒。题目与回答的完整性逐题核对。汇总及限制见[首行评测报告](report.md)。

## 本次复算

在项目根目录执行下列命令可从脱敏逐题结果重新计算三列分数与覆盖数。该步骤只依赖 Python 标准库。

```bash
cd abra-experiments/task-2-math-knowledge
python3 summarize.py
```

数学评分加载器保留固定版 MathArena 的 `extract_and_grade` 函数体、解析器与答案映射，加载时跳过仅用于 Lean 竞赛和哈希答案的两个导入。simple-evals 模板与正则直接取自锁定源码。前导零、无答案框的整数、等价及不等价的分式或根式均有离线自检记录。

从固定版本重新准备数据时，在实验目录运行以下命令。GPQA 明文和原始回答仅保存在 `.private/task-2-math-knowledge/` 受限目录中。核对固定快照、CSV 哈希和自检后，即可从已保存的首次回答重做全部判分。

```bash
venv_dir="${XDG_CACHE_HOME:-$HOME/.cache}/abra-leaderboard-official/venv"
python3.12 -m venv "$venv_dir"
"$venv_dir/bin/pip" install -r requirements.txt
"$venv_dir/bin/python" -B sources.py
"$venv_dir/bin/python" -B protocol.py
for batch in pilot math gpqa-1 gpqa-2 gpqa-3 gpqa-4 gpqa-5; do
  "$venv_dir/bin/python" -B score.py "$batch" || exit 1
done
"$venv_dir/bin/python" -B score.py assemble
python3 summarize.py
```

如需从 AgenticFS 再取回答，先用 `run.py collect <批次>` 核对旧 Run，再用 `recover.py <批次>` 读取该 owner 的 Session 和 Task。脚本 `run.py launch <批次>` 在同一目录复用已保存的 UUID；因 `run.py` 与 `../task-1-easy-bench/run.py` 已由下方校验清单锁定文件哈希，而原 `.private/suwen.key` 已合并迁入 `.private/llm/deepseek-v41-flash-1017-public.env` 的 `token` 字段，离线 `score.py` / `summarize.py` 无需密钥，如需重跑 `launch` 可提取该 `token` 为 `0600` 单行文件并通过 `SUWEN_API_KEY_FILE` 传入。每个回执保存实际用例顺序、并发、生成预算、镜像及配置哈希。

在实验目录执行 `sha256sum -c results/checksums.sha256` 可核对评分代码、冻结输入、七批回执及输出的文件版本。[校验清单](../../abra-experiments/task-2-math-knowledge/results/checksums.sha256)
