"""Use only synthetic archives and receipts. No network or model calls."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from core import controller, ledger, recovery
from core.errors import InconclusiveVerifier
from core.files import freeze, read
from core.progress import Progress
from training import flash


def archive(status=503):
    return dict(
        answer="",
        ready_matches=False,
        ready_conflict=False,
        stops=[],
        assistants=[dict(stopReason="error")],
        receipt=dict(stop_reason="error"),
        wire=[("abra.response", dict(finish_reason=None))],
        http_attempts=[dict(status=status, call=1)],
    )


class Recovery(unittest.TestCase):
    def test_cause(self):
        failed = dict(state="failed")
        for code in (408, 429, 500, 502, 503, 504, None):
            self.assertTrue(recovery.cause(archive(code), {}, failed))
        for code in (200, 401, 403, 400):
            self.assertIsNone(recovery.cause(archive(code), {}, failed))
        data = archive()
        data["http_attempts"].append(dict(call=1, status=200))
        self.assertIsNone(recovery.cause(data, {}, failed))
        with patch.object(recovery, "verified_interruption", return_value=True):
            self.assertEqual(recovery.cause(data, {}, failed), "stream_interrupted")
        for change in (
            dict(answer="wrong"),
            dict(answer="I refuse."),
            dict(ready_conflict=True),
            dict(ready_matches=True),
            dict(stops=["length"]),
            dict(receipt=dict(stop_reason="length")),
            dict(receipt=dict(stop_reason="error", budget_exhausted=True)),
        ):
            self.assertIsNone(recovery.cause(dict(data, **change), {}, failed))
        for reason in ("stop", "content_filter", "length", "refusal", "max_tokens"):
            self.assertIsNone(
                recovery.cause(
                    dict(data, wire=[("abra.response", dict(finish_reason=reason))]),
                    {},
                    failed,
                )
            )
        self.assertIsNone(recovery.cause(data, {"answer": b"patch"}, failed))
        self.assertIsNone(recovery.cause(data, {}, dict(state="completed")))

    def test_stream_error(self):
        msg = dict(
            role="assistant",
            stopReason="error",
            content=[],
            errorMessage="model upstream service stream server error",
        )
        rows = [dict(message=msg)]
        events = [dict(type="run.failed")]
        self.assertTrue(recovery.delivery_error(rows, events))
        msg["content"] = ["partial"]
        self.assertFalse(recovery.delivery_error(rows, events))
        msg["content"] = []
        for reason in ("quota", "safety", "refusal", "invalid request", "unknown"):
            msg["errorMessage"] = reason
            self.assertFalse(recovery.delivery_error(rows, events))
        msg["errorMessage"] = "connection reset"
        self.assertFalse(recovery.delivery_error(rows, events + [dict(type="answer")]))
        self.assertTrue(recovery.delivery_error(rows, events))

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = b = Path(tmp.name)
        self.s = s = ledger.Sample("source", "case", 1)
        self.r = r = b / "runs" / "first"
        freeze(b / "manifest.sha256", "frozen")
        ident = dict(run="first", session="session", task="task", execution="execution")
        proof = dict(
            identity=ident, platform="failed", stop="error", archive_sha256="hash"
        )
        ledger.record_answer(b, s, ident, proof, "error")
        freeze(r / "id.validated.json", proof)
        freeze(
            r / "observed.json",
            dict(
                status="COMPLETED",
                cases=[
                    dict(id="id", state="failed", sessionId="session", taskId="task")
                ],
            ),
        )
        freeze(r / "settled.json", {})
        self.rec = rec = dict(
            run_id="first",
            kind="answer",
            inputs={"id": dict(sample=vars(s), files={}, backend="local")},
        )
        freeze(r / "receipt.json", rec)
        self.rows = {s: dict(backend="local", files={})}
        self.recs = {"first": rec}
        self.used = controller.owners(b, self.recs, self.rows)
        self.schedule = dict(order=["source"])
        self.progress = Progress(
            b,
            self.rows,
            self.schedule,
            self.recs,
            self.used,
            dict(isolation_threshold=1),
        )
        self.progress.isolate(s, dict(stage="grade", key=["grade", str(s.path)]))

    def collect(self):
        with patch("core.grade.original", return_value=(archive(), {})):
            return recovery.recover(
                self.b, self.rows, self.recs, self.used, self.progress, set(), {}
            )

    def test_requeue_and_restart(self):
        self.assertEqual(self.collect(), [self.s])
        self.assertFalse(self.progress.quarantine)
        self.assertFalse(self.used)
        self.assertFalse((self.b / "answer-holds" / self.s.dataset).exists())
        self.assertTrue((self.r / "id.quarantine.json").exists())
        self.assertEqual(
            read(self.r / "id.superseded.json")["identity"]["run"], "first"
        )
        self.assertEqual(self.progress.take("source", 1), [self.s])
        self.assertEqual(self.collect(), [])
        self.assertEqual(read(self.r / "receipt.json"), self.rec)
        rec = dict(self.rec, run_id="second")
        self.recs["second"] = rec
        self.progress.reserve(rec, self.used)
        self.assertEqual(controller.owners(self.b, self.recs, self.rows), self.used)
        self.assertEqual(self.used, {("answer", self.s): "second"})
        attempts = recovery.counts(self.recs)
        self.assertEqual((len(attempts), sum(attempts.values())), (1, 2))
        restart = Progress(self.b, self.rows, self.schedule, self.recs, self.used)
        self.assertEqual(restart.take("source", 1), [])
        self.assertIn(self.s, restart.unfinished)

    def test_restart_interrupted_release(self):
        with patch("core.recovery.commit", side_effect=OSError):
            with self.assertRaises(OSError):
                self.collect()
        recovery.pending(self.b)
        recovery.pending(self.b)
        self.assertEqual(controller.owners(self.b, self.recs, self.rows), {})
        self.assertTrue((self.r / "id.superseded.json").exists())

    def test_active_valid_and_exhausted(self):
        self.progress.active["first"] = self.rec
        self.assertEqual(self.collect(), [])
        self.progress.active.clear()
        for rid in ("pre1", "pre2"):
            self.recs[rid] = dict(self.rec, run_id=rid)
        self.assertEqual(self.collect(), [])
        self.recs = {"first": self.rec}
        freeze(self.b / self.s.path / "score.json", dict(result={"score": 0}))
        self.assertEqual(self.collect(), [])
        self.assertTrue((self.b / self.s.path / "answer.json").exists())

    def test_judge_backoff(self):
        self.assertFalse(
            controller.judge_backoff(
                self.b, self.s, InconclusiveVerifier("nemotron_review")
            )
        )
        self.assertFalse(controller.judge_backoff(self.b, self.s, ValueError()))
        from benchmarks._llm_judge import JudgeExhausted, TransportExhausted

        for e in (ValueError(), JudgeExhausted(), RuntimeError("local")):
            self.assertFalse(controller.judge_backoff(self.b, self.s, e))
        for e in (
            ConnectionError(),
            TransportExhausted(),
            RuntimeError("retryable judge transport failure"),
        ):
            self.assertTrue(controller.judge_backoff(self.b, self.s, e))
        self.assertEqual(recovery.failure_code(dict(failure=dict(code="unknown"))), {})
        self.assertEqual(
            recovery.failure_code(dict(failure=dict(code="network_error"))),
            {"failure_code": "network_error"},
        )

    def test_counts(self):
        with (
            patch.object(flash, "project", return_value={}),
            patch.object(flash, "measure", side_effect=ValueError),
        ):
            self.assertEqual(
                flash.original([], [], dict(turns=1, error_turns=1))["flash1214"], {}
            )
            with self.assertRaises(ValueError):
                flash.original([], [], dict(turns=1))


if __name__ == "__main__":
    unittest.main()
