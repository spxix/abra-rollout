"""Read-only FC, registry and Docker inventory. Keep full tag maps private."""

from experiment import D, ROOT, HOME, sha, encoded, freeze, read, manifest
from backends import abra
from pathlib import Path
import os
import subprocess, sys, json, traceback

repos = "abranext deep-swe-v1.1 officeqa-pro-v1 automation-bench-v1.0.6 browsecomp-plus nemo-gym-workplace dr-tulu2-search terminal-bench-2.1 swe-smith ultraterminal deepcoder-rllm swe-rebench-v21 tmax-v11".split()


def snapshot():
    from backends.fc import api

    stamp = abra.now().replace(":", "-")
    acr = api.ACR()
    details = {}
    report = dict(
        start=stamp,
        repos={},
        fc_templates=sorted(api.inventory()),
        fc_active=sorted(api.live_sandboxes()),
    )
    details["docker"] = subprocess.check_output(
        ["docker", "image", "ls", "--no-trunc", "--digests"], text=True
    )
    for name in repos:
        r = acr.call(
            "get_repository", repo_namespace_name="spx-sandbox", repo_name=name
        )
        if r.code != "success":
            report["repos"][name] = dict(code=r.code)
            continue
        tags = dict(sorted(api.tags(acr, r.repo_id).items()))
        details[name] = tags
        report["repos"][name] = dict(
            id=r.repo_id,
            private=r.repo_type == "PRIVATE",
            immutable=r.tag_immutability,
            count=len(tags),
            sha256=sha(encoded(tags)),
        )
    freeze(HOME / "cloud" / (stamp + ".json"), details)
    report.update(finish=abra.now(), snapshot_sha256=sha(encoded(details)))
    freeze(D / "checks" / ("cloud-" + stamp + ".json"), report)
    return D / "checks" / ("cloud-" + stamp + ".json")


def mirror_ownership(name, repo, tags):
    from core.files import read

    folder = D / "runtime/mirror" / name
    abra.require(repo["private"] and repo["immutable"])
    seen = set()
    unpublished = []
    for f in folder.rglob("receipt.json"):
        r = read(f)
        tag = f.parent.name
        abra.require(r["uuid"] and r["tag"] == tag and tag not in seen)
        if not f.with_name("published.json").exists():
            # A download can fail before any push. An attempted push always needs reconciliation.
            before = r["before"] if "base" in r else r["tags_before"]
            abra.require(
                tag not in before
                and tag not in tags
                and not f.with_name("publishing.json").exists()
            )
            unpublished.append(dict(receipt_sha256=sha(f.read_bytes()), tag=tag))
            continue
        seen.add(tag)
        pub = read(f.with_name("published.json"))
        sent = read(f.with_name("publishing.json"))
        if "base" in r:
            abra.require(
                r["repo_id"] == repo["id"]
                and tag not in r["before"]
                and pub["removed"]
                and r["base"] == read(f.parents[1] / "published.json")["digest"]
            )
        else:
            abra.require(
                r["repo"].split("/")[-1] == name
                and tag not in r["tags_before"]
                and r["tags_sha256"] == sha(encoded(r["tags_before"]))
                and sent["uuid"] == r["uuid"]
                and sent["repo_id"] == pub["repo_id"] == repo["id"]
                and r["manifest"] == pub["digest"]
            )
        abra.require(tags.get(tag) == pub["digest"])
    abra.require(seen == tags.keys())
    return sorted(unpublished, key=lambda x: x["tag"])


def reconcile(path, cfg):
    """Audit frozen additions against the pre-run snapshot. No deletion calls."""
    from backends.analysis_host import ssh
    from core.files import read

    dest = D / "checks" / cfg["name"]
    baseline = read(dest / "mirror-baseline.json")
    names = {"swe_rebench": "swe-rebench-v21", "tmax": "tmax-v11"}
    current = read(path)
    prior = read(D / "checks" / baseline["baseline"])

    def tags(snapshot_path, summary):
        full = HOME / "cloud" / snapshot_path.name.removeprefix("cloud-")
        raw = full.read_bytes()
        abra.require(sha(raw) == summary["snapshot_sha256"])
        return json.loads(raw)

    before = tags(D / "checks" / baseline["baseline"], prior)
    after = tags(path, current)
    abra.require(prior["snapshot_sha256"] == baseline["snapshot_sha256"])
    summary, rows = manifest(cfg, "deepseek")
    h = summary["manifest_sha256"]
    jobs = HOME / cfg["name"] / "images.json"
    abra.require(sha(jobs.read_bytes()) == baseline["jobs_sha256"])
    frozen = {(j["group"], j["case_sha256"]): j for j in read(jobs)}
    rows = [r for r in rows if r["item"] in names]
    abra.require({(r["item"], sha(r["id"].encode())) for r in rows} == frozen.keys())
    registry_bindings = {b: {} for b in names}
    for batch in D.glob(cfg["name"] + "-*/schedule.json"):
        for b, link in read(batch)["bindings"].items():
            if b not in names:
                continue
            for key, binding in link["cases"].items():
                abra.require(registry_bindings[b].setdefault(key, binding) == binding)
    expected = {name: set() for name in names.values()}
    referenced = {name: set() for name in names.values()}
    bindings = {name: [] for name in names.values()}
    for row in rows:
        group = row["item"]
        abra.require(h == baseline["manifest_sha256"])
        key = sha(row["id"].encode())
        root = D / "runtime/mirror" / cfg["name"] / group / key
        pin = root / "source.json"
        if not pin.is_file():
            abra.require(not (root / "bound.json").exists())
            continue
        source = read(pin)
        name = names[group]
        abra.require(
            (source["case_sha256"], source["group"], source["manifest_sha256"])
            == (key, group, h)
        )
        base = "sha-" + source["dev"]["manifest"]["sha256"][:24]
        expected[name].add(base)
        tag = (
            "task-" + key[:24] + "-" + source["dev"]["manifest"]["sha256"][:12]
            if group == "tmax"
            else base
        )
        expected[name].add(tag)
        if (root / "bound.json").exists():
            binding = read(root / "bound.json")
            image = binding["image"]
            abra.require(
                binding["manifest_sha256"] == h
                and binding["case_sha256"] == key
                and binding["group"] == group
                and binding["at"] <= current["finish"]
                and image["repo"].endswith("/" + name)
                and image["tag"] == tag
                and after[name][tag] == image["digest"]
                and registry_bindings[group].get(key, dict(image=image))["image"]
                == image
                and binding["recipe"] == frozen[group, key].get("recipe")
            )
            referenced[name].update((base, tag))
            bindings[name].append(
                dict(case_sha256=key, tag=tag, digest=image["digest"])
            )

    summary = {}
    for name in sorted(expected):
        meta = current["repos"][name]
        abra.require(
            meta["id"] == prior["repos"][name]["id"]
            and meta["private"]
            and meta["immutable"]
        )
        missing = mirror_ownership(name, meta, after[name])
        abra.require(
            all(after[name].get(tag) == digest for tag, digest in before[name].items())
        )
        added = {
            tag: digest
            for tag, digest in after[name].items()
            if tag not in before[name]
        }
        abra.require(set(added) <= expected[name])
        for tag in added:
            receipt = D / "runtime/mirror" / name / tag / "receipt.json"
            if tag.startswith("task-"):
                (receipt,) = (D / "runtime/mirror" / name).glob(
                    "sha-*/" + tag + "/receipt.json"
                )
            abra.require(read(receipt)["batch"] == h)
        retained = set(added) & referenced[name]
        candidates = sorted(set(added) - retained)
        summary[name] = dict(
            preexisting=len(before[name]),
            added=len(added),
            bound=len(bindings[name]),
            added_referenced=len(retained),
            added_pending_review=candidates,
            added_sha256=sha(encoded(added)),
            bindings_sha256=sha(encoded(bindings[name])),
            unpublished=len(missing),
        )
    local_tmp = ROOT / ".local/omni/runtime"
    scratch = dict(
        observed_at=abra.now(),
        local=sum(p.is_dir() for p in local_tmp.glob("tmp*")),
        relay=int(ssh("find ~ -maxdepth 1 -type d -name 'omni-????????' | wc -l")),
    )
    evidence = dest / (
        "mirror-audit-" + scratch["observed_at"].replace(":", "-") + ".json"
    )
    freeze(
        evidence,
        dict(
            observed_at=current["finish"],
            source=path.name,
            manifest_sha256=baseline["manifest_sha256"],
            baseline=baseline["baseline"],
            repositories=summary,
            temporary_directories=scratch,
            deleted=0,
        ),
    )
    print(json.dumps(summary))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        cfg = read(Path(sys.argv[1]))
        path = snapshot()
        print(path.name, flush=True)
        if sys.argv[2:] == ["reconcile"]:
            reconcile(path, cfg)
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)
            ],
        )
        sys.exit(1)
