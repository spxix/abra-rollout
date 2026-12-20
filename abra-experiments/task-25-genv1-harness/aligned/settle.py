"""Incremental read-only reconciliation followed by terminal readbacks and retirement."""

from concurrent.futures import ThreadPoolExecutor
import sys
from study import (
    OUT,
    LABELS,
    allocation,
    bind,
    campaign,
    cohort,
    encoded,
    freeze,
    ledger,
    paths,
    read,
    require,
    sha,
)
from backends import analysis_host
from core import reconcile
from verify import group, terminal
from verify import matched as compare

OUTCOMES = OUT / "results"


def harvest(label, final=False):
    b, c, cfg = bind(label)
    analysis_host.configure(cfg)
    rows = ledger.manifest(b, campaign.BASE, archived=True)
    ready = [(s, r) for s, r in rows.items() if (b / s.path / "score.json").is_file()]

    def cache(s):
        return c / "audited" / f"{sha(s.case.encode())}.json"

    todo = [(s, r) for s, r in ready if not cache(s).is_file()]
    for i in range(0, len(todo), 5):
        part = todo[i : i + 5]
        for (s, _), item in zip(part, group(b, cfg, part), strict=True):
            require(item["case"] == sha(s.case.encode()) and item["sample"] == 1)
            freeze(cache(s), item)
    results = [read(cache(s)) for s, r in ready]
    print(label, len(ready), sum(x["score"] for x in results), flush=True)
    if not final:
        return
    require(
        len(ready) == len(rows) == 113
        and results[: len(read(c / "pilot.json"))] == read(c / "pilot.json")
    )
    require(len({x["key"] for x in results}) == 113)
    require(all(x["checked"] and x["score"] in (0, 1) for x in results))
    with ledger.locked(b):
        s = read(b / "status.json")
        require(
            s["scored"] == 113
            and not any(
                s[k]
                for k in (
                    "holds",
                    "reserved_runs",
                    "unknown",
                    "quarantined",
                    "verify_backlog",
                    "archive_backlog",
                )
            )
        )
        require(
            allocation.charge(read(b.parent / "allocation.json")[b.name])
            == allocation.ZERO
        )
        require(
            not campaign.job_list(b.parent)
            and not list(b.glob("resources/*/templates.json"))
        )
        owned = {}
        for path in b.glob("runs/*/receipt.json"):
            rec = read(path)
            (cid,) = rec["ids"]
            entry = rec["inputs"][cid]
            sample = ledger.Sample(**entry["sample"])
            require(
                entry["backend"] == "dind"
                and sample in rows
                and rec["run_id"] == path.parent.name
            )
            require((path.parent / "settled.json").is_file())
            owned[path.parent.name] = dict(
                case=sha(sample.case.encode()),
                sample=sample.index,
                kind=rec["kind"],
                prepared=rec["prepared"],
                receipt=sha(path.read_bytes()),
            )
        selected = {
            i["run"]: (x["case"], k)
            for x in results
            for k, i in [
                ("answer", x["identity"]),
                ("verify", x["patch"].get("verify")),
            ]
            if i
        }
        require(set(owned) == set(selected))
        require(all((v["case"], v["kind"]) == selected[k] for k, v in owned.items()))
        with ThreadPoolExecutor(4) as pool:
            for v, st in zip(owned.values(), pool.map(terminal, owned), strict=True):
                v.update(status=st, cleanup="completed")
        target = OUTCOMES / (label + ".json")
        freeze(target, results)
        freeze(c / "runs.json", dict(sorted(owned.items())))
        if not (b / "retirement.json").exists():
            reconcile.retire(b, {"deepswe": {"score": (0, 1)}})
        detail = read(b / "retirement.json")
        require(detail["cloud_delete_calls"] == 0 and detail["readback"])
        freeze(
            c / "readback.json",
            dict(
                **detail,
                ids=sha(encoded(sorted(owned))),
                answers=113,
                terminal=len(owned),
                results=sha(target.read_bytes()),
                receipts=sha((c / "runs.json").read_bytes()),
            ),
        )


def settle(h):
    root, b = paths(h, "bio")
    with ledger.locked(root):
        analysis_host.configure(read(b / "config.json"))
        ids = set()
        for k in LABELS:
            if k.split("-")[0] != h:
                continue
            batch, c = cohort(k)
            audit = read(c / "readback.json")
            current = {p.parent.name for p in batch.glob("runs/*/receipt.json")}
            require(
                not ids.intersection(current)
                and len(current) == audit["terminal"]
                and audit["ids"] == sha(encoded(sorted(current)))
            )
            require(
                audit["results"] == sha((OUTCOMES / (k + ".json")).read_bytes())
                and audit["receipts"] == sha((c / "runs.json").read_bytes())
            )
            ids.update(current)
        if h != "pi":
            data = {
                h + "-" + m: {
                    x["key"]: x for x in read(OUTCOMES / (h + "-" + n + ".json"))
                }
                for m, n in [("gen", "bio"), ("kd", "kd")]
            }
            pairs = compare.contexts(data, h)
            require(len(pairs) == 113)
            freeze(OUTCOMES / (h + "-contexts.json"), pairs)
        require(not campaign.job_list(root))
        terminal(read(root / "build.json")["run"])
        campaign.settle(root)
        doc = read(root / "resources.json")
        require(
            doc["cloud_delete_calls"] == 0
            and doc["platform"]["terminal"] == len(ids) + 1
        )
        print(h, len(ids), "reconciled", flush=True)


if __name__ == "__main__":
    mode, label = sys.argv[1:]
    if mode == "settle":
        settle(label)
    else:
        require(mode in ("audit", "retire"))
        harvest(label, mode == "retire")
