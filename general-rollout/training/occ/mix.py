"""Deterministic, complete-track mixture builder from already validated OCC assets."""

import copy
import json
import math
import re
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from training.reader import digest

from . import MODEL, PIN, assets, check, line, private, read, save, sha, upstream
from . import recipe as portable
from .naming import resolve
from .release import (
    F,
    S,
    asset_name,
    images,
    query_ids,
    summarize,
    totals,
    unique,
    verify,
    write_files,
)

UNITS = ("tracks", F, S)


def rank(seed, scope, key):
    return digest(f"{seed}/{scope}/{key}".encode())


def cost(track, unit):
    return 1 if unit == "tracks" else sum(p[unit] for p in track["parts"])


def quota(records, unit, goal, seed, oversample):
    """Closest cumulative prefix. Exact ties favor fewer trajectories."""
    ordered = sorted(records, key=lambda r: rank(seed, "sample", r["id"]))
    result = []
    current = 0
    while ordered and current < goal:
        for t in ordered:
            after = current + cost(t, unit)
            if abs(after - goal) >= abs(current - goal):
                return result
            result.append(t)
            current = after
        if not oversample:
            break
    return result


def frozen_selection(recipe, pools, manifest):
    """Bind exact members to validated parents. Never fall back to a quota."""
    check(recipe["shortage"] == "error" and not recipe.get("oversample"))
    check(digest(manifest) == recipe["frozen"]["sha256"])
    wanted = {}
    for raw in manifest.splitlines():
        row = json.loads(raw)
        check(row["id"] not in wanted)
        wanted[row["id"]] = row
    chosen = {}
    for src in recipe["sources"]:
        key = (src["version"], src["item"])
        check(key not in chosen and not src.get("oversample"))
        check(src["mode"] in ("frozen", "exclude") and pools[key])
        take = []
        for t in pools[key]:
            if t["id"] in wanted:
                check(wanted.pop(t["id"]) == member(t))
                take.append(t)
        check(bool(take) == (src["mode"] == "frozen"))
        chosen[key] = sum(cost(t, recipe["unit"]) for t in take), take
    check(not wanted and sum(goal for goal, _ in chosen.values()) == recipe["total"])
    return chosen


def member(track):
    return {key: track[key] for key in ("id", "version", "asset", "sha256")}


def select(recipe, pools, *, manifest=None):
    check(recipe["sources"] and recipe.get("oversample", False) in (False, True))
    unit = recipe["unit"]
    total = recipe["total"]
    seed = recipe["seed"]
    shortage = recipe["shortage"]
    check(unit in UNITS and type(total) is int and total > 0 and type(seed) is int)
    check(shortage in ("error", "cap", "redistribute"))
    check(type(recipe.get("oversample", False)) is bool)
    if "frozen" in recipe:
        check(manifest is not None)
        return frozen_selection(recipe, pools, manifest)
    check(manifest is None)
    allocated = {}
    weights = {}
    limits = {}
    methods = {}
    for src in recipe["sources"]:
        key = (src["version"], src["item"])
        check(key not in methods)
        group = pools[key]
        check(len(group) > 0 and all(cost(t, unit) > 0 for t in group))
        capacity = sum(cost(t, unit) for t in group)
        over = src.get("oversample", recipe.get("oversample", False))
        check(type(over) is bool)
        limits[key] = math.inf if over else capacity
        mode = src["mode"]
        methods[key] = mode
        if mode == "all":
            allocated[key] = capacity
        elif mode == "exclude":
            allocated[key] = 0
        elif mode == "count":
            n = src["count"]
            check(type(n) is int and n >= 0)
            if n > len(group) and not over:
                check(shortage != "error")
                n = len(group)
            allocated[key] = sum(
                cost(t, unit) for t in quota(group, "tracks", n, seed, over)
            )
        elif mode == "target":
            n = src["target"]
            check(type(n) is int and n >= 0)
            if n > limits[key]:
                check(shortage != "error")
            allocated[key] = min(n, limits[key])
        else:
            check(mode == "weight" and 0 < src["weight"] < math.inf)
            weights[key] = src["weight"]
    remaining = total - sum(allocated.values())
    check(remaining >= 0)
    while weights:
        desired = {k: remaining * w / sum(weights.values()) for k, w in weights.items()}
        limited = [k for k in weights if desired[k] > limits[k]]
        if limited and shortage == "error":
            raise ValueError("source shortage")
        if not limited or shortage == "cap":
            for k, n in desired.items():
                allocated[k] = min(n, limits[k])
            break
        for k in limited:
            allocated[k] = limits[k]
            remaining -= limits[k]
            del weights[k]
    else:
        if remaining and shortage == "error":
            raise ValueError("unallocated budget")
    if unit == "tracks":
        # Largest remainders keep exact row budgets when shares are fractional.
        whole = {k: math.floor(x) for k, x in allocated.items()}
        extra = round(sum(allocated.values())) - sum(whole.values())
        for k in sorted(whole, key=lambda k: (whole[k] - allocated[k], k))[:extra]:
            whole[k] += 1
        allocated = whole
    result = {}
    for k, mode in methods.items():
        goal = allocated[k]
        group = pools[k]
        take = (
            group[:]
            if mode == "all"
            else quota(group, unit, goal, seed, math.isinf(limits[k]))
        )
        result[k] = (goal, take)
    return result


def version_inputs(root, recipe):
    pools = defaultdict(list)
    parents = {}
    for ver in dict.fromkeys(s["version"] for s in recipe["sources"]):
        check(Path(ver).name == ver and ver not in ("", ".", ".."))
        folder = Path(recipe.get("catalogs", {}).get(ver, root / "catalog")) / ver
        proof = read(folder / "summary.json")
        check(
            proof["version"] == ver
            and proof["model"] == MODEL
            and Path(proof["root"]).name == "datasets"
        )
        for file, h in proof["hashes"].items():
            check(sha(folder / file) == h)
        with (folder / "tracks.jsonl").open("rb") as f:
            for raw in f:
                t = json.loads(raw)
                check(t["version"] == ver and t["asset"] == asset_name(ver, t["item"]))
                pools[ver, t["item"]].append(t)
        parents[ver] = {"root": proof["root"], "receipt": sha(folder / "summary.json")}
    return pools, parents


def duplicate(t, n):
    copy_t = copy.deepcopy(t)
    copy_t["original_id"] = t["id"]
    if n:
        copy_t["id"] = digest(f"{t['id']}/repeat/{n}".encode())
        for z in copy_t["parts"]:
            z["id"] = digest(f"{z['id']}/repeat/{n}".encode())
    copy_t["repeat"] = n
    return copy_t


def plan(recipe, pools, *, manifest=None):
    choices = select(recipe, pools, manifest=manifest)
    stats = []
    selected = []
    counts = Counter()
    seen = set()
    for src in recipe["sources"]:
        key = (src["version"], src["item"])
        available = pools[key]
        target, take = choices[key]
        for t in take:
            h = t["id"]
            if counts[h]:
                check(
                    src.get("oversample", recipe.get("oversample", False))
                    and (*key, h) in seen
                )
            seen.add((*key, h))
            selected.append(duplicate(t, counts[h]))
            counts[h] += 1
        stats.append(
            dict(
                **{
                    ("requested_target" if k == "target" else k): v
                    for k, v in src.items()
                },
                available=totals(available),
                target=target,
                target_ratio=target / recipe["total"],
                selected=totals(take)
                if take
                else {
                    "tracks": 0,
                    "segments": 0,
                    "full_tokens": 0,
                    "supervision_tokens": 0,
                    "images": 0,
                    "turns": 0,
                },
                rate=len(take) / len(available),
            )
        )
    check(selected)
    selected.sort(key=lambda t: rank(recipe["seed"], "order", t["id"]))
    unique(selected, repeat=any(t["repeat"] for t in selected))
    summary = summarize(selected)
    for r in stats:
        r["actual_ratio"] = (
            r["selected"][recipe["unit"]] / summary["totals"][recipe["unit"]]
        )
        r["supervision_share"] = r["selected"][S] / summary["totals"][S]
    return selected, dict(**summary, sampling=stats, unique_tracks=len(counts))


def prepare(root, recipe_path):
    import yaml

    upstream()
    recipe = resolve(yaml.safe_load(recipe_path.read_bytes()))
    data_id = portable.data_id(recipe)
    name = recipe["version"]
    check(
        re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", name)
        and name not in {x["version"] for x in recipe["sources"]}
    )
    pools, parents = version_inputs(root, recipe)
    manifest = None
    if "frozen" in recipe:
        check(
            recipe["frozen"]["parents"] == {k: v["receipt"] for k, v in parents.items()}
        )
        manifest = (root / "selection.jsonl").read_bytes()
    tracks, stats = plan(recipe, pools, manifest=manifest)
    stats["sources"] = {
        r["data_id"]: r["selected"]
        for r in stats["sampling"]
        if r["selected"]["tracks"]
    }
    for r in stats["sampling"]:
        del r["item"]
    signature = sha(recipe_path)
    stats.update(
        data_id=data_id,
        version=name,
        unit=recipe["unit"],
        target=recipe["total"],
        seed=recipe["seed"],
        oversample=recipe.get("oversample", False),
        shortage=recipe["shortage"],
        model=MODEL,
        pin=PIN,
        recipe_sha256=signature,
        parents={k: v["receipt"] for k, v in parents.items()},
    )
    return tracks, stats, parents


def run(root, recipe_path, *, verify_only=False):
    tracks, stats, parents = prepare(root, recipe_path)
    name = stats["version"]
    data_id = stats["data_id"]
    cfg = read(root / "release.json")
    out = assets.delivery(cfg, create=not verify_only)
    target = out / "mixtures" / data_id
    check(not (out / "datasets" / data_id).exists())
    check(target.resolve() == target and (not verify_only or target.is_dir()))
    index = root / "mixtures" / name
    if not verify_only:
        private(index)
    if target.exists():
        stats["sample_sha256"] = sha(index / "sample.jsonl")
        check(stats == read(index / "statistics.json"))
        with (index / "sample.jsonl").open("rb") as f:
            existing = list(map(json.loads, f))
        check(
            [(x["id"], x["version"], x["asset"]) for x in tracks]
            == [(x["id"], x["version"], x["asset"]) for x in existing]
        )
        tracks = existing
    else:
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            folder = private(Path(temp) / data_id)

            def payload(t):
                base = Path(parents[t["version"]]["root"]) / t["asset"]
                with (base / t["file"]).open("rb") as f:
                    f.seek(t["offset"])
                    data = f.read(t["bytes"])
                check(digest(data) == t["sha256"])
                t["parent_file"] = t["file"]
                t["parent_offset"] = t["offset"]
                t["parent_sha256"] = t["sha256"]
                normalized = bytearray()
                result = bytearray()
                for raw, z in zip(data.split(b"\n")[:-1], t["parts"], strict=True):
                    row = images(json.loads(raw), base, False)
                    check(row["trajectory_id"] == t["original_id"])
                    if t["repeat"]:
                        row.update(id=z["id"], trajectory_id=t["id"])
                    normalized.extend(line(row))
                    result.extend(line(images(row, folder, True)))
                if t["repeat"]:
                    t["normalized"] = digest(normalized)
                else:
                    check(data == result and digest(normalized) == t["normalized"])
                return bytes(result)

            write_files(folder, tracks, payload)
            save(folder / "benchmark_query_ids.txt", query_ids(tracks))
            save(index / "sample.jsonl", b"".join(map(line, tracks)))
            stats["sample_sha256"] = sha(index / "sample.jsonl")
            save(index / "statistics.json", stats)
            save(
                folder / "README.md",
                portable.document(
                    data_id,
                    recipe_path.read_bytes(),
                    (index / "statistics.json").read_bytes(),
                ),
            )
            check(upstream()[3].check_release_dir(folder)["ok"] and not target.exists())
            folder.rename(target)
    check(
        (target / "README.md").read_bytes()
        == portable.document(
            data_id, recipe_path.read_bytes(), (index / "statistics.json").read_bytes()
        )
    )
    proof = verify(target, tracks)
    if verify_only:
        check(proof == read(index / "validation.json"))
    else:
        save(index / "validation.json", proof)
        save(recipe_path.parent / "statistics.json", stats)
    check(
        portable.contents(target)
        == {
            "recipe.yaml": recipe_path.read_bytes(),
            "statistics.json": (recipe_path.parent / "statistics.json").read_bytes(),
        }
    )
    row = assets.entry(
        cfg,
        name,
        data_id,
        "mixture",
        f"混合训练数据，{len(tracks):,} 条原轨，含配方、逐来源统计和复现说明。",
        stats["totals"],
    )
    assets.reconcile(
        out, {data_id: row}, {name}, kind="mixture", verify_only=verify_only
    )
    print(
        data_id,
        "verified",
        stats["totals"],
        "unique",
        stats["unique_tracks"],
        flush=True,
    )
