"""Pair public Task-9 scores with the revised Task-8 baseline, including missing slots."""
import hashlib
import itertools
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent / "task-8-general-eval-framework"


def read(p):
    return json.loads(p.read_bytes())


def check(ok):
    if not ok:
        raise ValueError("score, receipt or coverage mismatch")


def load(folder):
    projected = (folder / "first-pass/ready.json").exists()
    if projected:
        from attempts import ledger
        _,_,runs = ledger(folder)
    else:
        runs = {}
    for path in ([] if projected else folder.glob("runs/*/receipt.json")):
        receipt = read(path)
        check(path.parent.name == receipt["run_id"])
        for cid in receipt["ids"]:
            check(cid not in runs)
            runs[cid] = path.parent.name
    paths = {p.stem: p for p in folder.glob("scores/*.json")}
    changes = folder / "score-revisions.json"
    for cid, revision in (read(changes) if changes.exists() else {}).items():
        path = (folder / revision["path"]).resolve()
        check(path.is_relative_to(folder))
        check(hashlib.sha256(path.read_bytes()).hexdigest() == revision["sha256"])
        paths[cid] = path
    rows = {}
    for cid, path in paths.items():
        row = read(path)
        check(row["id"] == cid and row["sample"] == 1 and row["run_id"] == runs[cid])
        rows[cid] = row
    return runs, rows


def label(row, field):
    if row is None:
        return "missing"
    if row["reason"] == "judge_failed" or row["benchmark"] == "aa":
        return row["reason"]
    return str(int(row[field]))


def final_attempts(groups):
    trunc = read(ROOT / "truncation.json")
    check(trunc["limit"] == 131072)
    for name, rows in groups.items():
        cases = trunc["models"][name]["cases"]
        check(cases.keys() == {i for i,r in rows.items() if r["benchmark"] in ("arxivmath","apex","hle_diamond")})
        for i,v in cases.items():
            r = rows[i]
            check((v["archive"],v["run"],v["original"]) == (r["sha256"],r["run_id"],r["score"]))
            check(v["simulated"] == (0 if v["over"] else r["score"]))
            if v["over"]:
                rows[i] = dict(r, score=0, reason="simulated_length")
    assigned = read(ROOT / "supplement-infron-paired/paired.json")
    seen = set()
    for suffix,n in [("eas-timeout",20),("eas-hle",15),("eas-automation",54),
                     ("infron-hle",118),("infron-paired",161)]:
        name = suffix.split("-")[0]
        p = ROOT / ("supplement-" + suffix)
        runs, scores = load(p)
        selection = read(p / "selection.json")
        roster = (selection["pairs" if suffix=="eas-timeout" else "original"]
                  if name=="eas" else read(p/"schedule.json")["ids"])
        check(set(roster)==runs.keys()==scores.keys() and len(scores)==n)
        for i,r in scores.items():
            original = groups[name][i]
            check((name,i) not in seen and original["benchmark"]==r["benchmark"])
            seen.add((name,i))
            check(r["sha256"]==hashlib.sha256((ROOT.parents[1]/".private"/p.name/"answers"/(i+".json")).read_bytes()).hexdigest())
            if name=="infron":
                a=assigned[i]
                check(a["route"]=="standard" and a["original"]==original["run_id"]
                      and a["supplement"]==r["run_id"] and a["archive"]==r["sha256"])
            groups[name][i]=r
    check({i for name,i in seen if name=="infron"}==assigned.keys())
    return {name:{i:{k:r[k] for k in ("benchmark","sample","run_id","session_id","task_id","sha256","score","reason")}
                  | ({"exact":r["exact"]} if r["benchmark"]=="office" else {}) for i,r in rows.items()}
            for name,rows in groups.items()}


def compare(final=False):
    baseline_runs, baseline = load(BASE)
    check(len(baseline) == 2309 and baseline.keys() == baseline_runs.keys())
    groups = {"deepseek": baseline}
    for name in ("eas", "infron"):
        runs, rows = load(ROOT / ("task9-" + name))
        check(runs.keys() <= baseline.keys())
        check(all(r["benchmark"] == baseline[i]["benchmark"] for i, r in rows.items()))
        groups[name] = rows
    evidence = final_attempts(groups) if final else None
    result = {}
    for column, ref in read(BASE / "comparison.json")["columns"].items():
        bench = column.removesuffix("_exact")
        field = "exact" if column == "office_exact" else "score"
        ids = sorted(i for i, r in baseline.items() if r["benchmark"] == bench)
        n = len(ids)
        check(n == ref["n"])
        if not final:
            check(sum(baseline[i][field] for i in ids) == ref["observed_sum"])
        scores, pairs = {}, {}
        for name, rows in groups.items():
            seen = [rows[i] for i in ids if i in rows]
            points = sum(r[field] for r in seen)
            missing = n - len(seen)
            scores[name] = dict(
                scored=len(seen), missing=missing, points=points,
                pct=None if missing else 100 * points / n,
                possible_pct=[100 * (points - (missing if bench == "aa" else 0)) / n,
                              100 * (points + missing) / n],
                reasons=Counter(r["reason"] for r in seen),
            )
        for left, right in itertools.combinations(groups, 2):
            a, b = groups[left], groups[right]
            transitions = Counter()
            examples = {}
            for i in ids:
                key = label(a.get(i), field) + "->" + label(b.get(i), field)
                transitions[key] += 1
                if i in a and i in b and key not in examples:
                    examples[key] = {
                        side: {k: groups[side][i][k] for k in
                               ("id", "sample", "run_id", "session_id", "task_id", "reason")}
                        for side in (left, right)
                    }
            paired = [i for i in ids if i in a and i in b]
            delta = sum(b[i][field] - a[i][field] for i in paired)
            pairs[left + "->" + right] = dict(
                paired=len(paired), transitions=transitions, examples=examples,
                delta_pp=100 * delta / n if len(paired) == n else None,
            )
        result[column] = dict(n=n, scores=scores, pairs=pairs)
    if final:
        check(all(v["missing"]==(586 if col=="automation" and name=="infron" else 0)
                  for col,g in result.items() for name,v in g["scores"].items()))
        return dict(columns=result, attempts=evidence, limit=131072)
    return result


if __name__ == "__main__":
    check(sys.argv[1:] in ([],["--final"]))
    final = bool(sys.argv[1:])
    data = compare(final)
    target = ROOT / ("final-comparison.json" if final else "comparison.json")
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(target)
    for column, values in (data["columns"] if final else data).items():
        print(column, [(k, v["scored"], v["points"]) for k, v in values["scores"].items()])
