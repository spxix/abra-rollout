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
        for ds in ["polymath"]:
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

    def test_nemo(self):
        from benchmarks import _llm_judge as judge
        from core.files import encoded, sha, write
        from tempfile import TemporaryDirectory
        from pathlib import Path

        ds = "nemotron_sft_math_v4"
        mod = adapter(ds)[0]
        self.assertFalse(hasattr(mod, "score_answer"))
        ref = dict(
            question="Find all x with {x} positive.",
            answer="1, 2 if a>0; no solutions otherwise",
        )
        answer = "If a>0: {2,1}. Otherwise none."
        req = judge.judge_payload(ds, ref, answer, "m")
        self.assertTrue(
            req["messages"][-1]["content"].endswith(
                "Problem: "
                + ref["question"]
                + "\nPredicted answer: "
                + answer
                + "\nExpected answer: "
                + ref["answer"]
            )
        )
        self.assertEqual(
            (req["temperature"], req["reasoning_effort"], req["max_completion_tokens"]),
            (0, "minimal", 32768),
        )
        for invalid in (
            "Yes",
            "Reasoning: x\nJudgement: Yes\nJudgement: No",
            "Reasoning: \nJudgement: No",
            "Judgement: Yes",
        ):
            with self.assertRaises(ValueError):
                mod.verdict(invalid)
        with self.assertRaisesRegex(InconclusiveVerifier, "nemotron_reference"):
            mod.judge_payload(dict(ref, answer=""), answer, "m")
        for labels, expected in [
            (["Yes"], 1),
            (["invalid", "No"], 0),
            (["REVIEW"], InconclusiveVerifier),
            (["invalid"] * 3, judge.JudgeExhausted),
            (["http"] * 3, judge.TransportExhausted),
        ]:
            with TemporaryDirectory() as tmp:
                folder = Path(tmp)
                for i, label in enumerate(labels):
                    write(folder / f"{i}.request", sha(encoded(req)).encode())
                    data = (
                        dict(http=503)
                        if label == "http"
                        else dict(
                            model="m",
                            finish="stop",
                            content="Reasoning: Check cases.\nJudgement: " + label,
                        )
                    )
                    write(folder / f"{i}.json", encoded(data))
                args = (folder, ds, ref, answer, "m", {}, lambda: True, None)
                if isinstance(expected, int):
                    self.assertEqual(judge.judge(*args)["score"], expected)
                else:
                    with self.assertRaises(expected):
                        judge.judge(*args)
                self.assertFalse((folder / f"{len(labels)}.request").exists())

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
