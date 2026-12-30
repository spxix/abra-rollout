"""Check the production parser and isolate audit outcomes. No teacher or judge calls."""

import unittest, subprocess
from unittest.mock import patch
from benchmarks import adapter, _math_verify
from core.errors import InconclusiveVerifier
from math_scope import objective


class Math(unittest.TestCase):
    def test_proof(self):
        self.assertEqual(
            objective("Verify that the identity holds given $x=1$.", r"\(x=1\)"),
            "proof_only",
        )
        self.assertEqual(objective("Prove the statement.", "See proof"), "proof_only")
        self.assertEqual(
            objective("Show that a solution exists and find the minimum.", "1"),
            "mixed_objective",
        )
        self.assertEqual(objective("Find a counterexample.", "unparsed"), "answer_task")

    def test_equivalence(self):
        for ds in ["nemotron_sft_math_v4", "polymath"]:
            mod, lock, _ = adapter(ds)
            self.assertFalse(hasattr(mod, "judge_payload"))
            self.assertEqual(
                mod.score_answer(None, lock, dict(answer=r"\frac{1}{2}"), "0.5")[
                    "score"
                ],
                1,
            )
        for gold, response, label in [
            ("1/2", r"Therefore $\frac{2}{4}$.", "pass"),
            ("1/2", r"\boxed{0.6}", "fail"),
            ("2", "No conclusion.", "extraction_failed"),
            ("x^2+2x+1", r"Answer: $(x+1)^2$", "pass"),
        ]:
            r = _math_verify.score_answer(None, {}, dict(answer=gold), response)
            self.assertEqual((r["label"], r["score"]), (label, int(label == "pass")))
        with self.assertRaisesRegex(InconclusiveVerifier, "math_reference"):
            _math_verify.score_answer(None, {}, dict(answer=""), "1")

    def test_error(self):
        for exc, tag in [
            (subprocess.TimeoutExpired("validator", 90), "math_timeout"),
            (RuntimeError(), "math_runtime"),
        ]:
            with (
                patch.object(_math_verify, "isolated", side_effect=exc),
                self.assertRaisesRegex(InconclusiveVerifier, tag),
            ):
                _math_verify.score_answer(None, {}, dict(answer="1"), "1")


if __name__ == "__main__":
    unittest.main()
