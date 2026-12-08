"""OfficeQA Pro v2. Keep questions, references and full replies private."""

import csv, hashlib, json, sys, importlib.util
from pathlib import Path

H = Path(__file__).resolve().parent
P = H.parents[1] / ".private" / H.name
REV = "7b9a3c154ef9fb40215bb67934afc43e6799de16"
HASH = "0d91698c87df6d889339aac36f63ae0966607f169890b0bf8b472b26bfe8138f"
sys.dont_write_bytecode = True
path = P.parent / "task-5-frontier-bench/verification/g3/office/reward.py"
assert hashlib.sha256(path.read_bytes()).hexdigest() == HASH
spec = importlib.util.spec_from_file_location("office_reward", path)
reward = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reward)


def questions():
    path = P / "officeqa_pro_v2.csv"
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == "7e253ed35c2ad80f365140beacb4549f21733c9072938bf35cea41879b76182b"
    )
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len({x["uid"] for x in rows}) == 90 and all(
        x["question"] and x["answer"] for x in rows
    )
    return rows


def score(truth, reply, *, length=False, timed_out=False):
    if length or timed_out:
        return (0, 0)
    return tuple(
        int(reward.score_answer(truth, reply, tolerance=t)) for t in (0.01, 0.0)
    )


def calibrate():
    rows = questions()
    controls = 0
    for truth, near, wrong in [
        ("100", "100.5", "120"),
        ("$10,000.00", "$10,050.00", "$12,000.00"),
        ("[Ohio, 0.800]", "[Ohio, 0.804]", "[Ohio, 0.950]"),
    ]:
        for reply, expected in [
            (truth, (1, 1)),
            (near, (1, 0)),
            (wrong, (0, 0)),
            ("work\n<FINAL_ANSWER>" + truth + "</FINAL_ANSWER>", (1, 1)),
            ("", (0, 0)),
        ]:
            assert score(truth, reply) == expected
            controls += 1
        assert (
            score(truth, truth, length=True)
            == score(truth, truth, timed_out=True)
            == (0, 0)
        )
        controls += 2
    from collections import Counter

    replay = Counter(score(r["answer"], r["answer"]) for r in rows)
    result = dict(
        revision=REV,
        sha256=HASH,
        controls=controls,
        questions=len(rows),
        gold_self_replay={str(k): v for k, v in replay.items()},
    )
    print(json.dumps(result))
    (H / "reward-check.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(1)
    calibrate()
