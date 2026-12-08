"""Create independent inputs from checked publisher caches and compare frozen archives."""

import argparse, concurrent.futures, json, os, sys, traceback
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
G = ROOT / "general-eval"
sys.path.insert(0, str(G))
from cloud import api, answer, cases, verify
from cloud.resources import require, save

OLD = D.parent / "task-8-general-eval-framework"
P = api.PRIVATE / OLD.name
ORDER = ["deepswe", "office", "automation"]


def read(p):
    return json.loads(p.read_bytes())


def link(path, target):
    if not path.exists():
        path.symlink_to(target, target_is_directory=True)
    require(path.resolve() == target.resolve() and path.is_dir())


def prepare(out, commit, image, backend, small):
    private = api.PRIVATE / out.name
    private.mkdir(mode=0o700, exist_ok=True)
    require(not private.is_symlink() and not private.stat().st_mode & 0o077)
    for name in ("sources", "automation-env"):
        link(private / name, P / name)
    schedule = dict(order=ORDER)
    if small:
        schedule["ids"] = [
            next(iter(verify.LOCK)),
            *(cases.lock(b)["order"][0] for b in ORDER[1:]),
        ]
    config = read(G / "setup/config.json")
    config.update(commit=commit, image=image, slots=1 if small else 128)
    if small:
        config["verification_slots"] = 1
    if out.name == "task10-feedback":
        require(backend == "dind")
        selection = read(D / "feedback/selection.json")["replace"]
        ids = [cid for cid in cases.lock("automation")["order"] if cid in selection]
        require(len(ids) == len(selection) == 52)
        schedule = dict(order=["automation"], ids=ids)
        config["slots"] = 52
    if backend != "default":
        config["backends"] = dict.fromkeys(schedule["order"], backend)
    for name, obj in (
        ("config", config),
        ("schedule", schedule),
        ("models", read(G / "models.json")),
    ):
        cases.freeze(out / (name + ".json"), cases.encoded(obj))
    routing = cases.backends(out, config, schedule)
    hashes = []
    for b in schedule["order"]:
        order = verify.LOCK if b == "deepswe" else cases.lock(b)["order"]
        for cid in order:
            if b != "deepswe":
                ref = P / "references" / (cid + ".json")
                data = ref.read_bytes()
                require(api.sha(data) == cases.lock(b)["tasks"][cid])
                cases.freeze(private / "references" / ref.name, data)
            if routing[b] != "dind" or (small and cid not in schedule["ids"]):
                continue
            row = cases.inputs(private, b, cid, None)
            new = read(private / "inputs" / cid / "task_spec.json")
            old = read(P / "inputs" / cid / "task_spec.json")
            require(
                old.pop("execution_env") == "fc" and new.pop("execution_env") == "dind"
            )
            old.pop("template_id")
            require(
                new.pop("image") == cases.image(b, cid)
                and new.pop("limits") == cases.LIMITS
                and old == new
            )
            for name, h in row["files"].items():
                if name != "task_spec.json":
                    require(api.sha((P / "inputs" / cid / name).read_bytes()) == h)
            hashes.append(api.sha(cases.encoded(row)))
    save(
        out / "input-check.json",
        dict(
            count=len(hashes), digest=api.sha(cases.encoded(hashes)), backends=routing
        ),
    )


def replay(b):
    def one(cid):
        score = read(OLD / "scores" / (cid + ".json"))
        path = P / "answers" / (cid + ".json")
        require(
            api.sha(path.read_bytes())
            == score["sha256"]
            == path.with_suffix(".sha256").read_text()
        )
        a = read(path)["archive"]
        current = answer.external(P, cid, b, a)
        columns = ["score", "exact"] if b == "office" else ["score"]
        require(all(current[k] == score[k] for k in columns))
        return dict(id=cid, sha256=score["sha256"], **current)

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(one, cases.lock(b)["order"]))
    save(
        D / "calibration" / (b + ".json"),
        dict(
            n=len(rows),
            points=sum(r["score"] for r in rows),
            exact=sum(r["exact"] for r in rows) if b == "office" else None,
            differences=0,
            rows=rows,
        ),
    )


def reconcile():
    """Read back all Run identities, FC ledgers and original registry tags."""
    import collections, subprocess
    from dispatch import TERMINAL

    receipts = list(D.glob("**/runs/*/receipt.json"))
    runs = {p.parent.name: read(p) for p in receipts}
    require(
        len(runs) == len(receipts)
        and all(p.with_name("settled.json").is_file() for p in receipts)
    )
    require(all(r["run_id"] == k for k, r in runs.items()))
    statuses = {
        r["runId"]: r["status"]
        for r in json.loads(
            subprocess.check_output(
                ["abra", "list", "--all"], stderr=subprocess.DEVNULL, timeout=150
            )
        )
        if r["runId"] in runs
    }
    print("listed", len(statuses), "of", len(runs), flush=True)
    require(statuses.keys() == runs.keys() and set(statuses.values()) <= set(TERMINAL))
    at = api.now()
    templates = api.inventory()
    live = api.live_sandboxes()
    require(set(templates) == api.PROTECTED and not live)
    acr = api.ACR()
    sources = {}
    before = read(D / "inventory.json")
    tags = set()
    remaining = {}
    for b in ORDER:
        if b == "deepswe":
            repo = "spx-sandbox/deep-swe-v1.1"
            expected = {cid: r["image"] for cid, r in verify.LOCK.items()}
        else:
            im = cases.lock(b)["image"]
            repo = im["repo"]
            expected = {im["tag"]: im["digest"]}
        found = api.tags(acr, acr.repository(repo))
        digest = api.sha(json.dumps(found, sort_keys=True).encode())
        require(found == expected and digest == before[b]["snapshot"])
        sources[b] = dict(
            tags=len(found), digests=len(set(found.values())), snapshot=digest
        )
        tags.update(found.values())
        remaining[repo] = set(found)
    require(len(tags) == 108)
    owned = set()
    derived = set()
    for p in D.rglob("templates.json"):
        m = read(p)
        require(m["state"] == "retired")
        for item in m["items"].values():
            require(
                item["template_id"] not in templates
                and item["template_id"] not in owned
            )
            require(not ({item["tag"], item["build_tag"]} & remaining[m["repo"]]))
            owned.add(item["template_id"])
            derived.update((m["repo"], item[k]) for k in ("tag", "build_tag"))
    boxes = set()
    for p in D.rglob("sandbox.json"):
        r = read(p)
        if "template_id" in r:
            require(r["template_id"] in owned)
            require(r["termination_http"] == 404)
            boxes.add(r["sandbox_id"])
    for p in D.glob("task10-*/scores/*.json"):
        r = read(p)
        if "template_id" in r:
            require(r["template_id"] in owned)
            require(r["termination_http"] == 404)
            boxes.add(r["sandbox_id"])
    require(all(api.gone(i) == 404 for i in sorted(boxes)))
    save(
        D / "retirement.json",
        dict(
            at=api.now(),
            platform_at=at,
            run_count=len(runs),
            statuses=collections.Counter(statuses.values()),
            kinds=collections.Counter(r["kind"] for r in runs.values()),
            sandbox_ids_sha256=api.sha(cases.encoded(sorted(boxes))),
            run_ids_sha256=api.sha(cases.encoded(sorted(runs))),
            templates_retired=len(owned),
            tags_retired=len(derived),
            sandbox_404=len(boxes),
            protected=sorted(templates),
            live=len(live),
            sources=sources,
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="action", required=True)
    q = sub.add_parser("prepare")
    q.add_argument(
        "name",
        choices=[
            "task10-regression",
            "task10-feedback",
            "task10-fc-window",
            "task10-dind-window",
            "task10-default",
            "task10-explicit-fc",
        ],
    )
    q.add_argument("commit")
    q.add_argument("image")
    q.add_argument("backend", choices=["fc", "dind", "default"])
    sub.add_parser("replay").add_argument("benchmark", choices=ORDER[1:])
    sub.add_parser("reconcile")
    a = p.parse_args()
    try:
        if a.action == "reconcile":
            reconcile()
        elif a.action == "replay":
            replay(a.benchmark)
        else:
            prepare(
                D / a.name, a.commit, a.image, a.backend, a.name != "task10-regression"
            )
    except Exception as e:
        sys.exit(
            str(
                (
                    type(e).__name__,
                    [
                        (Path(f.filename).name, f.lineno)
                        for f in traceback.extract_tb(e.__traceback__)[-6:]
                    ],
                )
            )
        )
