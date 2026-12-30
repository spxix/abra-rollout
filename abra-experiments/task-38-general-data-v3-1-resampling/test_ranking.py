"""Synthetic checks of behavior evidence. Commands here are never executed."""

import unittest

from ranking import review, swe, terminal
from scan import behavior


def edit(t):
    return (t, "edit", {"path": "model.py"}, "ok", False)


def command(t, cmd, reply, err=False):
    return (t, "bash", {"command": cmd}, reply, err)


def record(steps, engineering=True):
    return behavior(steps, [""] * (steps[-1][0] + 1), engineering)


class Evidence(unittest.TestCase):
    def test_test_attempt_and_failed_retest(self):
        r = record(
            [
                edit(1),
                command(2, "pytest", "1 failed", True),
                edit(3),
                command(4, "pytest", "2 passed, 1 failed"),
            ]
        )
        self.assertTrue(r["cycle"] and r["strict"])
        self.assertFalse(r["tested_green"] or r["same_green"])

    def test_same_test_after_fix(self):
        r = record(
            [
                edit(1),
                command(2, "pytest", "1 failed", True),
                edit(3),
                command(4, "pytest", "2 passed"),
            ]
        )
        self.assertTrue(r["final_green"] and r["same_green"])
        self.assertEqual(swe(r | {"item": "smith"})[0], 6)

    def test_test_parallel_to_edit_not_independent(self):
        r = record([edit(1), edit(2), command(2, "pytest", "1 passed")])
        self.assertFalse(r["retest"] or r["final_green"])

    def test_later_change_requires_another_test(self):
        r = record([edit(1), command(2, "pytest", "1 passed"), edit(3)])
        self.assertTrue(r["tested_green"])
        self.assertFalse(r["final_green"])

    def test_pass_before_later_error_loses_priority(self):
        steps = [
            edit(1),
            command(2, "pytest", "1 failed", True),
            edit(3),
            command(4, "pytest", "1 passed"),
            command(5, "pytest", "command not found", True),
        ]
        r = record(steps) | {"item": "smith", "caveat": False, "turns": 6}
        self.assertTrue(r["same_green"] and r["late_test_error"])
        self.assertLess(swe(r)[0], 5)
        r = record(steps + [command(6, "pytest", "1 passed")]) | {"item": "smith"}
        self.assertEqual(swe(r)[0], 6)

    def test_parallel_tally_does_not_restore_priority(self):
        steps = [
            edit(1),
            command(2, "pytest", "1 failed", True),
            edit(3),
            command(4, "pytest", "1 failed", True),
            edit(5),
            command(5, "pytest", "1 passed"),
        ]
        r = record(steps) | {"item": "swe_rebench", "caveat": False, "turns": 6}
        self.assertTrue(r["cycle"] and r["test_passed_count"])
        self.assertFalse(r["tested_green"])
        self.assertLess(swe(r)[0], 5)

    def test_retry_needs_strictly_later_check(self):
        steps = [
            edit(1),
            command(2, "cat model.py", "missing", True),
            command(3, "cat model.py", "ok"),
            command(3, "head model.py", "ok"),
        ]
        r = record(steps, False)
        self.assertTrue(r["checked_last"])
        self.assertEqual(r["recovery"], [2])
        self.assertFalse(r["retry_checks"])
        self.assertEqual(terminal(r)[0], 3)
        r = record(steps + [command(4, "head model.py", "ok")], False)
        self.assertIn((2, 3, 4, 2), r["retry_checks"])
        self.assertEqual(terminal(r)[0], 4)

    def test_last_exact_retry_cannot_supplant_prior_related_retry(self):
        r = record(
            [
                edit(1),
                command(2, "cat model.py", "failed", True),
                command(3, "head model.py", "ok"),
                command(4, "cat model.py", "ok"),
            ],
            False,
        )
        self.assertEqual(r["recovery"], [2])
        self.assertEqual(r["retry_checks"], [(2, 3, 4, 1)])
        self.assertEqual(terminal(r)[0], 3)

    def test_readback_requires_output_and_link(self):
        for path, reply, expected in [
            ("model.py", "observed", True),
            ("other.py", "observed", False),
            ("model.py", "", False),
        ]:
            r = record([edit(1), command(2, "cat " + path, reply)], False)
            self.assertEqual(r["checked_last"], expected)
            self.assertEqual(terminal(r)[0] >= 3, expected)

    def test_unrelated_success_does_not_repair_failure(self):
        r = record(
            [
                edit(1),
                command(2, "cat model.py", "error", True),
                command(3, "cat other.py", "ok"),
            ],
            False,
        )
        self.assertFalse(any(r["recovery"]) or r["checked_last"])

    def test_error_signal_is_not_a_veto(self):
        d = {
            "item": "science_python",
            "final_tb": True,
            "fallback": {
                "claim": False,
                "thought_claim": False,
                "partial": False,
                "reason": 200,
                "answer_eq": 3,
            },
        }
        self.assertEqual(review(d), "post_exception_derivation")
        d["fallback"]["claim"] = True
        self.assertEqual(review(d), "pending")


if __name__ == "__main__":
    unittest.main()
