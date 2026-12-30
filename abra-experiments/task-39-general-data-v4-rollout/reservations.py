"""Replace only never-submitted campaigns, retaining a private audit copy."""

from contextlib import ExitStack
import fcntl, sys
from sources import HERE, ROOT, POOL, OUT, save, read, sha, secure
from core import campaign, ledger, allocation, assets
from core.files import encoded, write, sha as digest
from backends.abra import require, now
from selection import DATASETS, ORDER
from share import balance

GROUPS = {
    "science": ("sci266", "spark"),
    "envfactory": ("envfactory",),
    "uniform": ("envfactory",),
    "poly": ("poly",),
}
COUNTS = {
    "t39-01-dr": 577,
    "t39-02-mathv4": 800,
    "t39-03-poly": 800,
    "t39-04-sci266": 600,
    "t39-05-spark": 600,
    "t39-06-envfactory": 250,
    "t39-07-researcher": 1000,
}


def active():
    return {
        p.parent.name: p for p in campaign.indexes() if p.parent.name.startswith("t39-")
    }


def release(group):
    archive = OUT / ("superseded-" + group)
    names = {f"t39-{ORDER[key]}-{key}": key for key in GROUPS[group]}
    amount = sum(COUNTS[k] for k in names)
    with ExitStack() as stack:
        stack.enter_context(ledger.locked(HERE / "balance"))
        stack.enter_context(campaign.reservation_lock())
        lock = stack.enter_context((POOL / ".lock").open("a"))
        fcntl.flock(lock, fcntl.LOCK_EX)
        require(not archive.exists())
        before = active()
        require(set(names) <= set(before) <= set(COUNTS))
        cat = read(assets.CATALOG)
        paths = []
        proof = {}
        for name, key in names.items():
            count = COUNTS[name]
            root = HERE / name
            b = root / (name + "-carbon")
            stack.enter_context(ledger.locked(root))
            stack.enter_context(ledger.locked(b))
            private = campaign.private(root)
            exp = campaign.PRIVATE / "experiments" / b.name
            require(
                read(private / "owner.json") == dict(path=str(root))
                and read(exp / "owner.json") == dict(experiment=str(b))
            )
            status = read(b / "status.json")
            require(
                not list(b.glob("runs/*"))
                and not list(exp.glob("*/*/sample_*/answer/*"))
                and not list(b.glob("*/*/sample_*/answer.json"))
            )
            require(
                status["planned"] == count
                and sum(status["waiting"].values()) == count
                and not status["reserved_runs"]
                and not status["scored"]
                and not status["quarantined"]
            )
            require(
                not any(v["attempts"] for v in status["unit_status"].values())
                and allocation.totals(read(root / "allocation.json")) == allocation.ZERO
            )
            idx = POOL / (name + ".index")
            require(
                sha(idx)
                == sha(before[name])
                == read(root / "collection.json")["index_sha256"]
            )
            data = read(idx)["rows"]
            require(len(data) == count)
            ds = DATASETS[key]
            entry = cat["pools"].pop(ds)
            audit = HERE / (key + ".json")
            require(sha(audit) == cat["sources"].pop(ds) == entry["audit_sha256"])
            source = ROOT / "general-rollout/benchmarks" / ds / "source.json"
            require(sha(source) == entry["source_sha256"])
            paths.extend([root, exp, private, idx, audit, source])
            for label in sorted({ds, data[0]["dataset"]}):
                store = ROOT / ".data/processed/records" / (label + ".bin")
                parent = ROOT / ".data/pools" / label
                ip = parent / (entry["sha256"] + ".idx")
                require(
                    sha(store) == entry["sha256"]
                    and sha(ip) == entry["index_sha256"]
                    and list(parent.iterdir()) == [ip]
                )
                paths.extend([store, parent])
            proof[name] = dict(
                removed=count,
                attempts=0,
                runs=0,
                held=0,
                observed_at=status["at"],
                index=sha(idx),
                offline=sha(root / "offline.json"),
                admission=sha(root / "admission.json"),
                source=entry,
            )
        unchanged = {k: sha(p) for k, p in before.items() if k not in names}
        require(
            len(set(paths)) == len(paths)
            and all(p.exists() and p.resolve() == p for p in paths)
        )
        archive.mkdir()
        secure(archive)
        save(
            archive / "inventory.json",
            dict(paths=[str(p.relative_to(ROOT)) for p in paths], sources=proof),
        )
        for p in paths:
            dest = archive / p.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            p.rename(dest)
            if dest.is_file():
                dest.chmod(0o600)
        write(assets.CATALOG, encoded(cat), replace=True)
        after = active()
        require({k: sha(p) for k, p in after.items()} == unchanged)
        require(
            all(
                not (POOL / (k + ".index")).exists() and not (HERE / k).exists()
                for k in names
            )
        )
        total = sum(len(read(p)["rows"]) for p in after.values())
        require(total == sum(COUNTS[k] for k in unchanged))
        save(
            HERE / (group + "-release.json"),
            dict(
                at=now(),
                before=total + amount,
                released=amount,
                remaining=total,
                unchanged=unchanged,
                sources=proof,
            ),
        )
    balance()
    print("released", amount, "remaining", total)


def verify():
    with campaign.reservation_lock():
        paths = active()
        receipts = {g: read(HERE / (g + "-release.json")) for g in GROUPS}
        released = {
            k: r for receipt in receipts.values() for k, r in receipt["sources"].items()
        }
        names = {
            f"t39-{ORDER[key]}-{key}": key for group in GROUPS.values() for key in group
        }
        require(set(released) == set(names))
        held = {}
        inputs = set()
        keys = set()
        for name, p in paths.items():
            rows = read(p)["rows"]
            require(
                len(rows) == COUNTS[name] and sha(p) == sha(POOL / (name + ".index"))
            )
            require(read(HERE / name / "collection.json")["index_sha256"] == sha(p))
            base = HERE / name
            require(
                read(base / "admission.json")["offline"] == sha(base / "offline.json")
            )
            require(
                read(base / "offline.json")["manifest"]
                == read(base / (name + "-carbon") / "manifest.sha256")
            )
            if name in {"t39-02-mathv4", "t39-03-poly"}:
                key = name.split("-")[-1]
                change = read(base / "redraw.json")
                snapshot = read(OUT / "math-draw" / (key + ".snapshot"))
                prior = (
                    OUT
                    / "draw-history"
                    / name
                    / ".data/pools"
                    / HERE.name
                    / (name + ".index")
                )
                require(
                    sha(prior) == snapshot["meta"]["index"] == change["old_index"]
                    and sha(p) == change["new_index"]
                )
                require(read(prior)["rows"] == snapshot["rows"])
                require(change["used"] == sum(snapshot["marked"]))
                require(
                    all(
                        previous == current
                        for previous, current, used in zip(
                            snapshot["rows"], rows, snapshot["marked"], strict=True
                        )
                        if used
                    )
                )
                require(
                    all(
                        sha(base / (name + "-carbon") / "runs" / rid / "receipt.json")
                        == h
                        for rid, h in snapshot["receipts"].items()
                    )
                )
                require(read(HERE / (key + ".json"))["submitted"] == change["used"])
            elif name == "t39-01-dr":
                require(
                    all(sha(p) == rec["unchanged"][name] for rec in receipts.values())
                )
            if name in receipts["uniform"]["unchanged"]:
                require(sha(p) == receipts["uniform"]["unchanged"][name])
            if name in names:
                ds = DATASETS[names[name]]
                require(
                    sha(p) != released[name]["index"]
                    and {r["dataset"] for r in rows} == {ds}
                    and read(HERE / name / "offline.json")["checked"]
                    == {ds: COUNTS[name]}
                )
            for r in rows:
                k = tuple(r["input_key"])
                require(k not in inputs)
                inputs.add(k)
                keys.add((r["dataset"], r["id"]))
            held[name] = dict(planned=len(rows), sha256=sha(p))
        require(
            set(paths)
            == {p.stem for p in POOL.glob("t39-*.index")}
            == {p.parent.name for p in HERE.glob("t39-*/admission.json")}
        )
        pending = {k: v for k, v in COUNTS.items() if k not in paths}
        require(not pending or pending == {"t39-07-researcher": 1000})
        # The search corpus can still be building. Count its actual draw separately from live bookings.
        final = inputs.copy()
        if pending:
            from researcher import select

            selection, _, stats = select()
            require(
                stats["order_sha256"]
                == read(HERE / "researcher-draw.json")["order_sha256"]
            )
            final.update(tuple(r["input_key"]) for r in selection.meta)
        total = len(inputs) + sum(pending.values())
        require(len(final) == total)
        require(
            len(inputs) == len(keys) == sum(r["planned"] for r in held.values())
            and total == 4627
            and 5000 - total == 373
        )
        result = dict(
            at=now(),
            maximum=5000,
            active=held,
            active_unique=len(inputs),
            pending=pending,
            planned=total,
            remaining=5000 - total,
            input_digest=digest(encoded(sorted(inputs))),
            planned_inputs_sha256=digest(encoded(sorted(final))),
            replacements={
                k: dict(
                    released=r["released"],
                    replacement=sum(COUNTS[n] for n in r["sources"]),
                )
                for k, r in receipts.items()
            },
        )
        interim = HERE / "balance/capacity-uniform-3627.json"
        result["replacements"]["proof_only"] = dict(released=1, replacement=1)
        for key, r in read(HERE / "math-hold.json").items():
            result["replacements"]["uniform_" + key] = dict(
                released=r["pending"], replacement=r["pending"]
            )
        if not pending and interim.exists():
            require(
                read(interim)["planned_inputs_sha256"]
                == result["planned_inputs_sha256"]
            )
        path = interim if pending else HERE / "balance/capacity-4627.json"
        if not path.exists():
            save(path, result)
        else:
            require(dict(result, at=read(path)["at"]) == read(path))
        print(
            "active",
            len(inputs),
            "pending",
            sum(pending.values()),
            "total",
            total,
            "remaining",
            5000 - total,
        )


def attempts():
    """Read actual receipt history separately from reserved question capacity."""
    from core import controller, recovery
    from collections import Counter, defaultdict

    snapshot = {}
    for root in sorted(p.parent for p in HERE.glob("t39-*/admission.json")):
        b = root / (root.name + "-carbon")
        rows = read(POOL / (root.name + ".index"))["rows"]
        manifest = read(b / "manifest.json")
        require(len(rows) == COUNTS[root.name])
        frozen = {
            ledger.Sample(x["dataset"], x["case"], 1): x["inputs"]
            for x in manifest["cases"]
        }
        require(
            {(s.dataset, s.case) for s in frozen}
            == {(r["dataset"], r["id"]) for r in rows}
        )
        records = controller.receipts(b)
        owners = controller.owners(b, records, frozen)
        costs = recovery.counts(records)
        history = defaultdict(list)
        states = Counter()
        failures = Counter()
        for rid, rec in records.items():
            if rec["kind"] != "answer":
                continue
            require(rec["endpoint_sha256"] == read(b / "answer-endpoint.sha256"))
            require(
                all(
                    rec[k] == manifest["config"][k]
                    for k in ("commit", "owner", "tenant", "image", "revision")
                )
            )
            for cid, v in rec["inputs"].items():
                sample = ledger.Sample(**v["sample"])
                require(sample in frozen and v["files"] == frozen[sample]["files"])
                folder = b / "runs" / rid
                history[sample].append((rec["prepared"], rid, digest(encoded(v))))
                release = folder / (cid + ".released.json")
                if release.exists():
                    a = read(release)
                    require(
                        a["sample"] == vars(sample)
                        and a["run"] == rid
                        and a["no_valid_answer"]
                        and a["infra_confirmed"]
                    )
                    require(
                        sha(folder / (cid + ".superseded.json")) == a["answer"]
                        and sha(folder / (cid + ".quarantine.json")) == a["incident"]
                    )
                    require(
                        sha(folder / "receipt.json") == a["receipt"]
                        and sha(b / a["proof"]) == a["sha256"]
                    )
                    failures[a["failure"]] += 1
        for s, runs in history.items():
            require(
                len(runs) == costs[s] <= recovery.MAX_ATTEMPTS
                and len({h for _, _, h in runs}) == 1
            )
            current = owners.get(("answer", s))
            if current is None:
                states["waiting"] += 1
                continue
            require(sorted(runs)[-1][1] == current)
            if len(runs) == 1:
                continue
            answer = b / s.path / "answer.json"
            if not answer.exists():
                states["in_flight"] += 1
            else:
                result = read(answer)
                require(result["identity"]["run"] == current)
                states["returned_" + result["termination"]] += 1
        require(
            len(costs) <= len(rows)
            and sum(costs.values())
            == len(costs) + sum(failures.values()) - states["waiting"]
        )
        snapshot[root.name] = dict(
            unique=len(costs),
            attempts=sum(costs.values()),
            repeats=sum(costs.values()) - len(costs),
            failures=failures,
            replacements=states,
            commit=read(b / "recovery-update.json")["source_commit"]
            if (b / "recovery-update.json").exists()
            else manifest["config"]["source_commit"],
            receipts=digest(
                encoded(
                    sorted((rid, digest(encoded(rec))) for rid, rec in records.items())
                )
            ),
        )
        print(
            root.name,
            len(costs),
            sum(costs.values()),
            dict(failures),
            dict(states),
            flush=True,
        )
    plan = sum(COUNTS.values())
    require(plan == 4627 and 5000 - plan == 373)
    write(
        HERE / "balance/attempts.json",
        encoded(dict(at=now(), batches=snapshot, planned=plan, remaining=5000 - plan)),
        replace=True,
    )


if __name__ == "__main__":
    dict(release=release, verify=verify, attempts=attempts)[sys.argv[1]](*sys.argv[2:])
