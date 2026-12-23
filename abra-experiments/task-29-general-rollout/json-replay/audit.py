"""Count extraction failures without disclosing candidate or reference text."""

from json_scores import *
from collections import defaultdict
import re
import subprocess

ORIGINAL = "2a9e0f97e21bad70a5c497730169ab78a6bfd943"


def inspect_one(j):
    b, s, row, meta = j
    proof = read(b / s.path / "answer.json")["artifacts"]
    require(
        proof["archive_sha256"] == row["archive_sha256"]
        and row["evidence"] == decisions.evidence(b, s)
    )
    a, files = grade.original(b, s, proof, "answer")
    raw = a["answer"]
    k = s.dataset

    def out(key):
        return k, key, sha(encoded([row["sample_sha256"], sha(raw.encode())]))

    if k in ("bigcode", "contests"):
        pattern = (
            r"```(?:python3?|py)?[ \t]*\r?\n(.*?)```"
            if k == "bigcode"
            else r"```(?:cpp|c\+\+|cxx|gnu\+\+)?(?:17|20)?[ \t]*\r?\n(.*?)```"
        )
        matches = re.findall(pattern, raw, re.S | re.I)
        return out(
            "extracted" if len(matches) == 1 and matches[0].strip() else "missing"
        )
    try:
        obj = json.loads(raw)
    except ValueError:
        try:
            obj = load_answer(raw)
        except ValueError:
            return out("not_json")
        return out("fenced")
    return out("bare")


def main():
    crosscheck = Counter()
    labels = defaultdict(Counter)
    jobs = []
    for n in range(1, 11):
        for r in st.roots(n):
            for name in campaign.experiment(r)["shards"]:
                b = r / name
                p = b / "decisions.json"
                if not p.is_file():
                    p = b / "checks/interim-decisions.json"
                cases = None
                for ix, row in enumerate(read(p)):
                    k = row["item"]
                    label = (row.get("result") or {}).get("label", "pending")
                    labels[k][label] += 1
                    res = row.get("result") or {}
                    if k == "scienceworld" and label == "goal_incomplete":
                        crosscheck["simulation_incomplete"] += 1
                        crosscheck["simulation_max_score_rejected"] += int(
                            res.get("terminal_score") == 100
                        )
                    if k == "phys" and label == "subquestion":
                        crosscheck["physics_incomplete"] += 1
                        crosscheck["physics_weighted_full_rejected"] += int(
                            res.get("weighted") == 1
                        )
                    if (k, label) not in (
                        ("geometry", "schema"),
                        ("mathconstruct", "format"),
                        ("mathconstruct", "invalid_input"),
                        ("bigcode", "not_executable"),
                        ("contests", "compile"),
                    ):
                        continue
                    if cases is None:
                        cases = list(
                            ledger.manifest(b, campaign.BASE, archived=True).items()
                        )
                    s, m = cases[ix]
                    require(sha(encoded(vars(s))) == row["sample_sha256"])
                    jobs.append((b, s, row, m))
    counts = defaultdict(Counter)
    pins = {}
    upstream = {}
    for k in labels:
        p = (
            v.HERE.with_name("task-28-next-data-integration")
            / "checks"
            / (k + ".controls.json")
        )
        mod, lock, _ = benchmarks.adapter(k)
        # Reproduce the first audit, which preceded the fifth adapter correction.
        original = sha(
            subprocess.check_output(
                [
                    "git",
                    "show",
                    ORIGINAL + ":general-rollout/benchmarks/" + k + "/__init__.py",
                ]
            )
        )
        current = sha(Path(mod.__file__).read_bytes())
        upstream[k] = dict(original=original, corrected=current)
        pins[k] = dict(
            controls=sha(p.read_bytes()),
            source=sha(encoded(lock)),
            adapter=current if k in NAMES else original,
        )
    require(
        {k for k, r in upstream.items() if r["original"] != r["corrected"]}
        == set(NAMES) | {"geometry"}
    )
    freeze(
        OUT / "comparison.json",
        dict(base=ORIGINAL, sources=upstream, state_checks=crosscheck),
    )
    if (OUT / "audit.json").is_file():
        prev = read(OUT / "audit.json")
        require(prev["pins"] == pins and prev["original_counts"] == labels)
        return
    with ThreadPoolExecutor(72) as pool:
        results = list(pool.map(inspect_one, jobs))
    for k, label, h in results:
        counts[k][label] += 1
    print(counts, flush=True)
    freeze(
        OUT / "audit.json",
        dict(
            original_counts=labels,
            pins=pins,
            checks=counts,
            digest=sha(encoded(results)),
        ),
    )


if __name__ == "__main__":
    try:
        setup()
        main()
    except Exception as e:
        failure(e)
        sys.exit(1)
