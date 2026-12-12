"""Read-only FC, registry and Docker inventory. Keep full tag maps private."""

from check import D, ROOT, abra, sha, encoded, freeze, os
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
    freeze(ROOT / ".private/task-13-omni/cloud" / (stamp + ".json"), details)
    report.update(finish=abra.now(), snapshot_sha256=sha(encoded(details)))
    freeze(D / "checks" / ("cloud-" + stamp + ".json"), report)
    print(json.dumps(report))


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


def reconcile_round5(path):
    """Audit frozen additions against the pre-run snapshot. No deletion calls."""
    from backends.analysis_host import ssh
    from core.files import read
    from round4 import harbor_rows
    from live import adapter

    dest = D / "checks/round5"
    baseline = read(dest / "mirror-baseline.json")
    names = {"swe_rebench": "swe-rebench-v21", "tmax": "tmax-v11"}
    current = read(path)
    prior = read(D / "checks" / baseline["baseline"])

    def tags(snapshot_path, summary):
        full = ROOT / ".private/task-13-omni/cloud" / snapshot_path.name.removeprefix("cloud-")
        raw = full.read_bytes()
        abra.require(sha(raw) == summary["snapshot_sha256"])
        return json.loads(raw)

    before = tags(D / "checks" / baseline["baseline"], prior)
    after = tags(path, current)
    abra.require(prior["snapshot_sha256"] == baseline["snapshot_sha256"])
    rows = list(harbor_rows("round5"))
    registry_bindings = {group: adapter(group)[1]["cases"] for group in names}
    expected = {name: set() for name in names.values()}
    referenced = {name: set() for name in names.values()}
    bindings = {name: [] for name in names.values()}
    for index, (h, group, row) in enumerate(rows):
        abra.require(h == baseline["manifest_sha256"])
        key = sha(row["id"].encode())
        root = D / "runtime/mirror/round5" / key
        pin = root / "source.json"
        if not pin.is_file():
            abra.require(not (root / "bound.json").exists())
            continue
        source = read(pin)
        name = names[group]
        abra.require((source["case_sha256"], source["index"], source["manifest_sha256"]) == (key, index, h))
        base = "sha-" + source["manifest"][:24]
        expected[name].add(base)
        tag = "task-" + key[:24] + "-" + source["manifest"][:12] if group == "tmax" else base
        expected[name].add(tag)
        if (root / "bound.json").exists():
            binding = read(root / "bound.json")
            image = binding["image"]
            abra.require(
                binding["manifest_sha256"] == h and binding["case_sha256"] == key
                and binding["index"] == index and binding["at"] <= current["finish"]
                and image["repo"].endswith("/" + name)
                and image["tag"] == tag and after[name][tag] == image["digest"]
                and registry_bindings[group][key]["image"] == image
                and not registry_bindings[group][key].get("control_only")
            )
            referenced[name].update((base, tag))
            bindings[name].append(dict(case_sha256=key, tag=tag, digest=image["digest"]))

    summary = {}
    for name in sorted(expected):
        meta = current["repos"][name]
        abra.require(meta["id"] == prior["repos"][name]["id"] and meta["private"] and meta["immutable"])
        missing = mirror_ownership(name, meta, after[name])
        abra.require(all(after[name].get(tag) == digest for tag, digest in before[name].items()))
        added = {tag: digest for tag,digest in after[name].items() if tag not in before[name]}
        abra.require(set(added) <= expected[name])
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
    local_tmp = ROOT / ".private/task-13-omni/runtime"
    scratch = dict(
        observed_at=abra.now(),
        local=sum(p.is_dir() for p in local_tmp.glob("tmp*")),
        relay=int(ssh("find ~ -maxdepth 1 -type d -name 'omni-????????' | wc -l")),
    )
    evidence = dest / ("mirror-audit-" + scratch["observed_at"].replace(":", "-") + ".json")
    freeze(evidence, dict(
        observed_at=current["finish"], source=path.name, manifest_sha256=baseline["manifest_sha256"],
        baseline=baseline["baseline"], repositories=summary, temporary_directories=scratch, deleted=0))
    print(json.dumps(summary))


def reconcile(path, *, round4=False):
    from core.files import read, write

    report = read(path)
    details = read(
        ROOT / ".private/task-13-omni/cloud" / path.name.removeprefix("cloud-")
    )
    abra.require(sha(encoded(details)) == report["snapshot_sha256"])
    state = ROOT / "abra-ops/state.json"
    data = read(state)
    task = data["tasks"][D.name]
    extra = {}
    if round4:
        from accept import expansion, selections

        digest, rows = expansion()
        allocated = selections(digest, rows)
        pending = task["pending_cloud_resources"]
        abra.require(not pending["temporary_fc"] and not pending["temporary_tags"])
        absent = {
            name: mirror_ownership(name, report["repos"][name], details[name])
            for name in ("swe-rebench-v21", "tmax-v11")
        }
        extra = dict(
            manifest_sha256=digest,
            unpublished=absent,
            deleted=0,
            batches=sorted({r.name for r in allocated.values()}),
        )
    tags = {}
    for image in task["permanent_shared_images"]:
        tags[(image["repo"].split("/")[-1], image["tag"])] = image["digest"]
    for name in ("swe-rebench-v21", "tmax-v11"):
        for p in (D / "runtime/mirror" / name).rglob("published.json"):
            published = read(p)
            receipt = read(p.parent / "receipt.json")
            abra.require(receipt["tag"] == p.parent.name)
            if "removed" in published:
                abra.require(published["removed"])
            else:
                abra.require(published["repo_id"] == report["repos"][name]["id"])
                transfers = [read(f) for f in p.parent.glob("20*.json")]
                abra.require(
                    any(
                        x.get("removed") and x.get("digest") == published["digest"]
                        for x in transfers
                    )
                )
            tags[name, p.parent.name] = published["digest"]
    abra.require(
        (round4 or len(tags) == 13)
        and all(details[n].get(t) == h for (n, t), h in tags.items())
    )
    previous = data["cloud_resources_snapshot"]
    abra.require(
        set(report["fc_templates"]) == set(previous["fc_protected_template_ids"])
        and not report["fc_active"]
    )
    docker = int(subprocess.check_output(["docker", "info", "--format", "{{.Images}}"]))
    abra.require(docker == 1)
    evidence = D / "checks" / path.name.replace("cloud-", "registry-audit-")
    if round4:
        evidence = evidence.parent / "round4" / evidence.name
    freeze(
        evidence,
        dict(
            observed_at=report["finish"],
            source=str(path.relative_to(ROOT)),
            retained=[
                dict(repo=n, tag=t, digest=h) for (n, t), h in sorted(tags.items())
            ],
            docker=docker,
            fc_templates=report["fc_templates"],
            active_fc=[],
            **extra,
        ),
    )
    key = str(evidence.relative_to(ROOT))
    previous["task13_newer_snapshot"] = dict(
        observed_at=report["finish"],
        is_historical_snapshot=True,
        fc_ephemeral_templates_pending_cleanup=[],
        acr_ephemeral_tags_pending_cleanup=[],
        fc_active_sandbox_ids=[],
        observed_template_ids=report["fc_templates"],
        retained_alignment_tags=len(tags),
        evidence=key,
    )
    task["pending_cloud_resources"] = dict(
        temporary_fc=[], temporary_tags=[], evidence=key, is_historical_snapshot=True
    )
    write(state, encoded(data), replace=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1:] == ["--reconcile", "--round5"]:
            reconcile_round5(sorted((D / "checks").glob("cloud-20*.json"))[-1])
        elif "--reconcile" in sys.argv:
            reconcile(
                sorted((D / "checks").glob("cloud-20*.json"))[-1],
                round4="--round4" in sys.argv,
            )
        else:
            snapshot()
    except Exception as e:
        print(
            type(e).__name__,
            [
                (os.path.basename(f.filename), f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-5:]
            ],
        )
        sys.exit(1)
