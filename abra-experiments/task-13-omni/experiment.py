"""Read historical manifests and pool versions for offline controls only."""

import json
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
G = ROOT / "general-rollout"
sys.path.insert(0, str(G))
from core.files import read, freeze, sha, encoded
from core import ledger
from core.pool import DATA
from backends.abra import require

HOME = DATA / "processed/omni"


def binding(name, ids, images=None):
    if name == "browsecomp":
        return dict(
            source_sha256=sha((G / "benchmarks" / name / "source.json").read_bytes()),
            corpus=dict(
                path="omni/data/browsecomp.jsonl",
                sha256=read(D / "data/blacklist.json")[name]["decrypted_sha256"],
            ),
        )
    indices = read(D / "data/indices.json")
    if name not in indices:
        return None
    pool = indices[name]
    approved = read(D / "data/active.json")["pools"][name]
    require(
        pool["sha256"] == approved["sha256"]
        and pool["count"] == approved["accepted"]
        and approved["rescan_hits"] == 0
    )
    result = dict(
        source_sha256=sha((G / "benchmarks" / name / "source.json").read_bytes()),
        pool_index=dict(
            pool,
            pool=name,
            rescan_hits=approved["rescan_hits"],
            audit_sha256=sha((D / "data/active.json").read_bytes()),
        ),
    )
    if name in ("swe_rebench", "tmax"):
        keys = [sha(cid.encode()) for cid in ids]
        result["cases"] = {key: images[name][key] for key in keys}
    return result


def manifest(cfg, model):
    summary = read(D / "data" / (cfg["name"] + "-" + model + ".json"))
    raw = (HOME / cfg["name"] / model / "manifest.json").read_bytes()
    require(sha(raw) == summary["manifest_sha256"])
    rows = json.loads(raw)["rows"]
    require(
        len(rows) == summary["selected"] == len({(r["dataset"], r["id"]) for r in rows})
    )
    return summary, rows


def batch_roots(summary):
    for path in sorted(D.glob("*/selection.json")):
        selected = read(path)
        if (
            isinstance(selected, dict)
            and selected.get("manifest_sha256") == summary["manifest_sha256"]
        ):
            yield path.parent


def is_pilot(root):
    return "validated_units" not in read(root / "schedule.json")


def pilot_receipt(summary, spec):
    (path,) = (
        p / "checks/accepted.json"
        for p in batch_roots(summary)
        if (p / "checks/accepted.json").exists() and is_pilot(p)
    )
    doc = read(path)
    require(
        doc["accepted"]
        and doc["commit"] == spec["commit"]
        and doc["manifest_sha256"] == summary["manifest_sha256"]
    )
    return path
