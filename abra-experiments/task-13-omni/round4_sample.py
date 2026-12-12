"""Freeze Task-13 sampling manifests. Run with the private data venv. Never print samples."""

import argparse

import csv
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import traceback
from collections import Counter, defaultdict
from pathlib import Path

D = Path(__file__).resolve().parent
G = D.parents[1] / "general-rollout"
sys.path.insert(0, str(G))
from benchmarks import adapter
from benchmarks._closed import TASK, digest, source
from core.files import encoded, freeze, read, sha
from core.prepare import PRIVATE, SOURCES, prepare_one

SEED = 20261211
PUBLIC = {
    "arxivmath": 151,
    "apex": 12,
    "hle_diamond": 1000,
    "aa": 300,
    "ifbench": 300,
    "aa_lcr": 100,
    "mmmu_pro": 300,
    "office": 133,
    "automation": 120,
    "deepswe": 113,
    "browsecomp": 150,
}
TRAIN = [
    "deepcoder",
    "swe_rebench",
    "tmax",
    "deepmath",
    "science_open",
    "science_python",
    "workplace",
    "dr_tulu2_web",
    "dr_tulu2_finance",
    "nemotron_if",
    "ifevalg",
    "arena",
    "docvqa",
    "infographicvqa",
    "chartqa",
    "textvqa",
]
REPS = D / "checks/round3/representatives-2026-12-10T16-23-08.425188+00-00.json"
JUDGE = (
    D
    / "checks/rejudge/2cfb28cf708b07e91c24c64aeef9de001c319638c6ee135b80f610195249ef80/comparison.json"
)
DEST = TASK / "round4/manifest.json"


def need(ok, why="identity"):
    if not ok:
        raise ValueError(why)


def hashobj(x):
    return sha(
        json.dumps(
            x,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    )


def rank(item, layer, cid="", *, seed=SEED):
    return hashobj([seed, item, layer, cid])


def checked(path, h):
    need(digest(path) == h, "digest")
    return path


def dataset(item):
    if item.startswith("dr_tulu2_"):
        return "dr_tulu2"
    return "vqa" if item.endswith("vqa") or item == "chartqa" else item


# The 32K comparison supersedes the old judge helper. DR additionally restricted
# its source to Web and Finance. Bind the reviewed replacements exactly.
REVIEWED = {
    # Original Go scores replay unchanged. The expanded diagnostic only admits
    # previously unscored publisher test builds with explicit undefined symbols.
    "benchmarks/swe_rebench/__init__.py": "9828bb3ffe4ef4dad4ffa21aec9d67f9c87ea775b694464772f32f67c030f2c6",
    "benchmarks/_llm_judge.py": "9c119ddae329396287185a619e7515b7b65c912c7c3791f6fdfe7d49cb3ca7b6",
    "benchmarks/dr_tulu2/__init__.py": "fe55c9064faa81b5c5f6c29d1cea4c518079083464af0bf650f3007f492fe679",
    "benchmarks/dr_tulu2/source.json": "4004f08f5cdc8716218b70e3a892b03c886756bdfb7047f985e3780f78c9b7db",
}


def check_versions(root, manifest):
    import zipfile

    for name, expected in manifest["versions"].items():
        if not name.startswith("benchmarks/"):
            continue
        path = G / name
        if name in {
            "benchmarks/swe_rebench/source.json",
            "benchmarks/tmax/source.json",
        }:
            with zipfile.ZipFile(D / read(root / "runtime.json")["snapshot"]) as z:
                raw = z.read(name)
            need(sha(raw) == expected)
            before, now = json.loads(raw), read(path)
            before.pop("cases")
            now.pop("cases")
            need(before == now, "source drift")
        else:
            checked(path, REVIEWED.get(name, expected))


def proof():
    """Rebuild old inputs under their original limits, including attachments and references."""
    comparison = read(JUDGE)
    need(
        comparison["additional_generation"] == 0
        and comparison["config"]["max_completion_tokens"] == 32768
        and read(JUDGE.with_name("audit.json"))["comparison_sha256"] == digest(JUDGE)
    )
    judge = {
        (r["batch"], r["sample"]["dataset"], r["sample"]["case"]): r
        for r in comparison["rows"]
        if r.get("group") == "representative"
    }
    reps = read(REPS)
    out = {}
    groups = defaultdict(dict)
    for s in reps["samples"]:
        b, c = s["dataset"], s["case"]
        if b == "dr_tulu2" and c.startswith("science-"):
            continue
        need(not s["pending"] and s["index"] == 1)
        groups[s["batch"], b][c] = s
    for (batch, b), rows in sorted(groups.items()):
        root = D / batch
        path = checked(root / "manifest.json", read(root / "manifest.sha256"))
        manifest = read(path)
        check_versions(root, manifest)
        old = {x["case"]: x["inputs"] for x in manifest["cases"] if x["dataset"] == b}
        need(set(old) >= rows.keys())
        cfg = read(root / "config.json")
        mod = adapter(b)[0]
        with tempfile.TemporaryDirectory(dir=TASK) as t:
            args = [
                b,
                t,
                list(rows),
                next(iter(old.values()))["backend"],
                cfg.get("limits_by_dataset", {}).get(b, cfg.get("limits")),
                cfg.get("cloud", {}).get("registry"),
                cfg.get("solve_timeout_sec"),
            ]
            if getattr(mod, "interpreter", None):
                p = subprocess.run(
                    [PRIVATE / mod.interpreter, "-B", "-m", "core.prepare"],
                    cwd=G,
                    input=encoded(args),
                    capture_output=True,
                    check=False,
                    env=dict(os.environ, HF_HUB_OFFLINE="1", HF_DATASETS_OFFLINE="1"),
                )
                need(p.returncode == 0, "isolated material")
                rebuilt = json.loads(p.stdout)
            else:
                rebuilt = prepare_one(b, Path(t), *args[2:])
        for c, s in rows.items():
            need((b, c) not in out and rebuilt[c] == old[c], "material")
            sample = {"dataset": b, "case": c, "index": 1}
            score = root / b / c / "sample_1/score.json"
            need(read(score)["result"] == s["result"], "score")
            link = {
                "batch": batch,
                "sample": sample,
                "identity": s["identity"],
                "manifest_sha256": digest(path),
                "inputs_sha256": hashobj(old[c]),
                "score_sha256": digest(score),
            }
            if hasattr(mod, "judge_payload"):
                r = judge.pop((batch, b, c))
                need(
                    r["identity"] == s["identity"]
                    and r["reference_sha256"] == old[c]["reference"]
                    and r["sample"] == sample
                    and r["result"].get("score") is not None,
                    "judge",
                )
                link.update(
                    comparison_sha256=digest(JUDGE), comparison_row_sha256=hashobj(r)
                )
            out[b, c] = link
        print("verified", b, len(rows), flush=True)
    need(len(out) == 35 and sum("comparison_sha256" in x for x in out.values()) == 9)
    return out


def record(cid, group="all", sub="", value=None, **meta):
    return {
        "id": str(cid),
        "group": str(group),
        "sub": str(sub),
        "value": value,
        "meta": meta,
    }


def parquet(p, cols):
    import pyarrow.parquet as pq

    for batch in pq.ParquetFile(p).iter_batches(
        batch_size=32, columns=cols, use_threads=False
    ):
        yield from batch.to_pylist()


def public(b, lock, black):
    if b in ("automation", "browsecomp", "mmmu_pro"):
        ids = read(
            checked(TASK / "data/samples" / (b + ".json"), black[b]["sample"]["sha256"])
        )
        need(len(set(ids)) == PUBLIC[b])
        if b == "mmmu_pro":
            wanted = set(ids)
            for name in sorted(lock["files"]):
                for r in parquet(source(lock, name), ["id", "subject"]):
                    if str(r["id"]) in wanted:
                        yield record(r["id"], r["subject"])
        else:
            if b == "browsecomp":
                checked(TASK / "data/browsecomp.jsonl", lock["data_sha256"])
            for cid in ids:
                if b == "automation":
                    need(cid in lock["tasks"])
                yield record(cid, cid.split("-")[0] if b == "automation" else "all")
    elif b in ("arxivmath", "apex", "hle_diamond"):
        for name, m in lock.items():
            if not name.endswith(".parquet"):
                continue
            cols = ["image", "category"] if b == "hle_diamond" else ["problem"]
            for i, r in enumerate(
                parquet(checked(SOURCES / name, m["sha256"]), cols), 1
            ):
                if b == "hle_diamond":
                    yield record(
                        f"hle-diamond-{i:04}",
                        "image" if r["image"] else "text",
                        r["category"],
                    )
                elif b == "apex":
                    yield record(i)
                else:
                    yield record(name[:-8].replace("_", "-") + f"-{i:04}", name[:-8])
    elif b in ("aa", "office"):
        n = "AA-Omniscience_dataset_public.csv"
        p = (
            checked(SOURCES / n, lock[n]["sha256"])
            if b == "aa"
            else checked(
                SOURCES / "office/table.csv", lock["files"]["officeqa_pro.csv"]
            )
        )
        with p.open(encoding="utf-8-sig", newline="") as f:
            for i, r in enumerate(csv.DictReader(f), 1):
                if b == "aa":
                    yield record(f"aa-{i:04}", r["domain"], topic=r["subtopic"])
                else:
                    yield record(f"office-{i}", value=len(r["question"]))
    elif b == "aa_lcr":
        for cid, group, _, prompt, _ in adapter(b)[0].rows(lock):
            yield record(cid, group, chars=len(prompt.decode()))
    elif b == "ifbench":
        for i, r in enumerate(
            parquet(
                source(lock, "data/train-00000-of-00001.parquet"),
                ["instruction_id_list"],
            ),
            1,
        ):
            ids = r["instruction_id_list"]
            yield record(f"if-{i:03}", len(ids), types=ids)
    elif b == "deepswe":
        for cid, x in lock["cases"].items():
            cfg = tomllib.loads(
                checked(
                    SOURCES / "deep" / cid / "task.toml", x["files"]["task.toml"]
                ).read_text()
            )
            repo = (
                cfg["metadata"]["repository_url"]
                .lower()
                .rstrip("/")
                .removesuffix(".git")
            )
            yield record(cid, repo, budget=cfg["agent"]["timeout_sec"])
    else:
        raise ValueError("unknown source")


def training(b, r):
    c, s = r["id"], r["split"]
    if b == "swe_rebench":
        return record(c, s, r["repo"])
    if b == "tmax":
        return record(c, s)
    if b == "deepcoder":
        return record(c, s, "function" if r["reference"].get("fn_name") else "stdio")
    if b == "deepmath":
        return record(c, r["difficulty"])
    if b == "workplace":
        return record(c, s, "actions" if r["reference"]["ground_truth"] else "empty")
    if b in ("nemotron_if", "ifevalg"):
        ids = r["reference"]["instruction_id_list"]
        return record(c, len(ids), types=ids)
    if b == "vqa":
        w, h = r["size"]
        return record(
            c,
            r["variant"] or "all",
            value=w * h,
            width=w,
            height=h,
            disagreement=len(set(r["reference"].get("answers", []))) > 1,
        )
    return record(c, value=len(r["prompt"]))


def pools(b, active):
    entry = active["pools"][b]
    lock = adapter(b)[1]
    need(
        lock["accepted_sha256"] == entry["sha256"]
        and lock["pool_version"] == "round3"
        and entry["rescan_hits"] == 0
    )
    p = TASK / "pools/round3" / f"{b}-accepted-{entry['sha256']}.jsonl"
    import hashlib

    h = hashlib.sha256()
    result = defaultdict(list)
    counts = Counter()
    seen = set()
    with p.open("rb") as f:
        for line in f:
            h.update(line)
            r = json.loads(line)
            s = r["split"]
            counts[s] += 1
            item = s if b == "vqa" else "dr_tulu2_" + s if b == "dr_tulu2" else b
            row = training(b, r)
            need(item in TRAIN and row["id"] not in seen)
            seen.add(row["id"])
            row["material_sha256"] = sha(line)
            result[item].append(row)
    need(
        counts == entry["coverage"]
        and len(seen) == entry["accepted"]
        and h.hexdigest() == entry["sha256"]
    )
    return result


EXPLICIT = {
    "arxivmath": {"arxiv": 34, "arxiv_june": 16},
    "hle_diamond": {"text": 36, "image": 14},
    "deepcoder": {"lcbv5": 10, "primeintellect": 20, "taco": 20},
    "workplace": {"train": 35, "validation": 15},
    "chartqa": {"human": 40, "augmented": 10},
}
EQUAL = {"automation": 6, "mmmu_pro": 30, "tmax": 9, "swe_rebench": 5}


def quotas(cap, total, fixed, tie, explicit=None, equal=False):
    """Cover strata first, then apportion remaining capacity by largest remainder."""
    need(
        0 <= sum(fixed.values()) <= total <= sum(cap.values())
        and set(fixed) <= set(cap)
    )
    q = {k: fixed.get(k, 0) for k in cap}
    need(all(0 <= q[k] <= cap[k] for k in q))
    if explicit is not None:
        need(set(explicit) == set(cap) and sum(explicit.values()) == total)
        q = {k: max(q[k], min(cap[k], explicit[k])) for k in q}
        while sum(q.values()) > total:
            k = min(
                (k for k in q if q[k] > fixed.get(k, 0)), key=lambda k: (-q[k], tie(k))
            )
            q[k] -= 1
    left = total - sum(q.values())
    for k in sorted(q, key=tie):
        if left and not q[k] and cap[k]:
            q[k] += 1
            left -= 1
    if equal:
        while left:
            k = min((k for k in q if q[k] < cap[k]), key=lambda k: (q[k], tie(k)))
            q[k] += 1
            left -= 1
    if left:
        room = {k: cap[k] - q[k] for k in cap}
        n = sum(room.values())
        for k in q:
            q[k] += left * room[k] // n
        for k in sorted(q, key=lambda k: (-(left * room[k] % n), tie(k)))[
            : total - sum(q.values())
        ]:
            q[k] += 1
    need(sum(q.values()) == total and all(q[k] <= cap[k] for k in q))
    return q


def group(rows, key):
    d = defaultdict(list)
    for r in rows:
        d[r[key]].append(r)
    return d


def stratify(item, rows, seed=SEED):
    if item in {
        "office",
        "science_open",
        "science_python",
        "dr_tulu2_web",
        "dr_tulu2_finance",
        "arena",
        "chartqa",
        "docvqa",
        "infographicvqa",
        "textvqa",
    }:
        for g, part in group(rows, "group").items():
            valid = [r for r in part if r["value"] is not None]
            for r in part:
                r["sub"] = "missing"
            valid.sort(key=lambda r: (r["value"], rank(item, g, r["id"], seed=seed)))
            for i, r in enumerate(valid):
                r["sub"] = "q" + str(1 + 5 * i // len(valid))
    for r in rows:
        r["stratum"] = r["group"] + ("/" + r["sub"] if r["sub"] else "")
        r["order"] = rank(item, r["stratum"], r["id"], seed=seed)


def coverage(rows):
    meta = [r["meta"] for r in rows]
    out = {}
    for key in ("chars", "width", "height", "budget"):
        vals = [m[key] for m in meta if key in m]
        if vals:
            out[key] = [min(vals), max(vals)]
        if key == "budget" and vals:
            out["budget_counts"] = dict(sorted(Counter(map(str, vals)).items()))
    topics = {m["topic"] for m in meta if "topic" in m}
    if topics:
        out["topics"] = len(topics)
    combos = {tuple(sorted(m["types"])) for m in meta if "types" in m}
    if combos:
        out.update(types=len(set().union(*combos)), combinations=len(combos))
    if any("disagreement" in m for m in meta):
        out["disagreement"] = sum(m["disagreement"] for m in meta)
    return out


def select(item, rows, reuse, history, *, seed=SEED, previous=None):
    b = dataset(item)
    need(len({r["id"] for r in rows}) == len(rows))
    stratify(item, rows, seed)
    for r in rows:
        key = b, r["id"]
        r.update(item=item, dataset=b, reuse=reuse.get(key), historical=key in history)
    target = min(50, len(rows))
    eligible = rows
    if previous is not None:
        # Only the two capacity-limited units may select previously run problems.
        eligible = [
            r
            for r in rows
            if not r["historical"]
            or item == "apex"
            or (item == "dr_tulu2_finance" and (b, r["id"]) not in previous)
        ]
        need(len(eligible) >= target, "fresh sample capacity")
    groups = group(eligible, "group")
    if item in EQUAL:
        need(len(groups) == EQUAL[item])
    if item == "aa_lcr":
        need(len(groups) == (30 if previous is None else 25))

    def allocate(parts, n, prefix="", explicit=None, equal=False):
        cap = {k: len(v) for k, v in parts.items()}
        fixed = {k: sum(bool(r["reuse"]) for r in v) for k, v in parts.items()}
        return quotas(
            cap, n, fixed, lambda k: rank(item, prefix + k, seed=seed), explicit, equal
        )

    main = allocate(groups, target, explicit=EXPLICIT.get(item), equal=item in EQUAL)
    chosen = []
    for g, part in groups.items():
        subs = group(part, "sub")
        split = allocate(subs, main[g], g + "/")
        for k, v in subs.items():
            chosen.extend(
                sorted(v, key=lambda r: (not r["reuse"], r["historical"], r["order"]))[
                    : split[k]
                ]
            )
    need(len(chosen) == target)
    chosen.sort(key=lambda r: r["order"])
    for i, r in enumerate(chosen, 1):
        r["position"] = i
    cap = Counter(r["stratum"] for r in rows)
    picked = Counter(r["stratum"] for r in chosen)
    old = Counter(r["stratum"] for r in chosen if r["reuse"])
    # Repository names and document identifiers stay private.
    layers = [
        {
            "stratum_sha256": hashobj(k),
            "population": cap[k],
            "selected": picked[k],
            "reused": old[k],
        }
        for k in sorted(cap)
    ]
    stats = {
        "population": len(rows),
        "selected": len(chosen),
        "reused": sum(old.values()),
        "new": len(chosen) - sum(old.values()),
        "historical_population": sum(r["historical"] for r in rows),
        "historical_new": sum(r["historical"] and not r["reuse"] for r in chosen),
        "missing": sum(
            r["sub"] == "missing" or r["group"] in ("None", "") for r in rows
        ),
        "layers": layers,
        "population_coverage": coverage(rows),
        "selected_coverage": coverage(chosen),
        "deviations": {
            k: n - EXPLICIT[item][k]
            for k, n in main.items()
            if item in EXPLICIT and n != EXPLICIT[item][k]
        },
    }
    if previous is not None:
        stats["round4_overlap"] = sum((b, r["id"]) in previous for r in chosen)
        stats["first_seen"] = len(chosen) - stats["historical_new"]
        need(stats["round4_overlap"] == (12 if item == "apex" else 0), "round4 overlap")
        need(
            stats["historical_new"] == {"apex": 12, "dr_tulu2_finance": 1}.get(item, 0),
            "unexpected historical selection",
        )
        need(not stats["deviations"], "explicit quota")
        if item == "swe_rebench":
            need(len({r["stratum"] for r in chosen}) == 50, "repository coverage")
    return chosen, stats


def history():
    seen = set()
    for prefix in ("omni-", "alignment-", "round3-", "probe-metagross-"):
        for p in D.glob(prefix + "*/manifest.json"):
            for r in read(checked(p, read(p.with_name("manifest.sha256"))))["cases"]:
                b, c = r["dataset"], r["case"]
                if any((p.parent / b / c).glob("sample_*/answer.json")):
                    seen.add((b, c))
    return seen


ROUND4_EXECUTION = "03252af7f2ee7594c7a00213ac781992c28580712921cbb40a8dc42fa1ac5b6a"


def previous_round():
    path = D / "checks/round4" / ("execution-" + ROUND4_EXECUTION + ".json")
    execution = read(checked(path, ROUND4_EXECUTION))
    original = read(D / "data/round4.json")
    need(
        execution["total"]["planned"]
        == execution["total"]["ran"]
        == original["selected"]
        == 1312
    )
    need(execution["manifest_sha256"] == original["manifest_sha256"])
    frozen = read(checked(DEST, original["manifest_sha256"]))
    previous = {(r["dataset"], r["id"]) for r in frozen["rows"]}
    need(
        len(previous) == original["selected"]
        and original["sources"] == frozen["sources"]
    )
    return original, previous


def build(reuse, *, fifth=False):
    seed = 20261215 if fifth else SEED
    black = read(D / "data/blacklist.json")
    active = read(D / "data/active.json")
    need(
        active["blacklist_sha256"] == digest(D / "data/blacklist.json")
        and black["terminal"]["count"] == 89
    )
    for b, x in black.items():
        checked(TASK / "data/blacklist" / (b + ".jsonl"), x["sha256"])
    seen = history()
    hashes = {
        "active": digest(D / "data/active.json"),
        "blacklist": active["blacklist_sha256"],
        "representatives": digest(REPS),
        "comparison": digest(JUDGE),
        "history": hashobj(sorted(seen)),
    }
    previous = None
    if fifth:
        original, previous = previous_round()
        seen.update(previous)
        hashes.update(
            history=hashobj(sorted(seen)),
            round4=original["manifest_sha256"],
            round4_execution=ROUND4_EXECUTION,
        )
        for name in ("active", "blacklist"):
            need(hashes[name] == original["sources"][name], "source population changed")
    by_item = {}
    stats = {}
    for b in dict.fromkeys(map(dataset, [*PUBLIC, *TRAIN])):
        _mod, lock, _ = adapter(b)
        if b in ("swe_rebench", "tmax"):
            lock = {k: v for k, v in lock.items() if k != "cases"}
        hashes[b] = hashobj(lock)
        if fifth:
            need(hashes[b] == original["sources"][b], "dataset source drift")
        if b in PUBLIC:
            rows = list(public(b, lock, black))
            need(len(rows) == PUBLIC[b])
            for r in rows:
                r["material_sha256"] = hashobj([hashes[b], black[b], r["id"]])
            parts = {b: rows}
        else:
            parts = pools(b, active)
        for item, rows in parts.items():
            by_item[item], stats[item] = select(
                item, rows, reuse, seen, seed=seed, previous=previous
            )
            print(
                item,
                stats[item]["selected"],
                stats[item]["reused"],
                stats[item]["historical_new"],
                flush=True,
            )
        del rows, parts
    order = [*PUBLIC, *TRAIN]
    rows = [r for item in order for r in by_item[item]]
    need(
        set(by_item) == set(order)
        and sum(stats[k]["population"] for k in TRAIN) == active["accepted"] == 521957
    )
    need(
        sum(stats[k]["population"] for k in PUBLIC) == 2679
        and len(rows) == len({(r["dataset"], r["id"]) for r in rows}) == 1312
    )
    need(
        {(r["dataset"], r["id"]) for r in rows if r["reuse"]} == set(reuse)
        and sum(stats[k]["reused"] for k in PUBLIC) == (0 if fifth else 12)
    )
    need(
        sum(x["historical_new"] for x in stats.values()) == (13 if fifth else 0),
        "unresolved history",
    )
    manifest = {"seed": seed, "sources": hashes, "rows": rows}
    summary = {
        "seed": seed,
        "manifest_sha256": sha(encoded(manifest)),
        "sources": hashes,
        "selected": len(rows),
        "reused": len(reuse),
        "new": len(rows) - len(reuse),
        "items": {k: stats[k] for k in order},
    }
    if fifth:
        summary.update(
            first_seen=sum(x["first_seen"] for x in stats.values()),
            historical_reruns=13,
            round4_overlap=12,
        )
    return manifest, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--round", type=int, choices=(4, 5), default=4)
    round_number = parser.parse_args().round
    fifth = round_number == 5
    reuse = {} if fifth else proof()
    manifest, summary = build(reuse, fifth=fifth)
    other, check = build(reuse, fifth=fifth)
    need(
        encoded(other) == encoded(manifest) and encoded(check) == encoded(summary),
        "rebuild",
    )
    dest = TASK / f"round{round_number}/manifest.json"
    freeze(dest, manifest)
    need(
        digest(dest) == summary["manifest_sha256"]
        and dest.stat().st_mode & 0o777 == 0o600
        and dest.parent.stat().st_mode & 0o777 == 0o700
    )
    freeze(D / f"data/round{round_number}.json", summary)
    print(summary["manifest_sha256"])


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception as e:  # noqa: BLE001 - never expose restricted exception payloads
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)
