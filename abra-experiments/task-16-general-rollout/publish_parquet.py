"""Render the downstream README from the verified rows and publish once."""

import json
import os
from collections import Counter

import export_parquet as ex
from core.files import write
from export_parquet import need
from verify_parquet import INDEX_RESULT, RESULT, file_hash


def readme(result):
    doc = (ex.HERE / "README.md.in").read_text()
    section = doc.split("## 数据分类\n", 1)[1].split("## 数据分布", 1)[0]
    domains, items = {}, {}
    for line in section.splitlines():
        if not line.startswith("| ") or line.startswith(("| 分类 |", "| ---")):
            continue
        domain, names = line.strip("| ").split(" | ")
        need(domain not in domains)
        domains[domain] = Counter()
        for name in names.split("、"):
            need(name not in items)
            items[name] = result["datasets"][name]
            domains[domain].update(items[name])
    need(len(domains) == 9 and len(items) == len(result["datasets"]) == 16)
    total = result["totals"]

    def table(title, groups):
        lines = [
            f"| {title} | 条数 | 条数占比 | 整轨 tokens | 监督 tokens | 监督量占比 | 平均长度 |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for key, row in [*groups.items(), ("合计", total)]:
            n, full, sup = row["rows"], row["full_tokens"], row["supervision_tokens"]
            lines.append(
                f"| {key} | {n:,} | {n / total['rows']:.2%} | {full:,} | {sup:,} | "
                f"{sup / total['supervision_tokens']:.2%} | {full / n:,.1f} |"
            )
        return "\n".join(lines)

    return (
        doc.replace("@DOMAINS@", table("分类", domains)).replace(
            "@DATASETS@", table("数据集名称", items)
        )
    ).encode()


def main():
    result = json.loads(RESULT.read_bytes())
    need(result["manifest_sha256"] == ex.PIN and result["version"] == ex.VERSION)
    need(result["reader"] == ex.training.version() and result["unique_ids"] == 7146)
    need(set(result["matched_rows"].values()) == {7146})
    expected = {f["name"]: f["sha256"] for f in result["files"]}
    need(len(expected) == 10)
    _, parts = ex.inputs()
    index = ex.agenticfs_index(parts)
    proof = json.loads(INDEX_RESULT.read_bytes())
    need(proof["version"] == ex.VERSION and proof["manifest_sha256"] == ex.PIN)
    need(
        proof["verified_state_files"] == result["unique_ids"]
        and proof["sha256"] == ex.sha(index)
    )
    expected[ex.INDEX] = proof["sha256"]
    doc = readme(result)
    expected["README.md"] = ex.sha(doc)
    ex.BASE.mkdir(mode=0o700, exist_ok=True)
    ex.protected(ex.BASE, 0o700)
    if not os.path.lexists(ex.FINAL):
        ex.protected(ex.STAGE, 0o700)
        write(ex.STAGE / ex.INDEX, index)
        write(ex.STAGE / "README.md", doc)
        check(ex.STAGE, expected)
        need(not os.path.lexists(ex.FINAL))
        ex.STAGE.rename(ex.FINAL)
    check(ex.FINAL, expected)
    print(ex.FINAL, len(expected), sum(p.stat().st_size for p in ex.FINAL.iterdir()))


def check(folder, expected):
    ex.protected(folder, 0o700)
    need({p.name for p in folder.iterdir()} == set(expected))
    for name, digest in expected.items():
        path = folder / name
        ex.protected(path, 0o600)
        need(path.is_file() and file_hash(path) == digest)


if __name__ == "__main__":
    ex.run(main)
