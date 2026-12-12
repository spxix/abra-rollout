"""Synthetic Git histories for the model-free image audit."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from guest_gate import ISOLATION_DETAIL, isolation_result


class ImageHistory(unittest.TestCase):
    def test_ancestor_and_clean_history(self):
        for ancestor in (False, True):
            with self.subTest(ancestor=ancestor), tempfile.TemporaryDirectory() as temp:
                d = Path(temp)

                def git(*args):
                    return subprocess.check_output(
                        [
                            "git",
                            "-c",
                            "user.name=test",
                            "-c",
                            "user.email=test@example.invalid",
                            *args,
                        ],
                        cwd=d,
                    )

                git("init", "-q")
                for name in ("solution", "tests"):
                    (d / name).write_text("original baseline text\n")
                if ancestor:
                    (d / "solution").write_text("published implementation here\n")
                    git("add", ".")
                    git("commit", "-qm", "earlier")
                    (d / "solution").write_text("original baseline text\n")
                git("add", ".")
                git("commit", "-qm", "base")
                base = git("rev-parse", "HEAD").decode().strip()
                (d / "isolation-base").write_text(base)
                for name, line in (
                    ("solution", "published implementation here"),
                    ("tests", "published hidden test here"),
                ):
                    (d / name).write_text(line + "\n")
                    (d / ("isolation-" + name)).write_bytes(git("diff", "--", name))
                    git("checkout", "--", name)
                before = git("cat-file", "--batch-all-objects", "--batch-check")
                script = (
                    ISOLATION_DETAIL.replace("/logs/", temp + "/")
                    .replace("/solution/gold.patch", temp + "/gold.patch")
                    .replace("/tests/test.patch", temp + "/test.patch")
                )
                subprocess.run(
                    ["bash", "-c", script],
                    cwd=d,
                    env={**os.environ, "TMPDIR": temp},
                    check=True,
                )
                self.assertEqual(
                    before, git("cat-file", "--batch-all-objects", "--batch-check")
                )
                result = isolation_result(
                    dict(receipt=dict(network="none", command_exit=0)),
                    dict(evidence=(d / "isolation-result").read_bytes()),
                    base,
                )
                self.assertEqual(result["verdict"], "leak" if ancestor else "pass")
                self.assertEqual(result["solution_hits"], int(ancestor))
                self.assertEqual(result["solution_overlap"], int(ancestor))
                self.assertEqual(result["descendants"], 0)


class OracleRecovery(unittest.TestCase):
    def test_only_instance_may_change(self):
        from unittest.mock import patch
        import json
        import round4 as q

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(q, "D", Path(tmp)),
            patch.object(q.live.archive, "inputs", lambda folder, *_: folder),
        ):
            root = q.D / "case-oracle"
            retry = q.D / "case-retry-oracle"

            def put(path, data):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data))

            put(q.D / "data/round4.json", dict(manifest_sha256="sample"))
            put(
                retry / "recovery.json",
                dict(
                    case_sha256="key",
                    manifest_sha256="sample",
                    original=dict(run="first"),
                    archive_sha256="first",
                ),
            )
            put(
                retry / "result.json",
                dict(
                    identity=dict(run="second"),
                    result=dict(score=1),
                    image="image",
                    metrics=dict(model_requests=0),
                ),
            )
            for folder, run in ((root, "first"), (retry, "second")):
                put(folder / "cleanup.json", dict(run=run, state="completed"))
                dest = folder / "runs" / run
                put(
                    dest / (folder.name + ".archive.json"),
                    dict(identity=dict(run=run), archive_sha256=run),
                )
                put(
                    folder / "task_spec.json",
                    dict(instance_id=folder.name, image="image", timeout=10),
                )
                hashes = {
                    "task_spec.json": q.sha((folder / "task_spec.json").read_bytes()),
                    "input": "fixed",
                }
                put(
                    dest / "receipt.json",
                    dict(inputs={folder.name: dict(files=hashes)}),
                )
            self.assertEqual(q.recovered_oracle(root, "key"), retry / "result.json")
            with self.assertRaises(ValueError):
                q.recovered_oracle(root, "different")
            hashes["input"] = "different"
            put(dest / "receipt.json", dict(inputs={retry.name: dict(files=hashes)}))
            with self.assertRaises(ValueError):
                q.recovered_oracle(root, "key")
