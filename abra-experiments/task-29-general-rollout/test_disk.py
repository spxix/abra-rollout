"""Targeted checks of the task's digest evidence and the two dispatch lanes."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from batch import ledger, sha, encoded, freeze, read
from core import controller
from disk_queue import classify
from disk_admission import disk_hold,filter_ready


class Storage(unittest.TestCase):
    def test_generic_pull_error_does_not_hold(self):
        v = dict(pull_started_ms=100, disk_free_bytes=dict(minimum=0))
        self.assertEqual(classify("DinD init failed", v), ("image_pull", None))
        self.assertEqual(
            classify("no space left on device", v), ("image_pull", "platform_enospc")
        )
        v.update(pull_finished_ms=110, guest_disk_free_bytes=dict(minimum=0))
        self.assertEqual(classify("failed", v), ("execution", "guest_zero_free"))

    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.b = b = Path(t.name) / "batch" / "shard"
        self.holds = b.parent.parent / "checks/disk-holds"
        self.s = s = ledger.Sample("feature", "synthetic", 1)
        self.pin = pin = "sha256:" + "a" * 64
        self.rows = {s: dict(backend="dind", image=dict(digest=pin))}
        self.src = b / "checks/disk/proof.json"
        freeze(
            self.src,
            dict(digest=pin, status="await_capacity", signal="platform_enospc"),
        )
        freeze(
            self.holds / (pin[7:] + ".json"),
            dict(
                digest=pin,
                evidence=str(self.src.relative_to(Path(t.name))),
                sha256=sha(self.src.read_bytes()),
            ),
        )
        self.result = b / "checks/deferred" / (sha(encoded(vars(s))) + ".json")

    def blocked(self, kind="answer"):
        return disk_hold(self.b, self.rows, self.s, kind, self.holds)

    def test_scope_and_resume(self):
        self.rows[self.s]["image"]["digest"] = "sha256:" + "b" * 64
        self.assertFalse(self.blocked())
        self.assertFalse(self.result.exists())
        self.rows[self.s]["image"]["digest"] = self.pin
        self.assertTrue(self.blocked())
        self.assertTrue(self.blocked())
        self.assertEqual(read(self.result)["action"], "answer")
        self.assertFalse(list(self.b.glob("runs/*")))
        self.src.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.blocked()

    def test_separate_verify(self):
        self.rows[self.s]["image"]["digest"] = "sha256:" + "b" * 64
        f = self.b / self.s.path
        freeze(f / "answer.json", {"proof": "first"})
        spec = self.b / "verification/task_spec.json"
        freeze(spec, dict(image="registry/other@" + self.pin))
        freeze(f / "verify-ready.json", {spec.name: sha(spec.read_bytes())})
        with patch.object(controller, "input_folder", return_value=spec.parent):
            self.assertTrue(self.blocked("verify"))
        result = read(self.result)
        self.assertEqual(result["action"], "verify_only")
        self.assertEqual(result["answer_sha256"], sha((f / "answer.json").read_bytes()))

    def test_mixed_wave(self):
        from types import SimpleNamespace
        other=ledger.Sample("feature","eligible",1)
        self.rows[other]=dict(backend="dind",image=dict(digest="sha256:"+"b"*64))
        for _ in range(2):
            progress=SimpleNamespace(waiting={"feature":dict.fromkeys(self.rows)},quarantine=set())
            groups,pending=filter_ready(self.b,self.rows,progress,[("feature",list(self.rows),True,False,0)],[],self.holds)
            self.assertEqual(groups,[("feature",[other],True,False,0)])
            self.assertEqual(progress.quarantine,{self.s})
            self.assertEqual(list(progress.waiting["feature"]),[other])
            self.assertEqual(pending,[])
        self.assertFalse(list(self.b.glob("runs/*")))
