"""Schedule one immutable campaign. Shard names are opaque identifiers."""

import subprocess
import sys
import time

from backends.abra import now, require
from . import allocation, assets, campaign, ledger
from .files import encoded, freeze, read, sha, write


def validate(cfg, shards):
    policy = cfg["scheduler"]
    groups = policy["calibration"]
    grants = policy["grants"]
    steps = policy["steps"]
    limits = cfg["limits"]
    require(groups and grants.keys() == shards.keys())
    require(steps and all(type(n) is int and n > 0 for n in steps))
    require(steps == sorted(set(steps)) and steps[-1] <= limits["slots"])
    candidates = [n for group in groups.values() for n in group]
    require(len(candidates) == len(set(candidates)))
    require(set(candidates) == {n for n, s in shards.items() if not s["pilot"]})
    require(all(isinstance(g, list) and g for g in groups.values()))
    require(
        {tuple(g) for g in groups.values()}
        == {tuple(campaign.pilot_names(s)) for s in shards.values() if s["pilot"]}
    )
    for n, spec in grants.items():
        require(spec.keys() == {"weight", "verification_slots", "judge_workers"})
        require(
            all(type(v) is int and v >= 0 for v in spec.values()) and spec["weight"]
        )
        if n in candidates:
            require(size(shards[n]) == 1)
        for k in ("verification_slots", "judge_workers"):
            require(spec[k] <= limits[k])
    # Each approved group consumes at least one singleton before bulk dispatch.
    for k in ("verification_slots", "judge_workers"):
        peak = sum(r[k] for r in grants.values()) - sum(
            min(grants[n][k] for n in group) for group in groups.values()
        )
        require(peak <= limits[k])
    require(limits["sandbox_slots"] >= steps[-1] + limits["verification_slots"])
    for model in cfg["teachers"].values():
        p, judge = model["provider"], cfg["judge"]
        if any(p[k] == judge[k] for k in ("service", "quota")):
            require(limits["service_slots"] >= steps[-1] + limits["judge_workers"])
    return policy


def size(shard):
    return sum(len(u["ids"]) for u in shard["units"].values())


def dependencies(protocol, jobs):
    """Resolve the exact bindings for each shard, including split or mixed datasets."""
    by_key = {(j["group"], j["case_sha256"]): j for j in jobs}
    require(len(by_key) == len(jobs))
    result = {}
    for name, shard in protocol["shards"].items():
        keys = [
            (u["dataset"], sha(cid.encode()))
            for u in shard["units"].values()
            if u["dataset"] in assets.REPOS
            for cid in u["ids"]
        ]
        result[name] = [by_key[k] for k in keys]
        for j in result[name]:
            require(
                j["manifest_sha256"] == protocol["config"]["index_sha256"]
                and j["repo"] == assets.REPOS[j["group"]]
            )
    require(
        {(j["group"], j["case_sha256"]) for group in result.values() for j in group}
        == by_key.keys()
    )
    return result


def bound(folder, jobs):
    for j in jobs:
        if not (folder / j["group"] / j["case_sha256"] / "bound.json").is_file():
            return False
        assets.binding_for(j, folder)
    return True


def snapshot(batch):
    path = batch / "status.json"
    return read(path) if path.exists() else {}


def finished(s):
    return bool(
        s
        and s["scored"] + s["quarantined"] == s["planned"]
        and not any(s["reserved"].values())
        and not s["holds"]
        and not s["unknown"]
    )


def capacity(protocol, name, slots):
    cfg = protocol["config"]
    spec = cfg["scheduler"]["grants"][name]
    teacher = cfg["teachers"][protocol["shards"][name]["teacher"]]["provider"]
    shared = any(teacher[k] == cfg["judge"][k] for k in ("quota", "service"))
    j, v = spec["judge_workers"], spec["verification_slots"]
    return dict(
        slots=slots,
        verification_slots=v,
        judge_workers=j,
        service_slots=slots + j if shared else 0,
        sandbox_slots=slots + v,
    )


def targets(protocol, running, cap):
    """Allocate in frozen order for equal relative load. Drain unused pilots first."""
    shards = protocol["shards"]
    grants = protocol["config"]["scheduler"]["grants"]
    demand = {}
    for n, shard in shards.items():
        if n not in running or finished(running[n]):
            continue
        s = running[n]
        if not s:
            demand[n] = size(shard)
            continue
        ready = sum(
            u["waiting"]
            for u in s["unit_status"].values()
            if not u["blocked"] and u["state"] in ("approved", "ready")
        )
        if s["unknown"] or s["quota_paused"] or s["idle_reason"] == "paused":
            ready = 0
        demand[n] = s["reserved"].get("answer", 0) + ready
    answer = dict.fromkeys(demand, 0)
    for _ in range(cap):
        ready = [n for n in demand if answer[n] < demand[n]]
        if not ready:
            break
        choice = min(
            ready,
            key=lambda n: (bool(shards[n]["pilot"]), answer[n] / grants[n]["weight"]),
        )
        answer[choice] += 1
    return {n: capacity(protocol, n, a) for n, a in answer.items()}


def rebalance(root, protocol, running, cap):
    with allocation.transaction(root) as (state, limits):
        require(
            limits == protocol["config"]["limits"]
            and cap in [0, *protocol["config"]["scheduler"]["steps"]]
        )
        wish = targets(protocol, {n: snapshot(root / n) for n in running}, cap)
        # Never replace a done controller's zero grant with an old snapshot.
        for n, rec in state.items():
            desired = wish.get(n, allocation.ZERO)
            rec["target"] = {k: min(v, desired[k]) for k, v in rec["target"].items()}
        used = allocation.totals(state)
        bounds = dict(limits, slots=cap)
        for n, desired in wish.items():
            old = allocation.charge(state[n])
            state[n]["target"] = {
                k: min(v, old[k] + max(0, bounds[k] - used[k]))
                for k, v in desired.items()
            }
            for k, v in allocation.charge(state[n]).items():
                used[k] += v - old[k]
        return used


def load(root):
    p = campaign.experiment(root)
    validate(p["config"], p["shards"])
    runtime = read(root / "runtime.json")
    require(
        runtime["source_commit"] == campaign.source_version()
        and runtime["campaign"] == read(root / "experiment.sha256")
    )
    return p


def command(batch, action):
    return [sys.executable, "-B", campaign.BASE / "rollout", action, batch]


def call(batch, action):
    print(now(), batch.name, action, flush=True)
    subprocess.run(command(batch, action), stdout=subprocess.DEVNULL, check=True)


def verify(root, protocol, checks):
    groups = protocol["config"]["scheduler"]["calibration"]
    require(list(checks) == list(groups))
    for key, names in groups.items():
        rec = checks[key]
        path = campaign.pilot_path(root, {"pilot": names})
        require(
            path.parent.name == rec["shard"]
            and sha(path.read_bytes()) == rec["accepted"]
            and read(path) == campaign.accepted(path.parent)
        )
        approval = read(path)
        scope = [
            n
            for n, shard in protocol["shards"].items()
            if path.parent.name in campaign.pilot_names(shard)
        ]
        require(
            approval["accepted"] is True
            and approval["scope"] == scope
            and approval["campaign"] == sha(encoded(protocol))
        )
        require((path.parent / "report.json").is_file())
    return sha(encoded(checks))


def calibrate(root, inspect):
    """The caller supplies only the independent, domain-specific evidence check."""
    with ledger.locked(root / "operator"):
        protocol = load(root)
        groups = protocol["config"]["scheduler"]["calibration"]
        path = root / "checks/pilots.json"
        if path.exists():
            verify(root, protocol, read(path))
            return read(path)
        jobs = dependencies(protocol, campaign.job_list(root))
        checks = {}
        for key, names in groups.items():
            for n in names:
                batch = root / n
                require(bound(campaign.private(root) / "images/bindings", jobs[n]))
                if not (batch / "manifest.sha256").exists():
                    call(batch, "prepare")
                if not (batch / "evaluation.json").exists():
                    # Calibration precedes scale.json. A paused account may still
                    # have an existing Run whose archive or grade needs collecting.
                    if not any(batch.glob("runs/*/receipt.json")):
                        from .grade import quota
                        from .quota import QuotaPaused

                        if quota(read(batch / "config.json")).paused():
                            raise QuotaPaused()
                    with allocation.transaction(root) as (state, _):
                        require(
                            all(
                                allocation.charge(r) == allocation.ZERO
                                for k, r in state.items()
                                if k != n
                            )
                        )
                        require(allocation.totals(state)["slots"] <= 1)
                        if not finished(snapshot(batch)):
                            state[n]["target"] = capacity(protocol, n, 1)
                    if not finished(snapshot(batch)) or any(
                        allocation.charge(state[n]).values()
                    ):
                        call(batch, "run")
                    s = snapshot(batch)
                    require(finished(s))
                    if s["quarantined"]:
                        (sample,) = ledger.manifest(batch, campaign.BASE, archived=True)
                        require(
                            read(batch / "quarantine" / sample.path / "incident.json")[
                                "sample"
                            ]
                            == vars(sample)
                        )
                        continue
                    call(batch, "certify")
                if not (batch / "report.json").exists():
                    call(batch, "report")
                approved = batch / "accepted.json"
                if not approved.exists():
                    # Only an independently rejected attempt authorizes a fallback.
                    from . import decisions

                    rows = ledger.manifest(batch, campaign.BASE, archived=True)
                    (decision,) = decisions.effective(batch, rows).values()
                    require(
                        not campaign.ready_for_approval(protocol["shards"][n], decision)
                    )
                    continue
                require(campaign.accepted(batch) == read(approved))
                checks[key] = dict(
                    shard=n, accepted=sha(approved.read_bytes()), **inspect(key, batch)
                )
                break
            require(key in checks)
        require(allocation.totals(read(root / "allocation.json")) == allocation.ZERO)
        verify(root, protocol, checks)
        freeze(path, checks)
        return checks


def scaled(root, protocol, proof):
    path = root / "scale.json"
    records = read(path) if path.exists() else []
    steps = [0, *protocol["config"]["scheduler"]["steps"]]
    prev = 0
    for rec in records:
        require(rec["pilots"] == proof and rec["campaign"] == sha(encoded(protocol)))
        cap = rec["slots"]
        require(type(cap) is int and steps.index(cap) <= steps.index(prev) + 1)
        prev = cap
    return records


def scale(root, slots):
    with ledger.locked(root / "resize"):
        p = load(root)
        proof = verify(root, p, read(root / "checks/pilots.json"))
        records = scaled(root, p, proof)
        steps = [0, *p["config"]["scheduler"]["steps"]]
        prev = records[-1]["slots"] if records else 0
        require(type(slots) is int and steps.index(slots) <= steps.index(prev) + 1)
        if slots != prev:
            records.append(
                dict(at=now(), slots=slots, pilots=proof, campaign=sha(encoded(p)))
            )
            write(root / "scale.json", encoded(records), replace=True)
        return slots


def schedule(root):
    with ledger.locked(root / "operator"):
        p = load(root)
        proof = verify(root, p, read(root / "checks/pilots.json"))
        if not scaled(root, p, proof):
            scale(root, p["config"]["scheduler"]["steps"][0])
        return supervise(root, p, proof)


def supervise(root, p, proof):
    shards = p["shards"]
    images = dependencies(p, campaign.job_list(root))
    bindings = campaign.private(root) / "images/bindings"
    jobs, prepared, closed, failed = {}, set(), set(), set()

    def start(n, stage):
        print(now(), n, stage, flush=True)
        jobs[n] = (
            stage,
            subprocess.Popen(command(root / n, stage), stdout=subprocess.DEVNULL),
        )

    while len(closed) + len(failed) < len(shards):
        cap = scaled(root, p, proof)[-1]["slots"]
        for n, (stage, child) in list(jobs.items()):
            if child.poll() is None:
                continue
            del jobs[n]
            s = snapshot(root / n)
            if child.returncode or (
                stage == "run" and (not finished(s) or s["quarantined"])
            ):
                print(now(), n, stage, "audit", child.returncode, flush=True)
                failed.add(n)
            elif stage == "prepare":
                prepared.add(n)
            elif stage == "run":
                start(n, "certify")
            elif stage == "certify":
                start(n, "report")
            else:
                closed.add(n)
        running = set()
        for n in shards:
            batch = root / n
            if n in closed or n in failed:
                continue
            if n in jobs:
                if jobs[n][0] == "run":
                    running.add(n)
                continue
            if (batch / "report.json").exists() and (
                batch / "evaluation.json"
            ).exists():
                closed.add(n)
                continue
            if (batch / "pause-controller").exists():
                continue
            # An orphaned controller retains its file lock and its receipts.
            try:
                with ledger.locked(batch):
                    pass
            except BlockingIOError:
                if (batch / "manifest.sha256").exists():
                    running.add(n)
                continue
            if n not in prepared:
                if sum(stage == "prepare" for stage, _ in jobs.values()) >= 3:
                    continue
                try:
                    if not bound(bindings, images[n]):
                        continue
                except (OSError, ValueError, KeyError):
                    failed.add(n)
                    print(now(), n, "invalid binding", flush=True)
                    continue
                if not (batch / "manifest.sha256").exists():
                    start(n, "prepare")
                    continue
                prepared.add(n)
            if (batch / "evaluation.json").exists():
                start(n, "report")
            elif (
                finished(snapshot(batch))
                and allocation.charge(read(root / "allocation.json")[n])
                == allocation.ZERO
            ):
                if snapshot(batch)["quarantined"]:
                    failed.add(n)
                else:
                    start(n, "certify")
            else:
                start(n, "run")
                running.add(n)
        rebalance(root, p, running, cap)
        if len(closed) + len(failed) < len(shards):
            time.sleep(5)
    require(
        not failed
        and allocation.totals(read(root / "allocation.json")) == allocation.ZERO
    )
    return dict(reported=len(closed))
