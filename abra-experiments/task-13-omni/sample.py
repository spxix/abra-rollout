"""Freeze Task-13 sampling manifests. Run with the private data venv. Never print samples."""

import csv
import json
import sys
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
from core.prepare import SOURCES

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
HOME = D.parents[1] / ".data/processed/omni"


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
    from core.pool import records

    view = read(D / "data/indices.json")[b]
    need(view["sha256"] == entry["sha256"] and entry["rescan_hits"] == 0)
    import hashlib

    h = hashlib.sha256()
    result = defaultdict(list)
    counts = Counter()
    seen = set()
    for line in records(b, view):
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


def choose(item, rows, history, spec):
    b = dataset(item)
    seed = spec["seed"]
    need(len({r["id"] for r in rows}) == len(rows))
    stratify(item, rows, seed)
    for r in rows:
        r.update(item=item, dataset=b, historical=(b, r["id"]) in history)
    target = min(spec["size"], len(rows))
    chosen = []
    for historical in (False, True):
        available = [r for r in rows if r["historical"] == historical]
        n = min(target - len(chosen), len(available))
        if not n:
            continue
        groups = group(available, "group")
        explicit = EXPLICIT.get(item) if n == 50 else None
        if explicit and explicit.keys() != groups.keys():
            explicit = None
        main = quotas(
            {k: len(v) for k, v in groups.items()},
            n,
            {},
            lambda k: rank(item, k, seed=seed),
            explicit,
            item in EQUAL,
        )
        for g, part in groups.items():
            subs = group(part, "sub")
            split = quotas(
                {k: len(v) for k, v in subs.items()},
                main[g],
                {},
                lambda k: rank(item, g + "/" + k, seed=seed),
            )
            for k, v in subs.items():
                chosen.extend(sorted(v, key=lambda r: r["order"])[: split[k]])
    need(len(chosen) == target)
    chosen.sort(key=lambda r: r["order"])
    for i, r in enumerate(chosen, 1):
        r["position"] = i
    return chosen


def history(priors, hashes):
    from core.ledger import Sample

    registry = read(D / "data/history.json")
    sources = read(D / "sources.json")["batches"]
    seen = set()
    for batch in registry["legacy"]:
        path = D / batch / "manifest.json"
        for row in read(checked(path, sources[batch]["manifest"]))["cases"]:
            b, c = row["dataset"], row["case"]
            if any((path.parent / b / c).glob("sample_*/answer.json")):
                seen.add((b, c))
    for prior in priors:
        before = hashobj(sorted(seen))
        for entry in registry[prior]:
            key = entry["summary"]
            summary = read(D / "data" / (key + ".json"))
            hashes[key] = summary["manifest_sha256"]
            old = read(checked(HOME / entry["manifest"], hashes[key]))
            need(all(old["sources"][k] == hashes[k] for k in ("active", "blacklist")))
            need(old["sources"]["history"] == before, "history drift")
            index = checked(D / "checks" / entry["index"], entry["sha256"])
            with index.open("rb") as f:
                for r, v in zip(old["rows"], map(json.loads, f), strict=True):
                    sample = Sample(r["dataset"], r["id"], 1)
                    need(
                        v["sample_sha256"] == sha(encoded(vars(sample)))
                        and v["item"] == r["item"]
                    )
                    if "assigned" in v:
                        issued = v["assigned"]
                    elif "ran" in v:
                        issued = v["ran"]
                    else:
                        issued = bool(v["attempts"])
                        need(issued or v["held"])
                    need(type(issued) is bool)
                    if issued:
                        seen.add((sample.dataset, sample.case))
    hashes["history"] = hashobj(sorted(seen))
    return seen, old["sources"]


def build(cfg):
    black = read(D / "data/blacklist.json")
    active = read(D / "data/active.json")
    need(
        active["blacklist_sha256"] == digest(D / "data/blacklist.json")
        and black["terminal"]["count"] == 89
    )
    for b, x in black.items():
        checked(TASK / "data/blacklist" / (b + ".jsonl"), x["sha256"])
    hashes = dict(
        active=digest(D / "data/active.json"), blacklist=active["blacklist_sha256"]
    )
    seen, previous = history(cfg["history"], hashes)
    if "teachers" in cfg:
        from core.assets import exclusion_index
        freeze(HOME/cfg["name"]/"excluded.json",exclusion_index(seen))
    parts = {}
    counts = {}
    for b in dict.fromkeys(map(dataset, [*PUBLIC, *TRAIN])):
        _, lock, _ = adapter(b)
        # Keep the historical source fingerprint, including the experiment subset.
        if b in ("browsecomp", "mmmu_pro"):
            lock["sample_sha256"] = black[b]["sample"]["sha256"]
        if b == "browsecomp":
            lock["data_sha256"] = black[b]["decrypted_sha256"]
        if b in active["pools"]:
            lock = dict(
                lock,
                accepted_sha256=active["pools"][b]["sha256"],
                pool_version="round3",
            )
        hashes[b] = hashobj(
            {
                k: v
                for k, v in lock.items()
                if k != "cases" or b not in ("swe_rebench", "tmax")
            }
        )
        need(hashes[b] == previous[b], "dataset source drift")
        if b in PUBLIC:
            pop = list(public(b, lock, black))
            need(len(pop) == PUBLIC[b])
            for r in pop:
                r["material_sha256"] = hashobj([hashes[b], black[b], r["id"]])
            batches = {b: pop}
        else:
            batches = pools(b, active)
        for item, rows in batches.items():
            counts[item] = len(rows)
            parts[item] = choose(item, rows, seen, cfg["deepseek"])
        print(b, sum(len(parts[i]) for i in batches), flush=True)
        del rows, batches
    need(sum(counts[k] for k in TRAIN) == active["accepted"] == 521957)
    order = [*PUBLIC, *TRAIN]
    groups = {"deepseek": parts}
    if "gemini" in cfg:
        spec = cfg["gemini"]
        groups["gemini"] = {}
        for item in order:
            sub = sorted(parts[item], key=lambda r: rank(item,"paired",r["id"],seed=spec["seed"]))
            groups["gemini"][item] = [
                dict(r, position=i) for i,r in enumerate(sub[:spec["size"]],1)
            ]
    for model,unit in groups.items():
        rows = [r for k in order for r in unit[k]]
        need(len(rows) == len({(r["dataset"], r["id"]) for r in rows}))
        seed = cfg[model]["seed"]
        manifest = dict(seed=seed, sources=hashes, rows=rows)
        public_summary = dict(
            seed=seed,
            manifest_sha256=sha(encoded(manifest)),
            sources=hashes,
            selected=len(rows),
            historical=sum(r["historical"] for r in rows),
            items={
                k: dict(
                    population=counts[k],
                    selected=len(unit[k]),
                    historical=sum(r["historical"] for r in unit[k]),
                    order_sha256=hashobj([r["id"] for r in unit[k]]),
                    strata=len(set(r["stratum"] for r in unit[k])),
                )
                for k in order
            },
        )
        freeze(HOME / cfg["name"] / model / "manifest.json", manifest)
        freeze(D / "data" / (cfg["name"] + "-" + model + ".json"), public_summary)
        print(
            model,
            len(rows),
            public_summary["historical"],
            public_summary["manifest_sha256"],
            flush=True,
        )


if __name__ == "__main__":
    try:
        build(read(Path(sys.argv[1])))
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)
