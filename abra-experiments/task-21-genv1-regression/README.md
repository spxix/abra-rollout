# Task-21　GenV1 配对归因与训练侧核验

[diagnosis.html](../../abra-tasks/task-21-genv1-regression/diagnosis.html) 是独立可读的研究报告。按三方行为、具体分歧、教师监督、400K 适配和下一轮训练组织。[技术记录](../../abra-tasks/task-21-genv1-regression/report.md)保留统计口径和反例。网页中的证据链接使用仓库相对路径。[原始发布表](../../abra-tasks/task-20-deepseek-1214-genv1/summary.html)沿用 Task-20。

主对照为原版 DeepSeek V4.1 Flash 1214。沿用 Task-17 的服务字段，`kd` 对应主对照，`suwen` 对应同一模型在 Suwen 服务上的结果。

| 文件 | 内容 |
|---|---|
| [scores.csv](scores.csv) | 11 项原始得分、Suwen 实际分母、GenV1 对原版 1214 的同题输赢与净差、百分点、原始和校正 p 值、双方正常交付子集 |
| [cases.csv](cases.csv) | 四列逐项抽查 44 行、案例 234 行、256K 复测逐项抽查 18 行与案例 6 行，`followup` 组另有 9 道同题在原版 1214、GenV1 默认及四个干预组的 54 行。按 case 摘要前八位及分组、模型查找 sample、Run、Session、Task 和归档摘要。不同分组可能引用同一条轨迹 |
| [findings.json](findings.json) | 256K 增额、教师原件与交付、Pi 合成检查、五组压缩与提交结果、同题对照和测试重复漏项。`variants` 先列默认，再列四组干预。`cases` 的非空摘要样例依次为结局、调用、压缩、完全重读 |
| [results.sha256](results.sha256) | 三份本机明细及新增脱敏汇总的校验值，按下文重建后在本目录执行 `sha256sum -c results.sha256` 核对 |
| `pairs.json`（本地） | 四列成绩、缺测和输出计量、双向分差、终止原因、配对检验、首轮协议 |
| `mechanisms.json`（本地） | `contrasts` 的互斥题组、HLE 匹配、数学长解与工具分解，`style` 的同长度对照，`phases` 的修改前后监督、压缩与工具通道，`budget` 的 256K 重采分组，各基准独立复核 |
| `audit.json`（本地） | `columns` 逐项逐列抽查，`examples` 按 case 摘要前八位定位，`editing` 记录同一批软件示例的阶段，`budget_columns` 按复测项目抽查，`budget_examples` 绑定六份新答卷。身份由 Run、Session、Task 和 sample 共同确定 |
| [delivery.json](delivery.json) | `selection` 回读 10,000 条入选阶段和 7,944 条质检判决，`file_order` 检查原顺序与两种混排，`domains` 给出 16 个来源的 1214 重编码、K3 对照和监督占比，`total.cuts.400000` 为已确认训练长度的参考计算，`final_positions` 区分整轨位置和单轮思考深度 |
| [loader_reference.json](loader_reference.json) | 12 条定向样例、全量位置摘要、模型资产哈希。键为交付 Parquet 的 `id`，不含消息或 token 序列 |

复查机制时，`contrasts.token_cost` 在同一输出上替换分词器，`contrasts.notation` 将数学思考的 1214 计量拆成单字符 ASCII 和其余 token。`math.prefixes` 包含分段判分和错配对照，`math.anchors` 检查整段候选与原版合格答案末框的字面匹配，`math.at_signals` 逐个判分提示处的候选。`math.teacher_candidates` 与 `math.student_candidates` 用相同候选读取规则核对能否逐字还原已接受末答。`budget.replay.prior` 把原轨迹中的候选命中与新作答交叉。`deepswe.after_turn.reads` 检查上下文压缩前后重复读取，`ifbench.instruction_transfer` 在实际交付示范上比较不同检查器，`ifbench.gap_replay` 只改动空白边界重放指定规则。

## 给训练团队的最小核验

[loader_gate.py](loader_gate.py) 与 [ablation.py](ablation.py) 的对比、权重计算只依赖 Python 3.10 以上标准库。将这两个脚本和 `loader_reference.json`、`delivery.json` 放在同一目录。参考路径用 1214 的 thinking 模式、显式 max、保留历史思考及全部工具声明、无生成引导尾巴。参数保留对象，按 1214 的图像网格展开图像占位。标签从每个助手的 `<think>` **之后**开始，含 `</think>`、正文或调用及该轮 EOS。模型资产指纹见参考文件。目的是检查转换是否与该假设一致，真实配方可有意偏离。

1. 在真实 loader 读出单行后，截断、填充、打包和损失重加权前，对 12 个指定 `id` 调用 `loader_gate.fingerprint(input_ids, loss_mask)`。传入一维完整序列和正值表示监督的掩码。若训练框架的第 i 个掩码表示预测第 i+1 个 token，用 `next_token=True`，掩码可少一个位置，或同长且末位为零。不要传原始 token 标签充当掩码。若视觉输入另行注入，先在同一位置投影到参考定义的等长图像槽。
2. 在训练环境内只保留 `{id: fingerprint结果}` 的 JSON 映射。用 `python loader_gate.py --check 指纹文件` 检查定向样例。用 `--check-all` 比对全部 7,146 条，程序按 `id` 排序计算字段摘要，完整性与文件顺序无关。不同返回非零，输出差异字段，不输出原序列。`--generate` 仅供本工作区根据封存数据重建，不能用待测 loader 覆盖参考。
3. `ids_sha256` 不同先对模板、档位、工具、图像和特殊符。输入相同而 `spans_sha256` 或 `targets_sha256` 不同则对位移、掩码与末轮。若是有意设计，分别记录改动前后的域权重、完整末答和 EOS 保留率。打包后还要确认样本间注意力和下一 token 标签不串行。该程序检查单条位置，不验证打包内核或图像像素。
4. `python ablation.py` 输出六种方案的离线权重。`--alpha 0.25 --write weights.json` 写入新文件，已存在会拒绝覆盖。`design(snapshot)` 以 `delivery.json` 为输入，`spans(turns, domain)` 接受每个助手的三元组和对应方案的 `domains[来源]`。三元组是首个监督位置、思考结束符位置、EOS 后一位，均从 0 开始。返回的区间左闭右开，应用于目标位置，工具轮和最终正文分开。打包、过滤或重复采样后须按实际入训计量重新计算，避免在每个样本上再次归一化抵消域配比。

### 在训练进程内复用区间

指纹符合预期后，以下代码把交付分片的原始 `dataset` 名称映射到方案中的来源。输入仍是完整的单行，掩码须保持所有应监督位置为正值。无论输入掩码是否已错开一位，返回区间坐标始终位于目标 token 上。

```python
import json
from pathlib import Path

import ablation
import loader_gate

snapshot = json.loads(Path("delivery.json").read_text())
arm = ablation.design(snapshot)["answer_only"]

def row_weights(dataset, input_ids, loss_mask, *, next_token=False):
    turns = loader_gate.verified_turns(input_ids, loss_mask, next_token=next_token)
    key = snapshot["dataset_to_domain"][dataset]
    return list(ablation.spans(turns, arm["domains"][key]))
```

每个返回项依次给出起点、终点和权重。应用时非监督位置保持零。若损失在预测位置而非目标位置上加权，区间两端各减一，并在每个样本边界重新对齐。`verified_turns` 检查缺少整轮、边界无效和末轮未闭合等局部错误。整条内容被替换或消失依赖前面的全量核对。

### 对照训练与判读

若能重放真实配方，先固定原版 1214、原配方早期和末次检查点，核实服务、采样和实际数据路径一致。下面六组是同一交付包在无截断、每个目标 token 等权时的参考实验设计，字母与 Task-21 报告对应。若真实权重不同，按真实分母重算。不要把参考方案当作本次训练事实。

| 名称 | 单独要看的变化 |
|---|---|
| A `token_reference` | 维持原目标权重 |
| B `answer_only` | 域内让思考相对末答权重变为 1∶4，保持工具与标记不变 |
| E `terminal_boundary` | 只将最后一次思考结束符权重升到 4，增量从同域思考扣除 |
| C `domain_only` | SWE-Rebench 与 TMax 合计占比从 49.20% 调为 17.69% |
| D `joint` | 将 B 与 C 结合，检查两种调整有无相互作用 |
| `blanket_discount` | 对所有思考直接降权再域内归一的混杂对照，工具权重占比也会升至 32.55% |

先试 A、B、E。统一起点、行序、预算和学习率，在独立于训练及原评测的验证集上看同题正确数、截断、正常交卷后答错、既有长解保留和软件独立测试。若只减少截断却没有增加正确数，先补可验证的长解和纠错轨迹。若工具轮仍多，再做 C、D。不要把每行重新归一化后的权重与这里的总目标占比混用。

### 行级混排核验

只需读取十个原分片的 `id` 列。下面的 `ids` 是按原文件名及行序拼接的字符串列表。返回的是从 0 开始的扁平行号，原文件和目标内容保持不变。示例固定第一轮并核对输入和输出索引的摘要。省略种子时按内容摘要排序，复现报告中的打散对照。两种排列在每 32 条的 223 个完整组中，单组数据来源数中位数均为 11，原文件顺序为 2。

```python
import json
from pathlib import Path

from ablation import mix_indices
from loader_gate import stable

reference = json.loads(Path("delivery.json").read_text())["file_order"]
assert stable(ids) == reference["input_ids_sha256"]
order = mix_indices(ids, seed=1214, epoch=0)
assert stable(order) == reference["seed1214_epoch0_sha256"]
```

分布式读取应在按进程分配之前确定全局行序，后续轮次改变 `epoch`，同组消融共用行序。真实分桶、打包、丢尾后再按更新步核对来源与目标量。混排实验只改变顺序，不能消除长样本本身的权重。

### 建议回传的核验结果

请记录本次训练实际使用的初始化与检查点、数据版本、模板与分词器版本、思考档位和有意修改的字段。先给出定向样例与全量检查的差异字段，再按来源汇总打包前后行数、监督位置数、末答与 EOS 保留率、思考和工具的有效权重、更新步数和学习率。若有损失归一化或抽样，请同时注明实际分母和重复次数。只需回传这些摘要，不传题面、回答、逐条 token 或凭据。

## 工作区复现

在仓库根目录、原 eval-pre owner 和获授权的分析机环境执行。需要原始归档、Task-16 交付包及其封存验收、Task-17 至 Task-20 批次、Task-20 单次输出 256K 的独立补测与复判、1214 本地模型资产和原评分器环境。`remote.py` 锁定模型文件、分词器二进制、模板库和两个 Pi 日志读取器。只读原始输入，无新作答、裁判、云资源或评测状态变更。原始轨迹在分析机就地解析，评分数据仅在受权进程内传递。使用单线程内核及 2–3 个轻量工作进程。`derived/` 是 Git 忽略的可再生成缓存。

`phases.py` 复用 Task-16 已锁定的教师原件与交付投影，按执行阶段分别核对 K3 和 1214。`resample.py` 读取 Task-20 [复测结果](../task-20-deepseek-1214-genv1/budget-256k/comparison.json)与复判归档，校验样本全集、身份、请求和得分。它只将复测用作独立证据，不替换任何成绩。若在复测判分完成前用 `--partial` 缓存现有摘要，需在正式复判后运行无参数版本核对并生成复核结果。

[compact.py](compact.py) 在原件所在机器上复核教师事件、投影、评测摘要、下一请求及重读，按来源生成仅供本地分析的缓存。依赖已封存的 Task-22 运行目录、判分与 `derived/<组名>/samples.json`。只读沿用这些记录，缺失时不发起评测。[synthesis.py](synthesis.py) 交叉核对正式汇总、会话归档与独立测试哈希，读取同级 AbraNext 仓库、冻结提交及本机 npm 完整性缓存，用 Node 24 执行[合成检查](check_compact.mjs)。无外部模型请求。

```bash
set -euo pipefail
umask 077
export PYTHONDONTWRITEBYTECODE=1 TOKENIZERS_PARALLELISM=false
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1
export PYTHONPATH="$PWD/general-rollout:$PWD/.local/omni/main-extra:$PWD/.local/omni/search-env/lib/python3.12/site-packages"
py="$PWD/.local/general-rollout/omni/py312/bin/python"
x=abra-experiments/task-21-genv1-regression
"$py" "$x/evidence.py" --final
"$py" "$x/traces.py"
"$py" "$x/delivery.py" --smoke
"$py" "$x/delivery.py"
"$py" "$x/contract.py" --smoke
"$py" "$x/contract.py"
"$py" "$x/signals.py" --train
"$py" "$x/signals.py" --density
"$py" "$x/mixture.py"
"$py" "$x/loader_gate.py" --generate
"$py" "$x/ablation.py"
for mode in prompts schema stops; do "$py" "$x/protocol.py" --mode "$mode"; done
"$py" "$x/protocol.py" --mode markers --workers 1
"$py" "$x/protocol.py" --mode channels --workers 1
"$py" "$x/protocol.py" --mode k3 --workers 1 --smoke
"$py" "$x/protocol.py" --mode k3 --workers 1
"$py" "$x/probes.py"
"$py" "$x/closure.py"
"$py" "$x/closure.py" prefix
"$py" "$x/closure.py" anchors
"$py" "$x/closure.py" signaled
"$py" "$x/validation.py" --lanes genv1 kd genbio
"$py" "$x/validation.py" --transfer
"$py" "$x/validation.py" --gaps
"$py" "$x/judgment.py"
"$py" "$x/answers.py"
"$py" "$x/rubrics.py"
"$py" "$x/execution.py"
"$py" "$x/trail.py"
"$py" "$x/phases.py"
"$py" "$x/closure.py" teacher student
"$py" "$x/resample.py"
"$py" "$x/paired.py" --final
"$py" "$x/mechanisms.py" --final
"$py" "$x/compact.py" teacher kd genbio genv1 200k 380k high medium
"$py" "$x/synthesis.py" --refresh
"$py" "$x/presentation.py" --final
"$py" "$x/test_analysis.py"
```

已有完整同版缓存时，依次运行 `synthesis.py`、`presentation.py`、`test_analysis.py` 即可对照发布内容，不加写入参数。判分探针只回放原回答及诊断变体，个别候选判分异常单列。原生 Pi 复核的抽样按 `trail.py` 内固定摘要。更改测量逻辑后须在独立的空缓存中重新生成相应部分。`presentation.py --final` 保留网页正文，重建 25 张图表、两份 CSV 索引和本地明细校验值。复核既有发布时，先在本目录执行 `sha256sum -c results.sha256`，再直接运行 `presentation.py` 对比网页与索引，确认需要更新发布时才加 `--final`。网页不需服务器或外部脚本。

## 训练侧复核包

以下命令在本实验目录内生成 `loader-kit.zip`，适合交给有交付数据访问权的训练同事。包内只有两份脚本、两份脱敏 JSON 和操作说明。无题面、回答、图像、逐条 token 或服务身份。生成物不重复入库。

```bash
python3 - <<'PY'
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

guide = Path("README.md").read_text().split("## 给训练团队的最小核验\n", 1)[1]
guide = "# DeepSeek 1214 训练数据复核 · 2026-12-16-v1\n" + guide.split("## 工作区复现\n", 1)[0]
files = {p: Path(p).read_bytes() for p in ("loader_gate.py", "ablation.py", "loader_reference.json", "delivery.json")}
with ZipFile("loader-kit.zip", "x") as z:
    for name, data in {**files, "README.md": guide.encode()}.items():
        z.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
PY
```
