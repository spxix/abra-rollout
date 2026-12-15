"""Synthetic load and cache tests. No credentials, external service or trajectory access."""

import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import batches
import pending
import screen
from core.files import freeze, read
from core.quota import QuotaPaused
from training import review


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.checks = Path(tmp.name) / "checks"
        self.cfg = dict(
            initial=2,
            probe=4,
            window=4,
            view_batch=2,
            baseline_rps={"screen": 0, "a": 0, "b": 0},
        )
        freeze(self.checks / "review-workers.json", dict(config=self.cfg))

    def test_refill_behind_straggler_and_stable_order(self):
        later = threading.Event()

        def work(n):
            if n == 0:
                self.assertTrue(later.wait(5))
            elif n == 2:
                later.set()
            return n

        self.assertEqual(
            review.dispatch(self.checks, "a", [[0, 1], [2, 3]], work, lambda: False),
            list(range(4)),
        )

    def test_pause_blocks_refill(self):
        halted = threading.Event()
        calls = []

        def work(n):
            calls.append(n)
            halted.set()

        with self.assertRaises(QuotaPaused):
            review.dispatch(self.checks, "a", [range(50)], work, halted.is_set)
        self.assertLessEqual(len(calls), 2)
        self.assertGreater(len(calls), 0)

    def test_throughput_limits_and_reversion(self):
        r = review.metrics([(0, 1, "ok"), (0, 1, "ok"), (1, 2, "ok"), (1, 2, "ok")])
        self.assertEqual(
            (r["peak"], r["mean_active"], r["ok_per_second"], r["p95_seconds"]),
            (2, 2, 2, 1),
        )
        self.assertEqual(review.adjust(self.cfg, "a", 2, None, r), (4, 2))
        self.assertEqual(review.adjust(self.cfg, "a", 4, 2, r), (2, False))
        self.assertEqual(review.adjust(self.cfg, "a", 2, False, r), (2, False))
        self.cfg["baseline_rps"]["a"] = 3
        self.assertEqual(review.adjust(self.cfg, "a", 2, None, r), (2, None))
        limited = review.metrics([(1, 3, "429"), (2, 4, "http429")])
        self.assertEqual(limited["limited"], 2)
        self.assertEqual(review.adjust(self.cfg, "a", 4, 2, limited), (2, False))
        self.assertEqual(review.adjust(self.cfg, "a", 2, None, limited), (2, False))
        bad = self.checks / "bad"
        freeze(bad / "review-workers.json", dict(config=dict(self.cfg, initial=5)))
        with self.assertRaises(ValueError):
            review.settings(bad)

    def test_single_turn_with_displayed_offset_needs_exact_bytes(self):
        obj = dict(
            turns=1,
            evidence=[
                [1, "thinking@0", ""],
                [1, "thinking@24000", ""],
                [1, "answer", ""],
            ],
        )
        d = dict(
            input_sha256="h",
            accepted=False,
            turns=1,
            category="GAME",
            grounds="dominant",
            types=["int", "int"],
            bounds=[1, None],
            response=batches.sha(b'["GAME","dominant",1,24000]'),
        )
        self.assertEqual(
            pending.offset_turns(obj, d, "h"), (["GAME", "dominant", 1, 1], [1, 24000])
        )
        with self.assertRaises(ValueError):
            pending.offset_turns(dict(obj, turns=2), dict(d, turns=2), "h")
        with self.assertRaises(ValueError):
            pending.offset_turns(
                obj, dict(d, response=batches.sha(b'["GAME","dominant",1,24001]')), "h"
            )

    def test_close_three_timeouts_before_transport_recovery(self):
        events = [
            dict(
                attempt=i,
                uuid=str(i),
                started=200 * i,
                ended=200 * i + 180.25,
                status=status,
                input_sha256="digest",
            )
            for i in range(3)
            for status in ("start", "TimeoutError")
        ]
        self.assertEqual(pending.timeout_receipts(events, "digest"), ["0", "1", "2"])
        for tail in [
            dict(status="ok"),
            dict(input_sha256="other"),
            dict(uuid="1"),
            dict(ended=401),
        ]:
            with self.assertRaises(ValueError):
                pending.timeout_receipts(
                    events[:-1] + [dict(events[-1], **tail)], "digest"
                )
        for rows in [events[:-1], events + events[:2]]:
            with self.assertRaises(ValueError):
                pending.timeout_receipts(rows, "digest")

    def test_timeout_preserves_wire_and_restores_original(self):
        for client in (screen.post, screen.blind):
            request = object()
            lib = client.urllib
            with patch.object(lib.request, "build_opener") as builder:
                with pending.review_client(client, 960):
                    client.urllib.request.build_opener().open(request, timeout=180)
                builder.return_value.open.assert_called_once_with(request, timeout=960)
            self.assertIs(client.urllib, lib)

    def test_trial_prefill_no_transport_on_replay(self):
        row = dict(
            sample_sha256="sample",
            teacher="teacher",
            projection_sha256="projection",
            n=1,
        )
        gate = dict(meta=15, credential=False, all_unseen_404=[])
        parts = {m: ["example"] * 12 for m in screen.post.PROMPTS}
        version = dict(judge=dict(model="model"))
        features = dict(gate, projection="projection", views=parts)

        def fetch(folder, judge, body, mode):
            record = dict(status="ok", labels="N" * 12)
            freeze(
                folder / "attempts" / (mode + ".start"),
                dict(request=batches.sha(body), time=time.time()),
            )
            freeze(folder / "attempts" / (mode + ".end"), record)
            return record

        with (
            patch.object(pending.training, "run", return_value=[features]),
            patch.object(
                pending.grade,
                "quota",
                return_value=SimpleNamespace(paused=lambda: False),
            ),
            patch.object(screen.post, "fetch", side_effect=fetch) as mock,
        ):
            for _ in range(2):
                pending.fill_trial(
                    self.checks.parent, "fill", version, [row], [dict(gate=gate)]
                )
            self.assertEqual(mock.call_count, 3)
            self.assertEqual(
                review.summarize(self.checks)["screen"]["overall"]["ok"], 3
            )
            parts["a"][0] = "changed"
            folder = self.checks / "trial" / batches.series.VERSION
            with self.assertRaises(ValueError):
                screen.post.classify(folder, version, row, "a", parts["a"], True)
            self.assertEqual(mock.call_count, 3)

    def test_only_verified_conflicts_without_a_second_request(self):
        folder = self.checks / "blind"
        trial = self.checks / "trial" / pending.VERSION
        rows = [
            dict(n=i, sample_sha256=str(i), projection_sha256=str(i), teacher="t")
            for i in range(1, 6)
        ]
        actions = [
            dict(action="KEEP" if i == 1 else "DROP", sample_sha256=str(i))
            for i in range(1, 6)
        ]
        freeze(trial / "decisions.json", actions)
        freeze(trial / "decisions.sha256", batches.digest(trial / "decisions.json"))
        freeze(self.checks / "source/summary.json", {})
        freeze(
            folder / "protocol.json",
            dict(
                policy={},
                judge=screen.blind.JUDGE,
                source=batches.digest(self.checks / "source/summary.json"),
            ),
        )
        signals = [
            dict(sample=str(i), gate=dict(credential=i == 5), signals=i)
            for i in range(1, 6)
        ]
        obj = dict(turns=1)
        rec = dict(
            input_sha256=screen.request_sha(obj, "a"),
            status="ok",
            result=["KEEP", "none", 0, 0],
        )
        previous = {(i, "a"): [rec] for i in (1, 2, 4)}
        previous[4, "b"] = [dict(status="start")]
        with (
            patch.object(pending, "policy", return_value={}),
            patch.object(screen.blind, "setup"),
            patch.object(screen.blind, "OUT", folder),
            patch.object(
                screen.blind,
                "quota",
                SimpleNamespace(paused=lambda: False),
                create=True,
            ),
            patch.object(screen.audit, "remote", return_value=[dict(a=[])]),
            patch.object(screen.blind, "evidence", return_value=obj),
            patch.object(screen.blind, "infer", return_value=rec["result"]) as infer,
        ):
            pending.fill_missing(self.checks.parent, rows, signals, previous, "b")
            infer.assert_called_once_with(obj, "b", 2)
            self.assertFalse((folder / "b.json").exists())
            rec["input_sha256"] = "mismatch"
            with self.assertRaises(ValueError):
                pending.fill_missing(self.checks.parent, rows, signals, previous, "b")
            self.assertEqual(infer.call_count, 1)

    def test_blind_inputs_cache_and_concurrency(self):
        folder = self.checks / "blind"
        freeze(folder / "protocol.json", dict(policy="test"))
        rows = [
            dict(n=i, sample_sha256=str(i), teacher="t", projection_sha256=str(i))
            for i in range(1, 25)
        ]
        signals = [
            dict(sample=r["sample_sha256"], gate=dict(credential=False), signals=r["n"])
            for r in rows
        ]
        data = lambda n, *_: dict(
            turns=n, seen_thought_chars=1, thought_chars_after_redaction=1
        )
        later = threading.Event()

        def infer(obj, mode, seq):
            started = time.time()
            if seq == 1:
                self.assertTrue(later.wait(5))
            if seq == 3:
                later.set()
            rec = dict(
                seq=seq,
                mode=mode,
                status="ok",
                input_sha256=screen.request_sha(obj, mode),
                result=["KEEP", "none", 0, 0],
                started=started,
                ended=time.time(),
            )
            screen.blind.record(rec)
            return rec["result"]

        with (
            patch.object(screen.blind, "setup"),
            patch.object(screen.blind, "OUT", folder),
            patch.object(screen.blind, "log", folder / "votes.jsonl", create=True),
            patch.object(
                screen.blind,
                "quota",
                SimpleNamespace(paused=lambda: False),
                create=True,
            ),
            patch.object(
                screen.audit,
                "remote",
                side_effect=lambda group, mode: [dict(a=[]) for _ in group],
            ),
            patch.object(screen.blind, "evidence", side_effect=data),
            patch.object(screen.blind, "infer", side_effect=infer) as calls,
        ):
            for _ in range(2):
                result = screen.review_batch(folder, rows, signals, "a")
                self.assertEqual(list(result), list(range(1, 25)))
            self.assertEqual(calls.call_count, 24)
            self.assertEqual(list(result.values()), read(folder / "a.json"))
            self.assertEqual(
                review.summarize(self.checks)["blind"]["overall"]["ok"], 24
            )
            with patch.object(screen.blind, "evidence", return_value=data(52)):
                with self.assertRaises(ValueError):
                    screen.review_batch(folder, rows, signals, "a")
            self.assertEqual(calls.call_count, 24)
