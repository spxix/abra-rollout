import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from benchmarks import ultraterminal as ultra
from core.files import sha


class SeparateVerifier(unittest.TestCase):
    def test_archive_bound_material_and_hidden_replay(self):
        cfg = b"""
[environment]
docker_image="fixture"
workdir="/testbed"
allow_internet=false
healthcheck.command="true"
[agent]
timeout_sec=60
[verifier]
timeout_sec=25
environment_mode="separate"
artifact_paths=["/logs/artifacts/agent.diff"]
user="root"
"""
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(ultra, "TASK", Path(tmp)),
        ):
            path = Path(tmp) / "data/ultra/case.tar"
            path.parent.mkdir(parents=True)
            with tarfile.open(path, "w") as a:
                for name, raw in {
                    "task.toml": cfg,
                    "instruction.md": b"work\r\n",
                    "environment/setup/export_agent_diff.sh": b"export",
                    "tests/test.sh": b"hidden",
                    "solution/solve.sh": b"reference",
                }.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(raw)
                    info.mode = 0o751
                    a.addfile(info, io.BytesIO(raw))
            h = sha(path.read_bytes())
            case = dict(source_sha256=sha(b"fixture"), image_cwd="/")
            files, spec, _ = ultra.material("case", h, case)
            self.assertEqual(
                files, {"instruction.md": b"work\r\n", "export.sh": b"export"}
            )
            self.assertEqual(spec["patch_export"]["sha256"], sha(files["export.sh"]))
            self.assertFalse(spec["allow_internet"])
            data, v, timeout = ultra.replay("case", h, b"diff")
            self.assertEqual(timeout, 25)
            self.assertEqual(set(data.values()), {b"hidden", b"diff"})
            self.assertEqual(
                v["files"]["model.patch"]["path"], "/logs/artifacts/agent.diff"
            )
            self.assertIn("chmod 751", v["command"])
            with self.assertRaises(ValueError):
                ultra.material("case", sha(b"other"), case)
            with self.assertRaises(ValueError):
                ultra.material("case", h, dict(case, source_sha256=sha(b"other")))
            with self.assertRaises(ValueError):
                ultra.verify_input(
                    None,
                    "case",
                    dict(id="case", archive_sha256=h),
                    dict(receipt=dict(patch_sha256=sha(b"other"))),
                    {"model.patch": b"diff"},
                )

    def test_binary_reward_and_missing_artifact(self):
        def result(reward, code, answer):
            return ultra.verified(
                dict(reward=reward, exit=code), {"model.patch": answer}, {}
            )

        self.assertEqual(result(b"1.0", b"0", b"diff")["score"], 1)
        self.assertEqual(result(b"0", b"1", b"")["label"], "empty_patch")
        for args in [
            (b"nan", b"0", b"diff"),
            (b"1", b"1", b"diff"),
            (b"1", b"0", b""),
            (b"0", b"127", b"diff"),
        ]:
            with self.assertRaises(ValueError):
                result(*args)
