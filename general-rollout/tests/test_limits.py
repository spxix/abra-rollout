import json, tempfile, unittest
from pathlib import Path
from core.dispatch import capacities, dispatch
from core.timing import timeline
from core.grade import stop
from core.prepare import dependencies
from core.ledger import Sample


class Limits(unittest.TestCase):
    def test_order_and_resize(self):
        groups = [
            ("first", [1, 2], False, True, 1),
            ("second", [3, 4, 5], True, False, 1),
        ]
        self.assertEqual(
            dispatch(groups, [], capacities({"slots": 128}, 2), 0, 0),
            ([("second", [3, 4])], []),
        )
        self.assertEqual(
            dispatch(groups, [], capacities({"slots": 128}, 1), 2, 0), ([], [])
        )
        groups[0] = ("first", [1, 2], True, False, 1)
        self.assertEqual(
            dispatch(groups, [], capacities({"slots": 3}), 0, 0)[0],
            [("first", [1, 2]), ("second", [3])],
        )

    def test_weights(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [
                dict(
                    at=f"2026-12-07T00:00:{i:02}+00:00",
                    limits=[cap, 1, cap + 1],
                    reserved={"answer": used},
                    states={},
                    unobserved=0,
                    idle_reason="tail",
                )
                for i, cap, used in [(0, 1, 1), (10, 3, 1), (20, 3, 0)]
            ]
            (root / "events.jsonl").write_text(
                "".join(
                    json.dumps(dict(kind="snapshot", snapshot=r)) + "\n" for r in rows
                )
            )
            self.assertEqual(timeline(root)["reservation_fraction"]["answer"], 0.5)
            from core.timing import integrate

            current = integrate([(dict(rows[1], free=1), 10)], 30)
            self.assertEqual(current["totals"]["tail_idle"], 10)
            self.assertEqual(current["reservation_fraction"]["answer"], 1 / 3)

    def test_dependencies(self):
        files = list(dependencies(["gpqa_diamond"]))
        self.assertFalse(
            any(
                "tests" in f.parts or "fc" in f.parts or "_matharena" in f.name
                for f in files
            )
        )
        self.assertTrue(any("gpqa_diamond" in f.parts for f in files))
        with self.assertRaises(ValueError):
            Sample("a", "../b", 1)

    def test_stop(self):
        a = dict(
            receipt=dict(stop_reason="error"),
            stops=[],
            assistants=[],
            wire=[("abra.response", dict(finish_reason="content_filter"))],
            answer="",
        )
        self.assertEqual(stop(a), "content_filter")
        a["wire"] = []
        with self.assertRaises(ValueError):
            stop(a)
        a["stops"] = ["length"]
        self.assertEqual(stop(a), "length")
