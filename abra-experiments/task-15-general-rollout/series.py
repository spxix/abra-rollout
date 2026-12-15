"""Freeze only the next authorized batch. All identity checks use the full frozen draw."""

from collections import Counter
from fractions import Fraction as F
from pathlib import Path
import json
import os
import sys
import traceback

HERE = Path(__file__).resolve().parent
OLD = HERE.with_name("task-14-general-rollout")
WORK = HERE.parents[1]
sys.path[:0] = [str(WORK / "general-rollout"), str(OLD)]
import sample
from core import assets, campaign, ledger
from core.files import encoded, freeze, read, sha
from core.pool import DATA
from sample import need

PRIVATE = DATA / "processed" / HERE.name
ITEMS = list(sample.SIZES)
WEIGHTS = dict(
    zip(
        ITEMS,
        [
            F(k, 1000)
            for k in (
                40,
                228,
                228,
                80,
                F(1620, 19),
                F(1800, 19),
                40,
                108,
                12,
                35,
                35,
                10,
                1,
                1,
                1,
                1,
            )
        ],
        strict=True,
    )
)
FIRST = [26, 31, 101, 95, 202, 203, 93, 49, 2, 63, 66, 8, 10, 21, 13, 17]
TARGET = 160_000_000
FAMILY = {"text": sample.TEXT, "tool": sample.TOOLS, "vision": sample.VISION}
VERSION = "whole-v1.1"


def root_for(i):
    need(0 <= i <= 4)
    return HERE / f"t15-b{i:02}" if i else OLD / "t14-b01"


def index_path(root):
    return DATA / "processed" / root.parent.name / root.name / "index.json"


def digest(path):
    return sha(path.read_bytes())


def checked(path, expected):
    raw = path.read_bytes()
    need(sha(raw) == expected, "file digest")
    return raw


def protect():
    import subprocess

    for d in [
        DATA,
        DATA / "processed",
        DATA / "pools",
        DATA / "raw",
        WORK / ".private",
        PRIVATE,
    ]:
        if not d.exists() and d == PRIVATE:
            continue
        need(d.resolve() == d and d.stat().st_mode & 0o777 == 0o700)
        need(
            subprocess.run(
                ["git", "check-ignore", "-q", str(d / "probe")], cwd=WORK
            ).returncode
            == 0
        )
    need(sum(WEIGHTS.values()) == 1)
    cat = read(assets.CATALOG)
    need(
        digest(OLD.parent / "task-13-omni/data/blacklist.json")
        == cat["blacklist_sha256"]
    )
    need(sum(k["count"] for k in cat["pools"].values()) == 588766)


def read_index(root, checksum, order):
    path = index_path(root)
    need(path.resolve() == path and path.stat().st_mode & 0o777 == 0o600)
    index = json.loads(checked(path, checksum))
    assets.check_index(index)
    rows = index["rows"]
    keys = [sha(encoded(vars(ledger.Sample(r["dataset"], r["id"], 1)))) for r in rows]
    need(len(set(keys)) == len(rows) == 1000 and sha(encoded(keys)) == order)
    need(keys == [r["fingerprint"] for r in rows])
    for dataset, field in [("deepmath", "prompt_sha256"), ("vqa", "image_sha256")]:
        lookup = {r["id"]: r[field] for r in rows if r["dataset"] == dataset}
        for data in sample.records(
            dataset, assets.binding(dataset)["pool_index"], lookup
        ):
            obj = json.loads(data)
            need(
                lookup[obj["id"]]
                == (
                    sha(obj["prompt"].encode()) if dataset == "deepmath" else obj[field]
                )
            )
    return rows


def dimensions(rows):
    return dict(
        identities={r["fingerprint"] for r in rows},
        prompts={r["prompt_sha256"] for r in rows if r["item"] == "deepmath"},
        images={r["image_sha256"] for r in rows if r["item"] in sample.VISION},
    )


def extend(history, rows):
    d = dimensions(rows)
    need(
        len(d["identities"]) == len(rows)
        and len(d["prompts"]) == sum(r["item"] == "deepmath" for r in rows)
    )
    for k in ("identities", "prompts"):
        need(not history[k].intersection(d[k]), "historical " + k)
    overlap = len(history["images"] & d["images"])
    for k in d:
        history[k].update(d[k])
    return dict(images_reused=overlap, **{k: len(v) for k, v in history.items()})


def contribution(root):
    if root.parent == OLD:
        checks = OLD / "checks/whole-v1"
        dispatch = read(OLD / "checks/dispatch.json")
    else:
        checks = root / "checks"
        seal = read(checks / "accepted.json")
        need(seal["campaign"] == root.name and seal["accepted"] is True)
        for file, h in seal["proofs"].items():
            checked(root / file, h)
        need(
            {
                "resources.json",
                "checks/delivery.json",
                "checks/quality.json",
                "checks/dispatch.json",
                "checks/metrics.json",
                "checks/readback.json",
            }
            <= seal["proofs"].keys()
        )
        dispatch = read(checks / "dispatch.json")
    delivery = read(checks / "delivery.json")
    (info,) = delivery["batches"]
    need(
        info["campaign"] == root.name
        and dispatch["verified"]
        and dispatch["counts"]["answer"] == info["planned"] == 1000
        and dispatch["index"] == info["index_sha256"]
    )
    rows = read_index(root, info["index_sha256"], info["order"])
    counts = Counter(r["item"] for r in rows)
    need(counts == dispatch["items"])
    raw = checked(WORK / info["path"], info["sha256"])
    receipt = json.loads(checked(checks / "readback.json", info["readback_sha256"]))
    need(
        receipt
        == {
            k: info[k]
            for k in ("sha256", "rows", "supervision_tokens", "full_tokens", "images")
        }
    )
    selected = [json.loads(line) for line in raw.splitlines()]
    screen = delivery["screen"]
    decisions = json.loads(
        checked(
            root / "post-rollout" / screen["version"] / "decisions.json",
            screen["decisions_sha256"],
        )
    )
    expected = {z["sample_sha256"]: z for z in decisions if z["action"] == "KEEP"}
    need(len(expected) == sum(z["action"] == "KEEP" for z in decisions))
    keys = [r["sample_sha256"] for r in selected]
    need(
        len(set(keys)) == len(selected) == len(expected) == info["rows"]
        and sha(encoded(keys)) == info["selected_order"]
    )
    need(keys == [r["fingerprint"] for r in rows if r["fingerprint"] in expected])
    by_key = {r["fingerprint"]: r for r in rows}
    values = {k: [] for k in ITEMS}
    for r in selected:
        key = r["sample_sha256"]
        z = expected[key]
        need(
            z["item"] == r["item"] == by_key[key]["item"]
            and z["projection_sha256"] == r["projection_sha256"]
            and z["tokens"] == r["k3"]["supervision_tokens"]
        )
        values[r["item"]].append(z["tokens"])
    for k in ("supervision_tokens", "full_tokens", "images"):
        need(sum(r["k3"][k] for r in selected) == info[k])
    return dict(
        rows=rows,
        counts=counts,
        values=values,
        info=info,
        screen=screen["version"],
        delivery=digest(checks / "delivery.json"),
    )


def aggregate(batches):
    history = dimensions([])
    values = {k: [] for k in ITEMS}
    counts = Counter()
    for name, b in batches.items():
        need(b["info"]["campaign"] == name)
        extend(history, b["rows"])
        counts.update(b["counts"])
        for k in ITEMS:
            values[k].extend(b["values"][k])
    return history, counts, values


def apportion(weights, caps, n):
    need(n >= 0 and all(v >= 0 for v in weights.values()))
    pool = {k: v for k, v in weights.items() if v > 0}
    need(sum(caps[k] for k in pool) >= n, "insufficient eligible capacity")
    out = dict.fromkeys(weights, F(0))
    while n:
        proposed = {k: F(n) * v / sum(pool.values()) for k, v in pool.items()}
        limited = [k for k, v in proposed.items() if v > caps[k]]
        if not limited:
            out.update(proposed)
            break
        for k in limited:
            out[k] = F(caps[k])
            n -= caps[k]
            del pool[k]
    result = {k: int(v) for k, v in out.items()}
    for k in sorted(out, key=lambda k: result[k] - out[k])[
        : int(sum(out.values())) - sum(result.values())
    ]:
        result[k] += 1
    need(
        sum(result.values()) == sum(out.values())
        and all(result[k] <= caps[k] for k in result)
    )
    return out, result


def calibrate(counts, values, remaining, previous):
    total = {k: sum(values[k]) for k in ITEMS}
    need(all(counts[k] > 0 and total[k] > 0 for k in ITEMS), "zero historical yield")
    unit = {k: F(total[k], counts[k]) for k in ITEMS}
    gap = {k: max(F(0), TARGET * WEIGHTS[k] - total[k]) for k in ITEMS}
    demand = {k: gap[k] / unit[k] for k in ITEMS}
    continuous, take = apportion(demand, remaining, 1000)
    detail = {}
    for k in ITEMS:
        before = demand[k] * 1000 / sum(demand.values())
        low = total[k] - max(values[k])
        sensitivity = None
        if low:
            adjusted = dict(demand)
            adjusted[k] = max(0, TARGET * WEIGHTS[k] - low) * counts[k] / low
            sensitivity = apportion(adjusted, remaining, 1000)[1][k]
        detail[k] = dict(
            dispatched=counts[k],
            selected=len(values[k]),
            supervision=total[k],
            weight=float(WEIGHTS[k]),
            gap=float(gap[k]),
            unit=float(unit[k]),
            remaining=remaining[k],
            before_cap=float(before),
            continuous=float(continuous[k]),
            floor=int(continuous[k]),
            capped=continuous[k] == remaining[k] and before > remaining[k],
            prior=previous[k],
            take=take[k],
            delta=take[k] - previous[k],
            without_largest=sensitivity,
            forecast=float(take[k] * unit[k]),
            forecast_selected=take[k] * len(values[k]) / counts[k],
            reason="pool limit"
            if take[k] == remaining[k]
            else "cumulative gap / observed yield",
        )
    return take, dict(
        items=detail, forecast=sum(r["forecast"] for r in detail.values())
    )


def targets(take):
    result = {}
    for item, ratios in sample.TARGETS.items():
        if item == "deepmath":
            ratios = dict(zip("356789", (15, 20, 25, 25, 12, 3)))
        result[item] = apportion(ratios, dict.fromkeys(ratios, take[item]), take[item])[
            1
        ]
    return result


def config(name, index, take):
    cfg = sample.config(index)
    cfg.update(name=name, order=[k for k in ITEMS if take[k]])
    cfg["training"] = cfg["order"]
    cfg["scoring"]["arena_refusal_zero"] = True
    if name in ("t15-b02", "t15-b03", "t15-b04"):
        # Largest accepted plain verification attachment in Task-14.
        cfg["scoring"]["deepcoder_compress_above"] = 50_383_588
    batches = []
    names = {}
    available = take.copy()
    for category, group in FAMILY.items():
        candidates = [sample.PILOTS[category], *group]
        item = next(k for k in candidates if take[k])
        names[category] = []
        for i in range(min(3, take[item])):
            pilot = f"{name}-{category}-{i + 1}"
            names[category].append(pilot)
            batches.append(
                dict(
                    name=pilot,
                    units=[item],
                    take=1,
                    require_tool=category == "tool",
                    require_thinking=True,
                )
            )
            available[item] -= 1
    batches.sort(key=lambda x: int(x["name"][-1]))
    for label, group, category in [
        ("text", sample.TEXT, "text"),
        ("tools", sample.TOOLS, "tool"),
        ("vision", sample.VISION, "vision"),
        ("swe", ["swe_rebench"], "tool"),
        ("tmax", ["tmax"], "tool"),
    ]:
        group = [k for k in group if available[k]]
        if group:
            batches.append(
                dict(name=name + "-" + label, units=group, pilot=names[category])
            )
    cfg["teachers"]["gemini"]["batches"] = batches
    return cfg


def freeze_next(number):
    protect()
    need(1 <= number <= 4)
    root = root_for(number)
    prior = {root_for(i).name: contribution(root_for(i)) for i in range(number)}
    history, counts, values = aggregate(prior)
    need(len(history["identities"]) == 1000 * number)
    initial = read(OLD / "pool/sample.json")["items"]
    remaining = {k: initial[k]["available"] - counts[k] for k in ITEMS}
    if number > 1:
        prev = read(root_for(number - 1) / "checks/draw.json")["items"]["deepmath"]
        remaining["deepmath"] = prev["available"] - prev["take"]
    take, forecast = calibrate(
        counts, values, remaining, list(prior.values())[-1]["counts"]
    )
    need(number != 1 or list(take.values()) == FIRST)
    return freeze_draw(
        root, prior, history, remaining, take, forecast, config, number == 1
    )


def freeze_draw(
    root, prior, history, remaining, take, forecast, config, first_dedup=False
):
    """Freeze a calibrated draw, or verify the identical immutable draw on resume."""
    inputs = dict(quantities=take, targets=targets(take), history=history)
    checks = root / "checks"
    forecast["history"] = {k: b["delivery"] for k, b in prior.items()}
    freeze(checks / "forecast.json", forecast)
    path = index_path(root)
    if (checks / "draw.json").exists():
        proof = read(checks / "draw.json")
        rows = read_index(root, proof["index_sha256"], proof["order"])
        need(proof["cumulative"] == extend(history, rows))
        need(
            proof["passes"] == 2
            and Counter(r["item"] for r in rows) == take
            and read(checks / "config.json") == config(root.name, read(path), take)
        )
        return proof
    index, proof = sample.build(**inputs)
    need((index, proof) == sample.build(**inputs), "two-pass drift")
    assets.check_index(index)
    cfg = config(root.name, index, take)
    shards = campaign.plan(cfg, index)
    scheduled = [
        (v["dataset"], cid)
        for s in shards.values()
        for v in s["units"].values()
        for cid in v["ids"]
    ]
    need(
        len(scheduled) == len(set(scheduled)) == 1000
        and set(scheduled) == {(r["dataset"], r["id"]) for r in index["rows"]}
    )
    proof.update(
        cumulative=extend(history, index["rows"]),
        passes=2,
        index_sha256=cfg["index_sha256"],
        shards={
            k: sum(len(v["ids"]) for v in s["units"].values())
            for k, s in shards.items()
        },
    )
    for k, unit in proof["items"].items():
        need(
            unit["available"] <= remaining[k]
            if k == "deepmath" and first_dedup
            else unit["available"] == remaining[k]
        )
    freeze(path, index)
    freeze(checks / "config.json", cfg)
    freeze(checks / "draw.json", proof)
    return proof


def fail(exc):
    print(
        type(exc).__name__,
        [
            (Path(f.filename).name, f.lineno)
            for f in traceback.extract_tb(exc.__traceback__)[-6:]
        ],
        flush=True,
    )
    sys.exit(1)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        protect()
        with ledger.locked(PRIVATE):
            result = freeze_next(int(sys.argv[1]))
            print(
                {
                    k: result[k]
                    for k in ("index_sha256", "shards", "excluded", "cumulative")
                }
            )
    except Exception as exc:
        fail(exc)
