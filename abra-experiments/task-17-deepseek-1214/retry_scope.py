"""Freeze and verify only the 45 authorized Task-17 Suwen no-delivery records."""

import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / "general-rollout"))
from core import campaign, ledger, assets
from core.files import freeze, encoded, read, sha
from backends.abra import require

ORIGINAL = ROOT / "t17-suwen"
MAIN = ORIGINAL / "t17-suwen-main"
RETRY = ROOT / "t17-suwen-retry"
BATCH = RETRY / "t17-suwen-45"
INDEX = ROOT.parents[1] / ".data/pools/task-17-deepseek-1214"
COUNTS = {"browsecomp": 33, "hle_diamond": 12}
AUDIT = "c4778b89557fa0d27cca60b8b17dfd116d3b3995cf1d65b05d559287876d3908"
DECISIONS = "d2d5e84c36037683b2f39585b531403f0d655d1bd467f841d7ffd0cb01a35e3a"


def selection():
    require(sha((ROOT / "audit.json").read_bytes()) == AUDIT)
    audit = read(ROOT / "audit.json")
    require(sha((ROOT / "comparison.json").read_bytes()) == audit["comparison_sha256"])
    require(sha((MAIN / "decisions.json").read_bytes()) == DECISIONS)
    rec = read(MAIN / "decisions.json")
    missing = {x["sample_sha256"]: x for x in rec if x["score"] is None}
    proof = {x["sample_sha256"]: x for x in audit["no_delivery"]}
    require(
        len(rec) == 2678
        and len(missing) == len(proof) == len(audit["no_delivery"]) == 45
    )
    require(proof.keys() == missing.keys())
    require(
        sum(v["error_sha256"] == sha(b"upstream error") for v in proof.values()) == 44
    )
    keys = {}
    for h, x in missing.items():
        require(
            x["review"] == {"issue": "no_delivery"}
            and not x["result"]
            and not x["complete"]
        )
        require(
            x["archive_verified"]
            and x["termination"] == "error"
            and "answer" not in x["delivery"]
        )
        require(x["teacher"]["service"] == "ds_flash_1214_suwen" and x["sample"] == 1)
        require(proof[h]["item"] == x["item"])
        keys[x["item"], x["case_sha256"]] = h
    require(len(keys) == 45)
    cfg = read(ORIGINAL.with_suffix(".json"))
    require(cfg == read(ORIGINAL / "experiment.json")["config"])
    index = read(INDEX / "index.json")
    require(sha((INDEX / "index.json").read_bytes()) == cfg["index_sha256"])
    rows = [v for v in index["rows"] if (v["item"], sha(v["id"].encode())) in keys]
    require(Counter(v["item"] for v in rows) == COUNTS)
    pool = {
        ledger.Sample(v["dataset"], v["id"], 1): keys[v["item"], sha(v["id"].encode())]
        for v in rows
    }
    require(len(pool) == 45 and set(pool.values()) == proof.keys())
    sub = dict(index, rows=rows)
    assets.check_index(sub)
    cfg.update(name=RETRY.name, order=list(COUNTS), index_sha256=sha(encoded(sub)))
    cfg["teachers"]["suwen"]["batches"] = [dict(name=BATCH.name)]
    cfg["limits"]["tool_slots"] = 144
    require(cfg["limits"] == read(ORIGINAL / "limits.json")["limits"])
    evidence = dict(
        audit_sha256=AUDIT,
        decisions_sha256=DECISIONS,
        comparison_sha256=audit["comparison_sha256"],
        sample_set_sha256=sha(encoded(sorted(proof))),
        index_sha256=cfg["index_sha256"],
        by_item={
            k: dict(
                count=n,
                sample_set_sha256=sha(
                    encoded(sorted(h for s, h in pool.items() if s.dataset == k))
                ),
            )
            for k, n in COUNTS.items()
        },
        reason_counts=audit["terminal_counts"],
        original_manifest=read(MAIN / "manifest.sha256"),
        reused_build=read(ORIGINAL / "build.json")["run"],
        build_sha256=sha((ORIGINAL / "build.json").read_bytes()),
    )
    return pool, sub, cfg, evidence


def verify():
    pool, sub, cfg, evidence = selection()
    require(
        read(RETRY / "scope.json") == evidence
        and read(RETRY.with_suffix(".json")) == cfg
    )
    require(campaign.experiment(RETRY)["config"] == cfg)
    require(read(RETRY / "build.json") == read(ORIGINAL / "build.json"))
    require(read(INDEX / "retry.json") == sub)
    src = read(MAIN / "config.json")
    dst = read(BATCH / "config.json")
    require(
        {k for k in src.keys() | dst.keys() if src.get(k) != dst.get(k)}
        <= {"campaign", "revision", "source_commit"}
    )
    sch = read(BATCH / "schedule.json")
    campaign.verify_batch(BATCH, dst, sch)
    require(sch["judge"] == read(MAIN / "schedule.json")["judge"])
    old = ledger.manifest(MAIN, campaign.BASE, archived=True)
    new = ledger.manifest(BATCH, campaign.BASE, archived=True)
    require(list(new) == list(pool) and all(old[s] == new[s] for s in new))
    return pool


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["select"]:
        pool, sub, cfg, evidence = selection()
        with ledger.locked(RETRY):
            freeze(INDEX / "retry.json", sub)
            freeze(RETRY.with_suffix(".json"), cfg)
            freeze(RETRY / "scope.json", evidence)
            freeze(RETRY / "build.json", read(ORIGINAL / "build.json"))
        print(evidence)
    else:
        require(sys.argv[1:] == ["verify"])
        print("verified", len(verify()), read(BATCH / "manifest.sha256"))
