"""Read back immutable registry copies. Remove only locally owned build tags after batch retirement."""

import json, os, sys
from check import D, ROOT, abra, read, sha, encoded, freeze, ledger
from images import docker

need = abra.require
images = D / "images"


def inventory():
    return [
        json.loads(s)
        for s in docker(
            "image", "ls", "--no-trunc", "--digests", "--format", "{{json .}}"
        ).splitlines()
    ]


def keys(rows):
    return sorted((x["Repository"], x["Tag"], x["Digest"], x["ID"]) for x in rows)


def owners():
    result = {}
    for b in ("workplace", "browsecomp", "dr_tulu2"):
        root = images / b
        rec = read(root / "receipt.json")
        pub = read(root / "publication/receipt.json")
        tag = rec["local"]
        ident = read(root / "built.json")["id"]
        need(
            tag == "omni-" + rec["uuid"] + ":build"
            and not any(tag.split(":")[0] in s or ident in s for s in rec["before"])
        )
        need(pub["batch"] == rec["uuid"] and pub["image"] == ident)
        transfer = read(root / "publication/transfer.json")
        need(
            transfer["removed"]
            and transfer["digest"] == read(root / "image.json")["digest"]
        )
        result[tag] = ident
    for root in sorted(images.glob("python-*")):
        rec = read(root / "receipt.json")
        ids = {read(f)["id"] for f in root.glob("20*.json") if "id" in read(f)}
        (ident,) = ids
        need(
            all(
                x["ID"] != ident and x["Repository"] + ":" + x["Tag"] != rec["tag"]
                for x in map(json.loads, rec["before"])
            )
        )
        result[rec["tag"]] = ident
    return result


def registry(snapshot):
    summary = read(snapshot)
    source = (
        ROOT / ".private/task-13-omni/cloud" / (snapshot.name.removeprefix("cloud-"))
    )
    need(sha(source.read_bytes()) == summary["snapshot_sha256"])
    tags = read(source)
    expected = []
    for f in images.glob("**/image.json"):
        d = read(f)
        expected.append((d["repo"].split("/")[-1], d["tag"], d["digest"]))
    for f in (D / "runtime/mirror").glob("**/receipt.json"):
        r = read(f)
        name = r["repo"].split("/")[-1]
        if not f.with_name("published.json").exists():
            need(r["tag"] not in tags[name])
            continue
        pub = read(f.with_name("published.json"))
        need(
            pub["repo_id"] == summary["repos"][name]["id"]
            and pub["digest"] == r["manifest"]
        )
        expected.append((name, r["tag"], r["manifest"]))
    need(expected and all(tags[name][tag] == digest for name, tag, digest in expected))
    from backends.fc import api

    acr = api.ACR()
    outer = []
    for f in D.glob("g1/*/build.json"):
        b = read(f)
        digest = b["image"].split("@")[-1]
        cfg = api.registry(acr, "spx-sandbox/abranext", digest)
        need(
            cfg["config"]["Labels"]["org.opencontainers.image.revision"] == b["commit"]
        )
        # api.registry_worker rejects every platform except linux/amd64.
        outer.append(dict(commit=b["commit"], digest=digest))
    first = sorted((D / "checks").glob("cloud-*.json"))[0]
    initial = source.with_name(first.name.removeprefix("cloud-"))
    need(sha(initial.read_bytes()) == read(first)["snapshot_sha256"])
    before = read(initial)
    for name in {repo for repo, _, _ in expected}:
        original = before.get(name, {})
        published = {tag: digest for repo, tag, digest in expected if repo == name}
        need(not original.keys() & published.keys())
        need(tags[name] == original | published)
        need(summary["repos"][name]["private"] and summary["repos"][name]["immutable"])
    return dict(
        baseline=first.name,
        snapshot=snapshot.name,
        retained=sorted(expected),
        outer=outer,
        fc_active=summary["fc_active"],
        fc_templates=summary["fc_templates"],
    )


def finish(remove):
    evidence = registry(sorted((D / "checks").glob("cloud-*.json"))[-1])
    planned = owners()
    baseline = keys(
        map(json.loads, read(images / "python-3.12-slim-trixie/receipt.json")["before"])
    )
    live = inventory()
    need(all(x in keys(live) for x in baseline))
    evidence["owned"] = planned
    receipt = images / "retirement/receipt.json"
    remaining = {}
    for row in live:
        if keys([row])[0] in baseline:
            continue
        tag = row["Repository"] + ":" + row["Tag"]
        need(planned.get(tag) == row["ID"])
        remaining[tag] = row["ID"]
    need(receipt.exists() or remaining == planned)
    need(not docker("ps", "-aq"))
    if not remove:
        if (receipt.parent / "result.json").exists():
            need(not remaining and keys(live) == baseline)
            freeze(D / "checks" / ("registry-" + evidence["snapshot"]), evidence)
        print(len(remaining), len(evidence["retained"]))
        return
    status = read(sorted((D / "checks").glob("status-*.json"))[-1])
    need(
        not status["unresolved"]
        and all(
            (p.parent / "retirement.json").exists()
            or (p.parent / "checks/reconciled.json").exists()
            for p in D.glob("omni-*/runtime.json")
        )
    )
    if not receipt.exists():
        freeze(receipt, dict(at=abra.now(), before=keys(live), **evidence))
    need(read(receipt)["owned"] == planned)
    for tag, ident in planned.items():
        if tag in remaining:
            need(docker("image", "inspect", "--format", "{{.Id}}", tag) == ident)
            docker("image", "rm", tag)
    need(
        keys(inventory()) == baseline
        and docker("info", "--format", "{{.Images}}") == "1"
    )
    if not (receipt.parent / "result.json").exists():
        freeze(
            receipt.parent / "result.json",
            dict(at=abra.now(), after=baseline, remaining=0),
        )


def alignment(remove):
    from backends.fc import api

    acr = api.ACR()
    base = next(images.glob("python@sha256-5b5fe805*"))
    rec = read(base / "receipt.json")
    pulled = read(next(base.glob("2026-12-09*.json")))
    baseline = keys([json.loads(x) for x in rec["before"]])
    need(
        rec["tag"] == pulled["digest"] and pulled["id"] not in {x[-1] for x in baseline}
    )
    owned = {}
    permanent = []
    for root in (images / "alignment/browsecomp", images / "deepcoder"):
        r = read(root / "receipt.json")
        ident = read(root / "built.json")["id"]
        remote = read(root / "image.json")
        owner = read(root / "publication/owner.json")
        pub = read(root / "publication/receipt.json")
        transfer = read(root / "publication/transfer.json")
        need(r["local"] == "omni-" + r["uuid"] + ":build" and r["base"] == pulled["id"])
        need(
            owner["batch"] == pub["batch"] == r["uuid"]
            and pub["image"] == ident == read(root / "checked.json")["image"]
        )
        need(
            transfer["removed"]
            and pub["repo"] == remote["repo"]
            and pub["tag"] == remote["tag"]
            and remote["tag"] not in pub["before"]
        )
        rid = acr.repository(remote["repo"])
        need(
            rid == owner["repo_id"]
            and acr.tag(rid, remote["tag"])["digest"]
            == remote["digest"]
            == transfer["digest"]
        )
        owned[r["local"]] = ident
        permanent.append(remote)
    owned[rec["tag"]] = pulled["id"]
    folder = images / "alignment/retirement"
    live = keys(inventory())
    remaining = {k: v for k, v in owned.items() if v in {x[-1] for x in live}}
    need(
        [x for x in live if x[-1] not in owned.values()] == baseline
        and len(live) == len(baseline) + len(remaining)
    )
    for tag, ident in remaining.items():
        need(docker("image", "inspect", "--format", "{{.Id}}", tag) == ident)
        need(not docker("ps", "-aq", "--filter", "ancestor=" + ident))
    if not remove:
        return
    if not (folder / "receipt.json").exists():
        need(remaining == owned)
        freeze(
            folder / "receipt.json",
            dict(at=abra.now(), owned=owned, permanent=permanent, before=live),
        )
    need(read(folder / "receipt.json")["owned"] == owned)
    for tag in remaining:
        docker("image", "rm", tag)
    need(
        keys(inventory()) == baseline
        and docker("info", "--format", "{{.Images}}") == "1"
    )
    if not (folder / "result.json").exists():
        freeze(folder / "result.json", dict(at=abra.now(), after=baseline, remaining=0))


if __name__ == "__main__":
    os.umask(0o077)
    operation = alignment if "--alignment" in sys.argv else finish
    if operation is alignment:
        sys.argv.remove("--alignment")
    need(sys.argv[1:] in ([], ["--remove-local"]))
    with ledger.locked(images / "retirement"):
        operation(bool(sys.argv[1:]))
