"""Render the downstream README from the verified rows and publish once."""

import json
import os
import re
from collections import Counter, defaultdict

import export_parquet as ex
from core.files import write
from export_parquet import need
from verify_parquet import RESULT, file_hash


def readme(result):
    doc = (ex.HERE / "README.md.in").read_text()
    # The source table is the only taxonomy. All counts come from the readback.
    pairs = re.findall(r"^\| ([A-Za-z ]+) \| `([a-z0-9_]+)` \|", doc, re.MULTILINE)
    domains, items = defaultdict(Counter), {}
    for domain, item in pairs:
        items[item] = result["datasets"][item]
        domains[domain].update(items[item])
    need(
        len(domains) == 9 and len(items) == len(pairs) == len(result["datasets"]) == 16
    )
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

    assets = "\n".join(
        f"| `{name}` | `{digest}` |"
        for name, digest in ex.training.LOCK["assets"].items()
        if not name.endswith(".whl")
    )
    return (
        doc.replace("@DOMAINS@", table("领域", domains))
        .replace(
            "@DATASETS@", table("dataset", {f"`{k}`": v for k, v in items.items()})
        )
        .replace("@ASSETS@", assets)
    ).encode()


def main():
    result = json.loads(RESULT.read_bytes())
    need(result["manifest_sha256"] == ex.PIN and result["version"] == ex.VERSION)
    need(result["reader"] == ex.training.version() and result["unique_ids"] == 7146)
    need(set(result["matched_rows"].values()) == {7146})
    expected = {f["name"]: f["sha256"] for f in result["files"]}
    need(len(expected) == 10)
    doc = readme(result)
    expected["README.md"] = ex.sha(doc)
    ex.BASE.mkdir(mode=0o700, exist_ok=True)
    ex.protected(ex.BASE, 0o700)
    if not os.path.lexists(ex.FINAL):
        ex.protected(ex.STAGE, 0o700)
        write(ex.STAGE / "README.md", doc)
        check(ex.STAGE, expected)
        need(not os.path.lexists(ex.FINAL))
        ex.STAGE.rename(ex.FINAL)
    check(ex.FINAL, expected)
    print(ex.FINAL, len(expected), sum(p.stat().st_size for p in ex.FINAL.iterdir()))
    print("README.md SHA-256", expected["README.md"])


def check(folder, expected):
    ex.protected(folder, 0o700)
    need({p.name for p in folder.iterdir()} == set(expected))
    for name, digest in expected.items():
        path = folder / name
        ex.protected(path, 0o600)
        need(path.is_file() and file_hash(path) == digest)


if __name__ == "__main__":
    ex.run(main)
