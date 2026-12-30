"""Use only synthetic archives and receipts. No network or model calls."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from core import accounting, controller, ledger, recovery
from core.errors import InconclusiveVerifier
from core.files import freeze, read
from core.progress import Progress
from training import flash


def archive(status=503):
    return {
        "answer": "",
        "ready_matches": False,
        "ready_conflict": False,
        "stops": [],
        "assistants": [{"stopReason": "error"}],
        "receipt": {"stop_reason": "error"},
        "wire": [("abra.response", {"finish_reason": None})],
        "http_attempts": [{"status": status, "call": 1}],
    }


class Recovery(unittest.TestCase):
    def test_fc_recovery_uses_actual_frozen_binding(self):
        from core.files import encoded, sha, write

        b, s = self.b, self.s
        source = b / "material"
        spec = {"execution_env": "fc", "instance_id": "frozen"}
        freeze(source / "inputs/task_spec.json", spec)
        meta = self.rows[s] = dict(
            backend="fc",
            image=dict(tag="tag", digest="image"),
            files={"task_spec.json": sha(encoded(spec))},
        )
        path = b / "resources" / s.dataset / "templates.json"
        item = dict(source="image", template_id="original", ready=True)
        templates = dict(state="ready", items={"tag": item})
        freeze(path, templates)
        with (
            patch("core.controller.material", return_value=source),
            patch("core.archive.material", return_value=source),
            patch("core.controller.abra.payload", return_value=b""),
        ):
            inputs, _ = controller.request(b, self.rows, [s], "answer", {}, {}, [])
            (submitted,) = inputs.values()
            self.rec["inputs"]["id"] = submitted
            write(self.r / "receipt.json", encoded(self.rec), replace=True)
            self.assertNotEqual(submitted["files"], meta["files"])
            recovery.check_inputs(b, s, meta, submitted, retry=False)
            for field, changed in (("template_id", "other"), ("source", "other")):
                new = dict(templates, items={"tag": dict(item, **{field: changed})})
                write(path, encoded(new), replace=True)
                with self.assertRaises(ValueError):
                    recovery.check_inputs(b, s, meta, submitted, retry=False)
                self.assertEqual(self.collect(), [])
            write(path, encoded(dict(templates, state="retired")), replace=True)
            recovery.check_inputs(b, s, meta, submitted, retry=False)
            self.assertEqual(self.collect(), [])
            write(path, encoded(templates), replace=True)
            bound = source / "bound-inputs/task_spec.json"
            saved = bound.read_bytes()
            write(bound, encoded(spec), replace=True)
            self.assertEqual(self.collect(), [])
            write(bound, saved, replace=True)
            self.assertEqual(self.collect(), [s])
            self.assertEqual(read(self.r / "receipt.json"), self.rec)

    def test_dind_pull_timeout_preserves_failed_archive(self):
        from core.files import encoded, sha, write

        b, r, s = self.b, self.r, self.s
        spec = dict(
            execution_env="dind", image="pinned", instance_id="i", prompt_sha256="p"
        )
        inputs = b / "input"
        freeze(inputs / "task_spec.json", spec)
        meta = dict(backend="dind", files={"task_spec.json": sha(encoded(spec))})
        self.rows[s] = meta
        self.rec["inputs"]["id"].update(meta)
        write(r / "receipt.json", encoded(self.rec), replace=True)
        proof = dict(
            read(r / "id.validated.json"), stop="unknown", usage={"calls": 0}, files={}
        )
        freeze(r / "id.archive.json", proof)
        (r / "id.validated.json").unlink()
        (b / s.path / "answer.json").unlink()
        q = b / "quarantine" / s.path / "incident.json"
        row = read(q)
        row["incident"] = dict(stage="audit", key=["audit", "first/id", "source"])
        write(q, encoded(row), replace=True)
        receipt = dict(
            spec,
            pull_started_ms=1,
            answer_finished_ms=600001,
            kill_ok=True,
            status="finished",
            stop_reason="unknown",
        )
        a = dict(
            archive(),
            receipt=receipt,
            calls=[],
            wire=[],
            http_attempts=[],
            assistants=[],
        )
        for forbidden in (
            {"pull_finished_ms": 5},
            {"network": "none"},
            {"kill_ok": False},
            {"answer_finished_ms": 600000},
            {"image": "other"},
        ):
            self.assertIsNone(
                recovery.pull_failure(
                    dict(a, receipt=receipt | forbidden),
                    {},
                    proof,
                    {"state": "failed"},
                    spec,
                )
            )
        for forbidden in (
            {"answer": "already answered"},
            {"wire": [1]},
            {"assistants": [{}]},
            {"http_attempts": [{}]},
        ):
            self.assertIsNone(
                recovery.pull_failure(
                    a | forbidden, {}, proof, {"state": "failed"}, spec
                )
            )
        with (
            patch("core.archive.inputs", return_value=inputs),
            patch("core.grade.original", return_value=(a, {})),
        ):
            self.assertEqual(
                recovery.recover(
                    b, self.rows, self.recs, self.used, self.progress, set(), {}
                ),
                [s],
            )
        self.assertEqual(read(r / "id.archive.json"), proof)
        self.assertFalse((b / s.path / "answer.json").exists())
        self.assertEqual(accounting.validate_release(r, "id", s), "image_pull_timeout")
        self.assertEqual(self.progress.take("source", 2), [s])

    def test_cause(self):
        failed = {"state": "failed"}
        for code in (408, 429, 500, 502, 503, 504, None):
            self.assertTrue(recovery.cause(archive(code), {}, failed))
        for code in (200, 401, 403, 400):
            self.assertIsNone(recovery.cause(archive(code), {}, failed))
        data = archive()
        data["http_attempts"].append({"call": 1, "status": 200})
        self.assertIsNone(recovery.cause(data, {}, failed))
        with patch.object(recovery, "verified_interruption", return_value=True):
            self.assertEqual(recovery.cause(data, {}, failed), "stream_interrupted")
        for change in (
            {"answer": "wrong"},
            {"answer": "I refuse."},
            {"ready_conflict": True},
            {"ready_matches": True},
            {"stops": ["length"]},
            {"receipt": {"stop_reason": "length"}},
            {"receipt": {"stop_reason": "error", "budget_exhausted": True}},
        ):
            self.assertIsNone(recovery.cause(dict(data, **change), {}, failed))
        for reason in ("stop", "content_filter", "length", "refusal", "max_tokens"):
            self.assertIsNone(
                recovery.cause(
                    dict(data, wire=[("abra.response", {"finish_reason": reason})]),
                    {},
                    failed,
                )
            )
        self.assertIsNone(recovery.cause(data, {"answer": b"patch"}, failed))
        self.assertIsNone(recovery.cause(data, {}, {"state": "completed"}))

    def test_stream_error(self):
        msg = {
            "role": "assistant",
            "stopReason": "error",
            "content": [],
            "errorMessage": "model upstream service stream server error",
        }
        rows = [{"message": msg}]
        events = [{"type": "run.failed"}]
        self.assertTrue(recovery.delivery_error(rows, events))
        msg["content"] = ["partial"]
        self.assertFalse(recovery.delivery_error(rows, events))
        msg["content"] = []
        for reason in ("quota", "safety", "refusal", "invalid request", "unknown"):
            msg["errorMessage"] = reason
            self.assertFalse(recovery.delivery_error(rows, events))
        msg["errorMessage"] = "connection reset"
        self.assertFalse(recovery.delivery_error(rows, events + [{"type": "answer"}]))
        self.assertTrue(recovery.delivery_error(rows, events))

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = b = Path(tmp.name)
        self.s = s = ledger.Sample("source", "case", 1)
        self.r = r = b / "runs" / "first"
        freeze(b / "manifest.sha256", "frozen")
        ident = {
            "run": "first",
            "session": "session",
            "task": "task",
            "execution": "execution",
        }
        proof = {
            "identity": ident,
            "platform": "failed",
            "stop": "error",
            "archive_sha256": "hash",
        }
        ledger.record_answer(b, s, ident, proof, "error")
        freeze(r / "id.validated.json", proof)
        freeze(
            r / "observed.json",
            {
                "status": "COMPLETED",
                "cases": [
                    {
                        "id": "id",
                        "state": "failed",
                        "sessionId": "session",
                        "taskId": "task",
                    }
                ],
            },
        )
        freeze(r / "settled.json", {})
        self.rec = rec = {
            "run_id": "first",
            "kind": "answer",
            "inputs": {"id": {"sample": vars(s), "files": {}, "backend": "local"}},
        }
        freeze(r / "receipt.json", rec)
        self.rows = {s: {"backend": "local", "files": {}}}
        self.recs = {"first": rec}
        self.used = controller.owners(b, self.recs, self.rows)
        self.schedule = {"order": ["source"]}
        self.progress = Progress(
            b,
            self.rows,
            self.schedule,
            self.recs,
            self.used,
            {"isolation_threshold": 1},
        )
        self.progress.isolate(s, {"stage": "grade", "key": ["grade", str(s.path)]})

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
        with (
            patch("core.recovery.commit", side_effect=OSError),
            self.assertRaises(OSError),
        ):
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
        freeze(self.b / self.s.path / "score.json", {"result": {"score": 0}})
        self.assertEqual(self.collect(), [])
        self.assertTrue((self.b / self.s.path / "answer.json").exists())

    def test_failed_poll_preserves_terminal_capacity(self):
        item = {"state": "failed", "sessionId": "session", "taskId": "task"}
        self.assertFalse(controller.case_finished(item, False))
        self.assertTrue(controller.case_finished(item, True))
        self.assertTrue(
            controller.case_finished({**item, "stats": {"runMs": 8}}, False)
        )
        self.assertFalse(controller.case_finished({"state": "queued"}, True))
        prior = {"id": item}
        released = controller.previously_finished
        self.assertFalse(released(self.r, "id", "local", prior))
        item["finished"] = True
        self.assertTrue(released(self.r, "id", "local", prior))
        self.assertFalse(released(self.r, "sibling", "local", prior))
        self.assertFalse(released(self.r, "id", "fc", prior))
        freeze(self.r / "id.archive.json", read(self.r / "id.validated.json"))
        self.assertTrue(released(self.r, "id", "fc", prior))
        del item["finished"]
        self.assertTrue(released(self.r, "id", "local", prior))
        item["taskId"] = "different"
        self.assertFalse(released(self.r, "id", "local", prior))
        self.assertFalse(released(self.r, "id", "local", {}))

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
        self.assertEqual(recovery.failure_code({"failure": {"code": "unknown"}}), {})
        self.assertEqual(
            recovery.failure_code({"failure": {"code": "network_error"}}),
            {"failure_code": "network_error"},
        )

    def test_accounting(self):
        import uuid

        from core.files import encoded, sha, write

        root = self.b / "multi"
        config = {
            "owner": "owner",
            "tenant": "tenant",
            "commit": "sha",
            "image": "image",
            "revision": "rev",
        }
        meta = {"backend": "local", "files": {}}
        sample = {"dataset": "dataset", "case": "case"}
        manifest = {"config": config, "cases": [dict(**sample, inputs=meta, count=2)]}
        freeze(root / "manifest.json", manifest)
        freeze(root / "manifest.sha256", sha(encoded(manifest)))
        freeze(root / "answer-endpoint.sha256", "url")
        rid = str(uuid.uuid4())
        folder = root / "runs" / rid
        rec = dict(
            **config,
            run_id=rid,
            kind="answer",
            prepared="01",
            experiment=root.name,
            endpoint_sha256="url",
            ids=["a", "b"],
            inputs={
                k: dict(**meta, sample=dict(**sample, index=i))
                for i, k in enumerate(["a", "b"], 1)
            },
        )
        freeze(folder / "receipt.json", rec)
        proof = {
            "id": "a",
            "run": rid,
            "sample": rec["inputs"]["a"]["sample"],
            "failure": "http_503",
            "infra_confirmed": True,
            "no_valid_answer": True,
            "receipt": sha(encoded(rec)),
            "manifest": sha(encoded(manifest)),
            "answer": sha(encoded({})),
            "incident": sha(encoded({})),
        }
        freeze(folder / "a.infra.json", proof)
        freeze(folder / "a.superseded.json", {})
        freeze(folder / "a.quarantine.json", {})
        freeze(
            folder / "a.released.json",
            dict(
                proof,
                proof=str((folder / "a.infra.json").relative_to(root)),
                sha256=sha(encoded(proof)),
            ),
        )
        old = accounting.audit(root)
        self.assertEqual(old["replacements"], {"waiting": 1})
        self.assertEqual(old["repeat_attempts"], 0)
        rid2 = str(uuid.uuid4())
        path = root / "runs" / rid2 / "receipt.json"
        repeat = dict(
            rec, run_id=rid2, prepared="02", ids=["a"], inputs={"a": rec["inputs"]["a"]}
        )
        freeze(path, repeat)
        current = accounting.audit(root)
        self.assertEqual(
            (
                current["planned_questions"],
                current["planned_samples"],
                current["unique_questions"],
                current["unique_samples"],
                current["answer_attempts"],
                current["repeat_attempts"],
            ),
            (1, 2, 1, 2, 3, 1),
        )
        self.assertEqual(current["replacements"], {"in_flight": 1})
        s = ledger.Sample(**sample, index=2)
        freeze(
            root / s.path / "answer.json",
            dict(termination="stop", identity={"run": rid}),
        )
        freeze(
            root / "quarantine" / s.path / "incident.json",
            {"incident": dict(error="ValueError", stage="grade")},
        )
        self.assertEqual(accounting.audit(root)["isolated"], {"grading": 1})
        freeze(root / "evaluation.json", {})
        freeze(root / "decisions.sha256", "sealed")
        row = dict(result={"score": 0}, replay_verified=True, archive_verified=True)
        with patch("core.decisions.effective", return_value={s: row}):
            certified = accounting.audit(root)
            self.assertFalse(certified["isolated"])
            self.assertEqual(certified["resolved_by_replay"], {"grading": 1})
            row["archive_verified"] = False
            with self.assertRaises(ValueError):
                accounting.audit(root)
        (root / "evaluation.json").unlink()
        write(path, encoded(dict(repeat, endpoint_sha256="drift")), replace=True)
        with self.assertRaises(ValueError):
            accounting.audit(root)
        write(path, encoded(repeat), replace=True)
        write(folder / "a.superseded.json", encoded("drift"), replace=True)
        with self.assertRaises(ValueError):
            accounting.audit(root)

    def test_concurrency_with_unconfirmed_and_repeated_samples(self):
        first, second = self.b / "old", self.b / "later"
        freeze(
            first / "runs/r/x.archive.json",
            {
                "identity": {"run": "r"},
                "observation": {"receipt": {"answer_finished_ms": 2000}},
            },
        )
        freeze(first / "runs/r/z.archive.json", {"identity": {"run": "r"}})
        one = {
            "kind": "answer",
            "prepared": "1970-01-01T00:00:01+00:00",
            "inputs": {"x": {}, "z": {}},
        }
        two = {
            "kind": "answer",
            "prepared": "1970-01-01T00:00:02+00:00",
            "inputs": {"x": {}},
        }
        with patch(
            "core.controller.receipts",
            side_effect=[{"r": one}, {"b": two, "v": {"kind": "verify"}}],
        ):
            self.assertEqual(
                accounting.answer_concurrency([first, second]),
                {
                    "submitted": 3,
                    "finished": 1,
                    "unreturned": 1,
                    "missing_end": 1,
                    "peak": 2,
                    "open": 2,
                },
            )

    def test_incident_categories(self):
        for tag, error, expected in [
            ("science_review", "InconclusiveVerifier", "review"),
            ("math_reference", "InconclusiveVerifier", "math_reference"),
            (None, "JudgeExhausted", "judge_format"),
            (None, "TransportExhausted", "judge_transport"),
            (None, "ValueError", "answer_audit"),
        ]:
            problem = {"stage": "grade", "verifier_failure": tag, "error": error}
            self.assertEqual(
                accounting.category(problem, {"termination": "error"}), expected
            )

    def test_active_sibling_does_not_release_a_failed_case(self):
        from core.files import encoded, write

        (self.r / "settled.json").unlink()
        state = read(self.r / "observed.json")
        state["status"] = "RUNNING"
        state["cases"][0]["finished"] = True
        write(self.r / "observed.json", encoded(state), replace=True)
        q = self.b / "quarantine" / self.s.path / "incident.json"
        row = read(q)
        row["incident"]["error"] = "ValueError"
        write(q, encoded(row), replace=True)
        with patch("core.grade.original", return_value=(archive(), {})):
            self.assertEqual(
                recovery.isolated_trigger(self.b, self.s, self.rec, "id")["issue"],
                "http_503",
            )
            self.assertEqual(self.collect(), [])
        with patch(
            "core.grade.original", return_value=(dict(archive(), answer="valid"), {})
        ):
            self.assertIsNone(recovery.isolated_trigger(self.b, self.s, self.rec, "id"))
        self.assertEqual(self.used, {("answer", self.s): "first"})
        self.assertFalse((self.r / "id.released.json").exists())

    def test_judge_format_trigger_does_not_requeue_answer(self):
        from core.files import encoded, write

        q = self.b / "quarantine" / self.s.path / "incident.json"
        row = read(q)
        row["incident"]["error"] = "JudgeExhausted"
        write(q, encoded(row), replace=True)
        p = self.b / self.s.path / "answer.json"
        doc = read(p)
        doc["termination"] = doc["artifacts"]["stop"] = "stop"
        doc["artifacts"]["platform"] = "completed"
        write(p, encoded(doc), replace=True)
        write(self.r / "id.validated.json", encoded(doc["artifacts"]), replace=True)
        self.assertEqual(
            recovery.isolated_trigger(self.b, self.s, self.rec, "id")["issue"],
            "judge_format",
        )
        self.assertEqual(self.collect(), [])
        row["incident"]["error"] = "unknown"
        write(q, encoded(row), replace=True)
        self.assertIsNone(recovery.isolated_trigger(self.b, self.s, self.rec, "id"))

    def test_exhausted_hold_only_restores_eligible_retries(self):
        from core.files import sha, encoded
        import copy

        for rid in ("before", "previous"):
            self.recs[rid] = dict(self.rec, run_id=rid)
        self.assertEqual(self.collect(), [])
        self.assertTrue((self.r / "id.exhausted.json").exists())
        self.assertFalse((self.r / "id.released.json").exists())
        hold = self.b / "answer-holds/source"
        self.assertTrue(hold.is_file())
        other = ledger.Sample("source", "retry", 1)
        rec = copy.deepcopy(self.rec)
        rec["run_id"] = "another"
        rec["inputs"]["id"]["sample"] = vars(other)
        self.recs["another"] = rec
        folder = self.b / "runs/another"
        proof = {
            "attempt": 1,
            "infra_confirmed": True,
            "no_valid_answer": True,
            "sample": vars(other),
        }
        waiting = self.progress.waiting["source"]
        waiting[other] = None
        self.assertEqual(self.collect(), [])
        self.assertTrue(hold.is_file())
        freeze(folder / "id.infra.json", proof)
        freeze(folder / "id.released.json", dict(proof, sha256=sha(encoded(proof))))
        fresh = ledger.Sample("source", "fresh", 1)
        waiting[fresh] = None
        self.assertEqual(self.collect(), [])
        self.assertTrue(hold.is_file())
        del waiting[fresh]
        self.assertEqual(self.collect(), [])
        self.assertFalse(hold.exists())
        self.assertEqual(len(list((self.b / "recovery").glob("*.hold.json"))), 1)
        self.assertEqual(self.progress.take("source", 5), [other])
        self.assertIn(self.s, self.progress.quarantine)
        self.assertEqual(self.used, {("answer", self.s): "first"})

    def test_post_rollout_migration(self):
        from core import campaign
        from core.files import sha, encoded

        old = "42d95f5fbfa5a75f9d7a23c235f9d6f68a700e445710b255ee11148bfe3a44ab"
        new = "feb1d5a4bb672603c36c0d3dc4ef8893092ec238c5f9e2ce2041411c36b373df"
        frozen = {"judge": "independent", "reader": {"code": {"flash.py": old}}}
        active = {"judge": "independent", "reader": {"code": {"flash.py": new}}}
        b = self.b / "batch"
        manifest = {"versions": {"training/flash.py": old}}
        freeze(b / "manifest.json", manifest)
        freeze(b / "manifest.sha256", sha(encoded(manifest)))
        validate = campaign.validate_review_reader
        with self.assertRaises(FileNotFoundError):
            validate(self.b, ["batch"], frozen, active)
        freeze(
            b / "recovery-update.json",
            {
                "manifest": sha(encoded(manifest)),
                "versions": {"training/flash.py": new},
            },
        )
        binding = validate(self.b, ["batch"], frozen, active)
        self.assertEqual(binding["before"], sha(encoded(frozen)))
        self.assertEqual(binding["after"], sha(encoded(active)))
        for change in (
            {"judge": "other"},
            {"reader": {"code": {"flash.py": "arbitrary"}}},
        ):
            with self.assertRaises(ValueError):
                validate(self.b, ["batch"], frozen, {**active, **change})

    def test_counts(self):
        with (
            patch.object(flash, "project", return_value={}),
            patch.object(flash, "measure", side_effect=ValueError),
        ):
            self.assertEqual(
                flash.original([], [], {"turns": 1, "error_turns": 1})["flash1214"], {}
            )
            with self.assertRaises(ValueError):
                flash.original([], [], {"turns": 1})


if __name__ == "__main__":
    unittest.main()
