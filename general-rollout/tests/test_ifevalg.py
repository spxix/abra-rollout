import unittest
from benchmarks import ifevalg
from benchmarks._closed import ENV


class ConstraintFraction(unittest.TestCase):
    @unittest.skipUnless(
        (ENV / "py312/bin/python").exists(), "requires pinned validators"
    )
    def test_fraction_and_selection(self):
        ref = dict(
            instruction_id_list=["keywords:existence"] * 5,
            kwargs=[dict(keywords=[x]) for x in "red blue green pink gold".split()],
        )
        for answer, expected in [
            ("", 0),
            ("red blue green pink", 0.8),
            ("red blue green pink gold", 1),
        ]:
            result = ifevalg.score_answer(None, dict(kind="ifevalg"), ref, answer)
            self.assertEqual(result["score"], expected)
            self.assertEqual(
                result["constraints"],
                [int(x in answer) for x in "red blue green pink gold".split()],
            )
            self.assertTrue(ifevalg.valid_metric("score", result))
            self.assertEqual(result["training_eligible"], expected == 1)

    def test_full_export_and_full_credit_selection(self):
        import gzip, json, tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        from core import ledger, trajectories

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            samples = [
                ledger.Sample("ifevalg", "partial", 1),
                ledger.Sample("ifevalg", "full", 1),
            ]
            for s in samples:
                (root / s.path).mkdir(parents=True)
                (root / s.path / "score.json").write_text("{}")

            def scored(_, s):
                return dict(result=dict(score=0.8 if s == samples[0] else 1))

            with (
                patch.object(
                    trajectories, "material", return_value=root / "data" / "sample"
                ),
                patch.object(trajectories, "scored", side_effect=scored),
            ):
                for minimum, expected in [(float("-inf"), [0.8, 1]), (1, [1])]:
                    args = SimpleNamespace(
                        dataset="ifevalg",
                        min_score=minimum,
                        max_score=float("inf"),
                        clean=False,
                        quarantine=False,
                        min_variance=None,
                    )
                    proof = trajectories.export(root, samples, {}, args)
                    with gzip.open(root / "exports" / proof["file"]) as f:
                        self.assertEqual(
                            [json.loads(line)["result"]["score"] for line in f],
                            expected,
                        )
