import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from benchmarks import hotpot, tatqa, mechanics, orbit, geometry
from benchmarks._answer_json import load_answer


def fenced(obj):
    return "  ```JSON\r\n" + json.dumps(obj, ensure_ascii=False) + "\r\n``` \n"


class Answers(unittest.TestCase):
    def test_exact_payload(self):
        value = {"a": ["  x}  ", "中\n文", "```", 0.5]}
        raw = json.dumps(value)
        for text in (raw, fenced(value), "```\n" + raw + "\n```", "~~~json\n" + raw + "\n~~~~"):
            self.assertEqual(load_answer(text), value)
        for name in (hotpot, tatqa, mechanics, orbit, geometry):
            self.assertIn("_answer_json.py", name.dependencies)

    def test_never_search_for_an_answer(self):
        block = fenced({"answer": "x"})
        for x in (block + block, "explanation\n" + block, block + "prose",
                  "```json\n{}", "```json\n{}\n~~~", "```json\n{} {}\n```",
                  "```json\n{'value': 1}\n```", "````json\n{}\n```"):
            with self.assertRaises(ValueError):
                load_answer(x)

    def check_grade(self, mod, ref, obj, score):
        lock = dict(revision="test", archive_sha256="fixture")
        def grade(text):
            return mod.grade(ref, {"answer": text}, {}, src=None, lock=lock)
        self.assertEqual(grade(fenced(obj)), grade(json.dumps(obj)))
        self.assertEqual(grade(fenced(obj))["score"], score)

    def test_facts(self):
        ref = dict(answer="red", support=[["Book", 3]])
        for facts, score in ((ref["support"], 1), ([["Book", 4]], 0), ([], 0)):
            self.check_grade(hotpot, ref, dict(answer="red", supporting_facts=facts), score)

    def test_units(self):
        for n, unit, score in ((2, "m", 1), (2, "s", 0), (3, "m", 0), ("2", "m", 0)):
            self.check_grade(mechanics, dict(answer=2, unit="m"), dict(value=n, unit=unit), score)

    def test_scale_delegated_to_publisher(self):
        metric = SimpleNamespace(
            extract_gold_answers=lambda _: ("arithmetic", ["2"], "million"),
            get_answer_str=lambda spans, scale: (spans, scale),
            add_percent_pred=lambda normal, *args: normal,
            get_metrics=None,
            metric_max_over_ground_truths=lambda _, pred, target: (int(pred == target), 0),
        )
        with patch.object(tatqa, "official", return_value=metric):
            for scale, score in (("million", 1), ("", 0), ("billion", 0)):
                self.check_grade(tatqa, {}, dict(answer=["2"], scale=scale), score)

    def test_citation_scope_and_verdict(self):
        ref = dict(question="q", answer="v", facts=["a"], pages={"x": "a", "y": "b"})
        obj = dict(answer="v", evidence=[dict(page="x", claim="a")])
        def payload(text):
            return orbit.judge_payload(ref, text, "judge")
        self.assertEqual(payload(fenced(obj)), payload(json.dumps(obj)))
        def body(obj):
            return json.loads(payload(fenced(obj))["messages"][1]["content"])
        self.assertEqual(body(obj)["pages"], {"x": "a"})
        self.assertEqual(body(obj)["submission"], obj)
        self.assertIsNone(body(dict(answer="v", evidence=[]))["submission"])
        obj["evidence"][0]["page"] = "unavailable"
        self.assertIsNone(body(obj)["submission"])
        for flag in (True, False):
            verdict = dict(answer_correct=True, valid_citations=True, supported=[flag])
            self.assertEqual(orbit.verdict_with_reference(ref, json.dumps(verdict))["score"], int(flag))

    def test_diagram_certificate(self):
        ref = dict(vertex="C", target="AB", legs={"AC": 3, "BC": 4}, value=5)
        for terms, score in (([9, 16, 25], 1), ([9, 16, 24], 0)):
            answer = dict(ref, squares=terms)
            value = geometry.score_answer(None, None, ref, fenced(answer))
            self.assertEqual(value, geometry.score_answer(None, None, ref, json.dumps(answer)))
            self.assertEqual(value["score"], score)
