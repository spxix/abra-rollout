"""Recompute the first leaderboard row from sanitized per-case grades, offline."""
import json
from collections import Counter
from pathlib import Path

OUT = Path(__file__).resolve().parent / "results"


def summarize(rows):
    summary = {}
    assert len({r["id"] for r in rows}) == len(rows)
    for bench, count in {"aime_2026":30, "hmmt_feb_2026":33, "gpqa_diamond":198}.items():
        group = [r for r in rows if r["benchmark"] == bench]
        assert len(group) == count
        calls = [r["model_calls"] for r in group if isinstance(r["model_calls"], int)]
        pi_turns = [r["turns"] for r in group if r.get("model_ids")]
        assert all(r["closed"] == int(r["raw"] and r["tool_group"] in {"local", "none"}) for r in group)
        tools = Counter(r["tool_group"] for r in group if r["tool_group"] is not None)
        scores = {k:sum(r[k] for r in group) for k in ("closed","raw","ready","no_extraction","length")}
        summary[bench] = dict(planned=count, submitted=sum(r["state"] != "withheld" for r in group),
             platform_completed=sum(r["state"] == "completed" for r in group),
             withheld=sum(r["state"] == "withheld" for r in group),
             platform_failed=sum(r["state"] not in {"completed", "withheld"} for r in group),
             wrong_extracted=sum(r["ready"] and not r["no_extraction"] and not r["raw"] for r in group),
             **scores, model_calls=sum(calls), model_calls_n=len(calls), mean_model_calls=sum(calls)/len(calls) if calls else None,
             pi_turns=sum(pi_turns), pi_turns_n=len(pi_turns), mean_pi_turns=sum(pi_turns)/len(pi_turns) if pi_turns else None,
             tool_groups={k:tools[k] for k in ("none","local","external")})
    return summary


if __name__ == "__main__":
    rows = json.loads((OUT / "grades.json").read_text())
    result = json.dumps(summarize(rows), indent=2, ensure_ascii=False) + "\n"
    (OUT / "summary.json").write_text(result)
    print(result)
