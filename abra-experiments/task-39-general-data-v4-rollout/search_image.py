"""Authenticated private image operations tied to the Task-39 OpenResearcher draw."""

import json, shlex, sys, time, uuid, fcntl, math
from backends.fc import api
from backends.abra import require
from corpus import transfer, remote
from sources import HERE, sha, ROOT, OUT, read, save
from core.files import encoded, sha as digest

SOURCE = read(ROOT / "general-rollout/benchmarks/dr_tulu2/source.json")["image"]


def worker(action, **kwargs):
    for name in ["image_worker.py"] + (["pack_search.py"] if action == "pack" else []):
        p = HERE / name
        transfer(p, p.name, sha(p))
    req = dict(action=action, repo=api.REGISTRY + "/" + SOURCE["repo"], **kwargs)
    body = b""
    if action in ("base", "publish"):
        a = api.ACR()
        require(
            a.tag(a.repository(SOURCE["repo"]), SOURCE["tag"])["digest"]
            == SOURCE["digest"]
        )
        user, token = a.token()
        body = json.dumps(dict(user=user, token=token)).encode()
    data = json.loads(
        remote(
            "python3 -B image_worker.py " + shlex.quote(json.dumps(req)),
            body,
            timeout=5400,
        )
    )
    if "error" in data:
        print(data["error"], data["locations"], flush=True)
        raise RuntimeError("search image operation failed")
    return data


def build():
    path = HERE / "search-image.json"
    while True:
        state = remote(
            "if [ -d lucene ]; then echo ready; elif grep -qE 'Error|Exception' prepare.log; then echo failed; else ls checks|wc -l; fi"
        ).strip()
        print(api.now(), "indexed staging", state.decode(), flush=True)
        if state == b"ready":
            break
        require(state != b"failed")
        time.sleep(90)
    proof = worker("pack")
    counts = proof["totals"]
    require(
        counts["lucene_documents"] == counts["accepted"]
        and counts["rows"] == counts["accepted"] + counts["overlap"] + counts["empty"]
    )
    raw = read(ROOT / ".data/raw" / HERE.name / "corpus/tree.json")
    require(raw["revision"] == "8367703babe6e080899a48782f365c284c32b668")
    hashes = {
        i["rfilename"].split("/")[-1]: i["lfs"]["sha256"]
        for i in raw["files"]
        if i["rfilename"].endswith(".parquet")
    }
    require(len(hashes) == 98 and hashes == json.loads(remote("cat expected.json")))
    a = api.ACR()
    repo = SOURCE["repo"]
    rid = a.repository(repo)
    tag = "t39-or-" + proof["digest"][7:25]
    job = HERE / "search-build"
    job.mkdir(mode=0o700, exist_ok=True)
    receipt = job / "receipt.json"
    fixed = dict(
        batch="t39-07-researcher",
        repo=repo,
        repo_id=rid,
        tag=tag,
        base=SOURCE["digest"],
        proof=proof,
        corpus=digest(encoded(hashes)),
    )
    if not receipt.is_file():
        tags = api.tags(a, rid)
        require(tag not in tags)
        save(
            receipt,
            dict(
                **fixed,
                uuid=str(uuid.uuid4()),
                timestamp=api.now(),
                before=tags,
                before_sha256=digest(encoded(dict(sorted(tags.items())))),
            ),
        )
    record = read(receipt)
    require(
        all(record[k] == v for k, v in fixed.items())
        and tag not in record["before"]
        and record["before_sha256"]
        == digest(encoded(dict(sorted(record["before"].items()))))
    )
    current = api.tags(a, rid)
    if tag not in current:
        # One immutable tag per content digest. An interrupted attempt is reconciled here.
        worker("publish", tag=tag, digest=proof["digest"])
    image = dict(repo=repo, tag=tag, digest=proof["digest"])
    require(a.tag(rid, tag)["digest"] == proof["digest"])
    cfg = api.registry(a, repo, image["digest"])
    require(
        cfg["layers"] == proof["layers"]
        and cfg["last"] == proof["last"]
        and cfg["config"]["User"] == "1001:1001"
        and cfg["config"]["WorkingDir"] == "/app"
    )
    disk = max(
        50, 10 * math.ceil((20 + (proof["bytes"] + proof["unpacked"]) / (2**30)) / 10)
    )
    require(disk <= 256)
    save(
        path,
        dict(
            image=image,
            receipt=sha(receipt),
            corpus_revision=raw["revision"],
            shards=len(hashes),
            counts=counts,
            disk_gib=disk,
        ),
    )
    print("verified", counts, disk, flush=True)


if __name__ == "__main__":
    with (OUT / "image.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if sys.argv[1] == "base":
            print(worker("base"))
        elif sys.argv[1] == "build":
            build()
        else:
            raise ValueError("unknown action")
