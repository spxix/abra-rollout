"""Close the interrupted campaign separately, then reconcile unique account runs."""

from collections import Counter
import sys
import study
import continuation as cont
from study import (
    OUT,
    LABELS,
    abra,
    allocation,
    campaign,
    encoded,
    freeze,
    ledger,
    read,
    require,
    sha,
)
from backends import analysis_host, mirror
from core.dispatch import TERMINAL
from verify import matched, terminal


def inventory(owned):
    runs = abra.cli("list", "--all")
    states = {r["runId"]: r["status"] for r in runs}
    require(len(states) == len(runs) and all(states.get(k) in TERMINAL for k in owned))
    return dict(
        at=abra.now(),
        terminal=len(owned),
        outside_active=sum(v not in TERMINAL for v in states.values()),
    )


def first(h):
    root, b = study.paths(h, "bio")
    with ledger.locked(root):
        require(
            allocation.totals(read(root / "allocation.json")) == allocation.ZERO
            and not campaign.job_list(root)
        )
        protocol = campaign.experiment(root)
        owned = set()
        for name in protocol["shards"]:
            label = h + "-" + name.split("-")[-1]
            if label in cont.ROUTES:
                cont.remaining(label)
            batch, c = study.cohort(label)
            require(batch == root / name)
            proof = read(c / "readback.json")
            ids = {p.parent.name for p in batch.glob("runs/*/receipt.json")}
            require(
                len(ids) == proof["terminal"]
                and proof["ids"] == sha(encoded(sorted(ids)))
            )
            require(
                not owned.intersection(ids)
                and proof.get("submitted", proof.get("answers"))
                + proof.get("unsubmitted", 0)
                == 113
            )
            owned.update(ids)
        rid = read(root / "build.json")["run"]
        terminal(rid)
        owned.add(rid)
        abra.preflight(read(root / "runtime.json"))
        folder = campaign.private(root) / "images"
        if not (root / "resources.json").exists():
            platform = inventory(owned)
            before = read(folder / "before.json")
            require(sha(encoded(before)) == read(root / "preflight.json")["before"])
            current = mirror.snapshot(before["repos"])
            report = mirror.reconcile(folder, [], current)
            require(report["cloud_delete_calls"] == 0)
            freeze(folder / ("after-" + sha(encoded(current)) + ".json"), current)
            freeze(
                root / "resources.json",
                dict(
                    **report,
                    platform=platform,
                    at=current["at"],
                    before=sha(encoded(before)),
                    after=sha(encoded(current)),
                ),
            )
        print(h, "first batches", len(owned), flush=True)


def close():
    roots = set()
    counts = Counter()
    builds = set()
    owned = {}
    cases = set()
    for label in LABELS:
        projects = [study.cohort(label)]
        if label in cont.ROUTES:
            projects.append(cont.cohort(label))
        rows = read(OUT / "results" / (label + ".json"))
        require(len(rows) == len({t["case"] for t in rows}) == 113)
        if cases:
            require({r["case"] for r in rows} == cases)
        cases = {r["case"] for r in rows}
        actual = set()
        for b, c in projects:
            roots.add(b.parent)
            rec = read(c / "readback.json")
            require(rec["readback"] and rec["cloud_delete_calls"] == 0)
            runs = read(c / "runs.json")
            require(
                len(runs) == rec["terminal"] and rec["receipts"] == sha(encoded(runs))
            )
            require(set(runs) == {p.parent.name for p in b.glob("runs/*/receipt.json")})
            require(not set(owned).intersection(runs))
            if "interrupted" in rec:
                repairs = read(c / "repairs.json")
                require(len(repairs) == rec["interrupted"])
                counts["adapter"] += sum(
                    r["decision"] == "repair_adapter" for r in repairs
                )
                counts["service"] += sum(
                    r["decision"] == "repair_service" for r in repairs
                )
            if "answers" in rec:
                require(rec["results"] == sha(encoded(rows)))
            for rid, v in runs.items():
                require(v["cleanup"] == "completed" and v["status"] in TERMINAL)
                require(
                    sha((b / "runs" / rid / "receipt.json").read_bytes())
                    == v["receipt"]
                )
                owned[rid] = label
                actual.add(rid)
                counts[v["kind"]] += 1
        require(all(r["identity"]["run"] in actual for r in rows))
    require(counts["answer"] - counts["adapter"] - counts["service"] == 791)
    for root in sorted(roots):
        doc = read(root / "resources.json")
        require(doc["cloud_delete_calls"] == 0 and not campaign.job_list(root))
        require(allocation.totals(read(root / "allocation.json")) == allocation.ZERO)
        builds.add(read(root / "build.json")["run"])
    for p in (OUT / "build-failures").glob("*/checks/terminal.json"):
        builds.add(p.parents[1].name)
    for rid in sorted(builds):
        terminal(rid)
    require(not set(owned).intersection(builds))
    analysis_host.configure(study.MODELS["bio"])
    for h in ("dsh", "mini", "agy"):
        cols = {
            h + "-" + m: {
                x["key"]: x for x in read(OUT / "results" / (h + "-" + n + ".json"))
            }
            for m, n in (("kd", "kd"), ("gen", "bio"))
        }
        pairs = matched.contexts(cols, h)
        require(
            len(pairs) == 113 and all(v["tools"] == "exact" for v in pairs.values())
        )
        freeze(OUT / "results" / (h + "-contexts.json"), pairs)
    account = inventory(set(owned) | builds)
    fc = mirror.snapshot([])
    target = OUT / "results/closure.json"
    if not target.exists():
        freeze(
            target,
            dict(
                **account,
                counts=counts,
                valid_answers=791,
                columns=len(LABELS),
                case_count=len(cases),
                ids=sha(encoded(sorted(owned))),
                builds=sorted(builds),
                templates=len(fc["templates"]),
                sandboxes=len(fc["sandboxes"]),
                snapshot=sha(encoded(fc)),
                cloud_delete_calls=0,
                resources={
                    p.name: sha((p / "resources.json").read_bytes())
                    for p in sorted(roots)
                },
            ),
        )
    print("closed", counts, account["terminal"])


if __name__ == "__main__":
    {"first": first, "close": close}[sys.argv[1]](*sys.argv[2:])
