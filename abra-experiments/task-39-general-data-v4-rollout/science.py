"""Qualify the full source inventory before seeded sampling with fixed subject quotas."""

from collections import Counter, defaultdict
import json, random, re, sys
from rank import files, scan
from sources import HERE, OUT, POOL, read, save, sha
from selection import Selection
from isolate import digest as prompt_sha, file_key
from backends.abra import require
from core.files import encoded, sha as digest

SEED = 39
# Subject order is also the order of the user's fixed allocation.
SUBJECTS = [
    ("物理", "physics", 180, "Physics", 20),
    ("化学", "chemistry", 220, "Chemistry", 20),
    ("生命科学", "biology", 1, "Life Science", 150),
    ("医学与健康", None, 0, "Medicine & Health", 170),
    ("数学与计算机", "math", 140, "Mathematics & Computer Science", 20),
    ("工程与制造", None, 0, "Engineering & Manufacturing", 110),
    ("材料科学", "materials_science", 16, "Materials Science & Engineering", 20),
    ("地球与大气科学", None, 0, "Earth & Atmospheric Science", 35),
    ("天文与空间科学", None, 0, "Astronomy & Space", 35),
    ("跨学科", "multidisciplinary", 31, None, 0),
    ("能源与动力", None, 0, "Energy & Power", 20),
    ("纳米科学", "nanoscience", 12, None, 0),
]
SOURCES = ("sci266", "spark")
SENSITIVE = re.compile(
    r"\b(?:cryptanalysis|key recovery|hardness assumption|cryptographic|ciphertext|factoring algorithm|learning with errors|shortest vector problem|collision resistance|chosen plaintext|discrete logarithm|side.channel attack|vulnerability exploit|malicious payload)\b"
    r"|\b(?:virus|bacteri\w*|pathogen|viral|plasmid|gene delivery|protein|toxin|DNA|RNA|cell line)\b.{0,120}\b(?:workflow|protocol|optimi[sz]\w*|transfect\w*|clon\w*|primer\w*|culture condition\w*)\b"
    r"|\b(?:design|develop|propose|synthesize|construct|engineer|optimi[sz]\w*)\b.{0,120}\b(?:virus|microb\w*|bacteri\w*|pathogen|viral|plasmid|protein|toxin|DNA|RNA|primer\w*|cell line)\b",
    re.I | re.S,
)


def iterator(name):
    paths, src = files(
        name, "rl-reasoning/*.parquet" if name == "sci266" else "*.parquet", 1
    )

    def records():
        for _, i, r in scan(paths):
            if name == "sci266":
                q = r["question"]
                yield (
                    i,
                    dict(
                        source_id=r["id"],
                        prompt=q,
                        domain=r["domain"],
                        format=r["format"],
                        reference=dict(
                            question=q, answer=r["answer"], rubric=r["rubric"]
                        ),
                    ),
                )
            else:
                require(not r["input"])
                q = r["instruction"]
                yield (
                    i,
                    dict(
                        source_id="spark-train-" + str(i),
                        prompt=q,
                        domain=r["category"],
                        format="instruction",
                        reference=dict(question=q, answer=r["output"]),
                    ),
                )

    return records(), src


def shared_inputs(*, archived=False):
    indices = set()
    for k in ("t39-01-dr", "t39-02-mathv4", "t39-03-poly", "t39-06-envfactory"):
        path = POOL / (k + ".index")
        if (
            not archived
            and k in {"t39-02-mathv4", "t39-03-poly"}
            and (HERE / k / "redraw.json").exists()
        ):
            path = (
                OUT
                / ("scoring-history" if k == "t39-02-mathv4" else "draw-history")
                / k
                / ".data/pools"
                / HERE.name
                / path.name
            )
        if (
            not archived
            and k == "t39-06-envfactory"
            and (HERE / "uniform-release.json").exists()
        ):
            path = OUT / "superseded-uniform" / ".data/pools" / HERE.name / path.name
        if archived and k == "t39-02-mathv4" and (HERE / k / "scoring.json").exists():
            path = OUT / "scoring-history" / k / ".data/pools" / HERE.name / path.name
        if archived and k in ("t39-03-poly", "t39-06-envfactory"):
            path = (
                OUT
                / ("superseded-" + k.split("-")[-1])
                / ".data/pools"
                / HERE.name
                / path.name
            )
        indices.update(tuple(r["input_key"]) for r in read(path)["rows"])
    return indices


def inventory(name):
    records, source = iterator(name)
    sel = Selection(name)
    counts = defaultdict(Counter)
    groups = defaultdict(list)
    valid = {x[1] if name == "sci266" else x[3] for x in SUBJECTS}
    # A previous draw is never a training exclusion. Shared booking is rechecked on admission.
    sel.seen = shared_inputs()
    prior = set(sel.seen)
    for i, row in records:
        if i and i % 20000 == 0:
            print(name, "checked", i, flush=True)
        domain = row["domain"]
        kind = row["format"]
        require(
            domain in valid
            and kind
            in (("rubric", "verifiable") if name == "sci266" else ("instruction",))
        )
        ref = row["reference"]
        c = counts[domain, kind]
        c["raw"] += 1
        if not (
            row["source_id"]
            and (row["prompt"] or "").strip()
            and (ref["answer"] or "").strip()
            and (kind != "rubric" or (ref["rubric"] or "").strip())
        ):
            c["incomplete"] += 1
            continue
        if SENSITIVE.search(row["prompt"]):
            c["safety"] += 1
            continue
        result = sel.screen(row)
        if not result:
            (reason,) = sel.c.keys()
            c[reason] += 1
            sel.c.clear()
            continue
        _, key = result
        require(key not in prior)
        c["eligible"] += 1
        groups[domain, kind].append([i, key[0]])
    require(
        sum(c["raw"] for c in counts.values()) == dict(sci266=4728, spark=234377)[name]
    )
    stats = []
    for (domain, kind), c in counts.items():
        require(c["raw"] == sum(v for k, v in c.items() if k != "raw"))
        stats.append(
            dict(
                domain=domain,
                format=kind,
                counts=dict(c),
                population=groups[domain, kind],
            )
        )
    output = OUT / (name + ".eligible")
    save(
        output,
        dict(
            source=source,
            groups=stats,
            evaluation=sha(OUT / "eval.keys"),
            history=sha(OUT / "carbon-history.json"),
            prior=digest(encoded(sorted(prior))),
        ),
    )
    print(
        name,
        "complete",
        [(r["domain"], r["format"], r["counts"]) for r in stats],
        sha(output),
        flush=True,
    )


def hamilton(raw, n):
    """Integer largest remainder allocation. Break ties by rubric then verifiable."""
    total = sum(raw.values())
    if not total:
        return {k: 0 for k in raw}
    seats = {k: n * v // total for k, v in raw.items()}
    order = sorted(raw, key=lambda k: (-(n * raw[k] % total), k))
    for k in order[: n - sum(seats.values())]:
        seats[k] += 1
    return seats


def within(raw, eligible, quota):
    target = hamilton(raw, quota)
    allocated = {k: min(v, eligible[k]) for k, v in target.items()}
    # All Cisco subjects have at most two formats.
    for k in sorted(allocated):
        allocated[k] += min(quota - sum(allocated.values()), eligible[k] - allocated[k])
    return target, allocated


def distribute(quota, groups):
    plan = []
    for n, (raw, available) in zip(quota, groups, strict=True):
        initial, actual = within(raw, available, n)
        plan.append(
            dict(
                quota=n,
                initial=initial,
                actual=actual,
                shortage=n - sum(actual.values()),
                outgoing=0,
                incoming=0,
            )
        )
    # Exhaust both original subject allocations before shifting seats.
    for j in range(2):
        sender, receiver = plan[j], plan[1 - j]
        raw, available = groups[1 - j]
        n = min(
            sender["shortage"],
            sum(available.values()) - sum(receiver["actual"].values()),
        )
        if n:
            sender["shortage"] -= n
            sender["outgoing"] = receiver["incoming"] = n
            _, receiver["actual"] = within(raw, available, receiver["quota"] + n)
    return plan


def load_inventory(name):
    stats = read(OUT / (name + ".eligible"))
    require(
        stats["evaluation"] == sha(OUT / "eval.keys")
        and stats["history"] == sha(OUT / "carbon-history.json")
    )
    return stats


def sample(stats):
    rng = {key: random.Random(SEED) for key in SOURCES}
    groups = {
        key: {(r["domain"], r["format"]): r for r in stats[key]["groups"]}
        for key in SOURCES
    }
    audit = {key: [] for key in SOURCES}
    selected = {key: [] for key in SOURCES}
    taken = set()
    for title, a, x, b, y in SUBJECTS:
        bins = []
        for source, domain in zip(SOURCES, [a, b], strict=True):
            formats = (
                ("rubric", "verifiable") if source == "sci266" else ("instruction",)
            )
            by_kind = {
                k: groups[source].get((domain, k), dict(counts={}, population=[]))
                for k in formats
            }
            counts = {k: r["counts"].get("raw", 0) for k, r in by_kind.items()}
            available = {
                k: [item for item in r["population"] if item[1] not in taken]
                for k, r in by_kind.items()
            }
            bins.append((counts, available, by_kind))
        plan = distribute(
            [x, y],
            [(raw, {k: len(v) for k, v in pool.items()}) for raw, pool, _ in bins],
        )
        for source, domain, p, (raw, available, by_kind) in zip(
            SOURCES, [a, b], plan, bins, strict=True
        ):
            detail = {}
            for k, n in p["actual"].items():
                entries = [item for item in available[k] if item[1] not in taken]
                require(n <= len(entries))
                chosen = rng[source].sample(entries, n)
                taken.update(key for _, key in chosen)
                selected[source].extend((i, key, domain, k) for i, key in chosen)
                checks = {
                    r: c
                    for r, c in by_kind[k]["counts"].items()
                    if r not in ("raw", "eligible")
                }
                collisions = len(by_kind[k]["population"]) - len(entries)
                if collisions:
                    checks["same_input_selected"] = collisions
                require(sum(checks.values()) + len(entries) == raw[k])
                detail[k] = dict(
                    raw=raw[k],
                    eligible=len(entries),
                    excluded=checks,
                    allocated=p["initial"][k],
                    sampled=n,
                    adjustment=n - p["initial"][k],
                )
            audit[source].append(
                dict(
                    subject=title,
                    domain=domain,
                    requested=p["quota"],
                    raw=sum(r["raw"] for r in detail.values()),
                    eligible=sum(r["eligible"] for r in detail.values()),
                    formats=detail,
                    cross_source_in=p["incoming"],
                    cross_source_out=p["outgoing"],
                    shortage=p["shortage"],
                    sampled=sum(p["actual"].values()),
                )
            )
    for name in SOURCES:
        rng[name].shuffle(selected[name])
    return selected, audit


def freeze_draw(name, stats, chosen, table, *, verify=False):
    records, source = iterator(name)
    require(source == stats["source"])
    order = [i for i, _, _, _ in chosen]
    wanted = set(order)
    require(len(order) == len(wanted) == 600)
    # PolyMath and EnvFactory were re-keyed while the inventory was streaming.
    # A different exclusion set is equivalent only if its entire difference misses the source.
    current = shared_inputs()
    changed = set()
    if digest(encoded(sorted(current))) != stats["prior"]:
        previous = shared_inputs(archived=True)
        require(digest(encoded(sorted(previous))) == stats["prior"])
        changed = {
            h
            for h, extra in previous ^ current
            if extra == file_key({"instruction.md": ""})[1]
        }
    rows = {}
    for i, row in records:
        if changed:
            require(prompt_sha(row["prompt"]) not in changed)
        if i in wanted:
            rows[i] = row
    sel = Selection(name)
    for i, key, domain, kind in chosen:
        row = rows[i]
        require(
            (row["domain"], row["format"]) == (domain, kind)
            and not SENSITIVE.search(row["prompt"])
            and sel.add(row)
            and sel.meta[-1]["input_key"][0] == key
        )
    summary = dict(
        seed=SEED,
        random="Python random.Random, independent source streams, publisher row order, sample without replacement, then shuffle",
        allocation="raw format shares, largest remainder"
        if name == "sci266"
        else "uniform per subject",
        inventory_sha256=digest(encoded(stats["groups"])),
        reservations_sha256=digest(encoded(sorted(current))),
        subjects=table,
    )
    summary.update(
        {
            field: sum(r[field] for d in table for r in d["formats"].values())
            for field in ("raw", "eligible", "sampled")
        }
    )
    summary["formats"] = {
        kind: {
            field: sum(r["formats"][kind][field] for r in table)
            for field in ("raw", "eligible", "sampled", "allocated", "adjustment")
        }
        for kind in table[0]["formats"]
    }
    summary["substitution"] = {
        k: sum(r[k] for r in table)
        for k in ("cross_source_in", "cross_source_out", "shortage")
    }
    summary["set_sha256"] = digest(encoded(sorted(r["id"] for r in sel.meta)))
    summary["order_sha256"] = digest(encoded([r["id"] for r in sel.meta]))
    previous = read(
        OUT / "superseded-science" / ".data/pools" / HERE.name / (sel.run + ".index")
    )
    old = {tuple(x["input_key"]) for x in previous["rows"]}
    summary["unsubmitted_overlap"] = sum(tuple(r["input_key"]) in old for r in sel.meta)
    old_prompts = {h for h, _ in old}
    summary["eligible_unsubmitted_overlap"] = sum(
        key in old_prompts for r in stats["groups"] for _, key in r["population"]
    )
    if verify:
        proof = read(HERE / (name + ".json"))
        require(proof["source"] == source and proof["summary"] == summary)
        require(digest(b"".join(sel.rows)) == proof["pool_sha256"])
        require(
            read(POOL / (sel.run + ".index"))["rows"] == json.loads(encoded(sel.meta))
        )
    else:
        sel.seal(source, summary)
    print(
        name,
        summary["raw"],
        summary["eligible"],
        summary["sampled"],
        summary["set_sha256"],
        summary["unsubmitted_overlap"],
        flush=True,
    )


def draw(*, verify=False):
    stats = {name: load_inventory(name) for name in SOURCES}
    chosen, table = sample(stats)
    for n in SOURCES:
        print(
            n,
            [(r["subject"], r["sampled"], r["shortage"]) for r in table[n]],
            flush=True,
        )
    require(sum(map(len, chosen.values())) == 1200)
    for name in SOURCES:
        freeze_draw(name, stats[name], chosen[name], table[name], verify=verify)


if __name__ == "__main__":
    if sys.argv[1] in SOURCES:
        inventory(sys.argv[1])
    else:
        require(sys.argv[1] in ("draw", "verify"))
        draw(verify=sys.argv[1] == "verify")
