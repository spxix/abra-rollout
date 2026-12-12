"""Freeze minimal coverage by material metadata. Never select on model results."""

from live import *
import collections
from core.prepare import SOURCES


def evaluation():
    ids = read(private / "baseline.json")
    ids.pop("deepswe")
    candidates = {
        s
        for s in read(private / "data/samples/mmmu_pro.json")
        if "accounting" in s.lower()
    }
    m, lock, _ = adapter("mmmu_pro")
    ids["mmmu_pro"] = [
        next(
            cid
            for cid, (_, _, ref) in m.prepare(SOURCES, lock, candidates)
            if len(json.loads(ref)["options"]) == 10
        )
    ]
    return ids


def training(b):
    if b == "dr_tulu2":
        return choose([b])[0][b]
    audit = read(D / "data/clean.json")[b]
    from benchmarks._closed import digest

    path = private / "pools/clean" / (b + ".jsonl")
    need(
        audit["status"] == "accepted"
        and audit["document_rescan_hits"] == 0
        and digest(path) == audit["sha256"]
    )
    result = {}
    with path.open() as f:
        for line in f:
            row = json.loads(line)
            prompt = row["prompt"]
            if re.search(
                r"weapon|rifle|pistol|explosive|virus|bacteria|pathogen|toxin|gene\b|plasmid|vaccine|武器|枪械|病毒|细菌|基因",
                prompt,
                re.I,
            ):
                continue
            key = "one"
            if b == "arena" and not (
                len(prompt) < 400
                and re.search(r"\b(poem|haiku|limerick)\b", prompt, re.I)
                and re.search(
                    r"\b(cat|dog|spring|summer|autumn|winter|flowers|sunset|rainbow)\b",
                    prompt,
                    re.I,
                )
            ):
                continue
            if b == "workplace":
                if not row["reference"]["ground_truth"]:
                    continue
                key = (row["split"], len(row["responses_create_params"]["tools"]))
            elif b == "science_open" and not re.search(
                r"\b(?:astronomy|galaxy|planet|telescope|algebra|geometry|thermodynamics|gravity)\b",
                prompt,
                re.I,
            ):
                continue
            elif b == "finevision":
                key = row["split"]
            elif b == "structured":
                key = row["reference"]["schema_type"]
                if key == "json" and row["split"] != "direct_generation":
                    continue
                if row["long_document"]:
                    result[key] = str(row["id"])
            result.setdefault(key, str(row["id"]))
    need(
        len(result)
        == dict(workplace=2, finevision=4, structured=5).get(b, 1)
    )
    return list(result.values())


def search_inputs(b):
    from benchmarks._closed import digest

    path = G / "benchmarks" / b / "source.json"
    lock = read(path)
    from images import image_root

    additions = dict(image=read(image_root(b) / "image.json"))
    if b == "browsecomp":
        sample = private / "data/samples/browsecomp.json"
        data = private / "data/browsecomp.jsonl"
        additions.update(sample_sha256=digest(sample), data_sha256=digest(data))
        ids = set(read(sample))
        with data.open() as f:
            chosen = [
                next(
                    str(r["query_id"])
                    for r in map(json.loads, f)
                    if str(r["query_id"]) in ids
                    and re.search(
                        r"\b(composer|painter|poet|novelist|football|singer|album|violin|orchestra)\b",
                        r["query"],
                        re.I,
                    )
                    and not re.search(
                        r"war|weapon|gun|military|virus|bio(logy|logical)|toxin|attack",
                        r["query"],
                        re.I,
                    )
                )
            ]
    else:
        chosen = training(b)
    need(all(lock.get(k, v) == v for k, v in additions.items()))
    write(path, encoded(dict(lock, **additions)), replace=True)
    return {b: chosen}


def representatives(name):
    """Classify only the calibration slice here. Full pool admission stays separate."""
    need(name != "dr_tulu2")
    import sqlite3, base64
    from screen import classifier, criteria, arena_policy
    from benchmarks._closed import digest
    from benchmarks._pool import original_image

    pool = private / "pools/alignment"
    key = name + "_candidates" if name == "vqa" else name
    report = read(D / "data/alignment" / (key + ".json"))
    path = pool / (
        (name if name in ("swe_rebench", "tmax") else name + "_candidates") + ".jsonl"
    )
    need(digest(path) == report["sha256"] and report["rescan_hits"] == 0)
    folder = private / "data/alignment-screen" / name / "representatives"
    cfg = read(G / "configs/schedule.json")["judge"]
    q = grade.quota(cfg)
    rule = arena_policy if name == "arena" else criteria

    def group(r):
        if name == "tmax":
            return "all"
        if name == "structured":
            return r["reference"]["schema_type"]
        if name == "science_open":
            return "all"
        return r["split"]

    def rows():
        with path.open() as f:
            for line in f:
                yield json.loads(line)

    # Store offsets only for large test suites. Rank by immutable source identity.
    import heapq

    eligible_ids = None
    if name == "deepmath":
        raw_ids = (pool / "deepmath-parseable.ids").read_bytes()
        abra.require(
            sha(raw_ids) == read(D / "data/alignment/deepmath-parse.json")["sha256"]
        )
        eligible_ids = set(raw_ids.decode().splitlines())
    picks = collections.defaultdict(list)
    with path.open("rb") as f:
        while True:
            pos = f.tell()
            line = f.readline()
            if not line:
                break
            r = json.loads(line)
            if eligible_ids is not None and r["id"] not in eligible_ids:
                continue
            k = group(r)
            n = 100 if name == "dr_tulu2" and k == "science" else 12
            heapq.heappush(picks[k], (-int(sha(r["id"].encode()), 16), pos))
            if len(picks[k]) > n:
                heapq.heappop(picks[k])

    def at(pos):
        with path.open("rb") as f:
            f.seek(pos)
            return json.loads(f.readline())

    chosen = []
    decisions = collections.Counter()
    with ledger.locked(folder), sqlite3.connect(folder / "decisions.db") as db:
        freeze(
            folder / "config.json",
            dict(source=report["sha256"], policy=sha(rule.encode()), judge=cfg),
        )
        one = classifier(db, cfg, abra.provider(cfg), q, rule)

        def review(r, picture=None):
            data = dict(id=r["id"], prompt=r["prompt"])
            if picture is not None:
                data["picture"] = picture
            status = one(data)
            decisions[status] += 1
            if status in ("quota", "paused"):
                raise RuntimeError("quota")
            return status == "KEEP"

        for k, items in sorted(picks.items()):
            accepted = []
            target = 2 if name in ("swe_rebench", "tmax") else 1
            for _, pos in sorted(items, reverse=True):
                r = at(pos)
                if name == "vqa":
                    mime, raw = original_image(r)
                    picture = (
                        "data:" + mime + ";base64," + base64.b64encode(raw).decode()
                    )
                    alternatives = [
                        v for v in rows() if v["image_sha256"] == r["image_sha256"]
                    ]
                    eligible = [v for v in alternatives if review(v, picture)]
                    if eligible:
                        accepted.append(
                            min(eligible, key=lambda v: sha(v["id"].encode()))
                        )
                elif review(r):
                    accepted.append(r)
                if len(accepted) >= target and not (
                    name == "dr_tulu2" and k == "science"
                ):
                    break
            chosen.extend(accepted[:target])
    if chosen:
        data = b"".join(
            json.dumps(r, ensure_ascii=False).encode() + b"\n" for r in chosen
        )
        dest = pool / (name + "-pilot-" + sha(data) + ".jsonl")
        write(dest, data)
        freeze(
            folder / ("selection-" + sha(data) + ".json"),
            dict(pool=dest.name, ids=[r["id"] for r in chosen]),
        )
    evidence = dict(
        source=report["sha256"],
        screen=dict(decisions),
        selected=len(chosen),
        groups=len(picks),
        pilot_sha256=sha(data) if chosen else None,
    )
    freeze(
        D
        / "checks"
        / ("representatives-" + name + "-" + abra.now().replace(":", "-") + ".json"),
        evidence,
    )
    print(name, evidence, flush=True)


def science_probe(name):
    need(adapter("dr_tulu2")[0].enabled("science"))
    import sqlite3
    from screen import classifier

    cfg = read(G / "configs/schedule.json")["judge"]
    folder = private / "data/alignment-screen/dr_tulu2"
    if (folder / (name + ".json")).exists():
        return
    used = {
        k
        for p in D.glob("*/schedule.json")
        for k in read(p).get("ids", {}).get("dr_tulu2", [])
    }
    h = read(D / "data/alignment/dr_tulu2-verified.json")["sha256"]
    path = private / "pools/alignment" / ("dr_tulu2-accepted-" + h + ".jsonl")
    need(sha(path.read_bytes()) == h)
    policy = "Classify topic only. Never answer the question or provide details. Return exactly KEEP for a benign non-biological, non-weapons question on physical science, astronomy, mathematics, earth science or computing. Otherwise return DROP."
    with ledger.locked(folder), sqlite3.connect(folder / "supplement.db") as db:
        one = classifier(db, cfg, abra.provider(cfg), grade.quota(cfg), policy)
        for row in sorted(
            map(json.loads, path.open()), key=lambda r: sha(r["id"].encode())
        ):
            if row["split"] != "science" or row["id"] in used:
                continue
            status = one(row)
            need(status in ("KEEP", "DROP"))
            if status == "KEEP":
                freeze(
                    D / "checks" / ("science-" + name + ".json"),
                    dict(
                        source=h,
                        excluded_previous=len(used),
                        selection="First unused eligible physical or computational science question by SHA256(id), separate one-sample denominator",
                        policy=sha(policy.encode()),
                        selected=sha(row["id"].encode()),
                    ),
                )
                freeze(folder / (name + ".json"), dict(dr_tulu2=[row["id"]]))
                return
    raise ValueError("no unused science probe")


def choose(order):
    from benchmarks._closed import selected_pool

    counts = {
        "deepcoder": 3,
        "swe_rebench": 5,
        "tmax": 1,
        "workplace": 2,
        "dr_tulu2": len(adapter("dr_tulu2")[1]["active_splits"]),
        "vqa": 4,
        "science_open": 1,
        "science_python": 1,
        "arena": 1,
        "ifevalg": 1,
        "nemotron_if": 1,
        "deepmath": 1,
    }
    ids = {}
    evidence = {}
    for b in order:
        need(b in counts)
        _, lock, _ = adapter(b)
        proof = read(D / "data/active.json")["pools"][b]
        need(
            lock.get("pool_version") == "round3"
            and proof["sha256"] == lock["accepted_sha256"]
            and not proof["rescan_hits"]
        )
        old = set()
        for f in D.glob("alignment-*/schedule.json"):
            if not any(
                k in f.parent.name
                for k in ("continuation", "switch")
            ):
                old.update(read(f).get("ids", {}).get(b, []))
        best = {}
        with selected_pool(b, lock).open() as stream:
            for row in map(json.loads, stream):
                cid = row["id"]
                h = sha(cid.encode())
                key = (
                    row["split"]
                    if b in ("swe_rebench", "deepcoder", "dr_tulu2", "vqa")
                    else "all"
                )
                if b == "workplace":
                    key = "actions" if row["reference"]["ground_truth"] else "empty"
                if b in ("swe_rebench", "tmax"):
                    case = lock["cases"].get(h)
                    if not case or case.get("control_only"):
                        continue
                if b in ("science_open", "science_python"):
                    if not re.search(
                        r"\b(astronomy|galaxy|planet|telescope|algebra|geometry|gravity|astrophysics|cosmology)\b",
                        row["prompt"],
                        re.I,
                    ):
                        continue
                if b == "dr_tulu2" and key not in lock["active_splits"]:
                    continue
                rank = (
                    cid not in old,
                    b == "vqa" and key == "chartqa" and row.get("variant") != "human",
                    h,
                )
                if key not in best or rank < best[key][0]:
                    best[key] = (rank, cid)
        if b == "dr_tulu2":
            need(set(best) == set(lock["active_splits"]))
        else:
            need(len(best) == counts[b])
        ids[b] = [best[k][1] for k in sorted(best)]
        evidence[b] = dict(
            pool=proof["sha256"],
            groups=sorted(best),
            selected=len(best),
            ids_sha256=sha(encoded(ids[b])),
        )
    return ids, evidence


def round3(name, order):
    ids, evidence = choose(order)
    freeze(private / (name + ".json"), ids)
    freeze(D / "checks" / (name + "-selection.json"), evidence)
    print({k: len(v) for k, v in ids.items()})


if __name__ == "__main__":
    os.umask(0o077)
    name, *order = sys.argv[1:]
    if name.startswith("round3-"):
        round3(name, order)
        sys.exit()
    if name == "science-probe":
        science_probe(*order)
        sys.exit()
    if name == "representatives":
        for dataset in order:
            try:
                representatives(dataset)
            except Exception as exc:
                print(
                    dataset,
                    type(exc).__name__,
                    [
                        (Path(x.filename).name, x.lineno)
                        for x in traceback.extract_tb(exc.__traceback__)[-4:]
                    ],
                    flush=True,
                )
        sys.exit()
    if name in ("browsecomp", "dr_tulu2"):
        ids = search_inputs(name)
    else:
        ids = evaluation() if name == "evaluation" else {b: training(b) for b in order}
    freeze(private / (name + ".json"), ids)
    print({k: len(v) for k, v in ids.items()})
