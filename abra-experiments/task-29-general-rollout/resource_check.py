"""Read-only run and image reconciliation for a collection with unresolved records."""

import os
import sys
import time
from collections import Counter
from wave import configure

from backends import abra
from batch import (
    HERE,
    PRIVATE,
    campaign,
    encoded,
    freeze,
    ledger,
    read,
    require,
    root_for,
    sha,
)
from core import allocation
from core.dispatch import TERMINAL
from rolling import roots
from subscription import failure


def receipts(n, cfg, *, settled_only=False):
    require((root_for(n) / "checks" / ("formal-dispatch.json" if settled_only else "interim.json")).exists())
    runs = {}
    for r in roots(n):
        if not settled_only:
            require(allocation.totals(read(r / "allocation.json")) == allocation.ZERO)
        for pattern in (
            "*/runs/*/receipt.json",
            "checks/office-replay/*/runs/*/receipt.json",
        ):
            for p in r.glob(pattern):
                rec = read(p)
                folder = p.parent
                require(rec["run_id"] == folder.name and folder.name not in runs)
                require(
                    rec["experiment"] == p.parents[2].name
                    and set(rec["ids"]) == set(rec["inputs"])
                )
                require(
                    all(
                        rec[k] == cfg[k] for k in ("commit", "image", "tenant", "owner")
                    )
                )
                extra = pattern.startswith("checks/")
                q = p.parents[2] / "settled.json" if extra else folder / "settled.json"
                if settled_only and not q.is_file():
                    continue
                require(q.is_file() and (not extra or rec["kind"] == "verify"))
                runs[folder.name] = (p, extra)
    return runs


def check(p, extra):
    r = read(p)
    folder = p.parent
    rid = folder.name
    # Bound the rate of this independent audit and reuse the terminal observation.
    for wait in (0.45, 4, 15):
        time.sleep(wait)
        try:
            q = abra.cli("status", rid, "--json")
            break
        except Exception:
            if wait == 15:
                raise
    require(
        q["runId"] == rid
        and q["status"] in TERMINAL
        and q["cleanup"]["state"] == "completed"
    )
    cases = {x["id"]: x for x in q["result"]}
    require(set(cases) == set(r["ids"]) and len(cases) == len(q["result"]))
    evidence = []
    stats = Counter()
    for cid, x in cases.items():
        require(x["sessionId"] and x["taskId"])
        if r["kind"] == "verify":
            require(x["stats"]["model"]["calls"] == 0)
        archived = folder / (cid + ".archive.json")
        proof = None
        if archived.exists():
            item = read(archived)
            identity = item["identity"]
            require(
                (identity["run"], identity["session"], identity["task"])
                == (rid, x["sessionId"], x["taskId"])
            )
            proof = sha(archived.read_bytes())
        stats["archive" if proof else "no_archive"] += 1
        validated = (folder / (cid + ".validated.json")).is_file()
        released = (folder / (cid + ".released.json")).is_file()
        stats["released" if released else "validated" if validated else "audit"] += 1
        evidence.append((cid, x["sessionId"], x["taskId"], x["state"], proof))
    return {
        "at": abra.now(),
        "receipt": sha(p.read_bytes()),
        "kind": "office_replay" if extra else r["kind"],
        "cases": len(cases),
        "stats": stats,
        "state": q["status"],
        "cleanup": "completed",
        "evidence": sha(encoded(sorted(evidence))),
    }


def batch(n, cfg, *, settled_only=False):
    import json

    runs = receipts(n, cfg, settled_only=settled_only)
    dest = root_for(n) / "checks/terminal-runs.json"
    partial = PRIVATE / "terminal-audit" / f"{n}.jsonl"
    if dest.exists():
        data = read(dest)["runs"]
    else:
        data = {}
        if partial.exists():
            with partial.open("rb+") as f:
                for line in f:
                    if not line.endswith(b"\n"):
                        f.truncate(f.tell() - len(line))
                        break
                    rid, proof = json.loads(line)
                    require(rid in runs and rid not in data)
                    data[rid] = proof
        with partial.open("ab") as f:
            for rid, (p, extra) in sorted(runs.items()):
                if rid in data:
                    continue
                data[rid] = check(p, extra)
                f.write(
                    json.dumps([rid, data[rid]], separators=(",", ":")).encode() + b"\n"
                )
                f.flush()
    require(set(data) == set(runs))
    counts = Counter()
    for rid, (p, extra) in runs.items():
        v = data[rid]
        require(
            v["receipt"] == sha(p.read_bytes())
            and v["cleanup"] == "completed"
            and v["state"] in TERMINAL
        )
        counts[v["kind"] + "_runs"] += 1
        counts[v["kind"] + "_cases"] += v["cases"]
        counts.update(v["stats"])
    if settled_only:
        print(abra.now(), n, "settled only", len(data), dict(counts), flush=True)
        return data
    require(counts["answer_cases"] >= 1000)
    freeze(dest, {"runs": data, "counts": counts})
    print(abra.now(), n, len(data), dict(counts), flush=True)
    return data


def run(numbers, *, settled_only=False):
    configure()
    cfg = read(root_for(1) / "runtime.json")
    abra.preflight(cfg)
    with ledger.locked(PRIVATE / "terminal-audit"):
        all_runs = set()
        for n in numbers:
            data = batch(n, cfg, settled_only=settled_only)
            require(all_runs.isdisjoint(data))
            all_runs.update(data)
        return all_runs


def reconcile_collection():
    """Recheck all receipts, unresolved verdicts and SWE guest disk measurements."""
    from collections import defaultdict
    from core import archive, decisions, scheduler

    summary = read(HERE / "checks/collection.json")
    ids = run(range(1, 11))
    all_runs, issues, measurements = Counter(), defaultdict(Counter), defaultdict(Counter)
    pins, attempts, samples, observations = defaultdict(set), Counter(), set(), []
    audits, evidence, examples = {}, {}, {}
    for n in range(1, 11):
        base = root_for(n) / "checks"
        terminal = read(base / "terminal-runs.json")
        all_runs.update(terminal["counts"])
        evidence[base.parent.name] = sha(encoded(terminal))
        observations.extend(r["at"] for r in terminal["runs"].values())
        pending = read(base / "interim.json")["pending"]
        require(audits.keys().isdisjoint(pending))
        audits.update(pending)
        for phase in roots(n):
            for name in campaign.experiment(phase)["shards"]:
                b = phase / name
                state = scheduler.snapshot(b)
                require(scheduler.finished(state) and not state["reserved_runs"] and not state["unknown"])
                manifest = ledger.manifest(b, campaign.BASE, archived=True)
                rows = decisions.effective(b, manifest)
                if rows is None:
                    rows = dict(zip(manifest, read(b/"checks/interim-decisions.json"), strict=True))
                for s, row in rows.items():
                    key = sha(encoded(vars(s)))
                    require(key == row["sample_sha256"] and key not in samples)
                    samples.add(key)
                    if row["score"] is None:
                        issue = row["review"]["issue"]
                        require(not row["selected"])
                        issues[issue][s.dataset] += 1
                        who = row.get("identity") or pending[key]
                        require(who["run"] in terminal["runs"])
                        examples.setdefault(issue, dict(batch=n, dataset=s.dataset,
                            sample=s.index, case_sha256=sha(s.case.encode()),
                            identity={k: who[k] for k in ("run","session","task")}))
                    if s.dataset not in ("feature","smith","swe_gym"):
                        continue
                    pin = manifest[s]["image"]["digest"]
                    if key in pending:
                        p = pending[key]
                        require(p["action"] == p["kind"] == "answer" and p["digest"] == pin)
                        require(p["calls"] == 0 and p["kill_ok"] and not (b/s.path/"answer.json").exists())
                        folder = archive.packet(b,s,"answer") / p["run"]
                        a = read(folder / "archive.json")
                        require(p["archive"] == sha((folder/"archive.json").read_bytes()))
                        require(a["answer_sha256"] == sha(b"") and not any(a.get(k) for k in
                            ("assistants","tools","calls","http_attempts","quota_exhausted","payment_required")))
                        require(not a["receipt"].get("exports") and not any((folder/"files").glob("*")))
                        require(a["source"]["session"] == p["session"] and a["source"]["task"] == p["task"])
                        pins[p["stage"]].add(pin)
                        attempts[p["stage"]] += 1
                        continue
                    for kind, filename in (("answer","answer.json"),("verify","verification.json")):
                        file = b/s.path/filename
                        if not file.exists():
                            require(kind == "verify")
                            continue
                        proof = read(file)
                        proof = proof.get("artifacts",proof)
                        run_id = proof["identity"]["run"]
                        require(run_id in terminal["runs"])
                        path = archive.packet(b,s,kind)/run_id/"archive.json"
                        require(sha(path.read_bytes()) == proof["archive_sha256"])
                        receipt = read(path)["receipt"]
                        digest = receipt["image"].rsplit("@",1)[-1]
                        if kind == "answer":
                            require(pin == digest)
                            pins["answered_" + s.dataset].add(pin)
                        minimum = receipt.get("guest_disk_free_bytes",{}).get("minimum")
                        measurements[s.dataset + "/" + kind][
                            "missing" if minimum is None else "zero" if minimum == 0 else "positive"
                        ] += 1
                        if minimum == 0:
                            pins["observed_zero"].add(digest)
    queue = read(HERE / "checks/disk-queue.json")
    require({x["sample_sha256"]: x for x in queue["items"]} == audits)
    require(sum(attempts.values()) == len(queue["items"]) == len(audits))
    require(len(samples) == summary["totals"]["reserved"] == 10000)
    require({k:sum(v.values()) for k,v in issues.items()} == summary["unresolved"])
    require(len(observations) == len(ids) == sum(v for k,v in all_runs.items() if k.endswith("_runs")))
    result = dict(runs=len(ids), totals=all_runs, first_read=min(observations),
        last_read=max(observations), uuids=sha(encoded(sorted(ids))), terminal_batches=evidence,
        unresolved=issues, examples=examples, startup=attempts, disk=measurements,
        digest_counts={k:len(v) for k,v in pins.items()},
        pull_answer_overlap=len(pins["image_pull"] & pins["answered_feature"]),
        startup_zero_overlap=len((pins["image_pull"] | pins["initialization"]) & pins["observed_zero"]),
        allocation=allocation.ZERO, queue=sha(encoded(queue)), collection=sha(encoded(summary)))
    freeze(HERE / "checks/terminal-audit.json", result)
    print({k:v for k,v in result.items() if k not in ("examples","terminal_batches")})


def inventory(n, *, observation=None):
    """Observe, without retiring a shard, mutating a subscription, or deleting tags."""
    from account import current
    from backends import mirror
    from core import assets
    from native_queue import pending
    from subscription import BASE, CACHE, DATASETS, api, owned_rule, queue, rules, setup

    cfg = read(root_for(1) / "runtime.json")
    setup(1)
    configure()
    if observation is None:
        live = current(cfg)
        active_runs = len(live)
    else:
        # The scoped observation matches every live UUID, including unrelated campaigns.
        receipt = HERE / "t29-b11-mix/checks" / ("account-"+sha(encoded(observation))[:12]+".json")
        require(read(receipt)==observation and "external" in observation["active"])
        active_runs = sum(observation["active"].values())
    phases = [
        r for j in range(1, n + 1) for r in roots(j) if (r / "runtime.json").exists()
    ]
    before = {}
    for r in phases:
        p = campaign.private(r) / "images/before.json"
        require(sha(p.read_bytes()) == read(r / "preflight.json")["before"])
        before[r] = read(p)
    names = set(DATASETS.values()) | {"swe-smith"}
    for v in before.values():
        names.update(v["repos"])
    snapshot = mirror.snapshot(sorted(names))
    digest = sha(encoded(snapshot))
    freeze(PRIVATE / "terminal-audit" / ("cloud-" + digest + ".json"), snapshot)
    results = {}
    for r, v in before.items():
        jobs = campaign.job_list(r)
        report = mirror.reconcile(campaign.private(r) / "images", jobs, snapshot)
        require(report["cloud_delete_calls"] == 0)
        results[r.name] = {"before": sha(encoded(v)), "images": len(jobs), **report}
    tags = snapshot["repos"]
    acr = api.ACR()
    assigned = set()
    for f in BASE.glob("slot-*/rule.json"):
        active, rid, _ = owned_rule(acr, f.parent)
        require(rid in active and rid not in assigned)
        assigned.add(rid)
    all_rules = rules(acr)
    require(assigned <= all_rules.keys())
    work = sum(
        1
        for p in BASE.glob("slot-*/*/receipt.json")
        if not (p.parent / "verified.json").exists()
        and not (p.parent / "failed.json").exists()
    )
    pins = {}
    for index in (1, 3):
        jobs, cut = queue(index)
        for j in jobs:
            group = j["group"]
            loc = (
                campaign.private(root_for(index))
                / "images/bindings"
                / group
                / j["case_sha256"]
                / "source.json"
            )
            candidate = next(
                (CACHE / root_for(index).name).glob(
                    "*/requests/" + assets.identity(j)["source_sha256"] + "/source.json"
                ),
                loc,
            )
            h = read(candidate)["dev"]["manifest"]["sha256"]
            name = DATASETS[group]
            require(tags[name]["tags"]["sha-" + h[:24]] == "sha256:" + h)
            pins[h] = name
    original = read(root_for(1) / "checks/canonical-162-4561b783.json")
    require(sha(encoded(sorted(pins.items()))) == original["identity"])
    waiting = sum(len(list(pending(i))) for i in (1, 3))
    info = {
        "at": snapshot["at"],
        "observed": abra.now(),
        "after": digest,
        "active_runs": active_runs,
        **({"observed_by_task": observation["active"]} if observation is not None else {}),
        "tags": {k: len(v["tags"]) for k, v in tags.items()},
        "phases": results,
        "templates": len(snapshot["templates"]),
        "sandboxes": len(snapshot["sandboxes"]),
        "tasks": work,
        "pending": waiting,
        "canonical": len(pins),
        "canonical_digest": original["identity"],
        "owned_rules": len(assigned),
        "other_rules": len(all_rules) - len(assigned),
        "cloud_delete_calls": 0,
    }
    freeze(HERE / "checks" / ("cloud-" + digest[:12] + ".json"), info)
    print(
        {k: v for k, v in info.items() if k != "phases"},
        sum(v["images"] for v in results.values()),
        all(v["templates_unchanged"] for v in results.values()),
    )
    return info


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1] == "inventory":
            inventory(int(sys.argv[2]))
        elif sys.argv[1] == "settled":
            run([int(sys.argv[2])], settled_only=True)
        elif sys.argv[1:] == ["reconcile"]:
            reconcile_collection()
        else:
            run(list(map(int, sys.argv[1:])))
    except Exception as e:
        failure(e)
        sys.exit(1)
