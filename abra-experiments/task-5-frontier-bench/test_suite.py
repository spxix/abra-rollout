"""Independent runner regressions. No submission, cleanup or model traffic."""

import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import suite as s
import workflow


class SuiteTests(unittest.TestCase):
    def test_rotation_resume_waits_for_revocation_without_another_reset(self):
        import closeout as c

        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            root = Path(tmp)
            for attr, path in dict(
                LEDGER=root, PRIVATE=root, KEY=root / "key", PRIOR=root / "prior"
            ).items():
                stack.enter_context(patch.object(c, attr, path))
            c.KEY.write_bytes(b"old")
            c.KEY.chmod(0o600)
            (root / "rotation.previous").write_bytes(b"old")
            s.save(c.PRIOR, {})
            s.save(root / "receipt.json", {})
            control = stack.enter_context(
                patch.object(c, "control", return_value=(b"new", "request"))
            )
            old_codes = iter([200, 401])
            stack.enter_context(
                patch.object(
                    c,
                    "status",
                    side_effect=lambda k: 200 if k == b"new" else next(old_codes),
                )
            )
            stack.enter_context(patch("time.sleep"))
            inventory = stack.enter_context(patch.object(c, "inventory_check"))
            c.rotate()
            c.rotate()
            inventory.assert_not_called()
            self.assertEqual(
                [x.args[0] for x in control.call_args_list], ["DescribeApiKey"] * 2
            )
            self.assertEqual(c.KEY.read_bytes().strip(), b"new")
            self.assertEqual(c.KEY.stat().st_mode & 0o777, 0o600)
            self.assertEqual(s.read(root / "verified.json")["old_status"], 401)
            self.assertFalse((root / "rotation.previous").exists())

    def test_required_export_rates_exclude_optional_diagnostics(self):
        ok = dict(
            required_file="model.patch",
            termination_http=404,
            outcome="verified",
            archive_verified=True,
            recovery_attempts=[],
            export_attempts=[
                dict(artifact="model.patch", attempt=1, outcome="ok"),
                dict(artifact="worktree.patch", attempt=2, outcome="failed"),
            ],
        )
        recovered = dict(ok, archive_verified=False, recovery_attempts=[{}])
        lost = dict(recovered, outcome="lost")
        stats = s.exports.rates([ok, recovered, lost])
        self.assertEqual(
            [stats[k]["rate"] for k in ("first", "recovery", "final")],
            [1 / 3, 1 / 2, 2 / 3],
        )
        self.assertIsNone(s.exports.rates([ok])["recovery"]["rate"])

    def test_export_expiry_waits_for_ownership_and_404(self):
        import exports as e

        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            root = Path(tmp)
            spec = root / "c/inputs/task_spec.json"
            s.save(spec, dict(template_id="template", prompt_sha256="prompt"))
            record = dict(
                run_id="run",
                image="image",
                inputs={"c": {"task_spec.json": s.sha(spec.read_bytes())}},
            )
            row = dict(
                id="c", sessionId="session", taskId="task", sample=1, image="image"
            )
            receipt = dict(
                instance_id="c",
                template_id="template",
                prompt_sha256="prompt",
                status="finished",
                answer_finished_ms=1,
                required_artifact="model.patch",
                sandbox_id="sandbox",
                export_ok=False,
                archive_verified=False,
                export_attempts=[],
                recovery=dict(deadline_ms=100000),
            )
            observe = lambda _: dict(receipt=receipt, files={})
            stack.enter_context(patch.object(e, "restricted", return_value=root))
            stack.enter_context(patch.object(e, "event"))
            clock = stack.enter_context(patch.object(e.time, "time", return_value=1))
            own = stack.enter_context(
                patch.object(e, "ownership", side_effect=ValueError("foreign"))
            )
            settle = stack.enter_context(patch.object(s.recovery, "settle_verified"))
            gone = stack.enter_context(patch.object(e, "gone", return_value=404))
            self.assertRaises(
                ValueError, e.reconcile, root, record, row, inspect_case=observe
            )
            own.side_effect = None
            own.return_value = True
            orphan = root / "c/exports/run/model.patch"
            orphan.parent.mkdir(parents=True)
            orphan.write_bytes(b"")
            self.assertRaises(
                ValueError, e.reconcile, root, record, row, inspect_case=observe
            )
            settle.assert_not_called()
            orphan.unlink()
            self.assertEqual(
                e.reconcile(root, record, row, inspect_case=observe), "pending"
            )
            settle.assert_not_called()
            gone.assert_not_called()
            clock.return_value = 101
            for _ in range(2):
                self.assertEqual(
                    e.reconcile(root, record, row, inspect_case=observe), "lost"
                )
            settle.assert_called_once()
            gone.assert_called_once()

    def test_payload_and_public_receipt_are_separate(self):
        import os
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            x = object.__new__(s.Experiment)
            x.out = Path(tmp)
            x.limit = 4
            x.service = "fixture"
            x.model = dict(id="other")
            x.models = dict(
                providers={"fixture": dict(apiKey="synthetic-private-model")}
            )
            clear = dict(env={}, secretEnv={})
            x.base = dict(
                commit="sha",
                submission=dict(commit="sha", config=dict(agentConfig=clear)),
            )
            x.runtime = dict(image="digest")
            x.ids = {"office": ["a"], "aa": ["b"]}
            x.attachments = lambda b, ids: ([dict(id=ids[0])], {ids[0]: {}}, 1, 4800)
            stack.enter_context(patch.object(s.ops, "OPS", x.out / "operations"))
            stack.enter_context(patch.object(s.probe, "active_runs", return_value=[]))
            stack.enter_context(
                patch.object(
                    s, "abra_json", return_value=dict(agentConfig=clear, revision="r")
                )
            )
            stack.enter_context(
                patch.object(s.fc_run, "secret", return_value="synthetic-private-fc")
            )

            def send(args, pass_fds, **kwargs):
                r = x.records()[-1]
                self.assertEqual(r["run_id"], args[2])
                data = json.loads(os.pread(pass_fds[0], 100000, 0))
                env = data["env"]
                self.assertEqual(env["ABRA_GENERAL_IMAGE_MODEL"], "other")
                self.assertEqual(
                    "E2B_SANDBOX_API_KEY" in env, r["benchmark"] == "office"
                )
                self.assertEqual(json.loads(env["ABRA_MODELS_JSON"]), x.models)
                return SimpleNamespace(returncode=0, stdout=args[2].encode())

            stack.enter_context(patch.object(s.subprocess, "run", side_effect=send))
            for b, ids in x.ids.items():
                x.submit(b, ids, x.records())
            for p in x.out.rglob("*"):
                if p.is_file():
                    self.assertNotIn(b"synthetic-private", p.read_bytes())

    def test_reconstruction_rejects_unexplained_differences(self):
        import world_replay as w

        a = dict(meta=dict(current_time="first"), gmail=dict(messages=[dict(body="a")]))
        b = dict(meta=dict(current_time="second"), gmail=a["gmail"])
        self.assertEqual(w.volatile_differences(a, b), {"/meta/current_time": 1})
        for change in (
            dict(gmail=dict(messages=[dict(body="b")])),
            dict(gmail=dict(messages=[])),
            dict(other=1),
        ):
            self.assertRaises(
                (AssertionError, ValueError),
                w.volatile_differences,
                a,
                dict(b, **change),
            )

    def test_only_confirmed_ci_rejections_reopen(self):
        r = dict(run_id="r", case_ids=["a"])
        result = dict(
            runId="r",
            status="FAILED",
            cleanup=dict(state="completed"),
            result=[dict(id="a")],
            failure=dict(
                code="ci_request_failed",
                refs=dict(upstreamCode="SYSTEM_NOT_FOUND_ERROR"),
            ),
        )
        self.assertTrue(s.ci_rejection(r, result))
        for change in (
            dict(runId="wrong"),
            dict(cleanup={}),
            dict(result=[]),
            dict(result=[dict(id="a", sessionId="s")]),
        ):
            self.assertFalse(s.ci_rejection(r, dict(result, **change)))

    def test_order_capacity_and_pilot(self):
        self.assertEqual(s.names(["aa,office", "apex"]), ["aa", "office", "apex"])
        self.assertRaises(ValueError, s.names, ["aa,aa"])
        self.assertEqual(sum(s.SIZES.values()), 2309)
        ids = {"aa": ["a", "b"], "office": ["c", "d", "e"], "automation": ["f", "g"]}
        ready = set(ids)
        self.assertEqual(s.choose(ids, set(), set(), 4, 0, 2, ready), ("aa", ["a"]))
        self.assertEqual(s.choose(ids, {"a"}, set(), 3, 0, 2, ready), ("office", ["c"]))
        # Earlier tails are still live. Only one creation slot remains.
        self.assertEqual(
            s.choose(ids, set("abcf"), set("acf"), 3, 1, 2, ready), ("office", ["d"])
        )
        self.assertEqual(
            s.choose(ids, set("abcdef"), set("acf"), 1, 0, 2, ready),
            ("automation", ["g"]),
        )
        self.assertIsNone(s.choose(ids, set("abcf"), set("af"), 2, 0, 2, ready))
        self.assertIsNone(s.choose(ids, set("abcf"), set("acf"), 0, 0, 2, ready))
        self.assertIsNone(s.choose(ids, set("abcf"), set("acf"), 3, 2, 2, ready))

    def test_resource_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            x = object.__new__(s.Experiment)
            x.out = Path(tmp)
            x.ids = {"office": [], "automation": []}
            for b in x.ids:
                s.save(
                    x.out / b / "templates.json",
                    dict(status="ready", items=[dict(template_id=b)]),
                )
            x.records = lambda: [dict(run_id=b, benchmark=b) for b in x.ids]
            runs, boxes = x.references(
                x.out / "office",
                list(x.ids) + ["other"],
                dict(a="office", b="automation", c="other"),
            )
            self.assertEqual(runs, {"other", "office"})
            self.assertEqual(boxes, dict(a="office", c="other"))

    def test_config_isolation(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(s, "ROOT", Path(tmp)),
            patch.object(s, "PRIVATE", Path(tmp) / ".private"),
        ):
            root = Path(tmp)
            s.PRIVATE.mkdir(mode=0o700)
            s.save(
                root / "examples/deepseek/models.json", dict(providers={"suwen": {}})
            )
            p = s.PRIVATE / "test.env"
            p.write_text(
                "SERVICE=other\nMODEL=another\nCONTEXT_WINDOW=65536\nMAX_TOKENS=4096\nREASONING_EFFORT=high\nRETURN_REASONING=false\n"
            )
            p.chmod(0o644)
            self.assertRaises(ValueError, s.config, p)
            p.chmod(0o600)
            with patch.object(
                s.probe, "model_config", side_effect=lambda a, b, specs: s.read(specs)
            ):
                service, model, providers = s.config(p)
                self.assertEqual(service, "other")
                self.assertEqual(model["thinkingLevelMap"], {"max": "high"})
                self.assertEqual(
                    providers["providers"][service]["models"][0]["id"], "another"
                )
                self.assertNotEqual(s.probe.MODEL, model["id"])
            p.write_text("TOKEN=forbidden")
            self.assertRaises(ValueError, s.config, p)

    def test_response_lost_resume_no_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            root = Path(tmp)
            out = root / "independent"
            template = root / "baseline"
            stack.enter_context(patch.object(s.ops, "OPS", out / "operations"))
            stack.enter_context(patch.object(workflow, "OPS", template))
            x = object.__new__(s.Experiment)
            x.ids = {"aa": ["a", "b"], "apex": ["c", "d"]}
            x.owner = {c: b for b in x.ids for c in x.ids[b]}
            x.out = out
            x.limit = 2
            x.policy = {"selected": "B", "width": 2, "spacing_s": 0}
            x.base = {"commit": "sha"}
            x.runtime = {"image": "digest", "oci": {"revision": "sha"}}
            x.model = {"id": "fixture"}
            x.profile = lambda r: None
            stack.enter_context(patch.object(s.probe, "account"))
            stack.enter_context(
                patch.object(s.probe, "image_identity", return_value=x.runtime["oci"])
            )
            stack.enter_context(patch.object(s.probe, "active_runs", return_value=[]))
            stack.enter_context(patch.object(s, "RELEASE", root / "release"))
            s.save(s.RELEASE / "drill/verified.json", dict(passed=True))
            s.save(
                s.RELEASE / "smoke/verified.json",
                dict(passed=True, commit="sha", image="digest", termination_http=404),
            )
            s.save(out / "experiment.json", dict(test=True))
            calls = []
            graded = []
            seen = {}

            def send(b, ids, history):
                rid = str(len(history) + 1)
                calls.extend(ids)
                s.save(
                    out / "runs" / rid.zfill(6) / "receipt.json",
                    dict(
                        run_id=rid,
                        benchmark=b,
                        case_ids=ids,
                        model=x.model,
                        commit="sha",
                        image="digest",
                        prepared_at=s.now(),
                    ),
                    True,
                )
                if len(history) == 0:
                    raise ValueError("simulated process loss after acceptance")

            def status(r):
                rid = r["run_id"]
                seen[rid] = seen.get(rid, 0) + 1
                if seen[rid] == 1:
                    return False, {}
                return True, {
                    c: dict(id=c, state="completed", sessionId="s" + c, taskId="t" + c)
                    for c in r["case_ids"]
                }

            def score(r, row):
                c = row["id"]
                graded.append(c)
                return dict(
                    id=c,
                    run_id=r["run_id"],
                    session_id="s" + c,
                    task_id="t" + c,
                    sample=1,
                    score=0,
                    reason="incorrect",
                )

            x.submit = send
            x.score = score
            stack.enter_context(patch.object(s.recovery, "status", side_effect=status))
            sleep = s.time.sleep
            stack.enter_context(
                patch.object(s.time, "sleep", side_effect=lambda _: sleep(0.001))
            )
            self.assertRaises(ValueError, workflow.stage, "suite", x.run, s.ops.OPS)
            for _ in range(2):
                workflow.stage("suite", x.run, s.ops.OPS)
            self.assertCountEqual(calls, x.owner.keys())
            self.assertCountEqual(graded, x.owner.keys())
            self.assertFalse(template.exists())
            self.assertTrue((out / "runs/000001/accepted.json").exists())
            for line in (s.ops.OPS / "events.jsonl").read_text().splitlines():
                ev = json.loads(line)
                if ev["event"] == "occupancy":
                    self.assertLessEqual(ev["reserved"], 2)
            (out / "aa/results.json").write_text("[]")
            self.assertRaises(AssertionError, x.run)


if __name__ == "__main__":
    unittest.main()
