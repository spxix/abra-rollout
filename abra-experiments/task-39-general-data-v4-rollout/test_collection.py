"""No provider calls. Exercise the locked reservation and grading paths on synthetic data."""

import json, unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import isolate
from core import campaign
from core.files import encoded, sha
from benchmarks import _carbon_closed as grader


class Controls(unittest.TestCase):
    def test_reservation(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(campaign, "PRIVATE", Path(tmp)),
            patch.object(isolate, "HERE", Path(tmp)),
            patch.object(
                isolate, "collected", side_effect=lambda k: k == ("old", "input")
            ),
        ):

            def register(name, key):
                root = Path(tmp) / ("t39-" + name)
                obj = dict(rows=[dict(input_key=key, item="d", dataset="d", id="1")])
                cfg = dict(
                    index_sha256=sha(encoded(obj)),
                    training=["d"],
                    teachers=dict(teacher=dict(provider=dict(model=isolate.CARBON))),
                )
                campaign.reserve_index(
                    root, cfg, obj, encoded(obj), check_training=isolate.check_training
                )

            register("one", ("q", "x"))
            register("one", ("q", "x"))
            register("two", ("q", "y"))
            with self.assertRaises(ValueError):
                register("three", ("q", "x"))
            with self.assertRaises(ValueError):
                register("four", ("old", "input"))

    def test_cross_model(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(campaign, "PRIVATE", Path(tmp)),
            patch.object(isolate, "HERE", Path(tmp)),
            patch.object(isolate, "collected", return_value=False),
        ):
            obj = dict(rows=[dict(item="d", dataset="d", id="1")])
            cfg = dict(index_sha256=sha(encoded(obj)), training=["d"])
            campaign.reserve_index(Path(tmp) / "other_model", cfg, obj, encoded(obj))
            self.assertEqual(campaign.reserved_ids(["d"]), {"d": {"1"}})
            obj["rows"][0]["input_key"] = ["original", "inputs"]
            cfg.update(
                index_sha256=sha(encoded(obj)),
                teachers=dict(teacher=dict(provider=dict(model=isolate.CARBON))),
            )
            campaign.reserve_index(
                Path(tmp) / "t39-same",
                cfg,
                obj,
                encoded(obj),
                check_training=isolate.check_training,
            )

    def test_closed(self):
        self.assertEqual(grader.exact_numeric("1/2", r"\boxed{0.5}"), "equal")
        self.assertEqual(grader.exact_numeric("1/2", "5"), "different")
        self.assertEqual(
            grader.exact_numeric("1/2", r"\boxed{1/2} or 5"), "undetermined"
        )
        for v, ok in [("CORRECT", 1), ("INCORRECT", 0)]:
            message = json.dumps(dict(verdict=v, criteria=[bool(ok)], reason="checked"))
            self.assertEqual(
                grader.verdict_with_reference(dict(rubric="required"), message)[
                    "score"
                ],
                ok,
            )
        for obj in [
            dict(verdict="CORRECT", criteria=[]),
            dict(verdict="CORRECT", criteria=[False]),
            dict(verdict="REVIEW", criteria=[True]),
        ]:
            with self.assertRaises(ValueError):
                grader.verdict_with_reference(
                    dict(rubric="required"), json.dumps(dict(obj, reason="checked"))
                )


if __name__ == "__main__":
    unittest.main()
