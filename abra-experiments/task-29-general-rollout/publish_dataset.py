"""Publish immutable verified shards and a matching mask index to both approved roots."""

from collections import Counter, defaultdict
from pathlib import Path
import os, shutil, sys, subprocess, traceback
import delivery as d
from core.files import write, freeze, sha, read
from publish_parquet import check as exact
from export_parquet import need

SHARED = Path("/SPXvePFS/share/users/wndai/general-rollout-traj/legacy")
EXAMPLE = """import json
from pathlib import Path
import pyarrow.parquet as pq

def rows(root):
    for file in sorted(root.glob("part-*.parquet")):
        with pq.ParquetFile(file) as pf:
            for chunk in pf.iter_batches(batch_size=16):
                yield from chunk.to_pylist()

def segments(root=Path(".")):
    with (root / "segments.jsonl").open() as index:
        for row, line in zip(rows(root), index, strict=True):
            m = json.loads(line)
            assert m["id"] == row["id"]
            messages = json.loads(row["messages"])
            tools = json.loads(row["tools"])
            skip = m["target_start"] - m["retained_from"]
            count = sum(x["role"] == "assistant" for x in messages)
            assert 0 <= skip < count == m["target_end"] - m["retained_from"]
            yield messages, tools, skip, m["original_id"]

print(sum(1 for _ in segments()), "段")"""


CHECKS = d.HERE / "checks"
MEASUREMENTS = CHECKS / "flash-1214.json"
REVISIONS = CHECKS / "readme-1214.json"


def current(release):
    # The historical README amendment only applies to pre-correction receipts.
    proof = CHECKS / (release + ".json")
    if proof.is_file() and "corrected" in read(proof):
        return None
    if not REVISIONS.exists():
        return None
    revision = read(REVISIONS)
    item = revision["versions"].get(release)
    if item is None:
        return None
    need(sha(MEASUREMENTS.read_bytes()) == revision["measurements"])
    path = CHECKS / (release + "-published.json")
    need(sha(path.read_bytes()) == item["publication"])
    original = read(path)
    need(original["verified"]["README.md"] == item["original_readme"])
    revised = dict(original)
    revised["bytes"] = item["bytes"]
    revised["verified"] = {**original["verified"], "README.md": item["readme"]}
    return original, revised


def check(folder, expected):
    """Only the approved README revision may differ from a publication receipt."""
    if folder.parent in (d.old.BASE, SHARED):
        pair = current(folder.name)
        if pair:
            original, revised = pair
            need(expected in (original["verified"], revised["verified"]))
            expected = revised["verified"]
            need(sum(p.stat().st_size for p in folder.iterdir()) == revised["bytes"])
    exact(folder, expected)


def refresh():
    """Stage both copies, retain the sealed originals and verify before signing."""
    # Import this task’s modules ahead of the legacy export helpers.
    sys.path.insert(0, str(d.HERE))
    import versions as v

    data = read(MEASUREMENTS)
    need(data["model"] == "deepseek-v4.1-flash" and data["revision"] == "1214")
    old = read(CHECKS / "versions.json")["versions"]
    need(set(old) == set(data["versions"]) == {v.V1, v.V2, v.V3})
    backups = d.PRIVATE / "published-docs"
    backups.mkdir(mode=0o700, exist_ok=True)
    d.protected(backups, 0o700)
    jobs = []
    ledger = {}
    for release in old:
        sealed = CHECKS / (release + "-published.json")
        need(old[release]["published"] == sha(sealed.read_bytes()))
        original = read(sealed)
        need(original["original"] == d.original())
        proof = read(CHECKS / (release + ".json"))
        need(
            proof["hashes"]
            == {k: h for k, h in original["verified"].items() if k != "README.md"}
        )
        backup = backups / (release + ".md")
        if not backup.exists():
            for base in (d.old.BASE, SHARED):
                exact(base / release, original["verified"])
            write(backup, (d.old.BASE / release / "README.md").read_bytes())
        d.protected(backup, 0o600)
        need(sha(backup.read_bytes()) == original["verified"]["README.md"])
        if release == v.V1:
            document = old_doc(proof)
        else:
            desc = backup.read_text().split("\n\n", 2)[2].split("\n\n## 分段与损失")[0]
            document = doc(proof, v.DOMAIN, d.names, desc)
            if release == v.V3:
                document = document.replace(
                    "每个分片对应一批。".encode(),
                    "每个分片混合两版对应批次的入选原轨。".encode(),
                )
        need(EXAMPLE.encode() in document)
        expected = {**proof["hashes"], "README.md": sha(document)}
        size = original["bytes"] - backup.stat().st_size + len(document)
        for base in (d.old.BASE, SHARED):
            d.protected(base, 0o700)
            folder = base / release
            dst = folder / "README.md"
            d.protected(dst, 0o600)
            staged = base / ("." + release + "-readme-1214")
            before = dst.read_bytes()
            exact(folder, expected if before == document else original["verified"])
            write(staged, document)
            d.protected(staged, 0o600)
            need(sha(staged.read_bytes()) == expected["README.md"])
            jobs.append((folder, staged, before, expected, size))
        ledger[release] = dict(
            publication=sha(sealed.read_bytes()),
            original_readme=sha(backup.read_bytes()),
            readme=sha(document),
            bytes=size,
            unchanged=proof["hashes"],
            example_segments=proof["totals"]["segments"],
        )
    changed = []
    try:
        for folder, staged, before, expected, size in jobs:
            dst = folder / "README.md"
            need(dst.read_bytes() == before)
            if before != staged.read_bytes():
                os.replace(staged, dst)
                changed.append((dst, before))
            else:
                staged.unlink()
            exact(folder, expected)
            need(sum(p.stat().st_size for p in folder.iterdir()) == size)
            if folder.parent == SHARED:
                result = subprocess.check_output(
                    [sys.executable, "-B", "-c", EXAMPLE],
                    cwd=folder,
                    stderr=subprocess.DEVNULL,
                )
                need(
                    result.decode().strip()
                    == str(ledger[folder.name]["example_segments"]) + " 段"
                )
        freeze(
            REVISIONS,
            dict(measurements=sha(MEASUREMENTS.read_bytes()), versions=ledger),
        )
    except BaseException:
        for dst, before in reversed(changed):
            write(dst, before, replace=True)
        raise
    for release in old:
        v.validate_release(release)
        print(release, ledger[release]["bytes"], ledger[release]["example_segments"])


def doc(proof, mapping, names, description):
    total = proof["totals"]
    sources = proof["sources"]
    note = "原始发布验收"
    if MEASUREMENTS.exists() and "corrected" not in proof:
        view = read(MEASUREMENTS)
        item = view["versions"].get(proof["version"])
        if item:
            need(
                item["input"]
                == sha((CHECKS / (proof["version"] + ".json")).read_bytes())
            )
            need(proof == read(CHECKS / (proof["version"] + ".json")))
            need(view["model"] == "deepseek-v4.1-flash" and view["revision"] == "1214")
            note = "`deepseek-v4.1-flash` 1214 版参考模板（保留思考，`reasoning_effort=max`）"
            total = item["totals"]
            sources = item["sources"]
            description = description.replace(
                "目标约 80M 有效监督 tokens。",
                "原始抽样预算约 80M 有效监督 tokens。本表按 1214 版重新计量，样本清单保持不变。",
            )
            description += f"\n\n独立段最长 {item['max_segment']:,} tokens。"
            if item["over_400k"]:
                description += f"共有 {item['over_400k']} 段超过 400,000 tokens。按该长度右裁会少 {total.get('truncated', 0):,} 个目标。表中保留完整序列。"
    groups = defaultdict(Counter)
    for k, r in sources.items():
        groups[mapping[k]].update(r)

    def table(title, items):
        out = [
            f"| {title} | 条数 | 条数占比 | 段数 | 整轨 tokens | 监督 tokens | 监督量占比 | 平均长度 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for label, v in [*items, ("合计", total)]:
            n = v["tracks"]
            s = v["supervision_tokens"]
            l = v["full_tokens"]
            out.append(
                f"| {label} | {n:,} | {n / total['tracks']:.2%} | {v['segments']:,} | {l:,} | {s:,} | {s / total['supervision_tokens']:.2%} | {l / n:,.1f} |"
            )
        return "\n".join(out)

    labels = "\n".join(
        f"| {cat} | {'、'.join(names[k] for k in sources if mapping[k] == cat)} |"
        for cat in groups
    )
    return f"""# 通用监督微调轨迹 · {proof["version"]}

**共 {total["tracks"]:,} 条轨迹、{total["segments"]:,} 个独立训练段。读取 Parquet 时必须同步读取 [分段索引](segments.jsonl)。** 每段独立编码、位置从零开始，禁止跨段拼接注意力。按 {note} 计算，全部输入及输出共 {total["full_tokens"]:,} tokens，有效监督 {total["supervision_tokens"]:,} tokens。仅供获授权人员使用。

{description}

## 分段与损失

每个分片对应一批。按文件名、行序与分段索引逐行配对。`id` 是该段消息与工具定义的联合指纹，`dataset` 是数据集名称。`original_id` 对应 [原件索引](agenticfs-index.jsonl) 内的 `id`，各段共享同一原件。单独查原件时，按此标识或数据集筛选原件索引，在有权限的分析机上打开 `agenticfs_path`。可用 `session_id` 和 `task_id` 核对归属。

`segment` 和原助手轮次从零起算。每段可见的助手轮范围为 `[retained_from, target_end)`，其中 `[target_start, target_end)` 计损。压缩前一段可能以工具反馈结尾。后段保留摘要和教师实际重看的消息。只对本段新增的助手推理、调用、正文和结束标记计损。忽略分段索引会重复监督。按轮次重新计算 token 边界，勿直接沿用历史编码的 `position`、`original_position`。工具反馈结尾的段不保留下一轮待生成的助手起始标记。

`messages` 依序保存系统、用户、助手和工具消息。允许多轮用户输入。助手的 `reasoning_content` 是可见思考，`content` 是正文。`tool_calls` 中的参数保留对象结构。按 `tool_call_id` 和名称配对工具返回。`tools` 为完整函数定义数组。文本和图片块按原序读取，`image_url.url` 是内嵌数据 URI。用户输入、摘要、图片、工具返回和重复助手历史只作上下文。

## 流式读取

在交付目录使用 Python 3.12、PyArrow 24 运行。将每段消息与工具定义交给相同版本的参考编码器，保留图像展开之后的助手损失区间列表 `spans[skip:]`。其余位置的标签全部屏蔽。

```python
{EXAMPLE}
```

## 数据分类

| 分类 | 数据集名称 |
|---|---|
{labels}

## 数据分布

条数按原轨去重。整轨 tokens 按同一原轨各独立段长度之和计，含工具定义、摘要、重放和图片展开。平均长度以条数为分母，单位为 tokens/条。条数与监督量占比各用全库对应总量作分母。

### 按分类

{table("分类", groups.items())}

### 按数据集

{table("数据集名称", [(names[k], r) for k, r in sources.items()])}
""".encode()


def old_doc(proof):
    template = (d.old.HERE / "README.md.in").read_text()
    desc = template.split("## 采集与验证")[1].split("## 数据分类")[0].strip()
    desc = desc.replace("交付的对话保留压缩前历史", "有压缩续写时按实际请求分段")
    desc = (
        desc.split("**整轨质检**")[0]
        + "**整轨质检**　原始筛选的整轨上限"
        + desc.split("整轨上限", 1)[1]
    )
    labels = template.split("## 数据分类")[1].split("## 数据分布")[0]
    lookup = {}
    for line in labels.splitlines():
        if line.startswith("| ") and not line.startswith(("| 分类", "| ---")):
            cat, names = line.strip("| ").split(" | ")
            lookup.update(dict.fromkeys(names.split("、"), cat))
    return doc(
        proof,
        {k: lookup[v] for k, v in d.names.items() if k in proof["sources"]},
        d.names,
        "本版沿用截至 2026 年 12 月 16 日的全部入选轨迹，修正 9 条压缩续写的上下文，46 个重复助手轮仅作输入。\n\n"
        + desc,
    )


def publish(proof, document):
    release = proof["version"]
    need(release != d.old.VERSION and len(proof["files"]) == 10)
    expected = dict(proof["hashes"])
    expected["README.md"] = sha(document)
    need(len(expected) == 13)
    stage = d.PRIVATE / release
    target = d.old.BASE / release
    share = SHARED / release
    d.original()
    for base in [d.old.BASE, SHARED]:
        d.protected(base, 0o700)
    if not os.path.lexists(target):
        write(stage / "README.md", document)
        check(stage, expected)
        stage.rename(target)
    check(target, expected)
    if not os.path.lexists(share):
        tmp = SHARED / ("." + release + ".partial")
        tmp.mkdir(mode=0o700, exist_ok=True)
        d.protected(tmp, 0o700)
        for name in expected:
            if not os.path.lexists(tmp / name):
                shutil.copyfile(target / name, tmp / name)
        check(tmp, expected)
        need(not os.path.lexists(share))
        tmp.rename(share)
    check(share, expected)
    need(
        subprocess.check_output(
            [sys.executable, "-B", "-c", EXAMPLE], cwd=share, stderr=subprocess.DEVNULL
        )
        .decode()
        .strip()
        == str(proof["totals"]["segments"]) + " 段"
    )
    files = d.original()
    receipt = dict(
        release=release,
        original=files,
        verified=expected,
        shared=True,
        bytes=sum(p.stat().st_size for p in share.iterdir()),
    )
    revision = current(release)
    if revision:
        need(receipt == revision[1])
    else:
        freeze(d.HERE / "checks" / (release + "-published.json"), receipt)
    print(release, receipt["bytes"], len(expected))


if __name__ == "__main__":
    try:
        lock = d.protect()
        if sys.argv[1:] == ["--refresh-docs"]:
            refresh()
            sys.exit(0)
        need(not sys.argv[1:])
        proof = read(d.HERE / "checks" / (d.V1 + ".json"))
        publish(proof, old_doc(proof))
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)
