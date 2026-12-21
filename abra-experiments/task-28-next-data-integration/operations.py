"""Check task-owned UUIDs against eval-pre. Do not claim or delete shared resources."""

from collections import Counter
import os
import sys

from backends import abra, mirror
from core import campaign, allocation
from core.dispatch import TERMINAL
from core.files import encoded, freeze, read, sha
from gateway import COMMIT, HERE, TEACHER, JUDGE, require


def registry():
    """Recheck the task's published immutable tags, including the large original."""
    from backends.fc import api
    from concurrent.futures import ThreadPoolExecutor

    def check(p):
        image = read(p)["image"]
        acr = api.ACR()
        rid = acr.repository(image["repo"])
        require(api.tags(acr, rid).get(image["tag"]) == image["digest"])
        return p.stem, dict(image=image, proof=sha(p.read_bytes()), at=abra.now())

    root = HERE / "checks/images"
    paths = sorted(root.glob("*.bound.json")) + [root / "feature.cpu.json"]
    with ThreadPoolExecutor() as ex:
        return dict(ex.map(check, paths))


def pilot(p):
    runtime = read(p / "runtime.json")
    pin = read(p / "pilot.json")["commit"]
    require(
        runtime["commit"] == pin
        and pin in {COMMIT, read(HERE / "gateway/history.json")["commit"]}
    )
    require(read(p / "pilot.json")["judge"] == JUDGE)
    rr = read(p / "resources.json")
    require(
        not rr["cloud_delete_calls"]
        and all(
            not r["created"] and not r["unowned"] and r["reused"]
            for r in rr["repos"].values()
        )
    )
    root = campaign.private(p) / "images"
    before = read(root / "before.json")
    after = read(root / ("after-" + rr["after"] + ".json"))
    require(sha(encoded(before)) == rr["before"] and sha(encoded(after)) == rr["after"])
    totals = Counter()
    issued = []
    for sh in sorted(p.glob("t28-*")):
        # The campaign base is overridden per teacher. Verify the actual shard.
        cfg = read(sh / "config.json")
        require(all(cfg[k] == v for k, v in TEACHER.items()))
        require(read(sh / "schedule.json")["judge"] == JUDGE)
        ret = read(sh / "retirement.json")
        require(ret["readback"] and not ret["cloud_delete_calls"])
        status = read(sh / "status.json")
        require(
            status["scored"] == 1
            and status["planned"] == 1
            and not status["quarantined"]
            and not status["holds"]
            and not status["reserved_runs"]
        )
        vals = read(sh / "report.json")["timing"]
        require(vals["unit"] == "slot_seconds")
        totals.update(vals["totals"])
        for f in sorted(sh.glob("runs/*/receipt.json")):
            r = read(f)
            require(r["commit"] == pin and (f.parent / "settled.json").is_file())
            issued.append(
                dict(run=r["run_id"], prepared=r["prepared"], phase=r["kind"])
            )
    require(allocation.totals(read(p / "allocation.json")) == allocation.ZERO)
    train = read(p / "training.json")
    post = train["post_rollout"]
    report = read(p / "post-rollout" / post["version"] / "report.json")
    require(
        sha(encoded(report)) == post["report_sha256"]
        and report["kept"] == train["rows"]
        and report["eligible"] == post["eligible"]
    )
    return dict(
        post_requests=report["requests"],
        commit=runtime["source_commit"],
        revision=runtime["revision"],
        at=rr["at"],
        slots=dict(totals),
        issued=issued,
        templates_unchanged=rr["templates_unchanged"],
        snapshot_before=len(before["sandboxes"]),
        snapshot_after=len(after["sandboxes"]),
    )


def audit(done):
    pools = {}
    total = Counter()
    for p in sorted((HERE / "pilots").glob("t28-*")):
        if p.name in ("t28-multi-if", "t28-sequor"):
            key = p.name[4:].replace("-", "_")
            startup = read(HERE / f"checks/{key}.startup.json")
            require(
                startup["cleanup"] == "completed"
                and (
                    p / (p.name + "-1") / "runs" / startup["run"] / "settled.json"
                ).is_file()
            )
            continue
        if p.name == "t28-openthoughts":
            proof = read(HERE / "checks/openthoughts.startup.json")
            require(
                proof["cleanup"] == "completed"
                and proof["model_calls"] == 0
                and proof["tools"] == 0
                and (
                    p / "t28-openthoughts-1/runs" / proof["run"] / "settled.json"
                ).is_file()
            )
            continue
        if not (p / "resources.json").is_file():
            require(not done)
            continue
        summary = pilot(p)
        pools[read(p / "pilot.json")["order"][0]] = summary
        total.update(summary["slots"])
    print(len(pools), {k: round(v, 1) for k, v in total.items()}, flush=True)
    if not done:
        return
    owned = {}
    absent = {}
    for p in sorted(HERE.glob("**/runs/*/receipt.json")):
        rec = read(p)
        rid = rec["run_id"]
        require(rid == p.parent.name and rid not in owned)
        area = p.relative_to(HERE).parts[0]
        require(area in ("verification", "gateway", "pilots"))
        if area == "verification" and (p.parents[2] / "absent.json").exists():
            import subprocess

            record = read(p.parents[2] / "absent.json")
            require(
                record["run_id"] == rid
                and not record["accepted"]
                and record["status"] == 404
            )
            require(
                all(not read(f)["accepted"] for f in p.parent.glob("submit-*.json"))
            )
            result = subprocess.run(
                ["abra", "status", rid, "--json"], capture_output=True, timeout=90
            )
            require(
                result.returncode
                and f"GET api/lab/runs/{rid}: 404 not_found".encode() in result.stderr
            )
            absent[rid] = dict(
                confirmed=404, at=abra.now(), receipt=sha(p.read_bytes())
            )
            continue
        if area == "verification":
            root = p.parents[2]
            if (root / "failure.json").exists():
                incident = read(root / "failure.json")
                require(
                    incident["proof"] == sha(p.read_bytes())
                    and incident["run"] == rid
                    and incident["kill"]
                    and incident["stage"] == "create"
                    and not incident["pull"]
                    and incident["model_calls"] == 0
                    and incident["command_exit"] is None
                )
            else:
                require(read(root / "verified.json")["model_calls"] == 0)
        owned[rid] = dict(
            area=area,
            phase=rec["kind"],
            receipt=sha(p.read_bytes()),
            commit=rec["commit"],
        )
    # Each read is scoped to a submitted UUID. No reprovisioning or retirement here.
    states = Counter()
    from concurrent.futures import ThreadPoolExecutor

    def refresh(rid):
        r = abra.cli("status", rid, "--json")
        require(r["runId"] == rid and r["status"] in TERMINAL)
        return r["status"]

    with ThreadPoolExecutor() as ex:
        for entry, status in zip(owned.values(), ex.map(refresh, owned)):
            entry["status"] = status
            states[status] += 1
    from qualify import ORDER

    require(set(pools) == set(ORDER) and not any(campaign.reserved_ids(ORDER).values()))
    t = abra.now()
    current = mirror.snapshot([])
    evidence = dict(
        pilots=pools,
        registry=registry(),
        slot_seconds=dict(total),
        runs=owned,
        not_accepted=absent,
        statuses=dict(states),
        observed=t,
        shared=dict(
            at=current["at"],
            live=len(current["sandboxes"]),
            inventory_sha256=sha(encoded(current)),
            deletions=0,
        ),
    )
    freeze(
        HERE / "checks" / ("operations-" + sha(encoded(evidence))[:12] + ".json"),
        evidence,
    )
    print(len(pools), len(owned), states, t, evidence["shared"], flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    audit(sys.argv[1:] == ["close"])
