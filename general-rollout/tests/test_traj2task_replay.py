"""Offline regression checks for the archived Traj2Task incident paths."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from benchmarks.traj2task import replay
from core import decisions
from core.files import encoded, freeze, sha
from core.ledger import Sample
from training.reader import fingerprint


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sample = Sample("traj2task", "fixture", 1)
        packet = patch.object(
            replay.archive, "packet", return_value=self.root / "packet"
        )
        packet.start()
        self.addCleanup(packet.stop)

    def test_filtered_requires_matching_empty_patch_and_failed_reward(self):
        def adjudicate(patch_bytes=b"", reward=b"0", **overrides):
            receipt = {
                "execution_env": "dind",
                "kill_ok": True,
                "archive_verified": True,
                "export_ok": True,
                "post_verify_status": "passed_transport",
                "command_exit": 0,
                "patch_sha256": sha(patch_bytes),
                "verifier_files": {"reward.txt": sha(reward)},
            }
            return replay.filtered(
                {"receipt": receipt | overrides, "ready_matches": False},
                {"model.patch": patch_bytes, "reward.txt": reward},
                {"platform": "failed", "stop": "error"},
                ["content_filter"],
                {"trace": {"error_turns": 1}},
            )

        result, detail = adjudicate()
        self.assertEqual((result["score"], detail["additional_generation"]), (0, 0))
        for changed in (
            {"patch_bytes": b"change"},
            {"reward": b"1"},
            {"patch_sha256": "changed"},
            {"kill_ok": False},
            {"command_exit": 124},
            {"post_verify_status": "unresolved"},
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                adjudicate(**changed)

    def test_pending_requires_settlement_identity_cleanup_and_absent_patch(self):
        run = self.root / "runs/r"
        origin = {"session": "ses", "task": "t", "execution": "exe"}
        freeze(
            run / "receipt.json",
            {
                "run_id": "r",
                "kind": "answer",
                "inputs": {"c": {"backend": "dind", "sample": vars(self.sample)}},
            },
        )
        freeze(run / "settled.json", {})
        freeze(run / "c.origin.json", origin | {"run": "r"})
        path = self.root / "packet/r/archive.json"
        path.parent.mkdir(parents=True)
        incident = {"key": ["archive", "r/c", "traj2task"], "target": "r/c"}
        receipt = {
            "execution_env": "dind",
            "status": "finished",
            "kill_ok": True,
            "cleanup": "kill_acknowledged",
            "required_artifact": "model.patch",
            "export_ok": False,
            "archive_verified": False,
            "post_verify_status": "unresolved",
            "export_attempts": [{"step": "stat", "reason": "invalid_size"}],
        }

        def inspect(**changes):
            path.write_bytes(
                encoded(
                    {
                        "receipt": receipt | changes,
                        "source": origin | {"verified": True},
                    }
                )
            )
            return replay.missing_export(self.root, self.sample, incident)

        self.assertEqual(inspect()["issue"], "patch_export_invalid_size")
        for changes in (
            {"kill_ok": False},
            {"cleanup": "pending"},
            {"export_attempts": []},
            {"verifier_files": {"reward.txt": "hash"}},
            {"archive_verified": True},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                inspect(**changes)
        (path.parent / "files").mkdir()
        (path.parent / "files/model.patch").write_bytes(b"")
        with self.assertRaises(ValueError):
            inspect()
        (path.parent / "files/model.patch").unlink()
        (run / "settled.json").unlink()
        with self.assertRaises(ValueError):
            inspect()

    def test_error_turn_is_excluded_even_after_successful_retry(self):
        record = {"assistants": [{"stopReason": "error"}, {"stopReason": "stop"}]}
        freeze(self.root / "packet/r/archive.json", record)
        freeze(
            self.root / self.sample.path / "answer.json",
            {
                "artifacts": {
                    "archive_sha256": sha(encoded(record)),
                    "identity": {"run": "r"},
                }
            },
        )
        src = {"verified": True}
        info = {
            "trace": {"turns": 2, "missing": 1, "unpaired": 0, "error_turns": 1},
            "adjacent": 1,
            "source": fingerprint(src),
        }
        with (
            patch.object(replay.analysis_host, "ssh") as fetch,
            patch("training.bundle", return_value="fake"),
        ):

            def get():
                fetch.return_value = json.dumps(info).encode()
                return dict(replay.interrupted(self.root, {self.sample: src}))[
                    self.sample
                ]

            row = get()
            self.assertEqual(row["flash1214"], {})
            stages = decisions.select(
                row
                | {
                    "score": 1,
                    "complete": True,
                    "archive_verified": True,
                    "replay_verified": True,
                }
            )
            self.assertTrue(stages["full_score"])
            self.assertFalse(stages["complete"])
            info["trace"]["error_turns"] = 0
            with self.assertRaises(ValueError):
                get()
            info["trace"]["error_turns"] = 1
            info["source"] = "different"
            with self.assertRaises(ValueError):
                get()
