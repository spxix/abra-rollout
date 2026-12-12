import json
import unittest
from pathlib import Path
from benchmarks import vqa


class OriginalAnswers(unittest.TestCase):
    def score(self, kind, answers, answer):
        lock = json.loads(Path(vqa.__file__).with_name("source.json").read_text())
        pin = lock["code"]["mmf" if kind == "textvqa" else "pix2struct"]
        if not (vqa.LOCAL / "upstream" / pin["file"]).exists():
            self.skipTest("pinned upstream metric unavailable")
        return vqa.score_answer(None, lock, dict(kind=kind, answers=answers), answer)

    def test_anls(self):
        self.assertEqual(self.score("docvqa", ["other", "ABCD"], "abce")["score"], 0.75)
        self.assertEqual(self.score("infographicvqa", ["ab"], "ac")["score"], 0)

    def test_chart(self):
        self.assertEqual(self.score("chartqa", ["0"], "0.0")["score"], 0)
        self.assertEqual(self.score("chartqa", ["100"], "105")["score"], 1)
        self.assertEqual(self.score("chartqa", ["100"], "106")["score"], 0)

    def test_votes(self):
        result = self.score("textvqa", ["yes"] * 2 + ["no"] * 8, "Yes")
        self.assertAlmostEqual(result["score"], 0.6)
        self.assertEqual(result["label"], "partial")
        with self.assertRaises(ValueError):
            self.score("textvqa", ["yes", "no"], "yes")
