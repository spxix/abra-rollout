"""Bind disjoint live batches and image lookups to the reviewed expansion sample."""

import argparse
import json
import os
import re
import sys
import traceback
from pathlib import Path

import live
from live import D, private, read, freeze, sha, need, ledger
from preflight import inspect_inputs

COMMIT = "880da4b73c5bc08db718f6a68384fde8b026a32e"
SERVICE = "ds41_metagross_tmp_router"
HARBOR = ("swe_rebench", "tmax")


def manifest():
    raw = (private / "round4/manifest.json").read_bytes()
    digest = sha(raw)
    need(digest == read(D / "data/round4.json")["manifest_sha256"])
    rows = json.loads(raw)["rows"]
    need(len({(r["dataset"], r["id"]) for r in rows}) == len(rows) == 1312)
    return digest, [r for r in rows if r["reuse"] is None]


def select(rows, items, occupied, limit):
    need(items and set(items) <= {r["item"] for r in rows})
    units = {}
    ids = {}
    for r in rows:
        b, cid, item = r["dataset"], r["id"], r["item"]
        if item not in items or (b, cid) in occupied:
            continue
        u = units.setdefault(item, dict(dataset=b, ids=[]))
        need(u["dataset"] == b)
        if limit is not None and len(u["ids"]) >= limit:
            continue
        u["ids"].append(cid)
        ids.setdefault(b, []).append(cid)
    need(set(units) == set(items) and all(u["ids"] for u in units.values()))
    return units, ids


def isolation(key, image, digest):
    path = D / "checks/round4/isolation" / (key + ".json")
    if not path.exists():
        return None
    proof = read(path)
    need(
        proof["case_sha256"] == key
        and proof["image_digest"] == image
        and proof["manifest_sha256"] == digest
        and proof["commit"] == COMMIT
        and re.fullmatch(r"[0-9a-f-]{36}", proof["run"])
    )
    if proof["verdict"] != "pass":
        return None
    return dict(run=proof["run"], sha256=sha(path.read_bytes()), image=image)


def recovered_oracle(root, key):
    retry = root.with_name(root.name.removesuffix("-oracle") + "-retry-oracle")
    if not (retry / "result.json").exists():
        return None
    result = read(retry / "result.json")
    if result["result"]["score"] != 1:
        return None
    link = read(retry / "recovery.json")
    need(
        link["case_sha256"] == key
        and link["manifest_sha256"] == read(D / "data/round4.json")["manifest_sha256"]
    )
    original = read(
        root / "runs" / link["original"]["run"] / (root.name + ".archive.json")
    )
    need(
        original["identity"] == link["original"]
        and original["archive_sha256"] == link["archive_sha256"]
    )
    bindings = []
    for folder, identity in ((root, link["original"]), (retry, result["identity"])):
        run = identity["run"]
        cleanup = read(folder / "cleanup.json")
        need(cleanup["run"] == run and cleanup["state"] == "completed")
        archive = read(folder / "runs" / run / (folder.name + ".archive.json"))
        need(archive["identity"] == identity)
        receipt = read(folder / "runs" / run / "receipt.json")
        hashes = dict(receipt["inputs"][folder.name]["files"])
        sample = ledger.Sample("swe_rebench", folder.name, 1)
        inputs = live.archive.inputs(folder, sample, "verify", "dind")
        raw = (inputs / "task_spec.json").read_bytes()
        need(sha(raw) == hashes.pop("task_spec.json"))
        spec = json.loads(raw)
        need(
            spec.pop("instance_id") == folder.name and spec["image"] == result["image"]
        )
        bindings.append((spec, hashes))
    need(bindings[0] == bindings[1] and result["metrics"]["model_requests"] == 0)
    return retry / "result.json"


def calibrated(b, cid, split, *, require_isolation=True):
    _, lock, _ = live.adapter(b)
    key = sha(cid.encode())
    case = lock["cases"].get(key)
    if not case or case.get("control_only"):
        return False
    image = case["image"]
    prefix = "swe-" + split if b == "swe_rebench" else "tmax"
    expected = {"nop": 0}
    if b == "swe_rebench":
        if require_isolation and not isolation(
            key, image["digest"], read(D / "data/round4.json")["manifest_sha256"]
        ):
            return False
        expected["oracle"] = 1
    for kind, score in expected.items():
        name = f"round4-{prefix}-{key[:12]}-{kind}"
        path = D / "g1" / COMMIT[:12] / name / "result.json"
        if not path.exists() and kind == "oracle":
            path = recovered_oracle(path.parent, key)
        if not path or not path.exists():
            return False
        proof = read(path)
        need(proof["image"].endswith("/" + image["repo"] + "@" + image["digest"]))
        if proof["result"]["score"] != score:
            return False
    return True


def prepare(args):
    digest, rows = manifest()
    need(re.fullmatch(r"round4-[a-z0-9-]+", args.batch))
    root = D / args.batch
    hold = D / "checks/round4/swe-hold.json"
    coverage = getattr(args, "run_coverage", False)
    if coverage:
        need(args.items == ["swe_rebench"] and args.limit is None and hold.is_file())
    if "swe_rebench" in args.items and hold.exists() and not coverage:
        raise ValueError("SWE-rebench isolation incident")
    with ledger.locked(private / "round4"):
        occupied = set()
        for other in D.glob("round4-*/"):
            if other == root:
                continue
            record = read(other / "selection.json")
            need(record["manifest_sha256"] == digest)
            for u in record["units"].values():
                for cid in u["ids"]:
                    key = u["dataset"], cid
                    need(key not in occupied)
                    occupied.add(key)
        if (root / "selection.json").exists():
            prior = read(root / "selection.json")
            keys = {
                (u["dataset"], cid) for u in prior["units"].values() for cid in u["ids"]
            }
            rows = [r for r in rows if (r["dataset"], r["id"]) in keys]
        elif set(args.items).intersection(HARBOR) and not coverage:
            for _, b, row in harbor_rows():
                if b in args.items and not calibrated(b, row["id"], row.get("split")):
                    occupied.add((b, row["id"]))
        units, ids = select(rows, args.items, occupied, args.limit)
        if coverage:
            need(live.coverage_dispatch(ids, args.batch))
            approval = read(D / "checks/round4/swe-coverage-resume.json")
            controls = read(D / approval["controls"])
            need(controls["manifest_sha256"] == digest and controls["commit"] == COMMIT)
            mod, lock, _ = live.adapter("swe_rebench")
            keys = {sha(cid.encode()) for cid in ids["swe_rebench"]}
            evidence = {}
            for row in controls["rows"]:
                key = row["case_sha256"]
                if row["dataset"] == "swe_rebench" and key in keys:
                    case = lock["cases"][key]
                    need(not case.get("control_only") and case["image"] == row["image"])
                    evidence[key] = dict(image=row["image"]["digest"], calibrated=row["passed"])
            need(keys == evidence.keys())
            freeze(root / "checks/run-coverage.json", dict(approval=approval, cases=evidence))
        elif "swe_rebench" in ids:
            _, lock, _ = live.adapter("swe_rebench")
            keys = [sha(cid.encode()) for cid in ids["swe_rebench"]]
            proofs = {
                k: isolation(k, lock["cases"][k]["image"]["digest"], digest)
                for k in keys
            }
            need(all(proofs.values()))
            freeze(root / "checks/isolation.json", proofs)
        capacity = json.loads(args.capacity)
        need(
            set(capacity)
            == {
                "slots",
                "service_slots",
                "verification_slots",
                "judge_workers",
                "sandbox_slots",
                "tool_slots",
            }
        )
        need(all(type(v) is int and v >= 0 for v in capacity.values()))
        freeze(
            root / "selection.json",
            dict(manifest_sha256=digest, units=units, capacity=capacity),
        )
    need(not (root / "runtime.json").exists())
    for b, wanted in ids.items():
        proof = inspect_inputs({b: wanted}, canonical=True)
        freeze(root / "checks" / ("inputs-" + b + ".json"), proof)
    live.prepare(
        COMMIT, args.batch, ids, service=SERVICE, units=units, capacity=capacity
    )


def harbor_rows(round_name="round4"):
    from benchmarks._closed import selected_pool

    if round_name == "round4":
        digest, rows = manifest()
    elif round_name == "round5":
        raw = (private / round_name / "manifest.json").read_bytes()
        digest = sha(raw)
        need(digest == read(D / "data/round5.json")["manifest_sha256"])
        full = json.loads(raw)
        rows = full["rows"]
        need(full["seed"] == 20261215 and len(rows) == len({(r["dataset"],r["id"]) for r in rows}) == 1312)
        need(all(sum(r["dataset"] == b for r in rows) == 50 for b in HARBOR))
    else:
        raise ValueError("unsupported sample round")
    for b in HARBOR:
        _, lock, _ = live.adapter(b)
        wanted = [r["id"] for r in rows if r["dataset"] == b]
        keys = {r["id"]: r for r in rows if r["dataset"] == b}
        found = {}
        with selected_pool(lock["pool"], lock).open() as stream:
            for line in stream:
                row = json.loads(line)
                if row["id"] in keys:
                    need(row["id"] not in found)
                    if round_name == "round5":
                        need(sha(line.encode()) == keys[row["id"]]["material_sha256"])
                    found[row["id"]] = row
        need(found.keys() == keys.keys())
        for cid in wanted:
            yield digest, b, found[cid]


def pilot(args):
    import accept

    root = D / args.batch
    need(root.parent == D and root.name.startswith("round4-"))
    unit = read(root / "selection.json")["units"][args.item]
    for cid in unit["ids"]:
        decision = root / ledger.Sample(unit["dataset"], cid, 1).path / "pilot.json"
        if decision.exists() and not read(decision)["advance"]:
            return
    path = accept.pilot(root, args.item)
    evidence = read(path)
    # An in-place reward survives a service error. Keep the score and review
    # the interrupted pilot separately before allowing more requests.
    need(
        evidence["checks"]["termination"]
        in ("stop", "end_turn", "length", "max_tokens")
    )
    live.approve(root.name, args.item, evidence["sample"]["case"], path)
    print(args.item, path.name)


def stage_times(root, archived, samples, solving):
    """Retain only measured intervals. Archive lag includes polling and verification."""
    from core.timing import seconds

    units = read(root / "selection.json")["units"]
    items = {(u["dataset"], cid): k for k, u in units.items() for cid in u["ids"]}
    for path in (root / "runs").glob("*/receipt.json"):
        run = read(path)
        for key, sent in run["inputs"].items():
            s = sent["sample"]
            item = items[s["dataset"], s["case"]]
            fields = samples[item][run["kind"]]
            fields["attempt"].append(1)
            archive = path.with_name(key + ".archive.json")
            if not archive.exists():
                continue
            proof = read(archive)
            for k, source in (("queue_s", "queuedMs"), ("run_s", "runMs")):
                value = proof["timing"].get(source)
                if type(value) is int and value >= 0:
                    fields[k].append(value / 1000)
            obs = proof.get("observation") or {}
            receipt = obs.get("receipt") or {}
            start = receipt.get("started_ms")
            init = obs.get("initialization_finished_ms")
            end = receipt.get("answer_finished_ms")
            if run["kind"] == "answer" and start and end and start < end:
                solving[start] += 1
                solving[end] -= 1
            done = archived.get(run["run_id"] + "/" + key)
            for k, a, b in (
                ("initialization_s", start, init),
                ("runtime_start_to_answer_s", start, end),
                ("solve_s", init, end),
                ("answer_to_archive_event_s", end, done),
                ("prepared_to_archive_event_s", seconds(run["prepared"]) * 1000, done),
            ):
                if a is not None and b is not None and 0 < a <= b:
                    fields[k].append((b - a) / 1000)


def utilization(args):
    """Integrate overlapping batch observations. Never extend a finished batch."""
    from collections import Counter, defaultdict
    from statistics import median
    from core.timing import intervals, seconds
    from round4_analysis import dist

    changes = defaultdict(Counter)
    batches = {}
    fills = {}
    seen = set()
    samples = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    solving = Counter()
    for path in sorted(D.glob("round4-*/events.jsonl")):
        root = path.parent
        with path.open("rb") as stream:
            end = stream.seek(0, 2)
            durations = [dt for _, dt in intervals(stream, end)]
            if not durations:
                continue
            stale = 3 * median(durations)
            batches[root.name] = dict(bytes=end, stale_s=stale)
            for row, dt in intervals(stream, end):
                t = seconds(row["at"])
                cap = min(row["limits"][0], row["limits"][2])
                delta = Counter(open=cap)
                if dt > stale:
                    delta["missing"] = cap
                else:
                    delta["observed"] = cap
                    delta["answer"] = row["reserved"].get("answer", 0)
                    delta["verify"] = row["reserved"].get("verify", 0)
                    delta["judge"] = row["judge_reserved"]
                    delta["dispatchable"] = row["dispatchable"]
                    delta.update({"idle_" + k: n for k, n in row["idle_slots"].items()})
                    if row["unobserved"]:
                        delta["queue_unknown_batches"] = 1
                    else:
                        delta["queued_label"] = row["states"].get("queued", 0)
                    trace = row.get("trace")
                    if trace and t - seconds(trace["at"]) + dt <= 120:
                        delta["visible"] = trace["visible"]
                        delta["pending_response"] = trace["pending"]
                        delta["missing_trace_slots"] = trace["missing"]
                    else:
                        delta["stale_trace_batches"] = 1
                changes[t].update(delta)
                changes[t + dt].subtract(delta)
            stream.seek(0)
            previous = None
            archived = {}
            while stream.tell() < end:
                line = stream.readline(end - stream.tell())
                if not line.endswith(b"\n"):
                    break
                event = json.loads(line)
                if event["kind"] == "finished" and event["stage"] == "archive":
                    archived[event["target"]] = seconds(event["at"]) * 1000
                if event["kind"] == "snapshot":
                    previous = event["snapshot"]
                if event["kind"] != "reserve":
                    continue
                rid = event["run"]
                need(rid not in seen)
                seen.add(rid)
                if not previous or event["lane"] != "answer":
                    continue
                for first, n in previous["waiting"].items():
                    if not n or first == event["dataset"]:
                        continue
                    order = read(root / "schedule.json")["order"]
                    if order.index(first) >= order.index(event["dataset"]):
                        continue
                    key = root.name + "/" + first
                    fills.setdefault(
                        key,
                        dict(
                            previous_at=previous["at"],
                            waiting=n,
                            states=previous["unit_status"],
                            at=event["at"],
                            run=rid,
                            dataset=event["dataset"],
                            count=event["count"],
                        ),
                    )
                    break
        stage_times(root, archived, samples, solving)
    now = Counter()
    totals = Counter()
    peaks = Counter()
    last = None
    for t, diff in sorted(changes.items()):
        if last is not None:
            dt = t - last
            for k, n in now.items():
                totals[k] += n * dt
                if dt:
                    peaks[k] = max(peaks[k], n)
            totals["outside_128_target"] += max(0, 128 - now["open"]) * dt
            totals["above_128_target"] += max(0, now["open"] - 128) * dt
        now.update(diff)
        last = t
    need(not any(now.values()))
    active = peak_solving = 0
    for t in sorted(solving):
        active += solving[t]
        peak_solving = max(peak_solving, active)
    need(active == 0)
    at = live.abra.now()
    path = D / "checks/round4" / ("utilization-" + at.replace(":", "-") + ".json")
    freeze(
        path,
        dict(
            at=at,
            batches=batches,
            runs=len(seen),
            first=min(changes),
            last=last,
            integrated_seconds=totals,
            peak_observed=peaks,
            peak_runtime_start_to_answer=peak_solving,
            cross_item_examples=fills,
            stages={
                item: {
                    lane: dict(
                        attempts=len(fields["attempt"]),
                        **{k: dist(v) for k, v in fields.items() if k != "attempt"},
                    )
                    for lane, fields in lanes.items()
                }
                for item, lanes in samples.items()
            },
        ),
    )
    print(path.name, len(seen), len(fills), peaks["answer"])


def images(args):
    import concurrent.futures

    sys.path.insert(0, str(D / "runtime"))
    import registry

    jobs = list(harbor_rows())
    pairs = [(b, r["image"]) for _, b, r in jobs]
    name = "round4-" + live.abra.now().replace(":", "-") + ".json"
    freeze(private / "runtime" / name, pairs)
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        results = list(pool.map(registry.one, dict.fromkeys(pairs)))
    by_pair = dict(zip(dict.fromkeys(pairs), results, strict=True))
    output = [
        dict(by_pair[p], manifest_sha256=h, case_sha256=sha(r["id"].encode()))
        for p, (h, _, r) in zip(pairs, jobs, strict=True)
    ]
    freeze(D / "runtime" / ("registry-" + name), output)
    print(name, len(output), len(results))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("prepare")
    p.add_argument("batch")
    p.add_argument("items", nargs="+")
    p.add_argument("--limit", type=int)
    p.add_argument("--run-coverage", action="store_true")
    p.add_argument("--capacity", required=True)
    p.set_defaults(run=prepare)
    p = sub.add_parser("approve")
    p.add_argument("batch")
    p.add_argument("item")
    p.set_defaults(run=pilot)
    sub.add_parser("utilization").set_defaults(run=utilization)
    sub.add_parser("images").set_defaults(run=images)
    args = parser.parse_args()
    try:
        args.run(args)
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)[-8:]
            ],
        )
        sys.exit(1)
