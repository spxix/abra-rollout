"""Material-only lookahead. No formal reservation, tasks or model requests."""

import os, sys, json, time, traceback
from collections import Counter
from pathlib import Path
from batch import (
    HERE,
    PRIVATE,
    FIRST,
    assets,
    available,
    campaign,
    read,
    ledger,
    root_for,
    sha,
    encoded,
    freeze,
    require,
)
from backends import mirror as m, abra

CACHE = PRIVATE / "image-queue"
SOURCES = ("swe_gym", "smith", "feature")


def plan(n):
    root = root_for(n)
    dest = CACHE / root.name
    with ledger.locked(dest):
        current = campaign.job_list(root)
        remaining = {}
        positions = {}
        for g in SOURCES:
            issued = len(campaign.reserved_ids([g])[g])
            previous = sum(j["group"] == g for j in current)
            desired = previous * (10 - n)
            accepted = read(available.HERE / "checks/full/coverage.json")[g]["accepted"]
            remaining[g] = min(accepted - issued, desired)
            positions[g] = max(1, previous)
        if any(remaining.values()):
            spec = [f"{g}={k}" for g, k in remaining.items() if k]
            path = dest / "estimate.json"
            draft = available.ready(spec, output=(path, dest / "selection.json"))
            rows = read(path)["rows"]
            upcoming = []
            for g in SOURCES:
                ids = [r["id"] for r in rows if r["item"] == g]
                for i, j in enumerate(assets.jobs_for(g, ids, draft["index_sha256"])):
                    upcoming.append((i // positions[g], i % positions[g], j))
            upcoming = [j for _, _, j in sorted(upcoming, key=lambda t: t[:2])]
        else:
            upcoming = []

        def key(j):
            return (j["repo"], assets.identity(j)["source_sha256"])

        known = set()
        jobs = []
        for j in current + upcoming:
            if key(j) not in known:
                jobs.append(j)
                known.add(key(j))
        freeze(dest / "jobs.json", jobs)
        require((dest / "jobs.json").stat().st_mode & 0o777 == 0o600)
        require(dest.stat().st_mode & 0o777 == 0o700)
        info = dict(
            basis=root.name,
            formal_reservation=False,
            current=Counter(j["group"] for j in current),
            forecast=remaining,
            candidates=len(current) + len(upcoming),
            unique=Counter(j["group"] for j in jobs),
            unique_current=len({key(j) for j in current}),
            sha256=sha(encoded(jobs)),
            pool=sha(assets.CATALOG.read_bytes()),
        )
        freeze(root / "checks/image-queue.json", info)
        print(json.dumps(info), flush=True)


def queue(n):
    r = root_for(n)
    info = read(r / "checks/image-queue.json")
    path = CACHE / r.name / "jobs.json"
    require(
        sha(path.read_bytes()) == info["sha256"]
        and info["pool"] == sha(assets.CATALOG.read_bytes())
    )
    return read(path), info["unique_current"]


def account(n):
    """Read back lookahead tags separately from formal campaign bindings."""
    last = root_for(n)
    digest = read(last / "resources.json")["after"]
    snapshot = campaign.private(last) / "images" / ("after-" + digest + ".json")
    require(sha(snapshot.read_bytes()) == digest)
    current = read(snapshot)
    # The first campaign used the frozen repositories. Its lookahead receipts
    # must be checked against those same IDs, even after the naming migration.
    missing = {
        repo
        for f in CACHE.glob("t29-b*/ahead/before.json")
        for repo in read(f)["repos"]
        if repo not in current["repos"]
    }
    extra = {}
    if missing:
        abra.preflight(read(last / "runtime.json"))
        extra = m.snapshot(sorted(missing))
        proof = last / "checks/legacy-repositories.json"
        if not proof.exists():
            freeze(proof, extra)
        require(read(proof)["repos"] == extra["repos"])
        extra = read(proof)
        current["repos"].update(extra["repos"])
    totals = {}
    owned = set()
    for i in range(1, n):
        root = root_for(i)
        out = CACHE / root.name / "ahead"
        if not (out / "before.json").exists():
            continue
        jobs, cut = queue(i)
        before = read(out / "before.json")
        require(sha(encoded(jobs[cut:])) == before["jobs_sha256"])
        sources = {
            (j["repo"], assets.identity(j)["source_sha256"], j["manifest_sha256"])
            for j in jobs[cut:]
        }
        counts = Counter()
        for path in out.glob("mirror/*/sha-*/receipt.json"):
            folder = path.parent
            name, tag = folder.parent.name, folder.name
            previous = before["repos"][name]
            final = current["repos"][name]
            rec = read(path)
            require(
                (name, rec["source"], rec["batch"]) in sources
                and rec["repo"] == "spx-sandbox/" + name
                and rec["existing_repo"] == previous["rid"] == final["rid"]
                and tag == rec["tag"] == "sha-" + rec["manifest"][7:31]
                and tag not in previous["tags"]
                and tag not in rec["tags_before"]
                and sha(encoded(rec["tags_before"])) == rec["tags_sha256"]
            )
            if not (folder / "published.json").exists():
                counts["unconfirmed" if tag in final["tags"] else "unpublished"] += 1
                continue
            start = read(folder / "publishing.json")
            end = read(folder / "published.json")
            require(
                start["uuid"] == rec["uuid"]
                and start["repo_id"] == end["repo_id"] == final["rid"]
                and rec["manifest"] == end["digest"] == final["tags"][tag]
                and (name, tag) not in owned
            )
            owned.add((name, tag))
            counts["retained"] += 1
        totals[root.name] = counts
    return dict(
        at=current["at"],
        after=digest,
        legacy_after=sha(encoded(extra)) if extra else None,
        campaigns=totals,
        retained=len(owned),
        identity_sha256=sha(encoded(sorted(owned))),
        cloud_delete_calls=0,
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        plan(int(sys.argv[1]))
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)
