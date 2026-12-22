import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from backends import activity, collect
from core import controller, scheduler, grade
from core.files import read, freeze, encoded
from core.quota import Quota, QuotaPaused, payment_required, EXHAUSTED


class Payment(unittest.TestCase):
    def test_calibration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = {"tenant": "test", "owner": "test"}
            q = Quota(root / "quotas", "teacher", dict(apiKey="fake"))
            state = root / "ses_a/state/rows.jsonl"
            state.parent.mkdir(parents=True)
            for status in (403, 429, 402):
                state.write_bytes(
                    (
                        json.dumps(
                            dict(
                                customType="abra.http.headers", data=dict(status=status)
                            )
                        )
                        + "\n"
                    ).encode()
                )
                r = activity.scan(root, "ses_a", {}, EXHAUSTED)
                terminal = collect.collect(
                    dict(
                        root=tmp,
                        sessionId="ses_a",
                        taskId="run_1",
                        quota_pattern=EXHAUSTED,
                    )
                )
                self.assertEqual(bool(terminal.get("payment_required")), status == 402)
                with patch.object(
                    controller, "ssh", return_value=encoded(dict(ses_a=r))
                ):
                    controller.activity(root, cfg, {"ses_a": "r"}, q)
                self.assertEqual(q.paused(), status == 402)
            self.assertEqual(read(q.path)["stage"], "http_402_check")
            self.assertFalse(
                Quota(root / "quotas", "judge", dict(apiKey="other")).paused()
            )
            sibling = Quota(root / "quotas", "teacher", dict(apiKey="different"))
            self.assertTrue(sibling.paused())
            freeze(root / "next/config.json", cfg)
            freeze(root / "next/manifest.sha256", "m")
            p = dict(config=dict(scheduler=dict(calibration={"text": ["next"]})))
            with (
                patch.object(scheduler, "load", return_value=p),
                patch.object(scheduler.campaign, "job_list", return_value=[]),
                patch.object(scheduler, "dependencies", return_value={"next": []}),
                patch.object(grade, "quota", return_value=sibling),
                patch.object(scheduler, "call") as call,
            ):
                with self.assertRaises(QuotaPaused):
                    scheduler.calibrate(root, None)
                call.assert_not_called()

    def test_http(self):
        for v in (
            "HTTP 402",
            "status: 402",
            '{"statusCode": 402}',
            "POST api/lab/runs: 402 payment_required",
        ):
            self.assertTrue(payment_required(v))
        for v in ("HTTP 403", "HTTP 429", "tokens: 402"):
            self.assertFalse(payment_required(v))
