import tempfile, time, threading, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import dispatch, units, judge_slots, reconcile
from core.files import encoded, sha
from core.ledger import Sample


class Direct(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_no_pilot_and_no_duplicate_after_resume(self):
        groups = {
            b: [Sample(b, str(i), 1) for i in range(n)]
            for b, n in [("deep", 113), ("office", 133)]
        }
        progress = SimpleNamespace(
            waiting={k: set(v) for k, v in groups.items()}, quarantine=set(), scores={}
        )

        def choose(direct=None):
            kw = {} if direct is None else {"direct": direct}
            ready, status = units.candidates(
                self.root, groups, progress, set(), **kw
            )
            return dispatch.allocate(ready, 128)

        self.assertEqual([len(v) for k, v in choose(False)], [1, 1])
        first = choose()
        self.assertEqual([len(v) for k, v in first], [113, 15])
        for k, v in first:
            progress.waiting[k].difference_update(v)
        self.assertEqual(choose(True), [("office", groups["office"][15:])])
        self.assertFalse(list(self.root.rglob("pilot.json")))

    def test_cancellation_rejects_delivery_or_unconfirmed_cleanup(self):
        receipt = dict(kind="answer", run_id="run")
        case = dict(id="case", sessionId="s", taskId="t", state="canceled")
        e = dict(id="case", run="run")
        status = dict(
            runId="run",
            status="CANCELED",
            cleanup=dict(state="completed"),
            result=[case],
        )
        phase = dict(case, delivery=False, cancelled=True)
        proof = dict(
            e,
            receipt=sha(encoded(receipt)),
            intent="proof",
            stalled=True,
            all_unfinished_stalled=True,
            before=phase,
            after=phase,
        )
        reconcile.validate_cancellation(e, receipt, status, proof)
        for change in [
            dict(after=dict(phase, delivery=True)),
            dict(before=dict(phase, taskId="other")),
            dict(all_unfinished_stalled=False),
            dict(receipt="bad"),
        ]:
            with self.assertRaises(ValueError):
                reconcile.validate_cancellation(
                    e, receipt, status, dict(proof, **change)
                )
        status["cleanup"]["state"] = "running"
        with self.assertRaises(ValueError):
            reconcile.validate_cancellation(e, receipt, status, proof)

    def test_shared_budget_and_identity(self):
        cfg = dict(shared_workers=8, endpoint_sha256=sha(b"correct"), model="original")
        lock = threading.Lock()
        occupied = peak = 0

        def work(i):
            nonlocal occupied, peak
            with judge_slots.slot(self.root, cfg, archived=i % 2):
                with lock:
                    occupied += 1
                    peak = max(occupied, peak)
                time.sleep(0.05)
                with lock:
                    occupied -= 1

        with patch.object(
            judge_slots,
            "provider",
            return_value=dict(baseUrl="correct", models=[dict(id="original")]),
        ):
            with ThreadPoolExecutor(16) as pool:
                list(pool.map(work, range(16)))
        self.assertLessEqual(peak, 8)
        with patch.object(
            judge_slots,
            "provider",
            return_value=dict(baseUrl="correct", models=[dict(id="tuned")]),
        ):
            with self.assertRaises(ValueError):
                work(1)
        self.assertTrue((self.root / "identity-error").exists())
