"""Partition frozen V3 index (13,165 queries) into 7 disjoint ~2,000-query native batches."""

import json
import os
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
PRIVATE_EXP = BASE / ".data/processed/task-33-deepseek-1214-v3-native-rollout"
V3_INDEX = PRIVATE_EXP / "v3-index.json"
TEMPLATE_CFG = HERE / "t33-v3-native.json"
BUILD_FILE = BASE / "abra-experiments/task-31-deepseek-1214-9source1224/t31-deepseek-1214-9source1224/build.json"

os.umask(0o077)
os.chdir(BASE)
sys.path.insert(0, str(BASE / "general-rollout"))
from core import assets, native
from core.files import encoded, read, sha, write

# Non-image items ordered tool-heavy -> closed-book; per-case-image items go to b06 (SWE 436) and b07 (TMax 560).
NON_IMAGE_ORDER = [
    "office_rl", "appworld", "sheetcopilot", "workplace",
    "dr_tulu2_web", "dr_tulu2_finance", "orbit", "finqa",
    "tatqa", "hotpot", "sequor", "multi_if", "scienceworld",
    "nemotron", "lego", "openthoughts", "science_python",
    "contests", "deepcoder", "bigcode", "kodcode",
    "mathconstruct", "sand_math", "deepmath", "geometry",
    "phys", "mechanics", "science_open",
    "collie", "nemotron_if", "ifevalg", "arena",
]
SWE_ITEMS = ["feature", "swe_gym", "swe_rebench", "smith"]
TMAX_ITEMS = ["tmax"]


def main():
    full = read(V3_INDEX)
    tmpl = read(TEMPLATE_CFG)
    assert sha(V3_INDEX.read_bytes()) == tmpl["index_sha256"]

    by_item = {}
    for row in full["rows"]:
        by_item.setdefault(row["item"], []).append(row)

    non_img_rows = [r for it in NON_IMAGE_ORDER for r in by_item[it]]
    swe_rows = [r for it in SWE_ITEMS for r in by_item[it]]
    tmax_rows = [r for it in TMAX_ITEMS for r in by_item[it]]
    assert len(non_img_rows) + len(swe_rows) + len(tmax_rows) == len(full["rows"]) == 13165

    # Partition into 7 disjoint batches (~2,000 each):
    # b01..b05: 2,000 non-image queries each (zero ACR sync wait!)
    # b06: 436 SWE image queries + 1,564 non-image queries = 2,000
    # b07: 560 TMax image queries + 605 non-image queries = 1,165
    slices = [
        ("t33-b01", non_img_rows[0:2000]),
        ("t33-b02", non_img_rows[2000:4000]),
        ("t33-b03", non_img_rows[4000:6000]),
        ("t33-b04", non_img_rows[6000:8000]),
        ("t33-b05", non_img_rows[8000:10000]),
        ("t33-b06", swe_rows + non_img_rows[10000:11564]),
        ("t33-b07", tmax_rows + non_img_rows[11564:]),
    ]

    # Verify exact disjoint union == V3 index
    seen = set()
    for name, rows in slices:
        for r in rows:
            k = (r["dataset"], r["id"])
            assert k not in seen, f"duplicate {k}"
            seen.add(k)
    expected = {(r["dataset"], r["id"]) for r in full["rows"]}
    assert seen == expected and len(seen) == 13165

    summary = []
    for name, rows in slices:
        # Group contiguous by item to satisfy campaign.plan() order invariant
        order = list(dict.fromkeys(r["item"] for r in rows))
        ordered_rows = [r for it in order for r in rows if r["item"] == it]
        b_idx = dict(sources=full["sources"], rows=ordered_rows)
        assets.check_index(b_idx)
        idx_raw = encoded(b_idx)
        idx_path = PRIVATE_EXP / f"{name}-index.json"
        write(idx_path, idx_raw, replace=True)

        b_cfg = dict(tmpl)
        b_cfg["name"] = name
        b_cfg["index_sha256"] = sha(idx_raw)
        b_cfg["order"] = order
        b_cfg["training"] = order
        cfg_path = HERE / f"{name}.json"
        write(cfg_path, encoded(b_cfg), replace=True)

        root = HERE / name
        init_res = native.initialize(root, idx_path, cfg_path)
        # Copy build.json into batch root
        braw = BUILD_FILE.read_bytes()
        assert sha(braw) == b_cfg["reuse_build_sha256"]
        write(root / "build.json", braw, replace=True)
        r1_res = native.prepare_round(root, 1, build_file=BUILD_FILE)
        counts = dict(Counter(r["item"] for r in ordered_rows))
        summary.append(
            dict(
                batch=name,
                rows=len(ordered_rows),
                items=len(order),
                images=r1_res["images"],
                index_sha256=init_res["index_sha256"],
                counts=counts,
            )
        )

    out = dict(
        source_manifest_sha256=tmpl["source_manifest_sha256"],
        v3_index_sha256=tmpl["index_sha256"],
        total_rows=13165,
        batches=summary,
    )
    write(HERE / "checks" / "batches.json", encoded(out), replace=True)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
