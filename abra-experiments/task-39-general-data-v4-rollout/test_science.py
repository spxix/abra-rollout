"""Offline science checks on synthetic replies and hashed publisher inventories."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from collections import Counter
from core.errors import InconclusiveVerifier
from core.files import encoded, write, sha
from core import pool, assets
from benchmarks import (
    cisco_rl_reasoning as cisco,
    spark_234k as spark,
    _llm_judge as judge,
)
import json
from sources import HERE, save

R = dict(
    format="rubric",
    question="q",
    answer="a",
    rubric="1. **A** (2.5 points): first instruction\n2. **B** (7.5 points): second instruction\nTotal: 10 points",
)
V = dict(
    format="verifiable",
    question="Express one km in metres.",
    answer="1000 m",
    rubric=None,
)
A = dict(id=1, points=2.5, reason="first")
B = dict(id=2, points=7.5, reason="second")


class Checks(TestCase):
    def test_criteria(self):
        def grade(items, total=10):
            return cisco.verdict_with_reference(
                R, json.dumps(dict(items=items, total=total))
            )

        result = grade([B, A])
        self.assertEqual(
            (result["score"], result["raw_score"], len(result["criteria"])), (1, 10, 2)
        )
        self.assertEqual(grade([A, dict(B, points=0)], 2.5)["score"], 0)
        packet = cisco.judge_payload(R, "response", "m")
        self.assertEqual(
            json.loads(packet["messages"][1]["content"])["rubric"], R["rubric"]
        )
        for bad in [
            [A],
            [A, A],
            [A, B, A],
            [A, dict(B, id=3)],
            [A, dict(B, id=True)],
            [A, dict(B, reason="")],
            *[[A, dict(B, points=p)] for p in (-1, 8, False, 1, "7.5", float("nan"))],
        ]:
            with self.assertRaises(ValueError):
                grade(bad)
        with self.assertRaises(ValueError):
            grade([A, B], 9)
        for bad in [
            "no score",
            R["rubric"].replace("10 points", "11 points"),
            R["rubric"].replace("2. **", "1. **"),
        ]:
            with self.assertRaisesRegex(InconclusiveVerifier, "science_rubric"):
                cisco.rubric(bad)

    def test_hle(self):
        p = cisco.judge_payload(V, "1 km = 1000 m", "m")
        self.assertIn("equivalent units", p["messages"][0]["content"])
        self.assertIn("1 km = 1000 m", p["messages"][1]["content"])
        for answer, correct in [("1 km", "yes"), ("100000 cm", "yes"), ("1 m", "no")]:
            result = cisco.verdict_with_reference(
                V,
                json.dumps(
                    dict(
                        extracted_final_answer=answer,
                        correct=correct,
                        reasoning="unit check",
                        confidence=100,
                        strict=True,
                    )
                ),
            )
            self.assertEqual(result["score"], int(correct == "yes"))

    def test_spark(self):
        ref = dict(question="Compute twice three.", answer="3+3=6.")
        self.assertNotIn(
            "items",
            json.loads(
                spark.judge_payload(ref, "2*3=6", "m")["messages"][1]["content"]
            ),
        )
        for value in ("CORRECT", "INCORRECT"):
            self.assertEqual(
                spark.verdict_with_reference(
                    ref, json.dumps(dict(verdict=value, reason="checked"))
                )["score"],
                int(value == "CORRECT"),
            )

    def test_replay(self):
        for ds, ref in [
            ("spark_234k", V),
            ("cisco_rl_reasoning", V),
            ("cisco_rl_reasoning", R),
        ]:
            with TemporaryDirectory() as tmp:
                folder = Path(tmp)
                payload = judge.judge_payload(ds, ref, "answer", "m")

                def reply(i, content):
                    write(folder / f"{i}.request", sha(encoded(payload)).encode())
                    write(
                        folder / f"{i}.json",
                        encoded(
                            dict(finish="stop", model="m", content=json.dumps(content))
                        ),
                    )

                def replay():
                    return judge.judge(
                        folder, ds, ref, "answer", "m", {}, lambda: True, None
                    )

                reply(0, dict(verdict="REVIEW", reason="ambiguous reference"))
                with self.assertRaisesRegex(InconclusiveVerifier, "science_review"):
                    replay()
                self.assertFalse((folder / "1.request").exists())
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            reply(0, dict(items=[A], total=10))
            with self.assertRaises(judge.QuotaPaused):
                replay()
            reply(1, dict(items=[A, B], total=10))
            self.assertEqual(replay()["score"], 1)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for i in range(3):
                reply(i, dict(items=[A, A], total=10))
            with self.assertRaises(judge.JudgeExhausted):
                replay()


def inventory():
    counts = Counter()
    criteria = Counter()
    for ds in ("cisco_rl_reasoning", "spark_234k"):
        for raw in pool.records(ds, assets.binding(ds)["pool_index"]):
            row = json.loads(raw)
            ref = row["reference"]
            if ds == "cisco_rl_reasoning":
                kind = cisco.kind(ref)
                assert kind == row["format"]
                if kind == "rubric":
                    w = cisco.rubric(ref["rubric"])
                    assert sum(w.values()) == 10
                    criteria[len(w)] += 1
                mod = cisco
            else:
                mod = spark
                kind = "spark"
            mod.judge_payload(ref, "synthetic", "offline")
            counts[kind] += 1
    assert counts == dict(verifiable=206, rubric=394, spark=600)
    save(
        HERE / "science-grading.json",
        dict(
            counts=counts,
            rubric_size=criteria,
            criteria=sum(k * n for k, n in criteria.items()),
            points_per_rubric=10,
            hle_template=sha(cisco.hle().encode()),
        ),
    )
    print(counts, criteria)


if __name__ == "__main__":
    inventory()
    main()
