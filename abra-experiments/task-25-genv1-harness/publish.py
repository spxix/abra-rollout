"""Update the embedded, sanitized data of the self-contained research article."""

import json
import os
import sys
from pathlib import Path

from compare import columns, report
from synthesis import (
    ARMS,
    HERE,
    OUT,
    grade_summary,
    historics,
    pair_data,
    pair_stats,
    read,
    stream,
)

ARTICLE = HERE.parents[1] / "abra-tasks" / HERE.name / "report.html"
PREFIX = '<script type="application/json" id="study">'
LABELS = [
    "pi-kd",
    "pi-gen",
    "swap",
    "dsh-kd",
    "dsh-gen",
    "mini-kd",
    "mini-gen",
    "agy-kd",
    "agy-gen",
]


def small(r):
    p = r["patch"]
    i = r["identity"]
    return [
        r["label"],
        r["score"],
        p["patch_bytes"],
        p["worktree_bytes"],
        r["turns"],
        r["calls"],
        r["output"],
        round(r["wall_ms"] / 60000, 1),
        r.get("compact"),
        i["run"],
        i["session"],
        i["task"],
        p.get("f2p"),
        p.get("p2p"),
        r["archive"],
        r.get("journal", {}).get("commit_commands"),
    ]


def compact_path(row):
    return [
        [
            c["at"],
            c["chars"],
            c["cue"],
            c.get("in_context"),
            c["first5_exact"],
            c["repeats"],
            c.get("post_commit"),
        ]
        for c in row["cuts"]
    ]


def pair_view(r):
    def points(d, mode="mean"):
        v = grade_summary(d, mode).get("overall")
        return [round(n * 100, 2) for n in v] if v else None

    return dict(
        case=r["case"][:12],
        arm=r["arm"],
        seq=r["cut"],
        input=r["input"],
        score=r["original_score"],
        order=r["index"],
        sizes=[
            r["facts"][k]["chars"] if r["results"][k]["stop"] == "stop" else None
            for k in ["kd", "gen"]
        ],
        main=points(r),
        single=points(r, "single"),
        cross=points(dict(r, reviews=r["cross"])),
        orders=[len(r["reviews"]), len(r["cross"])],
    )


def export(ready):
    if ready:
        data = {
            label: {r["key"]: r for r in read(OUT / (label + ".json"))}
            for label in LABELS
        }
        stats = read(OUT / "comparisons.json")
        C = read(OUT / "compact.json")
        pairs = read(OUT / "paired.json")
        cuts = read(OUT / "checkpoints.json")
        occ = read(OUT / "occupancy.json")
        assert stats == json.loads(json.dumps(report(data, cuts)))
        assert len(cuts) == 565 and sum(len(r["cuts"]) for r in cuts) == 1091
        assert len(pairs) == 50 and len({r["case"] for r in pairs}) == 50
        assert C["pairs"] == json.loads(json.dumps(pair_stats(pairs)))
        for arm in ("all", *ARMS):
            by_arm = historics([r for r in cuts if arm in ("all", r["arm"])])
            assert C["history"][arm] == json.loads(json.dumps(by_arm))
    else:
        from occupancy import gather

        data = columns()
        stats = report(data)
        pairs = pair_data()
        cuts = stream()
        C = {
            "history": {
                a: historics([r for r in cuts if a in ("all", r["arm"])])
                for a in ["all", *ARMS]
            },
            "pairs": pair_stats(pairs),
        }
        occ = gather()
    source = {r["key"]: r for r in cuts if r["arm"] == "genv1"}
    addition = OUT / "swapped-checkpoints.json"
    swapped = {r["key"]: r for r in read(addition)} if addition.exists() else {}
    hist = OUT / "swapped-audit.json"
    tab = []
    for k, v in data["pi-gen"].items():
        tab.append(
            {
                "case": v["case"][:12],
                "sample": v["sample"],
                "r": [
                    small(data[l][k]) if k in data.get(l, {}) else None for l in LABELS
                ],
                "p": compact_path(source[k]),
                "s": compact_path(swapped[k]) if k in swapped else None,
            }
        )
    assert len(tab) == len({r["case"] for r in tab}) == 113
    if ready:
        assert set(data) == set(LABELS) and len(swapped) == 113
    timing = OUT / "summary-time.json"
    clock = (
        {k: v["metrics"] for k, v in read(timing).items()} if timing.exists() else None
    )
    if ready:
        assert (
            clock["genv1"]["installed"] == stats["columns"]["pi-gen"]["compact"] == 171
        )
        assert clock["swap"]["installed"] == stats["columns"]["swap"]["compact"] == 163
        assert (
            clock["swap"]["attempts"]
            == stats["columns"]["swap"]["summary_calls"]
            == 207
        )
        assert stats["cohorts"]["no_summary_requests"]["n"] == 24
        assert C["pairs"]["valid"]["quality"]["overall"]["n"] == 39
        assert C["pairs"]["cross_valid"]["overall"]["n"] == 43
    reconciliation = None
    supplemental = None
    if ready:
        reconciliation = read(OUT / "resources.json")
        assert reconciliation["answer"] == sum(
            r["n"] for k, r in stats["columns"].items() if not k.startswith("pi-")
        )
        assert stats["portability"]["all_test_fail"] >= len(
            read(OUT / "test-overlap.json")
        )
        assert all(
            len(v) == stats["harness"][h]["n"]
            for h, v in read(OUT / "contexts.json").items()
        )
        if "agy_batches" in stats:
            supplemental = read(OUT / "agy-occupancy.json")
            assert all(set(column) == set(source) for column in data.values())
            assert all(r["n"] == 113 for r in stats["columns"].values())
            assert set(supplemental["completed"]) == {"agy-kd"}
            assert occ["end"] < supplemental["start"]
            assert supplemental["peak"]["answers"] == 37
            assert supplemental["charged_peak"] == {
                "slots": 37,
                "verification_slots": 8,
                "sandbox_slots": 45,
            }
            assert reconciliation["answer"] == 791
            assert reconciliation["total"] == (
                reconciliation["answer"]
                + reconciliation["verify"]
                + len(reconciliation["builds"])
            )
    result = {
        "resources": reconciliation,
        "clock": clock,
        "summary": stats,
        "compact": C,
        "swap": read(hist) if hist.exists() else None,
        "examples": read(OUT / "numeric-check.json"),
        "ledger": occ,
        "columns": LABELS,
        "cases": tab,
        "states": [pair_view(r) for r in pairs],
        "complete": ready,
    }
    if supplemental:
        result["supplemental"] = supplemental
    text = json.dumps(
        result, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    assert not any(
        v in text
        for v in (
            "apiKey",
            "Bearer ",
            "<script",
            "/SPXvePFS",
            "https://",
            "task_spec.json",
        )
    )
    return text.replace("<", "\\u003c")


if __name__ == "__main__":
    os.umask(0o077)
    ready = "--seal" in sys.argv
    template = ARTICLE.read_text()
    start = template.index(PREFIX) + len(PREFIX)
    end = template.index("</script>", start)
    text = export(ready)
    target = ARTICLE if ready else Path(sys.argv[1])
    assert ready or target.resolve() != ARTICLE.resolve()
    target.write_text(template[:start] + text + template[end:])
    print(len(text), target.name)
