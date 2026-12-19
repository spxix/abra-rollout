"""Join the archived decisions with the data actually exported, with pre-screen controls."""

import json

from audit import CACHE, ex, remote
from evidence import read, sha
from language import profile


def decisions():
    manifest, parts = ex.inputs()
    rows = {}
    for i, (p, b) in enumerate(
        zip(
            ex.batches.HISTORY + [ex.HERE / k for k in ex.batches.NAMES],
            manifest["batches"],
            strict=True,
        )
    ):
        folder = p.parent / "checks/whole-v1" if not i else p / "checks"
        delivery = json.loads(
            ex.checked(folder / "delivery.json", b["delivery_sha256"])
        )
        vs = json.loads(
            ex.checked(
                p / "post-rollout" / b["screen"] / "decisions.json",
                delivery["screen"]["decisions_sha256"],
            )
        )
        assert (
            read(p / "build.json")["commit"]
            == "257a67623ee1cbf0bb98f15806075146bbacda28"
        )
        for v in vs:
            bins = v["confirmed_bins"]
            key = v["projection_sha256"]
            assert key not in rows
            assert (len(bins) >= 3 or v["meta"] >= 30 and len(bins) >= 2) == (
                v["reasons"] == ["GAME"]
            )
            assert not v["confirmed"]
            vote = v["votes"]
            rows[key] = {
                "item": v["item"],
                "vote": bool(vote),
                "bins": len(bins),
                "meta": v["meta"],
                "cause": (v["reasons"] or ["keep"])[0],
                "kinds": "".join(vote["focus"]["labels"][j - 1] for j in bins),
                "agree": sum(
                    all(vote[m]["labels"][j - 1] == "G" for m in ("a", "b"))
                    for j in bins
                ),
            }
    assert {k for k, v in rows.items() if v["cause"] == "keep"} == {
        r["projection_sha256"] for group in parts.values() for r in group
    }
    return rows


def teachers():
    from corpus import records
    from training.post_scan import ROUTE, text

    votes = decisions()
    out = {}
    for n, i, r, ms, tools in records():
        key = r["projection_sha256"]
        if r["item"] not in ("science_open", "deepmath", "ifevalg", "nemotron_if"):
            continue
        t = ms[-1]["reasoning_content"]
        user = next(text(m["content"]).lower() for m in ms if m["role"] == "user")
        assert (
            sum(hit[0].lower() not in user for hit in ROUTE.finditer(t))
            == votes[key]["meta"]
        )
        out[key] = profile(t)
    (CACHE / "teacher.json").write_text(json.dumps(out, separators=(",", ":")))


def controls():
    from phases import prescreen_batches

    votes = decisions()
    wanted = []
    for i, batch in prescreen_batches():
        for r in batch:
            if r["item"] == "swe_rebench" or r["stage"] == "retained":
                continue
            if (
                r["stage"] == "screen_exclusion"
                and votes[r["projection"]]["cause"] != "GAME"
            ):
                continue
            if r["stage"] not in ("zero", "screen_exclusion"):
                continue
            wanted.append(
                {
                    "source": r["source"],
                    "projection": r["projection"],
                    "stage": r["stage"],
                    "item": r["item"],
                }
            )
    results = []
    for i in range(0, len(wanted), 128):
        group = wanted[i : i + 128]
        res = remote(group, "control")
        assert [r["projection"] for r in group] == [r["key"] for r in res]
        results.extend(res)
        print(len(results), flush=True)
    (CACHE / "control.json").write_text(json.dumps(results, separators=(",", ":")))


def windows(stream):
    """Reconstruct exactly the spans actually sent to the three archived judges."""
    from training import post_scan

    shown = 0
    overlap = []
    views = post_scan.excerpts(stream)
    for i in range(12):
        block = stream[i * len(stream) // 12 : (i + 1) * len(stream) // 12]
        seen = set()
        starts = {
            k: int(max(0, len(block) - 850) * frac)
            for k, frac in [("a", 0.2), ("b", 0.8)]
        }
        marks = [m.start() for m in post_scan.META.finditer(block)]
        starts["focus"] = (
            max(0, min(len(block) - 1200, marks[len(marks) // 2] - 600)) if marks else 0
        )
        spans = {}
        for k, start in starts.items():
            part = views[k][i]
            assert block[start : start + len(part)] == part
            spans[k] = set(range(start, start + len(part)))
            seen.update(spans[k])
        shown += len(seen)
        overlap.append([len(spans[k] & spans["focus"]) for k in ("a", "b")])
    return views, shown, overlap


def coverage():
    from corpus import records
    from training import post_rollout, post_scan

    votes = decisions()
    files = ex.batches.HISTORY + [ex.HERE / k for k in ex.batches.NAMES]
    full = {
        r["projection_sha256"]: r
        for b in files
        for r in read(next((b / "post-rollout").glob("*/decisions.json")))
    }
    covered = {}
    for n, i, r, ms, tools in records():
        key = r["projection_sha256"]
        if not votes[key]["vote"]:
            continue
        obj = full[key]
        stream = post_scan.redact(
            [dict(m, content=post_scan.text(m["content"])) for m in ms], r["item"]
        )
        views, shown, overlap = windows(stream)
        confirmed = []
        for mode, z in obj["votes"].items():
            assert (
                sha(post_rollout.request("deepseek-v4.1-flash-1017", mode, views[mode]))
                == z["input_sha256"]
            )
        for j in obj["confirmed_bins"]:
            confirmed.append(
                {
                    "bin": j,
                    "kind": obj["votes"]["focus"]["labels"][j - 1],
                    "overlap": [
                        overlap[j - 1][k]
                        for k, m in enumerate(("a", "b"))
                        if obj["votes"][m]["labels"][j - 1] == "G"
                        and post_scan.META.search(views[m][j - 1])
                    ],
                }
            )
        covered[key] = {"chars": len(stream), "shown": shown, "confirmed": confirmed}
    (CACHE / "coverage.json").write_text(json.dumps(covered, separators=(",", ":")))


if __name__ == "__main__":
    teachers()
    coverage()
    controls()
