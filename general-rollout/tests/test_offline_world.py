import unittest
from benchmarks import scienceworld as world, mathconstruct as contest
from core.files import encoded


class OfflineWorld(unittest.TestCase):
    def test_validated_terminal_state(self):
        row = dict(
            initial="start",
            done=True,
            score=100,
            steps=1,
            history=[
                [
                    dict(
                        action="look around",
                        observation="ok",
                        reward=100,
                        score=100,
                        done=True,
                    )
                ]
            ],
        )

        def grade(evidence):
            return world.grade(
                dict(initial="start", start=0),
                dict(calls=[dict(name="act")]),
                {"actions.json": encoded(evidence)},
                src=None,
                lock=None,
            )

        self.assertEqual(grade(row)["score"], 1)
        for override in (
            dict(initial="old"),
            dict(score=99),
            dict(steps=0),
            dict(history=[]),
            dict(done=False),
        ):
            with self.assertRaises(ValueError):
                grade(dict(row, **override))
        row["history"][0][0]["done"] = row["done"] = False
        self.assertEqual(grade(row)["score"], 0)

    def test_check_must_run(self):
        for status, expected in (("pass", 1), ("format", 0), ("violation", 0)):
            report = {"result.json": encoded(dict(result=status))}
            self.assertEqual(
                contest.verified_with_reference(report, {}, [], {})["score"], expected
            )
            with self.assertRaises(ValueError):
                contest.verified_with_reference(report, {}, ["failure"], {})
        with self.assertRaises(ValueError):
            contest.verified_with_reference({"result.json": b"{}"}, {}, [], {})
