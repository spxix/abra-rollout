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

    def test_missing_leg_and_angle_sum(self):
        for operation, values, terms in [
            (
                "leg",
                dict(known={"AC": 5, "BC": 4}, target="AB", vertex="B", value=3),
                [25, 16, 9],
            ),
            (
                "angles",
                dict(known={"CAB": 60, "ABC": 70}, target="ACB", value=50),
                [70, 60, 50],
            ),
        ]:
            ref = dict(values, operation=operation)
            valid = dict(values, terms=terms)
            for mutation, expected in [
                ({}, 1),
                (dict(target=values["target"][::-1]), 1),
                (dict(known={}), 0),
                (dict(terms=[*terms[:2], 0]), 0),
                (dict(value=False), 0),
                (dict(target="XY"), 0),
                (dict(terms=terms + [0]), 0),
            ]:
                result = score_answer(None, None, ref, json.dumps(valid | mutation))
                self.assertEqual(result["score"], expected)
