"""Reconcile the full experiment resource set before the first deletion."""

import json, subprocess
import attempts
from dispatch import TERMINAL, enabled, external_runs
from . import api, cases, verify
from .resources import candidates, require, save


def read(path):
    return json.loads(path.read_bytes())


def ledger_paths(out):
    yield from out.glob("deep/*/templates.json")
    yield from out.glob("*/templates.json")


def references(out):
    ledgers = {p: read(p) for p in ledger_paths(out)}
    require(not list(out.glob("deep/*/audit.json")))
    schedule = read(out / "schedule.json")
    selected = set(schedule["order"])
    routing = read(out / "backends.json") if (out / "backends.json").exists() else {}
    dind = {b for b, v in routing.items() if v == "dind"}
    require(ledgers or dind)
    selected -= dind
    wanted = {out / b / "templates.json" for b in selected & {"office", "automation"}}
    if "deepswe" in selected:
        wanted.update(
            out / "deep" / cid / "templates.json"
            for cid in enabled(schedule, verify.LOCK)
        )
    require(wanted == ledgers.keys())
    expected = {}
    for path, m in ledgers.items():
        if path.parent.parent.name == "deep":
            cid = path.parent.name
            require(m["originals"] == {cid: verify.LOCK[cid]["image"]})
            expected[cid] = m["items"][cid]["template_id"]
            if (path.parent / "historical").exists():
                require((path.parent / "comparison.json").exists())
        else:
            src = cases.lock(path.parent.name)
            require(m["originals"] == {src["image"]["tag"]: src["image"]["digest"]})
            (item,) = m["items"].values()
            expected.update(
                {cid: item["template_id"] for cid in enabled(schedule, src["order"])}
            )
    receipts = {p.parent.name: read(p) for p in out.glob("runs/*/receipt.json")}
    for b in dind:
        order = verify.LOCK if b == "deepswe" else cases.lock(b)["order"]
        for cid in enabled(schedule, order):
            score = read(out / "scores" / (cid + ".json"))
            rec = receipts[score["run_id"]]
            path = api.PRIVATE / out.name / "answers" / (cid + ".json")
            require(api.sha(path.read_bytes()) == score["sha256"])
            r = read(path)["archive"]["receipt"]
            require(
                score["id"] == cid
                and rec["inputs"][cid]["backend"] == "dind"
                and r["image"] == cases.image(b, cid)
                and r["kill_ok"]
                and r["archive_verified"]
            )
            if b == "deepswe" and score["reason"] != "length":
                rid = score["verification_run"]
                proof = read(out / "runs" / rid / "settled.json")
                require(
                    receipts[rid]["kind"] == "verify"
                    and proof["model_requests"] == 0
                    and proof["result"]["archive_sha256"] == score["sha256"]
                    and proof["result"]["patch"] == r["patch_sha256"]
                )
    for cid in expected:
        score = read(out / "scores" / (cid + ".json"))
        require(
            score["id"] == cid
            and score["template_id"] == expected[cid]
            and score["termination_http"] == 404
            and cid in receipts[score["run_id"]]["ids"]
        )
        require(
            api.sha((api.PRIVATE / out.name / "answers" / (cid + ".json")).read_bytes())
            == score["sha256"]
        )
    unresolved = set()
    for path in out.glob("audit/*.json"):
        incident = read(path)
        rec = receipts[incident["run"]]
        require(
            incident["disposition"] == "judge_exhausted"
            and rec["benchmark"] in ("aa", "hle_diamond")
            and path.stem == incident["id"]
            and path.stem in rec["ids"]
            and path.stem not in expected
        )
        unresolved.add(path.stem)
    skipped = attempts.excluded(out)
    submitted = [
        cid
        for rec in receipts.values()
        if rec.get("kind") != "verify"
        for cid in rec["ids"]
        if cid not in skipped.get(rec.get("run_id"), set())
    ]
    require(
        len(submitted) == len(set(submitted))
        and set(submitted)
        == unresolved | {p.stem for p in (out / "scores").glob("*.json")}
    )
    for path in out.rglob("sandbox.json"):
        require(read(path).get("termination_http") == 404)
    runs = json.loads(
        subprocess.check_output(
            ["abra", "list", "--all"], stderr=subprocess.DEVNULL, timeout=120
        )
    )
    states = {r["runId"]: r["status"] for r in runs}
    require(all(states.get(rid) in TERMINAL for rid in receipts))
    peers, unknown = external_runs(out, read(out / "config.json"), receipts, runs)
    require(not unknown)
    owned = {
        item["template_id"] for m in ledgers.values() for item in m["items"].values()
    }
    for peer in peers.values():
        for row in peer["inputs"].values():
            if row.get("backend") != "dind" and row["benchmark"] in (
                "office",
                "automation",
                "deepswe",
            ):
                require(row["template_id"] not in owned)
    require(all((out / "runs" / rid / "settled.json").exists() for rid in receipts))
    save(
        out / "retirement-runs.json",
        dict(at=api.now(), settled=len(receipts), peer_runs=sorted(peers)),
    )
    return ledgers


def sibling_batches(out):
    # Only experiments in this workspace directory can supply deletion evidence.
    # Read after the cloud inventory so an observed deletion has a durable intent.
    for config in out.parent.glob("*/config.json"):
        sibling = config.parent
        if (
            sibling == out
            or sibling.is_symlink()
            or not (sibling / "schedule.json").is_file()
        ):
            continue
        for path in ledger_paths(sibling):
            require(path.resolve() == path)
            yield read(path)


def inspect_all(ledgers, acr, out=None):
    templates = api.inventory()
    live = api.live_sandboxes()
    current = {}
    owner = {}
    for path, m in ledgers.items():
        rid = m["repo_id"]
        if rid not in current:
            require(acr.repository(m["repo"]) == rid)
            current[rid] = api.tags(acr, rid)
        for item in m["items"].values():
            for key in (item["template_id"], item["tag"], item["build_tag"]):
                require(key not in owner)
                owner[key] = path
    plan = []
    # Ownership cannot be claimed by a later batch for an earlier inventory item.
    for key, path in owner.items():
        batch = ledgers[path]
        for other in ledgers.values():
            if other["started"] < batch["started"]:
                require(key not in other["before_templates"])
                if batch["repo_id"] == other["repo_id"]:
                    require(key not in other["before_tags"])
    # A tag present at creation may belong to another batch that finishes first.
    # Its disappearance is allowed only with matching ownership, digest and intent.
    removed = set()
    siblings = list(sibling_batches(out)) if out is not None else []
    for other in siblings:
        for item in other["items"].values():
            require(item.get("template_id") not in owner)
            if other["repo_id"] in current:
                require(
                    item.get("tag") not in owner and item.get("build_tag") not in owner
                )
    for other in [*ledgers.values(), *siblings]:
        if other["repo_id"] not in current:
            continue
        for item in other["items"].values():
            for field, digest in (("tag", "derived"), ("build_tag", "build_digest")):
                key = item.get(field)
                if key and key in other.get("deleting", []):
                    require(other["state"] in ("retiring", "retired"))
                    require(
                        item["batch_id"] == other["batch"]
                        and key not in other["before_tags"]
                    )
                    require(
                        item["ready"] and item["source"] in other["originals"].values()
                    )
                    if field == "build_tag":
                        require(key == api.fc_build_tag(item["build_id"]))
                    removed.add((other["repo_id"], key, item[digest]))
    for path, m in ledgers.items():
        rid = m["repo_id"]
        require(all(current[rid].get(k) == v for k, v in m["originals"].items()))
        before = {
            key: digest
            for key, digest in m["before_tags"].items()
            if key in current[rid] or (rid, key, digest) not in removed
        }
        batch = dict(m, before_tags=before)
        for kind, key in candidates(batch, templates, current[rid], live, False, True):
            if kind == "template":
                (row,) = [r for r in m["items"].values() if r["template_id"] == key]
                detail = api.fc("GET", "/templates/" + key)
                require(
                    detail["templateID"] == key
                    and detail["public"] is False
                    and detail["accountID"] == "1961882798746698"
                )
                require(
                    {x["buildID"] for x in detail["builds"]} == {row["build_id"]}
                    and row["template_alias"] in detail["aliases"]
                )
            plan.append((path, kind, key))
    return plan


def retire(out):
    out = out.resolve()
    retire_verified(out, references(out))


def retire_verified(out, ledgers):
    """Caller holds the batch lock and has reconciled all references."""
    if not ledgers:
        save(
            out / "retirement.json",
            dict(at=api.now(), batches=0, readback=True, cloud_delete_calls=0),
        )
        return
    acr = api.ACR()
    plan = inspect_all(ledgers, acr, out)
    save(
        out / "retirement-preflight.json",
        dict(
            at=api.now(),
            batches=len(ledgers),
            remaining=len(plan),
            unresolved_closed_book=sorted(p.stem for p in out.glob("audit/*.json")),
        ),
    )
    for path, kind, key in plan:
        m = ledgers[path]
        m["state"] = "retiring"
        if key not in m.setdefault("deleting", []):
            m["deleting"].append(key)
        save(path, m)
        if kind == "template":
            require(api.fc("DELETE", "/templates/" + key) in (200, 204))
        else:
            require(
                acr.call("delete_repo_tag", repo_id=m["repo_id"], tag=key).code
                == "success"
            )
    require(not inspect_all(ledgers, acr, out))
    for path, m in ledgers.items():
        m.update(state="retired", retired=api.now())
        save(path, m)
    save(
        out / "retirement.json", dict(at=api.now(), batches=len(ledgers), readback=True)
    )
