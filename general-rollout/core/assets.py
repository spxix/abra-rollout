"""Versioned source references and image tasks. Never deserialize task programs."""

from collections import defaultdict
import json
import re
from .files import sha, read
from .pool import records
from .prepare import BASE
from backends.abra import require
from benchmarks import adapter

CATALOG = BASE / "configs/pools.json"
REPOS = {
    "tmax": "tmax-v11",
    "swe_rebench": "swe-rebench-v21",
    "smith": "t28-smith",
    "feature": "t28-feature",
    "swe_gym": "t28-swe-gym",
}


def binding(name):
    catalog = read(CATALOG)
    if name == "browsecomp":
        return dict(
            source_sha256=sha(
                (BASE / "benchmarks/browsecomp/source.json").read_bytes()
            ),
            corpus=catalog["corpus"],
        )
    if name in catalog["pools"]:
        view = catalog["pools"][name].copy()
        return dict(
            source_sha256=view.pop("source_sha256"),
            pool_index=dict(
                view,
                pool=name,
                rescan_hits=0,
                audit_sha256=view.get("audit_sha256", catalog["audit_sha256"]),
            ),
        )
    return None


def check_index(index):
    catalog = read(CATALOG)
    require(
        index["sources"]["active"] == catalog["audit_sha256"]
        and index["sources"]["blacklist"] == catalog["blacklist_sha256"]
    )
    groups = defaultdict(dict)
    for r in index["rows"]:
        name, cid = r["dataset"], r["id"]
        require(
            cid not in groups[name]
            and re.fullmatch("[a-f0-9]{64}", r["material_sha256"])
        )
        groups[name][cid] = r
    for name, items in groups.items():
        ref = binding(name)
        adapter(name, ref)
        if name in catalog["sources"]:
            require(index["sources"][name] == catalog["sources"][name])
        if name in catalog["public"]:
            for cid, r in items.items():
                raw = json.dumps(
                    [index["sources"][name], catalog["public"][name], cid],
                    sort_keys=True,
                    ensure_ascii=False,
                    allow_nan=False,
                    separators=(",", ":"),
                ).encode()
                require(sha(raw) == r["material_sha256"])
        if name not in catalog["pools"]:
            require(all(x["item"] == name for x in items.values()))
            continue
        for raw in records(name, ref["pool_index"], items):
            record = json.loads(raw)
            row = items[record["id"]]
            unit = (
                record["split"]
                if name == "vqa"
                else "dr_tulu2_" + record["split"]
                if name == "dr_tulu2"
                else name
            )
            require(row["item"] == unit and row["material_sha256"] == sha(raw))
    return groups


def repos_for(overrides=None):
    if not overrides:
        return dict(REPOS)
    require(
        isinstance(overrides, dict)
        and overrides.keys() <= REPOS.keys()
        and all(
            isinstance(v, str) and re.fullmatch(r"[a-z0-9][a-z0-9._-]*", v)
            for v in overrides.values()
        )
    )
    return {**REPOS, **overrides}


def jobs_for(name, ids, manifest, *, repos=None):
    mapping = repos_for(repos)
    if name not in mapping or not ids:
        return []
    mod, lock, _ = adapter(name, binding(name))
    data = {r["id"]: r for r in map(json.loads, records(name, lock["pool_index"], ids))}
    recipes = mod.recipes(data, lock) if hasattr(mod, "recipes") else {}
    return [
        dict(
            group=name,
            repo=mapping[name],
            case_sha256=sha(cid.encode()),
            image=data[cid]["image"],
            manifest_sha256=manifest,
            **({"recipe": recipes[cid]} if recipes else {}),
        )
        for cid in ids
    ]


def identity(job):
    image = job["image"]
    url = image if "." in image.split("/")[0] else "docker.io/" + image
    return dict(
        group=job["group"],
        repo=job["repo"],
        case_sha256=job["case_sha256"],
        source_sha256=sha(url.encode()),
        recipe=job.get("recipe"),
        manifest_sha256=job["manifest_sha256"],
    )


def binding_for(job, folder, tags=None):
    key = job["case_sha256"]
    loc = folder / job["group"] / key
    source = read(loc / "source.json")
    bound = read(loc / "bound.json")
    for k, value in identity(job).items():
        require(source[k] == bound[k] == value)
    h = source["dev"]["manifest"]["sha256"]
    require(
        re.fullmatch("[a-f0-9]{64}", h) and source["dev"]["platform"] == "linux/amd64"
    )
    base = "sha-" + h[:24]
    tag = "task-" + key[:24] + "-" + h[:12] if job.get("recipe") else base
    image = bound["image"]
    require(
        image["repo"] == "spx-sandbox/" + job["repo"]
        and image["tag"] == tag
        and re.fullmatch(r"sha256:[a-f0-9]{64}", image["digest"])
    )
    if not job.get("recipe"):
        require(image["digest"] == "sha256:" + h)
    if tags is not None:
        require(tags[base] == "sha256:" + h and tags[tag] == image["digest"])
    return dict(
        image=image,
        **identity(job),
        base_sha256=h,
        binding_sha256=sha((loc / "bound.json").read_bytes()),
    )


def attached(name, ids, manifest, folder, tags=None, *, repos=None):
    b = binding(name)
    mapping = repos_for(repos)
    if name in mapping:
        b["cases"] = {
            job["case_sha256"]: binding_for(job, folder, tags)
            for job in jobs_for(name, ids, manifest, repos=mapping)
        }
    return b


def exclusion_index(keys):
    """A public, order-independent set of previously dispatched sample fingerprints."""
    from .files import encoded
    from .ledger import Sample

    return sorted({sha(encoded(vars(Sample(n, cid, 1)))) for n, cid in keys})
