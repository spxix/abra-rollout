"""Grade private ready answers and publish only scores, IDs, hashes and diagnostics."""
import argparse
import re

from protocol import BENCHES, HELD, PRIVATE, common, grade_math, load_inputs, math_grader, verify
from run import OUT, original, read, save
from sources import sha


def grade_batch(name):
    verify()
    manifest, _, refs = load_inputs()
    index = {r["id"]: r for r in manifest["cases"]}
    receipt = read(OUT / f"{name}.receipt.json")
    platform = read(OUT / f"{name}.platform.json")
    answers = read(PRIVATE / f"{name}.answers.json")
    assert [r["id"] for r in answers] == [r["id"] for r in platform] == receipt["caseIds"]
    api, grade = common(), math_grader()
    grades = []
    for row, case in zip(answers, platform):
        cid = row["id"]
        assert all(row[k] == case.get(k) for k in ("state", "sample", "sessionId", "taskId"))
        s = case.get("stats") or {}
        model = s.get("model") or {}
        base = index[cid]
        bench, gold = base["benchmark"], refs[cid]["gold"]
        answer = row["answer"]
        ready = row["ready_seq"] is not None and bool((answer or "").strip())
        extracted, correct, warning = None, False, None
        tool_group = None
        if row["turns"] or ready:
            assert row["model_ids"] == [original.MODEL] and row["thinking_levels"] == ["max"], cid
            assert row["providers"] == ["spx-llm"] and base["query_sha256"] in row["query_sha256"], cid
            tool_group = ("external" if row["external_features"] else "local" if row["tool_counts"] else "none")
        if ready:
            if bench == "gpqa_diamond":
                m = re.search(api["ANSWER_PATTERN_MULTICHOICE"], answer)
                extracted = m[1] if m else None
                correct = gold == extracted
            else:
                extracted, correct, warning = grade_math(grade, bench, answer, gold, model["outputTokens"])
        grade_row = {k: v for k,v in row.items() if k not in {"answer", "query_sha256"}}
        grade_row.update(**base, batch=name, runId=receipt["runId"], answer_sha256=sha(answer.encode()) if answer else None,
                         gold=gold, extracted=extracted, warning=warning, ready=ready, tool_group=tool_group,
                         no_extraction=ready and extracted is None, length="length" in row["stop_reasons"],
                         model_calls=model.get("calls"), input_tokens=model.get("inputTokens"),
                         output_tokens=model.get("outputTokens"), run_ms=s.get("runMs"),
                         platform_tool_calls=(s.get("tools") or {}).get("calls"),
                         raw=int(correct), closed=int(correct and tool_group in {"local", "none"}))
        if bench == "gpqa_diamond" and name != "pilot":
            del grade_row["gold"]
        grades.append(grade_row)
    save(OUT / f"{name}.grades.json", grades)
    if name == "pilot":
        assert all(r["ready"] and r["state"] == "completed" and r["extracted"] is not None for r in grades)
        assert grades[-1]["gold"] in "ABCD" and grades[-1]["extracted"] in "ABCD"
        save(OUT / "pilot.verified.json", {"runId": receipt["runId"], "profile": receipt["profile"],
             "cases": [{k:r[k] for k in ("id", "input_tokens", "output_tokens", "run_ms", "length", "tool_group", "raw", "closed")} for r in grades]})
    print(name, len(grades), "ready", sum(r["ready"] for r in grades), "raw", sum(r["raw"] for r in grades))


def assemble():
    manifest, cases, _ = load_inputs()
    rows = [r for path in sorted(OUT.glob("*.grades.json")) for r in read(path)]
    by_id = {r["id"]:r for r in rows}
    assert len(by_id) == len(rows) and set(by_id) == set(cases)
    ordered = []
    for item in manifest["cases"]:
        cid = item["id"]
        if cid in HELD:
            ordered.append(dict(**item, state="withheld", sample=None, ready=False, raw=0, closed=0,
                                no_extraction=False, length=False, tool_group=None, model_calls=None))
        else:
            ordered.append(by_id[cid])
    save(OUT / "grades.json", ordered)


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("batch", help="batch name or 'assemble'")
    batch = a.parse_args().batch
    assemble() if batch == "assemble" else grade_batch(batch)
