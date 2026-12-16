# 通用训练轨迹交付 SOP

适用于把 `eval-pre` 已验收的多批轨迹整理成训练集。交付时复用各批最终生效的训练索引，不重新采集、判分或筛选。训练同事可以直接读 Parquet，也可以只取索引，在有权限的机器上查 AgenticFS 原件。

## 1. 确定版本和交付目录

| 用途 | 路径 |
| --- | --- |
| 受限暂存 | `.data/processed/<任务目录名>/<版本>/` |
| 正式目录 | `/SPXvePFS/users/wndai/general-rollout-traj/<版本>/` |
| 共享目录 | `/SPXvePFS/share/users/wndai/general-rollout-traj/<版本>/` |

版本用 `YYYY-MM-DD-vN`。首次交付用 `v1`，追加批次或变更训练内容时发布新快照，保留历史版本。修订说明、纠正名称或补充原件索引沿用原版本。共享时保留 `general-rollout-traj/<版本>/` 两层目录。

正式目录和共享目录只放 `part-*.parquet`、`agenticfs-index.jsonl` 和 `README.md`。脚本、模板和脱敏验收结果留在对应的 `abra-experiments/<任务目录名>/`，交付范围和结论写入对应的任务文档。面向训练人员的 [收集报告](trajectory-report.md) 单独存放。

## 2. 锁定生效索引

1. 从最后一批已验收的[累计清单](../abra-experiments/task-16-general-rollout/t16-b05/checks/cumulative.json)按顺序取各批的筛选版本、正式训练索引路径和摘要，逐批核对交付凭证与独立回读记录。历史批次有修订时以清单引用为准，禁止按文件修改时间选取或合并同一批的多个版本。
2. 对照冻结的抽样清单，逐行核对批次、筛选版本、题目指纹、数据集和行号。只导出已入选、作答完整、原件与回放均验证通过的记录。复算每批及累计条数、整轨 tokens、监督 tokens 和图片数。
3. 跨批检查题目指纹、用例、消息与工具的联合摘要、训练 token 序列摘要。发现重复、缺行、顺序或统计不符时停止发布，先查清单和版本引用，不静默删行、补样或改判。

## 3. 生成交付文件

### Parquet

按清单顺序分片，分片名补零以保证按文件名排序即可恢复原序。批次大小接近时每批一个分片，使用 Zstandard 压缩。通过[训练读取器](../general-rollout/training/reader.py)恢复上下文压缩前的完整对话，逐条核对内容摘要。每行仅含四个非空字段。

| 字段 | 写入规则 |
| --- | --- |
| `id` | 使用读取器的 `fingerprint([messages, tools])`，与训练索引中的 `projection_sha256` 一致。改名、换分片或跨版本复用时保持不变。 |
| `dataset` | 与最新周报和 README 对齐的数据集名称。同一来源的不同任务或工具配置按数据集名称区分。 |
| `messages` | JSON 数组。保留原始消息和内容块顺序、对象键序、系统提示、用户输入、助手的 `reasoning_content` 与回复、`tool_calls` 和工具返回。图片保留在原位置的 `image_url` 数据 URI 中。 |
| `tools` | JSON 数组。保留完整工具定义，无工具写 `[]`。调用参数保持对象类型。 |

分类只写入 README。不要增加分词结果、监督标记、独立思考或图片、工具调用副本、评分、质检或平台元数据。

### AgenticFS 原件索引

从验收过的原件引用生成 UTF-8 JSONL，每行只含 `id`、`dataset`、`session_id`、`task_id`、`agenticfs_path`。前两项与 Parquet 同序逐行对应。最后一项指向同一环境、租户和任务 owner 下的主会话原始文件，形如 `/mnt/agenticfs/eval-pre/<租户>/<owner>/sessions/<session_id>/state/<文件名>.jsonl`。

文件名取自原件清单，不按会话 ID 猜测。当前实现要求每条轨迹对应一个主会话文件。若清单引用多个文件，先核实拼接关系，不能只取第一个。索引不含正文、图片或凭据，按受限数据管理。

### 下游 README

沿用最新汇总中的中文分类和数据集名称，用「分类」「数据集名称」两列维护唯一映射。按相同名称介绍来源和任务特点，简述采集模型、生成配置、截止日期、验证与质检标准。由回读结果生成按分类和按数据集的两张分布表。

- 两表都列条数、条数占比、整轨 tokens、监督 tokens、监督量占比和平均长度。占比分别以全量条数和全量监督 tokens 为分母，平均长度为本组整轨 tokens 除以本组条数。
- 说明嵌套字段、思考、工具和图片的读法，给出能直接运行的流式读取示例及单独查原件的方法。内部任务编号、平台操作、模板验收过程和文件摘要留在项目内。

## 4. 导出和全量验收

以下为[十批交付](../abra-tasks/task-16-general-rollout/plan.md#十批正式训练集补充交付)实测入口。在仓库根目录使用 Bash。开发机使用 Python 3.12、PyArrow 24 和已缓存的 Pillow 13，分析机须能读取对应的 [AgenticFS](view-rollout-trajectory.md)。确认受限暂存目录已被 Git 忽略，目录权限为 `0700`、文件为 `0600`。全程使用版本锁，日志只输出计数、摘要和脱敏错误。

```bash
set -euo pipefail
umask 077
T=abra-experiments/task-16-general-rollout
PY="$HOME/.cache/abra-leaderboard-official/venv/bin/python"
run=(uv run --offline --no-project --python "$PY" --with pillow==13.0.0 python -B)
"${run[@]}" "$T/verify_parquet.py" --help
```

**首次发布**按下列顺序执行。示例脚本已固定 `2026-12-16-v1` 的清单、批次、名称、数量和验收记录路径。用于新快照前须依据新清单同步调整这些值、[说明模板](../abra-experiments/task-16-general-rollout/README.md.in)及验收预期，保留旧凭证。已有版本直接按第 5 节处理。

```bash
"${run[@]}" "$T/export_parquet.py"
"${run[@]}" "$T/verify_parquet.py"
"${run[@]}" "$T/verify_parquet.py" --index-only
"${run[@]}" "$T/publish_parquet.py"
```

| 步骤 | 通过条件 |
| --- | --- |
| [导出](../abra-experiments/task-16-general-rollout/export_parquet.py) | 索引和原件一致。先写临时分片，写完再改名。中断后可从相同输入续跑，已有分片也须通过全量回读。 |
| [Parquet 回读](../abra-experiments/task-16-general-rollout/verify_parquet.py) | 逐行核对四列、唯一 ID、数据集、消息顺序和内容。按调用 ID 与工具名配对，检查函数定义与参数。解码全部用户和工具图片，核对格式与数量。按数据集及全量复算统计。 |
| 训练一致性 | 编码端只接收回读的 `messages` 和 `tools`，使用[固定 K3 配置](../general-rollout/training/tokenizer.json)重新编码。逐条比对 token 序列摘要、参与损失计算的 token 范围和计数，任何差异均阻止发布。 |
| 原件核验 | `--index-only` 在分析机逐文件核对真实路径、可读性及内容摘要。当前单文件交付还要求轨迹 ID、会话 ID、任务 ID、文件路径各自唯一。 |
| [发布](../abra-experiments/task-16-general-rollout/publish_parquet.py) | [回读记录](../abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json)和[原件核验记录](../abra-experiments/task-16-general-rollout/checks/agenticfs-index.json)均与清单绑定。写入索引和 README，核对文件集合、权限和内容摘要，再在同一文件系统内将暂存目录整体移入正式位置。 |

## 5. 同版修订与共享验收

**已有版本。** 导出程序会拒绝覆盖正式目录，发布程序只校验已有目录。修订时在受限暂存区准备替换件。只改说明或补索引时逐文件确认 Parquet 未变。改数据集名称时逐行确认只有 `dataset` 按映射变化，同步索引、统计和 README，重新全量验收。核验通过后替换同版对应文件，保留原件直到两处回读通过。

**共享副本。** 将正式版本复制到授权的共享位置，先在目标文件系统暂存，校验后再发布。逐文件比较两处内容，并在共享目录运行 README 的读取示例，核对总条数和分布表。以下命令沿用第 4 节的环境，检查已发布的两个目录，并只读前两列核对索引行序。

```bash
version=2026-12-16-v1
src="/SPXvePFS/users/wndai/general-rollout-traj/$version"
dst="/SPXvePFS/share/users/wndai/general-rollout-traj/$version"
diff -qr -- "$src" "$dst"
"${run[@]}" - "$dst" <<'PY'
import json
import sys
from pathlib import Path
import pyarrow.parquet as pq

root = Path(sys.argv[1])
def keys():
    for path in sorted(root.glob("part-*.parquet")):
        with pq.ParquetFile(path) as part:
            for batch in part.iter_batches(columns=["id", "dataset"]):
                yield from batch.to_pylist()

seen = set()
with (root / "agenticfs-index.jsonl").open(encoding="utf-8") as index:
    for row, line in zip(keys(), index, strict=True):
        ref = json.loads(line)
        if row["id"] in seen or any(row[k] != ref[k] for k in row):
            raise ValueError("重复 ID 或索引行不匹配")
        seen.add(row["id"])
if not seen:
    raise ValueError("空交付目录")
print(len(seen), "条轨迹与索引逐行一致")
PY
```

**接收方访问。** 在接收方实际使用的开发机和授权身份下，分别验证能列出版本目录、读取 README、打开 Parquet 和读取索引。再在有对应 AgenticFS 挂载的机器上验证能按索引打开原件。共享盘和原件权限分开记录。只用发布账号通过时，明确标注接收方访问尚未验证。不要为排障放开公共目录或受限数据权限。

**交付通知。** 给出共享目录和可单独获取的索引路径、版本、文件数、磁盘占用、轨迹数、分类与数据集数、两种 token 总量、验收结果及访问条件。Git 只提交程序、模板、文档和脱敏汇总，禁止提交 Parquet、原件索引或轨迹正文。
