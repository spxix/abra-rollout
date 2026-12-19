"""Update the embedded, sanitized data of the self-contained research article."""

import json
import os
import sys
from pathlib import Path

from compare import columns, report
from occupancy import gather
from synthesis import ARMS, HERE, OUT, historics, pair_data, pair_stats, read, stream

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


def export(ready):
    data = columns()
    if ready:
        stats = read(OUT / "comparisons.json")
        assert stats == json.loads(json.dumps(report(data)))
        C = read(OUT / "compact.json")
        cuts = read(OUT / "checkpoints.json")
        occ = read(OUT / "occupancy.json")
    else:
        stats = report(data)
        cuts = stream()
        C = {
            "history": {
                a: historics([r for r in cuts if a in ("all", r["arm"])])
                for a in ["all", *ARMS]
            },
            "pairs": pair_stats(pair_data()),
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
    result = {
        "summary": stats,
        "compact": C,
        "swap": read(hist) if hist.exists() else None,
        "examples": read(OUT / "numeric-check.json"),
        "ledger": occ,
        "columns": LABELS,
        "cases": tab,
        "complete": ready,
    }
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
