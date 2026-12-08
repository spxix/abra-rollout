from core.files import read
from . import api
from .resources import candidates, require, save


def ledger_paths(out):
    return out.glob("resources/*/templates.json")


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
                    and detail["accountID"] == api.ACCOUNT
                )
                require(
                    {x["buildID"] for x in detail["builds"]} == {row["build_id"]}
                    and row["template_alias"] in detail["aliases"]
                )
            plan.append((path, kind, key))
    return plan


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
