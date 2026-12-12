import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import execution as run
from live import encoded, freeze, ledger, sha


class ExecutionCoverage(unittest.TestCase):
    def test_receipt_is_not_model_evidence(self):
        row = {"sample": {"dataset": "swe_rebench"}, "batch": "batch", "result": None}
        self.assertEqual(
            run.stage(row, None, [{"stage": "running"}], True),
            ("before_verified_archive", "running"),
        )
        self.assertEqual(
            run.stage(row, None, [], True), ("awaiting_dispatch", "prepared")
        )

    def test_collection_failure_is_not_evidence_of_execution(self):
        row = dict(
            sample=dict(dataset="swe_rebench"),
            batch="batch",
            result=None,
            pending_evidence=dict(stage="collect"),
        )
        self.assertEqual(
            run.stage(row, None, [dict(stage="failed")], True),
            ("quarantined_before_verified_archive", "collect"),
        )

    def test_zero_requires_complete_official_evidence(self):
        row = dict(
            sample=dict(dataset=run.SWE),
            result=dict(label="unresolved", score=0),
            verified=True,
        )
        proof = dict(ran=True, official_files=True, official_report_sha256="a")
        self.assertEqual(
            run.stage(row, proof, [], True), ("verified", "official_tests_failed")
        )
        proof.update(official_files=False, official_report_sha256=None)
        with self.assertRaises(ValueError):
            run.stage(row, proof, [], True)
        row.update(result=None)
        self.assertEqual(
            run.stage(row, proof, [], True),
            ("grading_incomplete", "missing_official_report"),
        )

    def test_model_activity_binds_journal_and_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            s = ledger.Sample("test", "one", 1)
            ident = dict(run="id", session="a", task="b", execution=None)
            source = dict(
                session="a",
                task="b",
                execution=None,
                verified=True,
                sources={"journal": "digest"},
            )
            body = dict(
                source=source,
                assistants=[{"model": "test"}],
                wire=[["abra.request", {}]],
            )
            actual = root / "packet/id"
            freeze(actual / "archive.json", body)
            (actual / "files").mkdir()
            artifact = actual / "files/result"
            artifact.write_bytes(b"ok")
            proof = dict(
                identity=ident,
                platform="failed",
                stop="error",
                source=source,
                archive_sha256=sha(encoded(body)),
                files={"result": sha(b"ok")},
            )
            record = dict(identity=ident, sample=vars(s), artifacts=proof)
            freeze(root / s.path / "answer.json", record)
            freeze(root / "runs/id/cid.archive.json", proof)
            row = dict(
                identity=ident,
                answer_sha256=sha(encoded(record)),
                archive_sha256=proof["archive_sha256"],
            )
            seq = [
                dict(
                    run="id",
                    cid="cid",
                    observed=dict(sessionId="a", taskId="b"),
                    receipt_sha256="r",
                )
            ]
            with patch.object(run.archive, "packet", return_value=actual.parent):
                self.assertTrue(run.evidence(root, s, row, seq)["ran"])
                artifact.write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    run.evidence(root, s, row, seq)

    def test_empty_publisher_results_do_not_count_as_a_scored_zero(self):
        row = dict(sample=dict(dataset=run.SWE), result=None)
        proof = dict(
            ran=True,
            official_files=True,
            official_reward=0,
            parsed_counts=dict(PASSED=0, FAILED=0, ERROR=0, SKIPPED=0),
            counts_match=True,
            verifier_rejection="missing_or_inconsistent_tests",
        )
        self.assertEqual(
            run.stage(row, proof, [], True), ("grading_incomplete", "no_executed_tests")
        )
        proof["counts_match"] = False
        self.assertEqual(
            run.stage(row, proof, [], True),
            ("grading_incomplete", "missing_or_inconsistent_tests"),
        )

    def test_signed_score_and_missing_delivery(self):
        row = dict(sample=dict(dataset="aa"), result=dict(score=-1), verified=True)
        self.assertEqual(
            run.stage(row, dict(ran=True), [], True), ("verified", "penalty")
        )
        row = dict(
            sample=dict(dataset="office"),
            result=None,
            pending_evidence=dict(reason="security_rejection_without_delivery"),
        )
        self.assertEqual(
            run.stage(row, dict(ran=True), [], True),
            ("answer_incomplete", "security_rejection_without_delivery"),
        )


if __name__ == "__main__":
    unittest.main()
