# Task-24 复核入口

[研究报告](../../abra-tasks/task-24-gemini-audit/report.html)使用现有原件和离线计算。公开结果仅含计数、位置、摘要、技术身份与已脱敏分类。

| 文件 | 复核内容 |
|---|---|
| [audit.json](audit.json) | pins 固定外部证据。status、flags、contexts 对账。positions 与 depth 分别统计绝对位置和末轮独立推理。compact 为 11 次切点，channels 为可见正文，mix 为权重反事实，examples 可按投影摘要前缀找 Session 和 Task |
| [contrasts.json](contrasts.json) | teacher 为同来源对照，paired 为三路同题与增额对照，actions 为压缩前相同调用数。kd 指原版 1214。开头 hits 的两位依次是原版、GenV1，1 表示命中。outcomes 两位同序，1 表示答对。窗口 any 和 median 顺序为评分揣测、停顿、带叹号停顿、重启、收尾 |
| [review.csv](review.csv) | 256 条复核并集，非拒收清单。以 id 在原交付索引定位。分片、行从 0 计，轮、调用、判词区段从 1 计。post_compact_turns 含截断前全部后续轮。末轮被裁时 last_thought400k 留空。visible 为带前言的工具轮或至少 8,192 token 的末答。new_route_extra_hits 只记加上可见文字后新触发的增量 |
| [Task-21 参考核验](../task-21-genv1-regression/README.md) | 1214 资产、加载器指纹、三路判分、逐列样本和轨迹来源。旧版脚本以本目录首次提交所在 Git 树的版本为准 |

## 执行环境

从仓库根目录运行。依赖原交付、Task-16 十批封存材料、[Task-21 工作区复现](../task-21-genv1-regression/README.md#工作区复现)生成的同版 derived 及 results.sha256、1214 只读资产和原 owner 的分析机访问。使用工作区现有 Python 3.12 及额外依赖，保留 assert。所有远端调用都是原位文件读取与计算，不需要模型服务、容器或平台作业。

```bash
umask 077
export PYTHONDONTWRITEBYTECODE=1 TOKENIZERS_PARALLELISM=false RAYON_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
X=abra-experiments/task-24-gemini-audit
A=abra-experiments/task-21-genv1-regression
export PYTHONPATH="$PWD/general-rollout:$PWD/.local/omni/main-extra:$PWD/.local/omni/search-env/lib/python3.12/site-packages:$PWD/$A:$PWD/abra-experiments/task-16-general-rollout:$PWD/$X"
p=$PWD/.local/general-rollout/omni/py312/bin/python
for f in test_audit audit corpus repair verdicts language overlap measure contrast24; do
    "$p" "$X/$f.py" || exit 1
done
git diff --exit-code HEAD -- "$X/audit.json" "$X/contrasts.json" "$X/review.csv"
```

- [audit.py](audit.py) 将源记录分成 36 组，最多 3 路。分析机执行 [raw.py](raw.py)，固定源文件及消息投影，逐轮复查历史与 1214 编码。[corpus.py](corpus.py) 两遍流读原分片，核对结构、内容摘要、重复和可见部分。工具前言单独分词，受连接处切词影响，不与整体标签数相加。
- [repair.py](repair.py) 对 11 条有压缩事件的原件执行内存重切，比较每轮目标序列，输出段长与指纹。只适用于本次单切点、无图且保留完整轮的记录。
- [verdicts.py](verdicts.py) 复原判决与视窗，验证归档请求摘要，另读取 875 条筛前对照。[language.py](language.py) 对评测原件读 3 × 1,463 和 534 份增额归档。只返回计数。评分揣测需英文评分主体与推测词在同句相距至多 60 字符。固定窗口用 Unicode 字符，两端比较要求互不重叠。该口径与 channels 中不要求标点的 wait 计数不同。
- [overlap.py](overlap.py) 绑定 2,679 对评测首轮上下文，只比较用户文本规范化摘要、128 字符窗口摘要及用户图片字节摘要。评测步长 64，训练步长 1，连续相同至少 191 字符必含一个对齐窗口。
- [measure.py](measure.py) 与 [contrast24.py](contrast24.py) 是汇总入口。有同版本地 cache 时只运行这两步。若改变代码或来源，先将原 cache 移至受保护的独立位置，避免复用已完成的编号组及分路文件。汇总前核对 pins，Task-21 后续重算如改变原证据，应在隔离副本中按旧版复现。cache 不入库。
- [test_audit.py](test_audit.py) 使用人工构造样例核验查重召回、视窗去重、缺失返回、参数类型、截断位置、词距及指纹故障。只更新排版时，在相同环境运行 `"$p" "$X/render.py"`，不访问原始数据。

归档哈希相同只核验证据身份。旧版判分的边界沿用原报告，不发起新判决。绝对位置按单条 1214 序列、从零开始统计。截断点没有穿过任一助手目标区间，程序对这一条件做了断言。mix 的权重均在全库重新归一，未模拟训练步或梯度。
