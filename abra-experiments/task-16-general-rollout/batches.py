"""Frozen history, calibration and scope of the five continuation batches."""

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1]
PREVIOUS = HERE.with_name("task-15-general-rollout")
sys.path.insert(0, str(PREVIOUS))
import series
from series import need, checked, digest, read, encoded, freeze, sha, sample
from core import campaign, ledger
from core.pool import DATA

BASELINE = PREVIOUS / "t15-b04/checks/cumulative.json"
PIN = "7830bbe97be53fb8d19fbd8a58693851121939fcc614ed541784d69a0b170fc1"
HISTORY = [series.root_for(i) for i in range(5)]
NAMES = ("t16-b01", "t16-b02", "t16-b03", "t16-b04", "t16-b05")
PRIVATE = DATA / "processed" / HERE.name
FIRST = [32, 37, 111, 111, 189, 152, 113, 48, 3, 77, 59, 12, 18, 15, 4, 19]


def root_for(i):
    need(type(i) is int and 1 <= i <= len(NAMES))
    return HERE / NAMES[i - 1]


def protect():
    series.protect()
    for folder in [
        PRIVATE,
        DATA / "processed/records",
        campaign.PRIVATE,
        campaign.PRIVATE / "campaigns",
        campaign.PRIVATE / "experiments",
    ]:
        if folder.exists():
            need(folder.resolve() == folder and folder.stat().st_mode & 0o777 == 0o700)
    for key, meta in read(series.assets.CATALOG)["pools"].items():
        for path in (
            DATA / "processed/records" / (key + ".bin"),
            DATA / "pools" / key / (meta["sha256"] + ".idx"),
        ):
            need(path.resolve() == path and path.stat().st_mode & 0o777 == 0o600)
            need(path.parent.stat().st_mode & 0o777 == 0o700)


def historical():
    pinned = json.loads(checked(BASELINE, PIN))
    batches = {}
    for root, ref in zip(HISTORY, pinned["batches"], strict=True):
        b = series.contribution(root)
        need(
            dict(**b["info"], screen=b["screen"], delivery_sha256=b["delivery"]) == ref
        )
        batches[root.name] = b
    history, _, _ = series.aggregate(batches)
    need(len(history["identities"]) == 5000 and len(history["prompts"]) == 581)
    expected = dict(
        rows=3558, full_tokens=64442694, supervision_tokens=26765569, images=238
    )
    need(
        {k: sum(b["info"][k] for b in batches.values()) for k in expected}
        == pinned["cumulative"]["readback"]
        == expected
    )
    return batches


def config(name, index, take):
    """Carry over the approved model and scoring settings, replacing the shard plan."""
    cfg = read(HISTORY[-1] / "checks/config.json")
    cfg.update(
        name=name,
        index_sha256=sha(encoded(index)),
        order=[k for k in series.ITEMS if take[k]],
    )
    cfg["training"] = cfg["order"]
    need(
        cfg["scoring"]["arena_refusal_zero"] is True
        and cfg["scoring"]["deepcoder_compress_above"] == 50_383_588
    )
    groups, grants, shards = {}, {}, []
    available = take.copy()

    def add(label, weight, verification, judge, **spec):
        key = name + "-" + label
        shards.append(dict(name=key, **spec))
        grants[key] = dict(
            weight=weight, verification_slots=verification, judge_workers=judge
        )
        return key

    for category, item in sample.PILOTS.items():
        need(take[item] >= 1)
        groups[category] = []
    for i in range(1, 4):
        for category, item in sample.PILOTS.items():
            if not available[item]:
                continue
            tools = category == "tool"
            key = add(
                f"{category}-{i}",
                1,
                0,
                int(tools),
                units=[item],
                take=1,
                require_tool=tools,
                require_thinking=True,
            )
            groups[category].append(key)
            available[item] -= 1
    for label, units, gate, weight, verifier, judge in [
        ("text", sample.TEXT, "text", 5, 16, 4),
        ("tools", sample.TOOLS, "tool", 3, 0, 10),
        ("vision", sample.VISION, "vision", 1, 0, 0),
        ("swe", ["swe_rebench"], "tool", 5, 0, 0),
        ("tmax", ["tmax"], "tool", 5, 0, 0),
    ]:
        active = [k for k in units if available[k]]
        if active:
            add(label, weight, verifier, judge, units=active, pilot=groups[gate])
    cfg["teachers"][cfg["control"]]["batches"] = shards
    cfg["scheduler"] = dict(
        calibration=groups, grants=grants, steps=[16, 32, 64, 96, 128]
    )
    return cfg


def accepted(number):
    """Recompute all preceding seals before admitting another 1,000 questions."""
    root_for(number)
    prior = historical()
    for i in range(1, number):
        p = root_for(i)
        prior[p.name] = series.contribution(p)
        rec = read(p / "checks/cumulative.json")
        need(
            rec["batches"]
            == [
                dict(**b["info"], delivery_sha256=b["delivery"], screen=b["screen"])
                for b in prior.values()
            ]
        )
        need(
            rec["new"]["frozen"] == i * 1000
            and rec["cumulative"]["frozen"] == len(prior) * 1000
        )
    return prior


def freeze_next(number):
    protect()
    root = root_for(number)
    prior = accepted(number)
    hist, counts, values = series.aggregate(prior)
    need(len(hist["identities"]) == (len(HISTORY) + number - 1) * 1000)
    previous = HISTORY[-1] if number == 1 else root_for(number - 1)
    pool = read(previous / "checks/draw.json")["items"]
    left = {k: pool[k]["available"] - pool[k]["take"] for k in series.ITEMS}
    take, forecast = series.calibrate(
        counts, values, left, prior[previous.name]["counts"]
    )
    if number == 1:
        need(left["deepmath"] == 96276 and list(take.values()) == FIRST)
        need(list(series.targets(take)["deepmath"].values()) == [17, 22, 28, 28, 13, 3])
    proof = series.freeze_draw(root, prior, hist, left, take, forecast, config)
    need(proof["excluded"] == len(prior) * 1000)
    return proof


if __name__ == "__main__":
    os.umask(0o077)
    try:
        protect()
        with ledger.locked(PRIVATE):
            draw = freeze_next(int(sys.argv[1]))
            print(
                {
                    k: draw[k]
                    for k in ("index_sha256", "excluded", "cumulative", "shards")
                }
            )
    except Exception as e:
        series.fail(e)
