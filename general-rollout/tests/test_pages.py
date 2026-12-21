import unittest
from benchmarks import finqa
from benchmarks._pages.reader import answer


class Pages(unittest.TestCase):
    def test_closed_set(self):
        pages = {"owned": ["value"]}
        self.assertIn(
            "error", answer(pages, "read_page", {"title": "../reference.json"})
        )
        self.assertEqual(answer(pages, "read_page", {"title": "owned"}), [[0, "value"]])

    def test_numeric(self):
        for raw, expected in [
            ("12.5%", 1),
            ("0.125", 1),
            ("0.1255", 0),
            ("nan", 0),
            ("0.125 and 12.5", 0),
        ]:
            result = finqa.grade(
                {"answer": 0.125}, {"answer": raw}, {}, src=None, lock=None
            )
            self.assertEqual(result["score"], expected)


class JointMetrics(unittest.TestCase):
    def test_disagreement(self):
        from benchmarks import hotpot

        r = hotpot.score(
            dict(answer="red", supporting_facts=[["A", 0]]),
            dict(answer="blue", support=[["A", 0]]),
        )
        self.assertTrue(hotpot.valid_metric("joint_f1", r))
        self.assertFalse(hotpot.valid_metric("joint_f1", dict(r, joint_f1=1)))
        self.assertEqual((r["score"], r["em"], r["sp_em"]), (0, 0, 1))
        self.assertFalse(hotpot.valid_metric("f1", dict(r, f1=float("nan"))))
