"""Synthetic negative controls for collection gates and evidence scoring."""

import json, unittest, sys
from sources import HERE
from isolate import family, keys, windows
from benchmarks.v4_musique import grade, normalize
from benchmarks.v4_musique.reader import answer
from core.files import sha
from core import campaign, build
from pathlib import Path


class Controls(unittest.TestCase):
    def test_pages(self):
        pages = [dict(id=i, title=str(i), text="test") for i in range(20)]
        self.assertEqual(len(answer(pages, "search", dict(query="test"))["results"]), 5)
        self.assertNotEqual(
            answer(pages, "search", dict(query="test")),
            answer(pages, "search", dict(query="test", offset=5)),
        )
        self.assertIn("error", answer(pages, "read_page", dict(id="../test")))
        hashes = {str(i): sha(json.dumps(p).encode()) for i, p in enumerate(pages)}
        ref = dict(hashes=hashes, answers=["The xy", "X-Y"], support=[1, 3, 5])
        audit = [
            dict(name="read_page", args=dict(id=i), result=hashes[str(i)], error=False)
            for i in [1, 3, 5]
        ]

        def score(audit, sp=[5, 1, 3], text="xy"):
            a = dict(answer=json.dumps(dict(answer=text, support=sp)), tool_audit=audit)
            return grade(ref, a, None, src=None, lock=None)["score"]

        self.assertEqual(score(audit), 1)
        self.assertEqual(score(audit[:-1]), 0)
        self.assertEqual(score(audit, [1, 3]), 0)
        self.assertEqual(score([dict(audit[0], result="wrong"), *audit[1:]]), 0)
        self.assertEqual(score(audit, text="x"), 0)

    def test_contamination(self):
        self.assertEqual(
            family("Solve for $x$: 12x + 26"), family("SOLVE for x: 45x + 42")
        )
        a = "a quick brown animal jumps over a wooden fence and hides under the nearest tree"
        self.assertFalse(set(windows(a)).isdisjoint(windows("Part 3. " + a.upper())))
        self.assertFalse(
            set(windows("甲乙丙丁戊己庚辛壬癸壹贰叁肆")).isdisjoint(
                windows("甲，乙丙丁戊己庚辛壬癸壹贰叁。")
            )
        )

    def test_reuse(self):
        dest = HERE.parent / "task-36-abralite-general/eb3fd812e5"
        sha = "eb3fd812e5328b5016725fd8948f62ab79bb9513"
        self.assertTrue(
            build.verified(dest, sha, "abralite").endswith(
                "eb8edfe95d4974a3f4bb467458b44d82ea69ef9f546e648620b22ab582a1fd10"
            )
        )
        with self.assertRaises(ValueError):
            build.verified(dest, "0" * 40, "abralite")


if __name__ == "__main__":
    unittest.main()
