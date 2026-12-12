import json, subprocess, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from benchmarks import swe_smith
from core import grade, ledger


class Replay(unittest.TestCase):
    def test_fresh_verifier_preserves_identity_and_never_reuses_solve_initialization(
        self,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = dict(
                execution_env="dind",
                pre_solve={"file": "private.patch"},
                patch_export={"file": "export.sh"},
                image="pinned",
                limits={"cpu": 4},
                allow_internet=False,
            )
            (root / "task_spec.json").write_text(json.dumps(spec))
            s = ledger.Sample("swe_smith", "fixture", 1)
            adapter = SimpleNamespace(
                verify_input=lambda *args: ({}, dict(files={}), 60)
            )
            with (
                patch.object(grade, "input_folder", return_value=root),
                patch.object(grade, "packet", return_value=root / "verify"),
            ):
                grade.verification(root, s, {"backend": "dind"}, adapter, {}, None, {})
            actual = json.loads((root / "verify/inputs/task_spec.json").read_text())
            self.assertNotIn("pre_solve", actual)
            self.assertNotIn("patch_export", actual)
            self.assertEqual(actual["mode"], "verify")
            for key in ("image", "limits", "allow_internet"):
                self.assertEqual(actual[key], spec[key])

    def test_offline_state_and_fresh_test_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("testbed", "tests", "logs"):
                (root / name).mkdir()
            repo = root / "testbed"

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=repo)

            git("init", "-q")
            (repo / "file").write_text("good\n")
            (repo / "check").write_text("cat file\n")
            git("add", ".")
            git(
                "-c",
                "user.name=test",
                "-c",
                "user.email=test@localhost",
                "commit",
                "-qm",
                "fixture",
            )
            (repo / "file").write_text("bad\n")
            fault = git("diff").decode()
            fix = git("diff", "-R")
            ref = dict(
                instance=dict(patch=fault),
                remove=["check"],
                restore=["check"],
                script="bash check\n",
            )
            for control, answer, expected in [
                ("nop", b"", "bad"),
                ("oracle", b"", "good"),
                ("interference", b"", "bad"),
                (None, fix, "good"),
            ]:
                git("reset", "--hard", "HEAD")
                data, v, _ = swe_smith.replay(ref, answer, control=control)
                for name, value in data.items():
                    (root / "tests" / name).write_bytes(value)
                command = v["command"]
                for name in ("testbed", "tests", "logs"):
                    command = command.replace("/" + name, str(root / name))
                subprocess.run(["bash", "-c", command], check=True)
                self.assertEqual((root / "logs/test.log").read_text().strip(), expected)
                self.assertEqual((root / "logs/status").read_text().strip(), "tested")
                if control == "nop":
                    git("reset", "--hard", "HEAD")
                    git("apply", str(root / "logs/initial.patch"))
                    self.assertFalse((repo / "check").exists())
                    self.assertEqual((repo / "file").read_text(), "bad\n")

    def test_invalid_model_patch_is_a_loss_but_missing_grading_evidence_is_unresolved(
        self,
    ):
        for status in (b"empty_patch", b"apply_failed"):
            result = swe_smith.verified_with_reference(
                {"status": status}, {}, {"test.log": "missing"}, {}
            )
            self.assertEqual(result, {"score": 0, "label": status.decode()})
        for status in (b"tested", b"unknown"):
            with self.assertRaises(ValueError):
                swe_smith.verified_with_reference(
                    {"status": status}, {}, {"test.log": "missing"}, {}
                )

    def test_replay_rejects_changed_archived_patch(self):
        with self.assertRaises(ValueError):
            swe_smith.verify_input(
                None,
                "case",
                {"instance": {"instance_id": "case"}},
                {"receipt": {"patch_sha256": "0" * 64}},
                {"model.patch": b"changed"},
            )
