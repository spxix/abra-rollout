"""Portable recipe and sampling record carried inside the permitted OCC README."""

import json
import re

from . import MODEL, check, digest, save
from .naming import identifier
from .release import S

FILES = (("recipe.yaml", "yaml"), ("statistics.json", "json"))


def data_id(spec):
    name = identifier(spec["name"], spec["version"])
    check(spec["data_id"] == name)
    return name


def document(name, recipe, statistics):
    stats = json.loads(statistics)
    check(name == stats["data_id"] and digest(recipe) == stats["recipe_sha256"])
    totals = stats["totals"]
    selection = (
        "在工作目录中提供与配方摘要一致的受限入选清单 `selection.jsonl`。逐项核对父版、原轨与内容摘要，按清单取整轨，不放回。最终按种子和原轨 ID 混排。"
        if any(r["mode"] == "frozen" for r in stats["sampling"])
        else "先结算固定用量，再按权重分配余量。需要下采样时按种子和原轨 ID 的哈希排序，取累计量最接近目标的前缀，等距取较短前缀。最终以独立排序键混排。过采样设置以配方为准。"
    )
    lines = [
        f"# {name} · 混合训练数据",
        "",
        f"版本 `{stats['version']}` 包含 {totals['tracks']:,} 条原轨、{totals['segments']:,} 段。按 `{MODEL}` 计量，整轨 {totals['full_tokens']:,} tokens，有效监督 {totals[S]:,} tokens。按文件名顺序读取本目录的全部 `*.jsonl`，以 LF 分行。图片相对本目录，只监督未屏蔽的助手轮。",
        "",
        "数据来自下列基准及公开任务集。题目 ID 见同目录的 `benchmark_query_ids.txt`。先按来源执行独立判分、质量筛选、完整原轨审计和 OCC 校验，再按配方取样。本目录可独立读取。",
        "",
        "## 来源与实际采样",
        "",
        "采样率为入选原轨数除以可用原轨数。监督占比以全库有效监督 tokens 为分母。按完整原轨抽取，保留全部分段。",
        "",
        "| 来源数据 ID | 来源版本 | 方式 | 可用原轨 | 入选原轨 | 采样率 | 有效监督 tokens | 监督占比 |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in stats["sampling"]:
        source = row["data_id"]
        lines.append(
            f"| `{source}` | {row['version']} | {row['mode']} | {row['available']['tracks']:,} | {row['selected']['tracks']:,} | {row['rate']:.2%} | {row['selected'][S]:,} | {row['supervision_share']:.2%} |"
        )
    lines.extend(
        [
            "",
            "## 复现",
            "",
            f"目标 {stats['target']:,}（单位 `{stats['unit']}`），随机种子 {stats['seed']}，供给不足策略 `{stats['shortage']}`。{selection}",
            "",
            "用下方命令将配方与统计提取到训练目录之外。复现时准备相同版本的基础资产及其受限索引，使用新工作目录和独立输出位置。原始统计仅作对照，重建的统计由混合命令生成。",
            "",
            "```bash",
            f'python general-rollout/occ extract-recipe "$MIXTURE" --output "$DEST/{name}"',
            f'mkdir -p "$NEW/data-recipes/{name}"',
            f'cp "$DEST/{name}/recipe.yaml" "$NEW/data-recipes/{name}/recipe.yaml"',
            f'python general-rollout/occ mix "$WORK" --recipe "$NEW/data-recipes/{name}/recipe.yaml"',
            "```",
            "",
            f"用原轨顺序和分段索引核对采样清单 SHA-256 `{stats['sample_sha256']}`。逐轨明细只保留在受限区。",
            "",
        ]
    )
    out = bytearray(("\n".join(lines) + "\n").encode())
    for (key, language), data in zip(FILES, [recipe, statistics], strict=True):
        check(b"\n```" not in data and not data.startswith(b"```"))
        out.extend(
            f"## {key}\n\n<!-- occ {key} {len(data)} {digest(data)} -->\n```{language}\n".encode()
        )
        out.extend(data)
        out.extend(b"```\n\n" if data.endswith(b"\n") else b"\n```\n\n")
    return bytes(out)


def contents(folder):
    doc = (folder / "README.md").read_bytes()
    result = {}
    for key, language in FILES:
        pattern = (
            rb"(?m)^<!-- occ "
            + re.escape(key.encode())
            + rb" ([0-9]+) ([a-f0-9]{64}) -->\n```"
            + language.encode()
            + rb"\n"
        )
        matches = list(re.finditer(pattern, doc))
        check(len(matches) == 1)
        match = matches[0]
        data = doc[match.end() : match.end() + int(match[1])]
        check(len(data) == int(match[1]) and digest(data) == match[2].decode())
        result[key] = data
    check(
        json.loads(result["statistics.json"])["recipe_sha256"]
        == digest(result["recipe.yaml"])
    )
    return result


def extract(folder, dest):
    files = contents(folder)
    check(not dest.resolve().is_relative_to(folder.resolve()))
    dest.mkdir(parents=True, mode=0o700, exist_ok=True)
    for key, value in files.items():
        save(dest / key, value)
    print("verified recipe.yaml and statistics.json")
