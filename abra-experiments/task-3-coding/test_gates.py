import base64
import copy
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fc_environment import FCEnvironment
from harbor.environments.factory import EnvironmentFactory
from harbor.models.task.config import EnvironmentConfig as TaskConfig
from harbor.models.trial.config import EnvironmentConfig as RunConfig
from harbor.models.trial.paths import TrialPaths
from regrade import classify
from runtime import PROTECTED, sha
from sync_and_build import REMOTE_PUSH, build, hard51_outcomes, retire


class OfflineGates(unittest.IsolatedAsyncioTestCase):
    async def test_custom_environment(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)

            def environment(tid):
                return EnvironmentFactory.create_environment_from_config(
                    RunConfig(
                        import_path="fc_environment:FCEnvironment",
                        kwargs={"prebuilt_template_id": tid},
                    ),
                    environment_dir=path,
                    environment_name="fixture",
                    session_id="test",
                    trial_paths=TrialPaths(trial_dir=path),
                    task_env_config=TaskConfig(docker_image="fixture"),
                )

            with self.assertRaises(ValueError):
                environment(" ")
            tid = "x" * 20
            env = environment(tid)
            self.assertIsInstance(env, FCEnvironment)
            sb = Mock(sandbox_id="offline")
            sb.files.read = AsyncMock(
                side_effect=["PATH=/bin\0FOO=x\0", "root", "/app"]
            )
            sb.files.write = AsyncMock()
            sb.commands.run = AsyncMock(
                return_value=Mock(stdout="0\n", stderr="", exit_code=0)
            )
            sb.kill = AsyncMock()
            with (
                patch(
                    "fc_environment.AsyncSandbox.create",
                    new_callable=AsyncMock,
                    return_value=sb,
                ) as create,
                patch("fc_environment.secret", return_value="offline"),
            ):
                await env.start()
                self.assertEqual(create.await_args.args, (tid,))
                self.assertEqual(create.await_args.kwargs["api_key"], "offline")
                self.assertEqual(env.image_env["FOO"], "x")
                await env.stop()
                self.assertEqual(
                    json.loads((path / "fc_receipt.json").read_text())["status"],
                    "killed",
                )

    async def test_uncertain_fc_delete_needs_exact_absence(self):
        from e2b.exceptions import SandboxException, SandboxNotFoundException

        env = object.__new__(FCEnvironment)
        sb = Mock()
        env.sandbox = sb
        env._record = Mock()
        sb.kill = AsyncMock(side_effect=SandboxException("503"))
        sb.get_info = AsyncMock(return_value=Mock())
        with patch("asyncio.sleep", new_callable=AsyncMock):
            with self.assertRaises(SandboxException):
                await env.stop()
        env._record.assert_not_called()
        self.assertIs(env.sandbox, sb)
        sb.kill = AsyncMock(side_effect=[SandboxException("503"), True])
        with patch("asyncio.sleep", new_callable=AsyncMock):
            await env.stop()
        self.assertEqual(env.termination_confirmation, "delete_ack")
        env._record.assert_called_once_with("killed")
        self.assertIsNone(env.sandbox)
        env.sandbox = sb
        env._record.reset_mock()
        sb.kill = AsyncMock(side_effect=SandboxException("503"))
        sb.get_info.side_effect = SandboxNotFoundException("404")
        with patch("asyncio.sleep", new_callable=AsyncMock):
            await env.stop()
        self.assertEqual(env.termination_confirmation, "get_404_after_delete_error")
        env._record.assert_called_once_with("killed")
        self.assertIsNone(env.sandbox)

    def test_registry_range_reassembly_and_digest(self):
        from io import BytesIO
        from registry_ranges import stream

        data = b"x" * (8 * 1024 * 1024) + b"tail"
        digest = "sha256:" + sha(data)

        def get_range(_url, start, end, size):
            self.assertEqual(size, len(data))
            return data[start : end + 1]

        with (
            patch("registry_ranges.source_location", return_value="fixture"),
            patch("registry_ranges.fetch_range", side_effect=get_range),
        ):
            out = BytesIO()
            stream(digest, len(data), out)
            self.assertEqual(out.getvalue(), data)
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                stream("sha256:" + "0" * 64, len(data), BytesIO())

    def test_parallel_template_checkpoints(self):
        from contextlib import ExitStack
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as tmp, ExitStack() as mocks:
            root = Path(tmp)
            cases = ["first", "second", "third", "fourth"]
            tags = {}
            for case in cases:
                directory = root / case
                directory.mkdir()
                (directory / "task.toml").write_text(
                    f'[environment]\ndocker_image="ghcr.io/scaleapi/swe-bench_pro-v2:{case}"\n'
                    "cpus=1\nmemory_mb=4096\nstorage_mb=10240\nbuild_timeout_sec=20\n"
                )

            def tag(repo_id, name):
                if name in tags:
                    return {"code": "success", "digest": tags[name]}
                return {"code": "IMAGE_NOT_EXIST", "digest": None}

            def retain_source(digest, instance, auth, **kw):
                self.assertNotIn(instance, tags)
                tags[instance] = digest

            def push(digest, name, layer, auth):
                self.assertNotIn(name, tags)
                tags[name] = "sha256:" + sha(name.encode())

            client = Mock()
            client.tag.side_effect = tag
            client.repository.return_value = "repo"
            client.token.return_value = ("user", "offline")
            template = Mock()
            template.build_in_background.side_effect = lambda obj, name, **kw: (
                SimpleNamespace(
                    template_id="id-" + name,
                    build_id="12345678-abc0-4000-8000-000000000000",
                )
            )
            template.get_build_status.return_value.status.value = "ready"
            mocks.enter_context(
                patch.multiple(
                    "sync_and_build",
                    manifest_path=lambda batch: root / "ledger.json",
                    active_runs=lambda: [],
                    inventory=lambda: {i: {"aliases": []} for i in PROTECTED},
                    ACR=lambda: client,
                    checked_inputs=lambda case: root / case,
                    image_config=lambda ref: (
                        "sha256:" + sha(ref.encode()),
                        "/app",
                        b"capture",
                    ),
                    retain_source=retain_source,
                    push=push,
                    attest_derived=lambda row, *args: {"digest": tags[row["tag"]]},
                    Template=template,
                    fc_options=lambda: {},
                    private_owned_template=lambda row, batch: "confirmed",
                    safe_save=lambda path, value: path.write_text(json.dumps(value)),
                )
            )
            build("mock-batch", cases, workers=4)
            ledger = json.loads((root / "ledger.json").read_text())
            self.assertEqual(ledger["status"], "ready")
            self.assertEqual([r["instance_id"] for r in ledger["items"]], cases)
            self.assertEqual(
                len({r["template_id"] for r in ledger["items"]}), len(cases)
            )
            for row in ledger["items"]:
                self.assertEqual(tags[row["instance_id"]], row["source_digest"])
                self.assertEqual(row["fc_build_tag"], "latest-fce2b-12345678-abc")
                self.assertEqual(
                    row["registry_attestation"]["digest"], tags[row["tag"]]
                )
                self.assertEqual(row["private_confirmed_at"], "confirmed")

    def test_hard51_retry_preserves_first_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch = "hard51-01"
            members = ["fixture-a", "fixture-b"]
            ledger = {
                "items": [{"instance_id": c} for c in members],
                "requested_instances": members,
            }

            def save(path, obj):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(obj))

            def record(name, run, grades, retryable, retry=None):
                folder = root / "runs" / name
                save(
                    folder / "receipt.json",
                    {
                        "run_id": run,
                        "batch_id": batch,
                        "stage": "solve",
                        "accepted": True,
                        "commit": "source",
                        "samples": 1,
                        "outer_retry": retry,
                        "submission": {"cases": [{"id": g["id"]} for g in grades]},
                    },
                )
                save(
                    folder / "platform.json",
                    {"status": "COMPLETED", "cleanup": "completed"},
                )
                save(folder / "grades.json", {"results": grades})
                save(
                    folder / "outer-retry.json",
                    {"run_id": run, "case_ids": retryable},
                )

            first = {
                "id": "case-001",
                "instance_id": members[0],
                "sample": 1,
                "category": "model",
                "score": 0,
                "reason": "length",
            }
            second = {
                "id": "case-002",
                "instance_id": members[1],
                "sample": 1,
                "category": "infrastructure",
                "score": None,
                "reason": "trace_identity",
            }
            record(batch, "run1", [first, second], ["case-002"])
            retry = {
                "index": 1,
                "parent": batch,
                "parent_run_id": "run1",
                "case_ids": ["case-002"],
            }
            record(
                batch + "-infra-1",
                "run2",
                [{**second, "category": "replay", "score": 1, "reason": "verified"}],
                [],
                retry,
            )
            with patch.multiple("sync_and_build", HERE=root, safe_save=save):
                self.assertEqual(hard51_outcomes(ledger, batch), ["run1", "run2"])
                outcomes = json.loads(
                    (root / "batches" / batch / "outcomes.json").read_text()
                )["results"]
                self.assertEqual([r["grade"]["score"] for r in outcomes], [0, 1])
                self.assertEqual([len(r["attempts"]) for r in outcomes], [1, 2])
                record(batch, "run1", [first, second], ["case-001", "case-002"])
                with self.assertRaises(ValueError):
                    hard51_outcomes(ledger, batch)
                record(batch, "run1", [first, second], ["case-002"])
                record(batch + "-infra-1", "run2", [second], ["case-002"], retry)
                last = {
                    **retry,
                    "index": 2,
                    "parent": batch + "-infra-1",
                    "parent_run_id": "run2",
                }
                record(batch + "-infra-2", "run3", [second], ["case-002"], last)
                with self.assertRaises(ValueError):
                    hard51_outcomes(ledger, batch)
                save(
                    root
                    / "runs"
                    / (batch + "-infra-2")
                    / "terminal-infrastructure.json",
                    {"run_id": "run3", "closed_case_ids": ["case-002"]},
                )
                self.assertEqual(
                    hard51_outcomes(ledger, batch), ["run1", "run2", "run3"]
                )

    def test_owned_batch_prior_to_any_delete(self):
        digest = "sha256:" + "a" * 64
        source_digest = "sha256:" + "c" * 64

        def row(i):
            bid = f"{i * 8}-1234-4000-8000-000000000000"
            return dict(
                instance_id="instance_" + i,
                source_digest=source_digest,
                batch_id="fixture",
                template_id="template" + i,
                build_id=bid,
                fc_build_tag=f"latest-fce2b-{i * 8}-123",
                repo_id="r",
                tag="tag" + i,
                tag_before={"code": "IMAGE_NOT_EXIST", "digest": None},
                acr_tag_created_by_batch=True,
                derived_digest=digest,
            )

        live = {t: {"public": True, "build_id": "protected"} for t in PROTECTED}
        for i in ("a", "b"):
            live["template" + i] = {
                "public": False,
                "build_id": f"{i * 8}-1234-4000-8000-000000000000",
            }
        before = sorted(PROTECTED)
        manifest = {
            "batch_id": "fixture",
            "pre_existing_tids": before,
            "items": [row("a"), row("b")],
        }

        def get(rid, name):
            if name.startswith("instance_"):
                return {"code": "success", "digest": source_digest}
            return {"code": "success", "digest": digest}

        for fault in (
            "other batch",
            "missing batch",
            "protected",
            "pre-existing",
            "public",
            "old tag",
            "live template",
            "live tag",
            "live fc tag",
            "wrong build",
            "wrong fc tag",
            "wrong digest",
            "delete retained tag",
            "missing retained tag",
        ):
            with self.subTest(fault=fault):
                m = copy.deepcopy(manifest)
                ls = copy.deepcopy(live)
                refs = set()
                r = m["items"][-1]
                tid = r["template_id"]
                getter = get
                if fault == "other batch":
                    r["batch_id"] = "other"
                if fault == "missing batch":
                    r.pop("batch_id")
                if fault == "protected":
                    r["template_id"] = before[0]
                if fault == "pre-existing":
                    m["pre_existing_tids"].append(tid)
                if fault == "public":
                    ls[tid]["public"] = True
                if fault == "old tag":
                    r.update(
                        acr_tag_created_by_batch=False,
                        tag_before={"code": "success", "digest": digest},
                    )
                if fault == "live template":
                    refs.add(tid)
                if fault == "live tag":
                    refs.add(("r", "tagb"))
                if fault == "live fc tag":
                    refs.add(("r", r["fc_build_tag"]))
                if fault == "wrong build":
                    r["build_id"] = "other"
                if fault == "wrong fc tag":
                    r["fc_build_tag"] = "latest-fce2b-00000000-000"
                if fault == "wrong digest":
                    r["derived_digest"] = "sha256:" + "b" * 64
                if fault == "delete retained tag":
                    r["tag"] = r["instance_id"]
                if fault == "missing retained tag":
                    getter = lambda rid, name: (
                        {"code": "IMAGE_NOT_EXIST", "digest": None}
                        if name == r["instance_id"]
                        else get(rid, name)
                    )
                dt = Mock(return_value=204)
                da = Mock(return_value="success")
                with self.assertRaises(ValueError):
                    retire(m, "fixture", ls, getter, refs, dt, da)
                dt.assert_not_called()
                da.assert_not_called()
        dt = Mock(return_value=204)
        da = Mock(return_value="success")
        retire(manifest, "fixture", live, get, set(), dt, da)
        self.assertEqual((dt.call_count, da.call_count), (2, 4))
        deleted_tags = [c.args[1] for c in da.call_args_list]
        self.assertEqual(
            deleted_tags,
            [
                "taga",
                "latest-fce2b-aaaaaaaa-123",
                "tagb",
                "latest-fce2b-bbbbbbbb-123",
            ],
        )

    def test_retain_source_automatic_resumable_fallback(self):
        from sync_and_build import retain_batch, retain_source

        raw = json.dumps(
            {
                "layers": [
                    {"digest": "sha256:" + "1" * 64, "size": 200 * 1024 * 1024},
                    {"digest": "sha256:" + "2" * 64, "size": 1024},
                ]
            }
        ).encode()
        digest = "sha256:" + sha(raw)
        ssh_calls = []

        def fake_ssh(cmd, payload=b"", timeout=0):
            ssh_calls.append(json.loads(payload.decode()))
            if len(ssh_calls) == 1:
                return json.dumps({"crane_exit": 1, "flags": ["http_401"]}).encode()
            return json.dumps({"crane_exit": 0, "flags": []}).encode()

        uploaded = []

        def fake_upload(src_repo, tgt_repo, layers, get_token, ssh_fn):
            uploaded.append((src_repo, tgt_repo, len(layers)))

        tokens = iter([("u2", "t2"), ("u3", "t3")])
        with (
            patch("sync_and_build.ssh", side_effect=fake_ssh),
            patch("sync_and_build.skopeo", return_value=raw),
            patch(
                "registry_upload.upload_missing_large_layers", side_effect=fake_upload
            ),
        ):
            retain_source(
                digest,
                "task-alpha",
                ("u1", "t1"),
                source="ghcr.io/example/bench",
                repo="spx-sandbox/terminal-bench-2",
                get_token=lambda: next(tokens),
            )
        self.assertEqual(len(ssh_calls), 2)
        self.assertEqual(
            uploaded, [("example/bench", "spx-sandbox/terminal-bench-2", 2)]
        )
        self.assertEqual(ssh_calls[1]["user"], "u2")

        # Verify retain_batch skips already-retained tags and retains new ones.
        store = {"task-old": digest}
        client = Mock()
        client.repository.return_value = "rid-tb2"
        client.token.return_value = ("u", "t")
        client.tag.side_effect = lambda rid, tag: (
            {"code": "success", "digest": store[tag]}
            if tag in store
            else {"code": "IMAGE_NOT_EXIST", "digest": None}
        )
        retained_calls = []

        def fake_retain(d, tag, auth, **kw):
            retained_calls.append((tag, kw["source"], kw["repo"]))
            store[tag] = d

        with (
            patch("sync_and_build.ACR", return_value=client),
            patch("sync_and_build.skopeo", return_value=raw),
            patch("sync_and_build.retain_source", side_effect=fake_retain),
        ):
            retain_batch(
                "ghcr.io/example/bench",
                "spx-sandbox/terminal-bench-2",
                ["task-old", "task-new"],
                workers=2,
            )
        self.assertEqual(
            retained_calls,
            [("task-new", "ghcr.io/example/bench", "spx-sandbox/terminal-bench-2")],
        )

    def test_private_registry_helper(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            script = home / "bin/crane"
            script.parent.mkdir()
            script.write_text("""#!/usr/bin/env python3
import json,os,pathlib,shutil,subprocess
root=pathlib.Path(os.environ['DOCKER_CONFIG'])
h=pathlib.Path(shutil.which('docker-credential-abra'))
for path in [*root.iterdir(),h]:
 assert os.environ['TASK_TOKEN'].encode() not in path.read_bytes()
helper=subprocess.run([h,'get'],input=os.environ['TASK_REGISTRY'],text=True,capture_output=True,check=True)
assert json.loads(helper.stdout)['Secret']==os.environ['TASK_TOKEN']
""")
            script.chmod(0o700)
            payload = dict(
                registry="registry.example",
                user="user",
                token="synthetic-helper-token",
                src="source",
                dst="dest",
                layer=base64.b64encode(b"meta").decode(),
            )
            # Isolate the fake user's home for executable helper discovery.
            result = subprocess.run(
                [sys.executable, "-c", REMOTE_PUSH],
                env={**os.environ, "HOME": str(home)},
                input=json.dumps(payload),
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0)
            self.assertEqual(list(home.iterdir()), [script.parent])

    def test_replay_classification(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "verifier").mkdir()
            (p / "agent").mkdir()
            patchfile = p / "model.patch"
            patchfile.write_bytes(b"nonempty")

            def put(name, obj):
                (p / name).write_text(json.dumps(obj))

            receipt = dict(
                export_ok=True,
                patch_bytes=8,
                prompt_sha256="prompt",
                patch_sha256=sha(b"nonempty"),
                stop_reason="aborted",
                budget_exhausted=True,
            )
            put("result.json", dict(task_name="source/case", exception_info=None))
            put(
                "agent/replay.json", dict(task="case", patch=str(patchfile), apply_rc=0)
            )
            put(
                "verifier/output.json",
                {"tests": [{"name": "test_csv", "status": "PASSED"}]},
            )
            (p / "verifier/reward.txt").write_text("1")
            grade = lambda: classify(receipt, patchfile, "prompt", "case", p)
            self.assertEqual(grade(), ("replay", 1, "budget"))
            receipt.update(stop_reason="toolUse")
            self.assertEqual(grade(), ("replay", 1, "budget"))
            for kind in ("length", "max_tokens"):
                receipt.update(stop_reason=kind, budget_exhausted=True)
                self.assertEqual(grade(), ("model", 0, "length"))
            receipt.update(stop_reason="stop")
            put(
                "agent/replay.json",
                dict(task="case", patch=str(patchfile), apply_rc=False),
            )
            self.assertEqual(grade()[0], "infrastructure")
            put(
                "agent/replay.json", dict(task="case", patch=str(patchfile), apply_rc=1)
            )
            self.assertEqual(grade(), ("model", 0, "apply_failed"))
            put(
                "agent/replay.json", dict(task="case", patch=str(patchfile), apply_rc=0)
            )
            put("verifier/output.json", {"tests": []})
            (p / "verifier/reward.txt").write_text("0")
            self.assertEqual(grade()[0], "infrastructure")
            self.assertEqual(
                classify(
                    receipt,
                    patchfile,
                    "prompt",
                    "case",
                    p,
                    collection_cause="verified_model_patch",
                )[:2],
                ("model", 0),
            )
            receipt["patch_bytes"] = 0
            receipt["patch_sha256"] = sha(b"")
            patchfile.write_bytes(b"")
            self.assertEqual(grade(), ("model", 0, "empty_patch"))


if __name__ == "__main__":
    unittest.main()
