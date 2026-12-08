"""Offline regression tests for the Task-7 closed-book archive decision."""
import unittest
from unittest.mock import patch

import resume


class FilterTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(state="failed", error="harness_error: " + resume.FILTER,
                        failure=dict(source="sandbox", code="harness_error"))
        self.data = dict(trace=dict(path="/unused", stop_reasons=["error"]),
                         receipt=dict(stop_reason="error"),
                         extra=dict(ready=False, answer=None, pi_visible="",
                                    infra_cause=None, puck_stop=None))
        journal = patch.object(resume, "journal_filtered", return_value=True)
        self.journal = journal.start()
        self.addCleanup(journal.stop)

    def test_terminal_and_live(self):
        self.assertTrue(resume.filtered(self.row, self.data))
        self.assertTrue(resume.filtered(dict(state="failed"), self.data))

    def test_unrelated_or_unconfirmed(self):
        for change in [dict(state="completed"), dict(error="gateway timeout"),
                       dict(failure=dict(source="sandbox", code="other"))]:
            self.assertFalse(resume.filtered(dict(self.row, **change), self.data))
        self.journal.return_value = False
        self.assertFalse(resume.filtered(self.row, self.data))

    def test_conflicting_archive(self):
        for field, value in [("ready", True), ("answer", "answer"), ("pi_visible", "partial"),
                             ("infra_cause", "gateway_error"), ("puck_stop", "length")]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                extra = dict(self.data["extra"], **{field: value})
                resume.filtered(self.row, dict(self.data, extra=extra))

    def test_normal_path_unchanged(self):
        with patch.object(resume, "original_archive") as original:
            args = ({}, dict(state="completed"), {}, self.data, None)
            resume.archive_one(*args)
            original.assert_called_once_with(*args)
            self.journal.assert_not_called()


if __name__ == "__main__":
    unittest.main()
