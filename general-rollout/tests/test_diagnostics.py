import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from backends.collect import waits
from core import diagnostics as d, ledger
from core.files import freeze, read
from core.prepare import BASE


class Diagnostics(unittest.TestCase):
    def test_extended_solve_only_counts_timed_new_answers(self):
        from unittest.mock import patch

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("core.archive.PRIVATE", Path(tmp)),
        ):
            root = Path(tmp) / "ledger"
            samples = {}
            for i, (elapsed, score) in enumerate(
                [(600000, 1), (600001, 0), (620000, 1), (700000, None), (None, 1)], 1
            ):
                sample = ledger.Sample("tmax", "test", i)
                samples[sample] = dict(backend="dind", previous_timeout_sec=600)
                identity = dict(run="r", session="s", task="t", layout="session")
                proof = dict(
                    identity=identity,
                    timing=dict(runMs=3000000),
                    observation=dict(
                        initialization_finished_ms=20000
                        if elapsed is not None
                        else None,
                        receipt=dict(
                            started_ms=1000, answer_finished_ms=20000 + (elapsed or 0)
                        ),
                    ),
                )
                ledger.record_answer(root, sample, identity, proof, "stop")
                if score is not None:
                    ledger.record_score(root, sample, dict(score=score))
            samples[ledger.Sample("tmax", "pending", 1)] = dict(
                previous_timeout_sec=600
            )
            samples[ledger.Sample("tmax", "old", 1)] = {}
            rows = d.collect(root, samples, {"tmax": ["score"]})
            stats = d.summarize(rows)["tmax"]["solve_extension"]
            self.assertEqual(
                (stats["planned"], stats["missing_time"], stats["exceeded"]), (6, 2, 3)
            )
            self.assertEqual(stats["exceeded_share_measured"], 0.75)
            self.assertEqual(stats["exceeded_share_planned_lower_bound"], 0.5)
            self.assertEqual(stats["exceeded_mean_score"], 0.5)
            self.assertEqual(stats["exceeded_missing_score"], 1)
            self.assertAlmostEqual(stats["extra_sec"]["total"], 120.001)
            self.assertIsNone(
                d.extension_summary([rows[-2]])["exceeded_share_measured"]
            )
            self.assertNotIn("solve_extension", rows[-1])

    def test_headers_and_interruption(self):
        def event(tag, sec):
            return {
                "customType": "abra." + tag,
                "timestamp": f"1970-01-01T00:00:{sec:02d}Z",
            }

        rows = [
            event("request", 1),
            event("http", 2),
            event("http", 3),
            event("request", 4),
            {"message": {"role": "assistant"}, "timestamp": "1970-01-01T00:00:05Z"},
            event("request", 6),
        ]
        self.assertEqual(
            waits(rows, 66000),
            [[1000, 1000, False], [4000, 1000, True], [6000, 60000, True]],
        )

    def test_missing_and_overlapping(self):
        def row(i, score, expired, wait):
            return d.observation(
                ledger.Sample("deepswe", "a", i),
                dict(score=score, label="tests_timeout" if expired else "correct"),
                ["score"],
                dict(budget_exhausted=expired),
                dict(calls=2, firstByteMs=80000),
                None,
                wait,
            )

        old = [row(1, 1, False, None), row(2, 0, True, None)]
        new = [row(1, 0, True, [[0, 60000, True]]), row(2, 1, False, None)]
        group = d.summarize(new, old)["deepswe"]
        flags = group["anomalies"]
        self.assertEqual(flags["long_wait"]["missing"], 1)
        self.assertIsNone(flags["long_wait"]["comparison"]["change_pp"])
        self.assertEqual(flags["tests_timeout"]["count"], 1)
        self.assertEqual(flags["long_wait"]["seconds"]["interrupted_wait"]["p95"], 60)
        c = flags["budget_exhausted"]["comparison"]
        self.assertEqual(c["change_pp"], 0)
        self.assertEqual(c["current_affected"]["score"]["delta"], -1)
        self.assertEqual(c["previous_affected"]["score"]["delta"], 1)
        self.assertEqual(c["either_affected"]["score"]["n"], 2)
        with self.assertRaises(ValueError):
            d.summarize(new, old + old)

    def test_judge_overlap_and_recovered_transport(self):
        import os
        from unittest.mock import patch
        from core.archive import packet

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("core.archive.PRIVATE", Path(tmp)),
        ):
            root = Path(tmp) / "ledger"
            sample = ledger.Sample("aa", "test", 1)
            identity = dict(run="r", session="s", task="t", layout="session")
            proof = dict(
                identity=identity,
                observation=dict(
                    receipt=dict(started_ms=15000, answer_finished_ms=35000),
                    waits_ms=[[15000, 10000, False]],
                ),
            )
            ledger.record_answer(root, sample, identity, proof, "stop")
            ledger.record_score(root, sample, dict(label="B", score=-1))
            folder = packet(root, sample, "judge")
            for suffix, stamp, body in [
                ("0.request", 10, {}),
                ("0.json", 20, {"http": 504}),
                ("1.request", 21, {}),
                ("1.json", 25, {"finish": "stop"}),
            ]:
                path = folder / suffix
                freeze(path, body)
                os.utime(path, (stamp, stamp))
            rows = d.collect(root, {sample: {"backend": "local"}}, {"aa": ["score"]})
            report = d.summarize(rows)["aa"]
            self.assertEqual(report["judge_clients_at_first"]["p50"], 1)
            self.assertEqual(report["wait_share_of_answer"], 0.5)
            self.assertEqual(report["anomalies"]["judge_transport"]["count"], 1)
            self.assertEqual(report["anomalies"]["judge_failed"]["count"], 0)
            self.assertEqual(report["seconds"]["judge_request"]["total"], 14)

    def test_default_report_offline_and_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            freeze(root / "config.json", {})
            freeze(root / "schedule.json", dict(order=["aa"], samples_per_case=2))
            ledger.check(root, BASE, [], {"aa": {"x": {"backend": "local"}}})
            a, b = ledger.manifest(root, BASE)
            identity = dict(run="r", session="s", task="t", layout="session")
            proof = dict(
                identity=identity,
                observation=dict(
                    receipt=dict(budget_exhausted=False, step_limit_reached=False),
                    waits_ms=[[0, 60000, False]],
                ),
            )
            ledger.record_answer(root, a, identity, proof, "length")
            ledger.record_score(root, a, dict(label="length", score=0))
            freeze(
                root / "incidents" / "failure.json",
                dict(stage="grade", target=str(b.path), error="JudgeExhausted"),
            )
            freeze(
                root / "runs/r/receipt.json",
                dict(kind="verify", inputs={"x": dict(sample=vars(a))}),
            )
            freeze(root / "runs/r/x.released.json", dict(id="x"))
            cmd = [sys.executable, "-B", str(BASE / "rollout"), "report", str(root)]
            report = json.loads(subprocess.check_output(cmd))
            self.assertIsNone(report["groups"]["aa"]["percent"])
            flags = report["diagnostics"]["aa"]["anomalies"]
            self.assertEqual(flags["judge_failed"]["count"], 1)
            self.assertEqual(flags["length"]["missing"], 1)
            self.assertEqual(flags["verification_environment"]["count"], 1)
            self.assertEqual(flags["long_wait"]["count"], 1)
            second = json.loads(
                subprocess.check_output(
                    cmd + ["--baseline", str(root / "report-samples.json")]
                )
            )
            self.assertEqual(second["groups"], report["groups"])
            self.assertEqual(second["baseline_sha256"], report["samples_sha256"])
            self.assertEqual(
                read(root / "report.json")["diagnostics"]["aa"]["matched"], 2
            )
