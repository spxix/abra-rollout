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
    def test_scoped_ordinals_preserve_content_checks(self):
        import selection

        blocked = {"17", "envfactory_rl:18"}
        keys = {isolate.iso.identity(value) for value in blocked}
        keys.update(isolate.keys("evaluation prompt"))

        def match(rows):
            return [(None, False, "restricted" in materials) for _, materials in rows]

        with (
            TemporaryDirectory() as tmp,
            patch.object(selection, "POOL", Path(tmp)),
            patch.object(selection, "collected", return_value=False),
            patch.object(isolate, "evalkeys", return_value=keys),
            patch.object(isolate, "match", return_value=match),
        ):
            for source in ("envfactory", "poly", "researcher"):
                pool = selection.Selection(source)
                row = dict(prompt="standalone question", source_id="17")
                with self.assertRaises(ValueError):
                    pool.screen(row)
                row["source_id"] = pool.ds + ":17"
                self.assertFalse(pool.screen(dict(row, prompt="evaluation prompt")))
                self.assertFalse(pool.screen(row, original=["evaluation prompt"]))
                self.assertFalse(pool.screen(row, materials=["restricted"]))
                self.assertTrue(pool.screen(row))
                self.assertFalse(pool.screen(dict(row, source_id=pool.ds + ":19")))
                other = dict(prompt="different item", source_id=pool.ds + ":18")
                self.assertEqual(bool(pool.screen(other)), source != "envfactory")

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


class ScienceSampling(unittest.TestCase):
    def test_proportions_use_original_inventory(self):
        from science import within, hamilton, SUBJECTS

        self.assertEqual([sum(r[i] for r in SUBJECTS) for i in (2, 4)], [600, 600])
        self.assertEqual(
            hamilton({"rubric": 2087, "verifiable": 925}, 180),
            {"rubric": 125, "verifiable": 55},
        )
        self.assertEqual(
            hamilton({"rubric": 664, "verifiable": 23}, 220),
            {"rubric": 213, "verifiable": 7},
        )
        expected, actual = within(
            {"rubric": 80, "verifiable": 20}, {"rubric": 21, "verifiable": 20}, 25
        )
        self.assertEqual(expected, {"rubric": 20, "verifiable": 5})
        self.assertEqual(expected, actual)

    def test_substitution_only_after_local_supply(self):
        from science import distribute

        def plan(m):
            return distribute(
                [10, 10],
                [
                    ({"rubric": 40, "verifiable": 10}, {"rubric": 4, "verifiable": m}),
                    ({"instruction": 40}, {"instruction": 12}),
                ],
            )

        a, b = plan(7)
        self.assertEqual(a["actual"], {"rubric": 4, "verifiable": 6})
        self.assertEqual(b["incoming"], 0)
        a, b = plan(3)
        self.assertEqual((a["outgoing"], b["incoming"], a["shortage"]), (2, 2, 1))
        self.assertEqual(b["actual"]["instruction"], 12)

    def test_subject_quotas_and_seed(self):
        from science import sample, SUBJECTS, SOURCES

        def data(name, at):
            groups = []
            for row in SUBJECTS:
                domain = row[at]
                if not domain:
                    continue
                for kind in ("rubric", "verifiable") if at == 1 else ("instruction",):
                    groups.append(
                        dict(
                            domain=domain,
                            format=kind,
                            counts=dict(raw=240, eligible=240),
                            population=[
                                [n, (name, domain, kind, n)] for n in range(240)
                            ],
                        )
                    )
            return {"groups": groups}

        stats = {k: data(k, i) for k, i in zip(SOURCES, [1, 3])}
        first, table = sample(stats)
        self.assertEqual((first, table), sample(stats))
        for k, i in zip(SOURCES, [2, 4]):
            self.assertEqual(len(set(x[1] for x in first[k])), 600)
            self.assertEqual([r["sampled"] for r in table[k]], [r[i] for r in SUBJECTS])


if __name__ == "__main__":
    unittest.main()
