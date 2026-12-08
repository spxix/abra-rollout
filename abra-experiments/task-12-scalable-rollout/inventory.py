"""Final read-only reconciliation of every Task-12 receipt and FC/ACR candidate."""

import datetime, os, sys, traceback
from execute import D, G, read, sha, encoded, freeze, abra
from core.dispatch import TERMINAL
from backends.fc import api
from verify_export import check


def snapshot(final):
    c = read(G / "configs/config.json")
    revision = abra.cli("profile", "--json")["revision"]
    clear = abra.preflight(dict(c, revision=revision))
    own = {p.parent.name for p in D.glob("**/runs/*/receipt.json")}
    runs = abra.cli("list", "--all")
    states = {r["runId"]: r["status"] for r in runs}
    a = dict(
        observed_at=abra.now(),
        owner_verified=True,
        revision=revision,
        cleared={k: len(v) for k, v in clear.items()},
        retained=len(runs),
        task_receipts=len(own),
        unconfirmed=sorted(own - states.keys()),
        active_run_ids=sorted(k for k, v in states.items() if v not in TERMINAL),
        pending=sorted(k for k in own if states.get(k) not in TERMINAL),
    )
    templates = api.inventory()
    boxes = api.live_sandboxes()
    fc = dict(
        observed_at=abra.now(),
        template_ids=sorted(templates),
        active_sandbox_ids=sorted(boxes),
    )
    start = read(D / "g0/inventory.json")
    acr = api.ACR()
    repos = {}
    pending = []
    candidates = 0
    for p in D.glob("**/resources/*/templates.json"):
        m = read(p)
        rid = m["repo_id"]
        tags = api.tags(acr, rid)
        items = m["items"].values()
        check(len({x["template_id"] for x in items}) == len(items), "owners")
        present = sum(
            int(x["template_id"] in templates)
            + int(x["tag"] in tags)
            + int(x["build_tag"] in tags)
            for x in items
        )
        candidates += 3 * len(items)
        if m["state"] != "retired" or present:
            pending.append(str(p.relative_to(D)))
        repos[m["repo"]] = dict(
            tags=len(tags),
            tag_map_sha256=sha(encoded(dict(sorted(tags.items())))),
            all_preexisting_preserved=all(
                tags.get(k) == v for k, v in m["before_tags"].items()
            ),
            originals_match=all(tags.get(k) == v for k, v in m["originals"].items()),
            task_candidates_present=present,
        )
    result = dict(
        abra=a,
        fc=fc,
        acr=dict(observed_at=abra.now(), repos=repos, candidates=candidates),
        outstanding_ledgers=pending,
    )
    at = abra.now().replace(":", "-")
    freeze(D / "inventory" / (at + ".json"), result)
    if final:
        check(
            not a["unconfirmed"] and not a["active_run_ids"] and not pending,
            "remaining",
        )
        check(not boxes and set(templates) == set(start["fc"]["template_ids"]), "fc")
        check(
            all(
                v["all_preexisting_preserved"] and v["originals_match"]
                for v in repos.values()
            )
            and candidates == 9,
            "acr",
        )
        freeze(D / "g5/final-inventory.json", result)
    print(
        "retained",
        a["retained"],
        "own",
        len(own),
        "active",
        len(a["active_run_ids"]),
        "unresolved",
        len(pending),
        "sandbox",
        len(boxes),
        "templates",
        len(templates),
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        snapshot(sys.argv[1:] == ["final"])
    except Exception as e:
        print(
            type(e).__name__,
            [(f.name, f.lineno) for f in traceback.extract_tb(e.__traceback__)[-5:]],
        )
        sys.exit(1)
