"""Read back all model-free Runs and exact permanent image tags. This never deletes resources."""

from control import D, PRIVATE, abra, read, freeze, sha, encoded, need
from control_status import one
from backends.fc import api
from backends.analysis_host import ssh
import concurrent.futures as cf
import os


def check():
    start = abra.now()
    paths = sorted((D / "controls").glob("*/runs/*/receipt.json"))
    with cf.ThreadPoolExecutor(5) as pool:
        runs = list(pool.map(one, paths))
    need(paths and len({r["run"] for r in runs}) == len(paths))
    need(
        all(
            r["status"] == "COMPLETED"
            and r.get("image_match")
            and r.get("metrics", {}).get("kill_ok")
            and r["metrics"].get("model_requests") == 0
            for r in runs
        )
    )
    acr = api.ACR()
    repos = {}
    for created in sorted((D / "mirror").glob("*/created.json")):
        root = created.parent
        name = root.name
        repo = acr.call(
            "get_repository", repo_namespace_name="spx-sandbox", repo_name=name
        )
        rid = read(created)["repo_id"]
        need(
            repo.code == "success"
            and repo.repo_id == rid
            and repo.repo_type == "PRIVATE"
            and repo.tag_immutability
        )
        tags = api.tags(acr, rid)
        published = {}
        absent = []
        for p in sorted(root.glob("sha-*/receipt.json")):
            item = read(p)
            tag = p.parent.name
            need(
                item["tag"] == tag
                and item["repo"] == "spx-sandbox/" + name
                and tag not in item["tags_before"]
            )
            if (p.parent / "published.json").exists():
                proof = read(p.parent / "published.json")
                need(
                    proof["repo_id"] == rid
                    and proof["digest"] == item["manifest"] == tags[tag]
                )
                published[tag] = proof["digest"]
            else:
                need(tag not in tags and not (p.parent / "publishing.json").exists())
                absent.append(tag)
        need(published == tags)
        repos[name] = dict(
            id=rid,
            private=True,
            immutable=True,
            retained=published,
            not_published=absent,
            sha256=sha(encoded(tags)),
        )
    need(set(repos) == {"swe-smith", "ultraterminal", "terminal-bench-2.1"})
    local = sum(1 for x in (PRIVATE / "runtime").glob("tmp*") if x.is_dir())
    remote = int(ssh("find ~ -maxdepth 1 -type d -name 'omni-????????' | wc -l"))
    need(local == remote == 0)
    need(paths == sorted((D / "controls").glob("*/runs/*/receipt.json")))
    result = dict(
        start=start,
        finish=abra.now(),
        runs=runs,
        repositories=repos,
        local_staging=local,
        remote_staging=remote,
        delete_calls=0,
    )
    path = D / "checks" / ("reconciled-" + sha(encoded(result))[:12] + ".json")
    freeze(path, result)
    print(path.name, len(runs), {k: len(v["retained"]) for k, v in repos.items()})


if __name__ == "__main__":
    import traceback
    from pathlib import Path

    os.umask(0o077)
    try:
        check()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)[-4:]
            ],
        )
        raise SystemExit(1)
