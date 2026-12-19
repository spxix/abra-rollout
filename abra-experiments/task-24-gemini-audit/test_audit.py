"""Offline boundary checks with synthetic, non-benchmark inputs."""

import unittest
from random import Random

from corpus import checks, near
from language import profile
from loader_gate import compare_population, population
from measure import depth, positions
from overlap import user
from overlap import windows as anchors
from raw import repeated
from verdicts import windows


class Audit(unittest.TestCase):
    def test_cross_pool(self):
        a, images = user(
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": " Ａ  b  "},
                        {
                            "type": "image_url",
                            "image_url": {"url": "data:image/png;base64,YQ=="},
                        },
                    ],
                }
            ]
        )
        self.assertEqual((a, len(images)), ("a b", 1))
        text = "".join(chr(1000 + i) for i in range(191))
        source = set(anchors("offset" + text, 1))
        self.assertTrue(
            all(source.intersection(anchors("+" * i + text, 64)) for i in range(64))
        )
        self.assertFalse(source.intersection(anchors(text[::-1], 64)))

    def test_near_matches_brute_force(self):
        rng = Random(24)
        bags = [set(rng.sample(range(60), rng.randint(30, 60))) for _ in range(80)]
        self.assertEqual(
            near(bags),
            [
                [i, j, round(len(a & b) / len(a | b), 5)]
                for i, a in enumerate(bags)
                for j, b in enumerate(bags[:i])
                if len(a & b) / len(a | b) >= 0.8
            ],
        )

    def test_overlap(self):
        for s in ("", "x" * 1000, "grader " + "x" * 50000):
            _, shown, _ = windows(s)
            self.assertLessEqual(shown, len(s))
            if len(s) < 2000:
                self.assertEqual(shown, len(s))
            else:
                self.assertLess(shown, len(s))

    def test_roles(self):
        tools = [
            {
                "function": {
                    "name": "read",
                    "parameters": {
                        "type": "object",
                        "required": ["path"],
                        "properties": {"path": {"type": "string"}},
                    },
                }
            }
        ]
        call = {"id": "a", "function": {"name": "read", "arguments": {"path": 2}}}
        ms = [
            {
                "role": "assistant",
                "content": "",
                "reasoning_content": "",
                "tool_calls": [call],
            },
            {"role": "tool", "tool_call_id": "a", "content": "x"},
        ]
        _, calls = checks(ms, tools)
        self.assertTrue(calls[0]["invalid"])
        call["function"]["arguments"]["path"] = "x"
        _, calls = checks(ms, tools)
        self.assertNotIn("invalid", calls[0])
        with self.assertRaises(AssertionError):
            checks(ms[:1], tools)

    def test_counter(self):
        row = {
            "turns": [
                [299990, 300005, 300010, 0, 0, 0, 1],
                [400000, 400001, 400005, 0, 0, 0, 1],
            ],
            "mass": 20,
            "final": -1,
        }
        self.assertEqual(positions([row])[300000]["post"], 10)
        self.assertEqual(positions([row])[0]["total"], 20)
        self.assertFalse(depth([row])[0]["n"])
        self.assertEqual(repeated([1, 2, 1, 2, 1], 2), [2, 2])

    def test_cues(self):
        self.assertEqual(profile("The grader likely expects.")["predict"], 1)
        self.assertEqual(profile("The grader. Likely damp.")["predict"], 0)
        self.assertEqual(profile("the judge " + "x" * 65 + " expects")["predict"], 0)

    def test_digest(self):
        f = population({"x": {"loss": 20}})
        self.assertEqual(compare_population(f, {"x": {"loss": 19}}), ["loss"])


if __name__ == "__main__":
    unittest.main()
