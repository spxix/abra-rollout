"""Verify 1214 counts against released segment sequences, without changing membership."""

import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

import flash_measure as flash
import versions as v
from versions import CHECKS, HERE, PRIVATE, V1, V2, V3, d, read, require, sha, summary

S = "supervision_tokens"
F = "full_tokens"
BASE = CHECKS / "effective/collection.json"
OUT = CHECKS / "flash-1214.json"


def checked_release(version, parts, measured):
    proof = v.validate_release(version)
    root = d.old.BASE / version
    meta = iter(map(json.loads, (root / d.SEGMENTS).read_bytes().splitlines()))
    originals = iter(map(json.loads, (root / d.old.INDEX).read_bytes().splitlines()))
    seen, encoded = set(), set()
    sources = defaultdict(Counter)
    cats = defaultdict(Counter)
    audit = []
    cuts = []
    readings = {}
    longest = 0
    over = 0
    for shard, rows in parts.items():
        data = v.records(root / shard)
        for r in rows:
            key, item = r["projection_sha256"], r["item"]
            require(key not in seen and next(originals) == d.source(r))
            seen.add(key)
            proof_row = measured[key]
            seq = proof_row["parts"]
            total = Counter(
                tracks=1,
                segments=len(seq),
                unchanged=int(len(seq) == 1),
                original_tokens=proof_row["original_tokens"],
            )
            cursor = 0
            for i, z in enumerate(seq):
                row = next(data)
                m = next(meta)
                require(row["dataset"] == d.names[item])
                require(
                    row["id"]
                    == m["id"]
                    == z["id"]
                    == d.old.fingerprint(
                        [json.loads(row["messages"]), json.loads(row["tools"])]
                    )
                )
                require(m["original_id"] == key and m["segment"] == i)
                require(
                    all(
                        m[k] == z[k]
                        for k in (
                            "segment",
                            "target_start",
                            "target_end",
                            "retained_from",
                        )
                    )
                )
                require(
                    0
                    <= m["retained_from"]
                    <= cursor
                    == m["target_start"]
                    < m["target_end"]
                )
                cursor += z["turns"]
                require(cursor == m["target_end"])
                require(z["digest"] not in encoded)
                encoded.add(z["digest"])
                longest = max(longest, z[F])
                over += int(z[F] > 400000)
                total.update(
                    {k: z[k] for k in (S, F, "turns", "images", "truncated", "thought")}
                )
                audit.append([key, row["id"], z["digest"], z[F], z[S]])
            require(cursor == r["k3"]["assistant_turns"])
            if len(seq) > 1:
                cuts.append(
                    dict(
                        id=key[:12],
                        dataset=item,
                        original=proof_row["original_tokens"],
                        parts=[
                            {
                                k: x[k]
                                for k in (
                                    F,
                                    S,
                                    "original_at",
                                    "at",
                                    "target_start",
                                    "target_end",
                                    "retained_from",
                                )
                            }
                            for x in seq
                        ],
                    )
                )
            sources[item].update(total)
            cats[v.DOMAIN.get(item, "多模态理解")].update(total)
            readings[key] = total
        require(next(data, None) is None)
    require(next(meta, None) is None and next(originals, None) is None)
    require(set(sources) == set(proof["sources"]))
    totals = sum(sources.values(), Counter())
    for key, c in [*sources.items(), (None, totals)]:
        sealed = proof["totals"] if key is None else proof["sources"][key]
        for field in ("tracks", "segments", "images", "turns", "unchanged"):
            require(c[field] == sealed.get(field, 0))
    require(len(encoded) == totals["segments"] and 0 < totals[S] < totals[F])
    return dict(
        totals=totals,
        categories=cats,
        sources=sources,
        cuts=cuts,
        max_segment=longest,
        over_400k=over,
        segment_checks=sha(v.encoded(audit)),
        input=sha((CHECKS / (version + ".json")).read_bytes()),
    ), readings


def report(parents, measured, releases, counts, pins):
    a = read(BASE)
    summary.validate(a)
    stages = read(PRIVATE / "flash-stages/measured.json")
    require(all(stages["pins"][k] == h for k, h in pins.items()))
    require(
        stages["pins"]["flash_stages.py"]
        == sha((HERE / "flash_stages.py").read_bytes())
    )
    changes = read(CHECKS / "effective/replacements.json")["changes"]
    added = {
        x["effective"]["sample_sha256"]: x["original"]["reason"]
        for x in changes
        if x["effective"]["stage"] == "retained"
    }
    gym = {
        x["sample_sha256"]
        for x in read(HERE / "swe-gym-replay/checks/resolution.json")["items"]
        if x["prior"] is None and x["retained"]
    }
    require(len(added) == 128 and len(gym) == 21 and gym <= added.keys())
    superseded = defaultdict(Counter)
    for x in stages["rows"]:
        superseded[x["batch"]][x["stage"] + "_supervision"] += x[S]
        superseded[x["batch"]][x["stage"] + "_measured"] += 1
    samples = {}
    selected = {}
    extra = Counter()
    first = []
    first_keys = {"05742eff5743", "d5c4a0cc0203", "c21f0ea62796", "b36fd73166d5"}
    for x in stages["rows"]:
        if x["case"][:12] in first_keys:
            samples[x["case"][:12]] = x[S]
    for j, (shard, rows) in enumerate(parents[V2].items(), 1):
        cohort = read(CHECKS / "effective" / v.root_for(j).name / "cohort.json")
        values = {k: Counter(r) for k, r in cohort["sources"].items()}
        for c in values.values():
            for k in (F, S, "original_tokens"):
                c.pop(k, None)
        old = Counter()
        for r in rows:
            h = r["sample_sha256"]
            key = r["projection_sha256"]
            t = counts[key]
            src = values[r["item"]]
            for k in (F, S, "original_tokens", "thought", "tracks"):
                src[k] += t[k]
            for flag in measured[key]["flags"]:
                require(flag in summary.FLAGS)
                src[flag] += 1
                src[flag + "_tokens"] += t[S]
            if h in added:
                extra[added[h]] += t[S]
                extra["added"] += t[S]
                if h in gym:
                    extra["gym"] += t[S]
            else:
                old.update(tracks=1, supervision_tokens=t[S])
            if r["case_sha256"][:12] in first_keys:
                samples[r["case_sha256"][:12]] = t[S]
            selected[h] = (j, r, measured[key]["parts"][-1]["last"])
        first.append(old)
        groups = defaultdict(Counter)
        for k, c in values.items():
            groups[v.DOMAIN[k]].update(c)
        total = sum(groups.values(), Counter())
        batch = a["batches"][j - 1]
        for key in (
            "reserved",
            "scored",
            "full_score",
            "base_eligible",
            "retained",
            "turns",
            "images",
            "segments",
        ):
            require(total[key] == batch["totals"].get(key, 0))
        batch.update(categories=groups, totals=total)
        stage = Counter(batch["stages"])
        rejected = superseded[j]
        for k in summary.OUTCOMES:
            if k in ("total", "retained"):
                continue
            stage[k + "_supervision"] = rejected[k + "_supervision"]
            stage[k + "_supervision_missing"] = (
                stage[k + "_rows"] - rejected[k + "_measured"]
            )
            require(stage[k + "_supervision_missing"] >= 0)
        stage["retained_supervision"] = total[S]
        for suffix in ("_supervision", "_supervision_missing"):
            stage["total" + suffix] = sum(
                stage[k + suffix] for k in summary.OUTCOMES if k != "total"
            )
        batch["stages"] = stage
        if j == 1:
            combined = defaultdict(Counter)
        for k, c in values.items():
            combined[k].update(c)
    classes = defaultdict(Counter)
    for key, values in combined.items():
        classes[v.DOMAIN[key]].update(values)
    total = sum(classes.values(), Counter())
    require(set(samples) == first_keys and len(selected) == total["tracks"] == 5770)
    for k in (S, F, "thought", "turns", "images", "original_tokens"):
        require(total[k] == releases[V2]["totals"][k])
    for k in (
        "tool_use",
        "modified",
        "retest",
        "corrected_retest",
        "continued",
        "terminal_cut",
    ):
        require(total[k] == a["totals"].get(k, 0))
    for k in ("long_final", "deep_final"):
        sample = a["examples"][k]
        candidates = [
            (n, r, x)
            for n, r, x in selected.values()
            if k in measured[r["projection_sha256"]]["flags"]
        ]
        n, r, last = next(
            (t for t in candidates if t[1]["case_sha256"] == sample["case_sha256"]),
            candidates[0],
        )
        sample.update(
            batch=n,
            dataset=r["item"],
            case_sha256=r["case_sha256"],
            sample=r["sample"],
            identity=r["identity"],
            marker=last,
        )
    lengths = sorted(t[S] for t in counts.values())
    distribution = {
        "median": median(lengths),
        "p95": lengths[math.ceil(0.95 * len(lengths)) - 1],
        "top_decile": sum(lengths[-math.ceil(0.1 * len(lengths)) :]),
    }
    a.update(
        sources=combined,
        classes=classes,
        totals=total,
        supervision_distribution=distribution,
        stages=sum((b["stages"] for b in a["batches"]), Counter()),
        old={k: releases[V1]["sources"][k] for k in a["old"]},
    )
    summary.validate(a)
    return dict(
        first=first,
        increments=extra,
        examples=samples,
        excluded=sha(v.encoded(stages)),
        stages=a["stages"],
        sources=combined,
        classes=classes,
        totals=total,
        old=a["old"],
        distribution=distribution,
        long_cases={k: a["examples"][k] for k in ("long_final", "deep_final")},
        batches=[
            {k: b[k] for k in ("categories", "totals", "stages")} for b in a["batches"]
        ],
    )


def run():
    v.configure()
    v.analysis_host.configure(read(v.root_for(1) / "runtime.json"))
    _lock = v.d.protect()
    parents = v.load_parts()
    measured, pins = flash.collect(v, parents)
    mixed, _, _ = v.allocation(parents)
    releases = {}
    for version, parts in {**parents, V3: mixed}.items():
        releases[version], data = checked_release(version, parts, measured)
        if version == V2:
            counts = data
        result = releases[version]
        print(
            version,
            result["totals"],
            result["over_400k"],
            result["max_segment"],
            flush=True,
        )
    raw = read(CHECKS / "versions.json")
    require(list(raw["versions"]) == list(releases))
    for version in releases:
        require(releases[version]["input"] == raw["versions"][version]["readback"])
    route = sha((HERE / "flash_parquet.py").read_bytes())
    for file in (PRIVATE / "flash-measure").glob(V2 + "-*.json"):
        entry = read(file)
        require("parquet" not in entry or entry["parquet"] == route)
    verified = dict(
        versions=releases,
        parquet_reader=route,
        model=flash.MODEL,
        revision="1214",
        assets=str(flash.REFERENCE),
        pins=pins,
        reducer=sha(Path(__file__).read_bytes()),
        baseline=sha(BASE.read_bytes()),
        releases=sha((CHECKS / "versions.json").read_bytes()),
    )
    v.freeze(OUT, verified)
    if sys.argv[1:] == ["--releases"]:
        return
    require(not sys.argv[1:])
    a = report(parents, measured, releases, counts, pins)
    a.update(
        measurements=sha(OUT.read_bytes()),
        stage_reader=sha((HERE / "flash_stages.py").read_bytes()),
    )
    v.freeze(CHECKS / "flash-1214-collection.json", a)


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        v.failure(exc)
        sys.exit(1)
