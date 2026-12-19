"""Read archived response counts only. No submission, scoring or file writes."""

import argparse
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "task-21-genv1-regression"))
import evidence as ev


def metrics(turns):
    n = sum(d for _, d in turns)
    ev.require(n > 0)

    def below(x):
        return sum(min(d, max(0, x - p)) for p, d in turns)

    def percentile(q):
        lo, hi = 0, max(p + d for p, d in turns)
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if 100 * below(mid) < q * n:
                lo = mid
            else:
                hi = mid
        return lo

    return dict(
        tokens=n,
        mean=round(sum(d * (2 * p + d - 1) for p, d in turns) / (2 * n), 2),
        p50=percentile(50),
        p90=percentile(90),
        **{f"ge{k}k_pct": round(100 * (n - below(k * 1000)) / n, 2)
           for k in (100, 150, 200, 250, 300)},
    )


def prefix(turns, budget):
    for p, d in turns:
        if not budget:
            break
        take = min(budget, d)
        yield p, take
        budget -= take
    ev.require(budget == 0)


def responses(path, digest):
    raw = path.read_bytes()
    ev.require(ev.sha(raw) == digest)
    turns, cuts = [], []
    archive = json.loads(raw)
    for kind, data in archive["wire"]:
        if kind == "abra.compaction":
            cuts.append(len(turns))
        if kind == "abra.response" and data.get("completion_tokens"):
            p, d = data["prompt_tokens"], data["completion_tokens"]
            ev.require(type(p) is int and p >= 0 and type(d) is int and d > 0)
            turns.append((p, d))
    # Platform totals also cover summary generation. Check against the separate
    # assistant usage records, which cover the same main turns as the wire.
    actual = sum((m.get("usage") or {}).get("output") or 0 for m in archive["assistants"])
    ev.require(actual == sum(d for _, d in turns))
    return turns, cuts


def historical(lane):
    folders = ev.folder(lane)
    for r in ev.read(ev.CACHE / (lane + ".json"))["rows"]:
        if r["unit"] == "deepswe":
            s = ev.lookup()[r["key"]]
            yield s, folders[s], r["identity"]["run"], r["archive"], r["output"]


def completed(batches):
    for batch in batches:
        rows = ev.ledger.manifest(batch, ev.campaign.BASE, archived=True)
        for s, r in ev.decisions.effective(batch, rows).items():
            ev.require(s.dataset == "deepswe" and r["state"] == "scored")
            ev.require(r["replay_verified"] and r["archive_verified"])
            yield s, batch, r["identity"]["run"], r["archive_sha256"], None


def summarize(records):
    cases, before, after = {}, [], []
    count = 0
    for s, root, run, digest, expected in records:
        path = ev.archive.packet(root, s, "answer") / run / "archive.json"
        turns, cuts = responses(path, digest)
        ev.require(s not in cases and turns)
        if expected is not None:
            ev.require(sum(d for p, d in turns) == expected)
        cases[s] = turns
        before.extend(sum(turns[i-1]) for i in cuts if i)
        after.extend(turns[i][0] for i in cuts if i < len(turns))
        count += bool(cuts)
    ev.require(len(cases) == 113)
    result = metrics([t for ts in cases.values() for t in ts])
    result.update(cases=len(cases), compacted=count, pre_n=len(before), post_n=len(after),
                  pre_median=statistics.median(before) if before else None,
                  post_median=statistics.median(after) if after else None)
    return cases, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batches", nargs="*", type=Path,
                        help="Completed pilot and main folders of one new arm")
    args = parser.parse_args()
    kd, ref = summarize(historical("kd"))
    gen, base = summarize(historical("genv1"))
    ev.require(kd.keys() == gen.keys())
    report = dict(kd=ref, genv1=base)
    report["higher"] = sum(metrics(gen[s])["mean"] > metrics(kd[s])["mean"] for s in kd)
    for label, cases in (("kd", kd), ("genv1", gen)):
        paired = []
        for s in kd:
            n = min(sum(d for p, d in arm[s]) for arm in (gen, kd))
            paired.extend(prefix(cases[s], n))
        report[label + "_matched"] = metrics(paired)
    if args.batches:
        cases, report["new_arm"] = summarize(completed(args.batches))
        ev.require(cases.keys() == gen.keys())
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
