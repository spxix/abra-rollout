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
