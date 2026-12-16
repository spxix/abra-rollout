"""Task-17 live DIND capacity amendment. All frozen batch identities stay intact."""

import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / "general-rollout"))
from backends.abra import now, require
from core import allocation, campaign, ledger, units
from core.files import encoded, freeze, read, sha, write

ORIGINAL = campaign.experiment
LANES = {
    "t17-kd": "6983847474d1824a45437ad39e308cebc073e914ee965bd9fb3b81ae3c4a5871",
    "t17-suwen": "a924f849e7c0cc7c3775d886bcfa46d52b30762703b254be1bd7088ab39c6fe1",
}
SHARED = {
    "slots": 256,
    "verification_slots": 16,
    "sandbox_slots": 272,
    "tool_slots": 288,
    "judge_workers": 16,
}


def limits(root):
    require(root.parent == ROOT and root.name in LANES)
    cfg = read(root.with_suffix(".json"))
    first = cfg["limits"]
    require(
        first
        == {
            "slots": 128,
            "verification_slots": 8,
            "judge_workers": 8,
            "sandbox_slots": 136,
            "service_slots": 136 if root.name == "t17-kd" else 0,
            "tool_slots": 48,
        }
    )
    return first, dict(first, tool_slots=144)


def amendment(root):
    first, changed = limits(root)
    frozen = read(root / "experiment.json")
    require(
        sha(encoded(frozen)) == read(root / "experiment.sha256") == LANES[root.name]
    )
    require(frozen["config"] == read(root.with_suffix(".json")))
    require(frozen["catalog"] == sha(campaign.assets.CATALOG.read_bytes()))
    require(read(campaign.private(root) / "owner.json") == {"path": str(root)})
    batches = list(frozen["shards"])
    require(batches == [root.name + "-pilot", root.name + "-main"])
    require(all(changed[k] <= units.CAPACITY[k] for k in changed))
    return {
        "experiment_sha256": LANES[root.name],
        "before": {"batches": batches, "limits": first},
        "after": {"batches": batches, "limits": changed},
        "manifests": {b: read(root / b / "manifest.sha256") for b in batches},
        "shared": SHARED,
    }


def experiment(root):
    root = root.resolve()
    bound = read(root / "limits.json")
    if (
        root.parent != ROOT
        or root.name not in LANES
        or not (root / "capacity-change.json").exists()
    ):
        return ORIGINAL(root)
    proof = read(root / "capacity-change.json")
    require(
        proof["amendment"] == amendment(root) and bound == proof["amendment"]["after"]
    )
    # Keep the campaign SHA and all derived configs bound to the original experiment.
    return read(root / "experiment.json")


def install():
    campaign.experiment = experiment


def check(root):
    protocol = experiment(root)
    for name in protocol["shards"]:
        d = root / name
        campaign.verify_batch(d, read(d / "config.json"), read(d / "schedule.json"))
        require(
            len(ledger.manifest(d, campaign.BASE))
            == (1 if name.endswith("-pilot") else 2678)
        )
        for unit, proof in read(d / "schedule.json").get("validated_units", {}).items():
            campaign.verify_approval(d, unit, proof)
    if (root / "capacity-change.json").exists():
        change = read(root / "capacity-change.json")
        digest = hashlib.sha256()
        with (root / "allocations.jsonl").open("rb") as stream:
            for line in stream:
                digest.update(line)
                if digest.hexdigest() == change["allocation_log_sha256"]:
                    require(json.loads(line)["batches"] == change["allocation_before"])
                    break
            else:
                raise ValueError("missing pre-amendment allocation record")
    return amendment(root)


def apply():
    roots = [ROOT / n for n in LANES]
    changes = {p: check(p) for p in roots}
    require(
        all(
            sum(m["after"]["limits"][k] for m in changes.values()) == v
            for k, v in SHARED.items()
        )
    )
    for p, m in changes.items():
        name = p.name + "-main"
        with allocation.transaction(p) as (state, bounds):
            require(bounds in (m["before"]["limits"], m["after"]["limits"]))
            require(
                state[name]["target"] in (m["before"]["limits"], m["after"]["limits"])
            )
            record = p / "capacity-change.json"
            if not record.exists():
                require(bounds == m["before"]["limits"])
                freeze(
                    record,
                    {
                        "at": now(),
                        "amendment": m,
                        "allocation_before": state,
                        "allocation_log_sha256": sha(
                            (p / "allocations.jsonl").read_bytes()
                        ),
                    },
                )
            require(read(record)["amendment"] == m)
            if bounds != m["after"]["limits"]:
                write(p / "limits.json", encoded(m["after"]), replace=True)
        check(p)
        allocation.grant(p, {name: {"tool_slots": 144}})
        print(now(), p.name, read(p / "allocation.json")[name]["target"])


if __name__ == "__main__":
    os.umask(0o077)
    install()
    if sys.argv[1:] == ["apply"]:
        apply()
    else:
        require(sys.argv[1:] == ["check"])
        for name in LANES:
            check(ROOT / name)
            print(name, "verified")
