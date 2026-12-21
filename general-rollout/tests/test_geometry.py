import json
import unittest

from benchmarks.geometry import score_answer


class DiagramTest(unittest.TestCase):
    def test_right_triangle(self):
        ref = dict(vertex="C", target="AB", legs={"AC": 3, "BC": 4}, value=5)
        answer = dict(
            vertex="C",
            target="BA",
            legs={"CB": 4, "CA": 3},
            value=5,
            squares=[16, 9, 25],
        )

        def grade(obj):
            return score_answer(None, None, ref, json.dumps(obj))["score"]

        self.assertEqual(grade(answer), 1)
        for update in (
            dict(vertex="A"),
            dict(legs={"CA": 4, "CB": 3}),
            dict(target="AC"),
            dict(squares=[16, 8, 25]),
            dict(value=5.001),
            dict(value=float("inf")),
            dict(value=True),
        ):
            self.assertEqual(grade({**answer, **update}), 0)
        for obj in ("A", ref, 5, None, {}):
            self.assertEqual(grade(obj), 0)
