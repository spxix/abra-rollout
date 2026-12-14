"""Deterministic stratification and disjoint dispatch shards for Task-14."""

from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import sys
import traceback

from core import assets, campaign, ledger, units
from core.files import encoded, freeze, read, sha
from core.pool import DATA, records

HERE = Path(__file__).resolve().parent
PRIVATE = DATA / "processed" / HERE.name
SEED = 20261214
SIZES = dict(
    deepcoder=90,
    swe_rebench=135,
    tmax=135,
    deepmath=165,
    science_open=45,
    science_python=50,
    workplace=80,
    dr_tulu2_web=72,
    dr_tulu2_finance=8,
    nemotron_if=60,
    ifevalg=60,
    arena=40,
    docvqa=15,
    infographicvqa=15,
    chartqa=15,
    textvqa=15,
)
TARGETS = dict(
    deepmath=dict(zip("356789", (25, 33, 41, 41, 20, 5))),
    deepcoder=dict(lcbv5=18, primeintellect=36, taco=36),
    workplace=dict(train=56, validation=24),
    chartqa=dict(human=12, augmented=3),
)
VISION = list(SIZES)[-4:]
TOOLS = ["science_python", "workplace", "dr_tulu2_web", "dr_tulu2_finance"]
TEXT = ["deepcoder", "deepmath", "science_open", "nemotron_if", "ifevalg", "arena"]
PILOTS = dict(text="deepmath", tool="dr_tulu2_web", vision="docvqa")
COMMIT = "257a67623ee1cbf0bb98f15806075146bbacda28"


def need(test, reason="sampling identity"):
    if not test:
        raise ValueError(reason)


def rank(*fields):
    return sha(
        json.dumps([SEED, *fields], ensure_ascii=False, separators=(",", ":")).encode()
    )


def strata(b, r):
    s = r["split"]
    if b == "deepmath":
        d = r["difficulty"]
        need(3 <= d <= 10 and 2 * d == int(2 * d))
        return b, str(min(9, max(3, int(d))) if d >= 5 else 3), "", None
    if b == "swe_rebench":
        return b, s, sha(r["repo"].encode()), None
    if b == "tmax":
        return b, s, "", None
    if b == "deepcoder":
        return b, s, "function" if r["reference"].get("fn_name") else "stdio", None
    if b == "workplace":
        return b, s, "actions" if r["reference"]["ground_truth"] else "empty", None
    if b in ("nemotron_if", "ifevalg"):
        return b, str(len(r["reference"]["instruction_id_list"])), "", None
    if b == "vqa":
        w, h = r["size"]
        return s, r["variant"] or "all", "", w * h
    return "dr_tulu2_" + s if b == "dr_tulu2" else b, "all", "", len(r["prompt"])


def quota(cap, n, tie, target=None, equal=False):
    need(0 <= n <= sum(cap.values()), "insufficient pool")
    q = {k: min(v, (target or {}).get(k, 0)) for k, v in cap.items()}
    need(sum(q.values()) <= n)
    left = n - sum(q.values())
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
        room = {k: cap[k] - q[k] for k in q}
        total = sum(room.values())
        for k in q:
            q[k] += left * room[k] // total
        for k in sorted(q, key=lambda k: (-(left * room[k] % total), tie(k)))[
            : n - sum(q.values())
        ]:
            q[k] += 1
    need(sum(q.values()) == n and all(q[k] <= cap[k] for k in q))
    return q


def choose(
    item, groups, excluded, *, quantities=SIZES, targets=TARGETS, prior_prompts=None
):
    sizes = {}
    chosen = []
    summary = {}
    for g, rows in groups.items():
        if rows[0]["value"] is not None:
            rows.sort(key=lambda x: (x["value"], rank(item, g, x["id"])))
            for i, r in enumerate(rows):
                r["sub"] = "q" + str(1 + i * 5 // len(rows))
        for r in rows:
            layer = g + ("/" + r["sub"] if r["sub"] else "")
            r["layer"] = layer
            r["rank"] = rank(item, layer, r["id"])
        if item == "deepmath" and prior_prompts is not None:
            for r in sorted(rows, key=lambda row: row["rank"]):
                if r["fingerprint"] in excluded:
                    continue
                h = r["prompt_sha256"]
                if h in prior_prompts:
                    excluded.add(r["fingerprint"])
                else:
                    prior_prompts.add(h)
        sizes[g] = sum(r["fingerprint"] not in excluded for r in rows)
    main = quota(
        sizes,
        quantities[item],
        lambda k: rank(item, k),
        targets.get(item),
        item in ("swe_rebench", "tmax"),
    )
    for g, rows in groups.items():
        subs = defaultdict(list)
        for r in rows:
            if r["fingerprint"] not in excluded:
                subs[r["sub"]].append(r)
        split = quota(
            {k: len(v) for k, v in subs.items()},
            main[g],
            lambda k: rank(item, g + "/" + k),
        )
        layers = {}
        for k, part in subs.items():
            ordered = sorted(part, key=lambda r: r["rank"])
            chosen.extend(ordered[: split[k]])
            layers[k] = dict(
                available=len(part),
                take=split[k],
                remaining=len(part) - split[k],
                order=sha("".join(x["fingerprint"] for x in ordered).encode()),
            )
        summary[g] = (
            dict(
                total=len(rows),
                available=sizes[g],
                take=main[g],
                remaining=sizes[g] - main[g],
                strata=len(layers),
                layers_sha256=sha(encoded(layers)),
            )
            if item == "swe_rebench"
            else layers
        )
    chosen.sort(key=lambda r: r["rank"])
    for i, r in enumerate(chosen, 1):
        r["position"] = i
        del r["value"], r["sub"]
    return chosen, dict(
        available=sum(sizes.values()), take=len(chosen), groups=main, layers=summary
    )


def build(prior=(), *, quantities=SIZES, targets=TARGETS, history=None):
    cat = read(assets.CATALOG)
    proof = HERE / "pool/active.json"
    need(sha(proof.read_bytes()) == cat["audit_sha256"])
    active = read(proof)
    need(
        active["blacklist_sha256"] == cat["blacklist_sha256"]
        and active["pools"].keys() == cat["pools"].keys()
        and sha((HERE / "pool/verified.json").read_bytes())
        == active["pools"]["deepmath"]["proof_sha256"]
    )
    excluded = set()
    for info in prior:
        index = (PRIVATE / info["name"] / "index.json").read_bytes()
        need(sha(index) == info["sha256"])
        keys = assets.exclusion_index(
            (r["dataset"], r["id"]) for r in json.loads(index)["rows"]
        )
        need(not excluded.intersection(keys))
        excluded.update(keys)
    prompts = None
    if history is not None:
        need(not prior)
        excluded.update(history["identities"])
        prompts = set(history["prompts"])
    prior_count = len(excluded)
    sources = dict(active=cat["audit_sha256"], blacklist=cat["blacklist_sha256"])
    by_unit = {}
    reports = {}
    for b, v in cat["pools"].items():
        sources[b] = cat["sources"][b]
        meta = active["pools"][b]
        need(
            meta["sha256"] == v["sha256"]
            and meta["rescan_hits"] == 0
            and meta["accepted"] == v["count"]
        )
        groups = defaultdict(lambda: defaultdict(list))
        seen = set()
        counts = Counter()
        size = 0
        for raw in records(b, v):
            size += len(raw)
            r = json.loads(raw)
            item, g, sub, value = strata(b, r)
            cid = r["id"]
            counts[r["split"]] += 1
            need(item in SIZES and cid not in seen)
            seen.add(cid)
            fingerprint = sha(encoded(vars(ledger.Sample(b, cid, 1))))
            row = dict(
                dataset=b,
                id=cid,
                item=item,
                material_sha256=sha(raw),
                fingerprint=fingerprint,
                sub=sub,
                value=value,
            )
            if b == "vqa":
                row["image_sha256"] = r["image_sha256"]
            if b == "deepmath":
                row["prompt_sha256"] = sha(r["prompt"].encode())
            groups[item][g].append(row)
        need(
            counts == meta["coverage"]
            and size == v["bytes"]
            and len(seen) == v["count"]
        )
        for item, g in groups.items():
            need(item not in by_unit)
            by_unit[item], reports[item] = choose(
                item,
                g,
                excluded,
                quantities=quantities,
                targets=targets,
                prior_prompts=prompts,
            )
    rows = [r for item in quantities for r in by_unit[item]]
    keys = [r["fingerprint"] for r in rows]
    need(
        len(rows) == len(set(keys)) == 1000
        and not excluded.intersection(keys)
        and Counter(r["item"] for r in rows) == quantities
        and sorted(keys)
        == assets.exclusion_index((r["dataset"], r["id"]) for r in rows)
    )
    images = {r["image_sha256"] for r in rows if r["item"] in VISION}
    need(
        (history is not None or len(images) == sum(quantities[k] for k in VISION))
        and len({r["prompt_sha256"] for r in by_unit["deepmath"]})
        == quantities["deepmath"]
    )
    return dict(sources=sources, rows=rows), dict(
        seed=SEED,
        excluded=prior_count,
        order=sha(encoded(keys)),
        images=len(images),
        items=reports,
    )


def config(index):
    batches = []
    names = {k: [f"t14-{k}-{j}" for j in (1, 2, 3)] for k in PILOTS}
    for j in range(3):
        for category, item in PILOTS.items():
            batches.append(
                dict(
                    name=names[category][j],
                    units=[item],
                    take=1,
                    require_tool=category == "tool",
                )
            )
    for name, group, category in [
        ("text", TEXT, "text"),
        ("tools", TOOLS, "tool"),
        ("vision", VISION, "vision"),
        ("swe", ["swe_rebench"], "tool"),
        ("tmax", ["tmax"], "tool"),
    ]:
        batches.append(dict(name="t14-" + name, units=group, pilot=names[category]))
    return dict(
        name="t14-b01",
        index_sha256=sha(encoded(index)),
        order=list(SIZES),
        training=list(SIZES),
        limits=dict(units.CAPACITY, service_slots=0),
        commit=COMMIT,
        solve_timeout_sec=10800,
        scoring=dict(
            require_complete=True,
            binary_full_credit=["ifevalg", "docvqa", "infographicvqa", "textvqa"],
        ),
        judge=dict(
            service="ds41_metagross_tmp_router",
            model="deepseek-v4.1-flash-1017",
            quota="suwen-metagross",
        ),
        control="gemini",
        teachers=dict(
            gemini=dict(
                provider=dict(
                    service="gemini-4-carbon-infron",
                    model="google/gemini-4-carbon",
                    quota="gemini-4-carbon-infron",
                    thinking_level="high",
                ),
                batches=batches,
            )
        ),
    )


def run():
    index, evidence = build()
    need((index, evidence) == build(), "two-pass drift")
    assets.check_index(index)
    cfg = config(index)
    shards = campaign.plan(cfg, index)
    counts = {
        k: sum(len(s["ids"]) for s in v["units"].values()) for k, v in shards.items()
    }
    all_ids = [
        (s["dataset"], cid)
        for v in shards.values()
        for s in v["units"].values()
        for cid in s["ids"]
    ]
    need(
        len(all_ids) == len(set(all_ids)) == 1000
        and set(all_ids) == {(r["dataset"], r["id"]) for r in index["rows"]}
    )
    freeze(PRIVATE / cfg["name"] / "index.json", index)
    freeze(HERE / "batch.json", cfg)
    freeze(
        HERE / "pool/sample.json",
        dict(**evidence, shards=counts, index_sha256=cfg["index_sha256"], passes=2),
    )
    print(
        dict(
            counts=counts,
            index=cfg["index_sha256"],
            groups={k: v["groups"] for k, v in evidence["items"].items()},
        )
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        with ledger.locked(PRIVATE):
            run()
    except Exception as exc:
        print(
            type(exc).__name__,
            [(f.name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)],
        )
        sys.exit(1)
