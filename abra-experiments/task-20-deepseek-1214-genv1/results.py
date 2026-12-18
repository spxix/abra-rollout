"""Rebuild Task-20's paired results from certified records and Task-19's frozen verdicts."""

import json
import os
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE / "t20-deepseek-1214-genv1"
MAIN = ROOT / "t20-main"
CHECKS = ROOT / "checks"
PREVIOUS = HERE.parent / "task-19-deepseek-1214-kd"
sys.dont_write_bytecode = True
sys.path.insert(0, str(PREVIOUS))

import compare as prior
from backends.abra import require
from core import archive, campaign, decisions, ledger, timing
from core.files import encoded, freeze, read, sha
from operations import peak

CFG = campaign.experiment(ROOT)["config"]
JUDGE = CFG["judge"]
ORDER = CFG["order"]
LANES = ("genv1", *prior.LANES)


def history(rows):
    source = PREVIOUS / "comparison.json"
    require(
        sha(source.read_bytes()) == read(CHECKS / "alignment.json")["baseline_sha256"]
    )
    baseline = read(source)
    require(JUDGE == baseline["judge"] == prior.JUDGE)
    require(
        list(rows.items())
        == list(ledger.manifest(prior.MAIN, campaign.BASE, archived=True).items())
    )
    data = {}
    for lane in prior.LANES:
        require((prior.CHECKS / (lane + "-lengths.json")).exists())
        selected = prior.load(lane, rows)
        require(set(selected) == set(rows))
        for unit in ORDER:
            group = [selected[s] for s in rows if s.dataset == unit]
            actual = prior.summary(group, unit)
            require(
                all(baseline["results"][unit][lane][k] == v for k, v in actual.items())
            )
        require(
            prior.distribution(r["output"] for r in selected.values())
            == baseline["total"][lane]
        )
        data[lane] = selected
    return data


def inspect_sample(pair):
    s, row = pair
    require(
        row["teacher"]
        == {k: CFG["teachers"]["genv1"]["provider"][k] for k in ("model", "service")}
    )
    require(
        row["archive_verified"]
        and row["replay_verified"]
        and row["recorded_score"] == row["score"]
    )
    judge = row["http"]["judge"]
    require(all(h["service"] == JUDGE["service"] for h in judge))
    if judge:
        folder = archive.material(MAIN, s) / s.path.name / "judge"
        responses = [read(p) for p in folder.glob("*.json")]
        require(all(x.get("model") in (None, JUDGE["model"]) for x in responses))
        require(
            any(
                x.get("model") == JUDGE["model"] and x.get("finish") == "stop"
                for x in responses
            )
        )
    path = archive.packet(MAIN, s, "answer") / row["identity"]["run"] / "archive.json"
    raw = path.read_bytes()
    require(sha(raw) == row["archive_sha256"])
    info = json.loads(raw)
    if s.dataset == "mmmu_pro":
        spec = read(archive.inputs(MAIN, s, "answer", "local") / "task_spec.json")
        require(
            info["images"] and info["images"] == [i["sha256"] for i in spec["images"]]
        )
        require(info["users"] == [spec["prompt_sha256"]])
    item = {
        "result": row["result"],
        "judge": bool(judge),
        "output": prior.count((MAIN, s, row)),
        "sample": s.index,
        "case": row["case_sha256"],
        "identity": row["identity"],
        "archive": row["archive_sha256"],
        "issue": row["review"].get("issue"),
    }
    stats = {
        "start": min((h["started_ms"] for h in info["http_attempts"]), default=None),
        "end": info["receipt"].get("answer_finished_ms"),
        "waits": [w[1] for w in info["waits_ms"] if not w[2]],
        "images": [info["users"], info["images"]] if s.dataset == "mmmu_pro" else None,
    }
    return item, stats


def operational(rows, effective, stats):
    require(read(ROOT / "judge-slots/identity.json") == JUDGE)
    images = [d["images"] for d in stats.values() if d["images"]]
    require(len(images) == 300)
    require(
        sha(encoded(images)) == read(prior.CHECKS / "audit.json")["mmmu_pro"]["digest"]
    )
    http = {
        k: Counter(
            str(h.get("status")) for r in effective.values() for h in r["http"][k]
        )
        for k in ("answer", "judge")
    }
    audit = {
        "rows": len(rows),
        "verdicts": Counter(r["state"] for r in effective.values()),
        "judge": JUDGE,
        "http": http,
        "decisions": read(MAIN / "decisions.sha256"),
        "mmmu_pro": {"verified": len(images), "digest": sha(encoded(images))},
        "discrepancies": sum(
            r["recorded_score"] != r["score"] for r in effective.values()
        ),
        "incidents": Counter(
            read(f)["stage"] + "/" + read(f)["error"]
            for f in MAIN.glob("incidents/*.json")
        ),
    }
    freeze(CHECKS / "audit.json", audit)
    with (MAIN / "events.jsonl").open("rb") as f:
        ticks = list(timing.snapshots(f, os.fstat(f.fileno()).st_size))
    reservations = [
        json.loads(line) for line in (ROOT / "judge-slots/usage.jsonl").open()
    ]
    periods = peak([(r[2], r[3]) for r in reservations])
    peaks = {
        "answers": max(t["reserved"].get("answer", 0) for t in ticks),
        "verification": max(t["reserved"].get("verify", 0) for t in ticks),
        "physical": max(sum(t["reserved"].values()) for t in ticks),
        "queued": max(t["states"].get("queued", 0) for t in ticks),
        "judge": periods["peak"],
        "dispatchable": max(t["dispatchable"] for t in ticks),
    }
    require(
        peaks["answers"] <= 128
        and peaks["verification"] <= 8
        and peaks["physical"] <= 136
        and peaks["judge"] <= 8
    )

    def analyze(group):
        return {
            "n": len(group),
            "active": peak([(d["start"], d["end"]) for d in group]),
            "latency_ms": prior.distribution([w for d in group for w in d["waits"]]),
        }

    result = {
        "peaks": peaks,
        "actual": analyze(list(stats.values())),
        "per_unit": {
            unit: analyze([d for s, d in stats.items() if s.dataset == unit])
            for unit in ORDER
        },
        "dispatch_time": timing.timeline(MAIN),
        "first": ticks[0]["at"],
        "last": ticks[-1]["at"],
        "runs": Counter(read(p)["kind"] for p in MAIN.glob("runs/*/receipt.json")),
        "allocations": sorted(
            {
                json.loads(x)["batches"][MAIN.name]["target"]["slots"]
                for x in (ROOT / "allocations.jsonl").open()
            }
        ),
    }
    freeze(CHECKS / "operations.json", result)
    return result


def comparison(rows, data):
    require(
        len(
            {
                item["identity"]["session"]
                for lane in data.values()
                for item in lane.values()
            }
        )
        == len(rows) * len(LANES)
    )
    results, spot = {}, {}
    for unit in ORDER:
        samples = [s for s in rows if s.dataset == unit]
        group = {lane: [data[lane][s] for s in samples] for lane in LANES}
        cols = {lane: prior.summary(g, unit) for lane, g in group.items()}
        for lane in prior.LANES:
            pairs = [
                (x, y)
                for x, y in zip(group["genv1"], group[lane], strict=True)
                if x["result"] and y["result"]
            ]
            cols[lane]["paired"] = prior.paired(
                *[
                    [prior.key(item["result"]) for item in group[key]]
                    for key in ("genv1", lane)
                ]
            )
            paired_lengths = [
                (x["output"], y["output"])
                for x, y in pairs
                if x["output"] is not None and y["output"] is not None
            ]
            cols[lane]["paired_length"] = {
                "n": len(paired_lengths),
                "delta": sum(a - b for a, b in paired_lengths),
                "baseline": sum(b for a, b in paired_lengths),
            }
            for key, side in (("loss", 0), ("win", 1)):
                labels = Counter(
                    p[side]["result"]["label"]
                    for p in pairs
                    if p[side]["result"]["score"] < p[1 - side]["result"]["score"]
                )
                require(sum(labels.values()) == cols[lane]["paired"][key])
                cols[lane]["paired"][key + "_labels"] = labels
        results[unit] = cols
        pos = next(
            i
            for i in range(len(samples))
            if all(
                g[i]["result"]
                and g[i]["output"] is not None
                and (g[i]["judge"] or unit not in prior.EXPECTED["kd"])
                for g in group.values()
            )
        )
        spot[unit] = {lane: g[pos] for lane, g in group.items()}
    return {
        "results": results,
        "total": {
            lane: prior.distribution(r["output"] for r in group.values())
            for lane, group in data.items()
        },
        "judge": JUDGE,
        "spot_checks": spot,
    }


def main():
    rows = ledger.manifest(MAIN, campaign.BASE, archived=True)
    require(len(rows) == 2679)
    data = history(rows)
    if sys.argv[1:] == ["--history"]:
        print(
            {
                lane: sum(r["result"] is not None for r in group.values())
                for lane, group in data.items()
            }
        )
        return
    require(not sys.argv[1:])
    effective = decisions.effective(MAIN, rows)
    require(effective and len(effective) == len(rows))
    with ThreadPoolExecutor(6) as pool:
        inspected = dict(
            zip(effective, pool.map(inspect_sample, effective.items()), strict=True)
        )
    data["genv1"] = {s: item for s, (item, _) in inspected.items()}
    operational(rows, effective, {s: v for s, (_, v) in inspected.items()})
    freeze(HERE / "comparison.json", comparison(rows, data))


if __name__ == "__main__":
    os.umask(0o077)
    main()
