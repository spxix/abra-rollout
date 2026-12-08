import contextlib, io, json, tempfile, unittest
from pathlib import Path
from unittest.mock import Mock, patch
from cloud import cases
from test_parallel import controller, record


class DinD(unittest.TestCase):
    def test_offline_archive_requires_positive_evidence(self):
        import archive

        wrong = Mock()
        wrong.stat.return_value = Mock(st_uid=1001, st_gid=0)
        with self.assertRaises(ValueError):
            archive.owned(wrong)
        with tempfile.TemporaryDirectory() as tmp, patch.object(archive, "owned"):
            root = Path(tmp) / "ses_test"
            output = root / "work/outputs/sandbox_receipt.json"
            output.parent.mkdir(parents=True)
            state = root / "state/history.jsonl"
            state.parent.mkdir()
            spec = dict(execution_env="dind", image="image", mode="verify")
            receipt = dict(
                execution_env="dind",
                image="image",
                sandbox_id="c" * 64,
                network="none",
                memory_bytes=2**33,
                nano_cpus=2000000000,
                kill_ok=True,
                archive_verified=True,
                model_requests=0,
                export_ok=True,
                status="finished",
                instance_id="case",
                uid=1001,
            )
            output.write_text(json.dumps(receipt))
            c = dict(
                sessionId=root.name,
                taskId="run_test",
                root=tmp,
                id="case",
                spec=spec,
                files={},
            )
            with self.assertRaises(ValueError):
                archive.collect(c)
            session = json.dumps(dict(type="session")) + "\n"
            state.write_text(session)
            self.assertEqual(archive.collect(c)["receipt"], receipt)
            for row in (
                dict(type="session"),
                dict(customType="abra.request"),
                dict(message=dict(role="assistant")),
            ):
                state.write_text(session + json.dumps(row))
                with self.assertRaises(ValueError):
                    archive.collect(c)
            state.write_text(session)
            for field in ("recovery", "interrupt_unconfirmed", "model_requests"):
                output.write_text(json.dumps(dict(receipt, **{field: True})))
                with self.assertRaises(ValueError):
                    archive.collect(c)

    def test_initial_diff_is_pinned_by_backend_and_image(self):
        rows = cases.lock("deep")["cases"]
        changed = [cid for cid, r in rows.items() if cases.dind_diff(cid) != r["diff"]]
        self.assertEqual(len(changed), 3)
        for cid in changed:
            self.assertEqual(cases.dind_diff(cid), cases.sha(b""))
            self.assertNotEqual(rows[cid]["diff"], cases.sha(b""))
        cid = changed[0]
        rows[cid]["diff"] = "unexpected"
        with patch.object(cases, "lock", return_value={"cases": rows}):
            with self.assertRaises(ValueError):
                cases.dind_diff(cid)

    def test_frozen_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            schedule = dict(order=["deepswe", "office", "aa"])
            c = dict(backends={"deepswe": "fc"})
            self.assertEqual(
                cases.backends(out, c, schedule), dict(deepswe="fc", office="dind")
            )
            with patch.dict(cases.DEFAULTS, office="fc"):
                self.assertEqual(cases.backends(out, {}, schedule)["office"], "dind")
            for invalid in ({"office": "fc"}, {"aa": "dind"}, {"office": "docker"}):
                with self.assertRaises(ValueError):
                    cases.backends(out, dict(backends=invalid), schedule)

    def test_new_defaults_and_legacy_receipts(self):
        for legacy in (True, False):
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                if legacy:
                    folder = out / "runs" / "old"
                    folder.mkdir(parents=True)
                    (folder / "receipt.json").write_text("{}")
                names = ["deepswe", "office", "automation"]
                self.assertEqual(
                    cases.backends(out, {}, dict(order=names)),
                    dict.fromkeys(names, "fc" if legacy else "dind"),
                )

    def test_verification_first_and_lost_ack(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.ExitStack() as stack,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            out = Path(tmp)
            ns = controller(out, stack, 1)
            ns["c"].update(slots=1, verification_slots=1)
            record(ns, "answer")
            ns["collect_one"] = Mock()
            ns["cli"] = lambda op, *a: (
                []
                if op == "list"
                else dict(
                    runId=a[0],
                    status="RUNNING",
                    progress=dict(
                        cases=[
                            dict(id=str(i), state="completed", stats={"tools": {}})
                            for i in range(16)
                        ]
                    ),
                )
            )
            meta = dict(archive_sha256="digest")
            ns["cloud"] = Mock(return_value=meta)
            ns["save"](out / "pending-verification/0.json", meta)
            ns["tick"](True)
            self.assertEqual(
                [call.args[0] for call in ns["submit"].call_args_list], [["16"], ["0"]]
            )
            ns["save"](
                out / "runs/verify/receipt.json",
                dict(
                    **ns["c"], kind="verify", ids=["0"], run_id="verify", identity="v"
                ),
            )
            ns["reconcile_verifier"] = Mock(side_effect=TimeoutError())
            ns["submit"].reset_mock()
            ns["tick"](True)
            ns["submit"].assert_called_once_with(["16"], {})
            self.assertEqual(
                ns["read"](out / "status.json")["verification_reserved"], 1
            )

    def test_repair_pin_requires_same_excluded_verifier(self):
        import runpy, uuid

        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            out = Path(tmp)
            ns = controller(out, stack)
            fn = runpy.run_path(str(Path(__file__).with_name("evaluate")))[
                "verifier_pin"
            ]
            fn.__globals__.update(ns)
            rid = str(uuid.uuid4())
            meta = dict(patch="first")
            ns["save"](
                out / "runs" / rid / "receipt.json",
                dict(kind="verify", inputs={"x": meta}),
            )
            ns["c"]["image"] = "repo@sha256:" + "a" * 64
            pin = dict(replaces=rid, commit="b" * 40, image="repo@sha256:" + "c" * 64)
            ns["schedule"]["verification_replays"] = {"x": pin}
            self.assertIs(fn("other", meta), ns["c"])
            with self.assertRaises(ValueError):
                fn("x", meta)
            with patch("attempts.excluded", return_value={rid: {"x"}}):
                self.assertEqual(fn("x", meta), pin)
                with self.assertRaises(ValueError):
                    fn("x", dict(patch="different"))

    def test_budget_cancellation_needs_a_verified_archive(self):
        import runpy

        accept = runpy.run_path(str(Path(__file__).with_name("evaluate")))[
            "budget_cancel"
        ]
        r = dict(state="canceled", failure=dict(source="sandbox", code="run_canceled"))
        meta = dict(backend="dind", benchmark="office")
        receipt = dict(
            status="finished",
            kill_ok=True,
            archive_verified=True,
            budget_exhausted=True,
            export_ok=False,
        )
        a = dict(receipt=receipt, answer="", stop="aborted")
        self.assertTrue(accept(r, meta, a))
        self.assertFalse(accept(r, meta, dict(a, answer="partial")))
        self.assertFalse(accept(dict(r, failure={}), meta, a))
        for k in ("kill_ok", "archive_verified", "budget_exhausted"):
            self.assertFalse(
                accept(r, meta, dict(a, receipt=dict(receipt, **{k: False})))
            )
        for b in ("automation", "deepswe"):
            m = dict(meta, benchmark=b)
            self.assertFalse(accept(r, m, a))
            self.assertTrue(
                accept(
                    r, m, dict(a, artifact="", receipt=dict(receipt, export_ok=True))
                )
            )

    def test_model_free_payload(self):
        import os

        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.ExitStack() as stack,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            out = Path(tmp)
            ns = controller(out, stack)
            import runpy

            submit = runpy.run_path(str(Path(__file__).with_name("evaluate")))["submit"]
            ns["c"].update(model="fixture", service="paid", revision="rev")
            ns.update(
                provider=dict(apiKey="forbidden"),
                version="v",
                limits={},
                entry=dict(id="fixture"),
            )
            submit.__globals__.update(ns)

            def inspect(args, **kw):
                body = json.loads(os.read(kw["pass_fds"][0], 100000))
                self.assertNotIn("forbidden", str(body))
                self.assertNotIn("E2B_SANDBOX_API_KEY", body["env"])
                self.assertTrue(body["config"]["dind"])
                self.assertEqual(body["config"]["resources"], cases.VM)
                self.assertIn("127.0.0.1:1", body["env"]["ABRA_MODELS_JSON"])
                self.assertTrue((out / "runs" / args[2] / "receipt.json").exists())
                return Mock(returncode=0, stdout=args[2].encode(), stderr=b"")

            with patch("subprocess.run", side_effect=inspect):
                submit(["0"], {}, {"0": dict(backend="dind", files={})})

    def test_retries_never_replace_an_archive_or_exceed_two(self):
        import attempts

        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            out = Path(tmp)
            ns = controller(out, stack)
            save = ns["save"]

            def release(rid):
                save(
                    out / "runs" / rid / "receipt.json",
                    dict(run_id=rid, ids=["x"], inputs={"x": dict(backend="dind")}),
                )
                proof = out / (rid + ".json")
                save(
                    proof,
                    dict(
                        run=rid,
                        id="x",
                        failure="eviction",
                        infra_confirmed=True,
                        no_valid_answer=True,
                    ),
                )
                attempts.release(
                    out,
                    out,
                    rid,
                    "x",
                    "eviction",
                    proof,
                    dict(
                        runId=rid,
                        status="FAILED",
                        result=[dict(id="x", state="failed")],
                    ),
                    save,
                    lambda: "now",
                )

            save(out / "answers/x.json", {})
            with self.assertRaises(ValueError):
                release("one")
            (out / "answers/x.json").unlink()
            release("one")
            release("two")
            with self.assertRaises(ValueError):
                release("three")
            self.assertEqual(attempts.excluded(out), {"one": {"x"}, "two": {"x"}})

    def test_only_incomplete_verification_can_be_replayed(self):
        import attempts, base64, hashlib
        import runpy

        save = runpy.run_path(str(Path(__file__).with_name("evaluate")))["save"]

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            answer = out / "answers/x.json"
            save(answer, {})
            receipt = dict(
                run_id="v",
                kind="verify",
                ids=["x"],
                inputs={
                    "x": dict(
                        backend="dind",
                        patch_sha256="patch",
                        archive_sha256=attempts.digest(answer),
                    )
                },
            )
            save(out / "runs/v/receipt.json", receipt)
            archived = out / "verify-results/v/archive.json"
            evidence = out / "proof.json"
            status = dict(
                runId="v", status="COMPLETED", result=[dict(id="x", state="completed")]
            )

            def release(code, reward):
                data = {"exit-code": str(code).encode()}
                if reward:
                    data["reward.json"] = b"{}"
                hashes = {k: hashlib.sha256(v).hexdigest() for k, v in data.items()}
                save(
                    archived,
                    dict(
                        files={
                            k: base64.b64encode(v).decode() for k, v in data.items()
                        },
                        receipt=dict(
                            verifier_files=hashes,
                            verification=dict(files={"model.patch": "patch"}),
                        ),
                    ),
                )
                save(
                    evidence,
                    dict(
                        run="v",
                        id="x",
                        failure="grading_environment",
                        infra_confirmed=True,
                        verification_sha256=attempts.digest(archived),
                    ),
                )
                attempts.release(
                    out,
                    out,
                    "v",
                    "x",
                    "grading_environment",
                    evidence,
                    status,
                    save,
                    lambda: "now",
                )

            with self.assertRaises(ValueError):
                release(124, False)
            with self.assertRaises(ValueError):
                release(0, True)
            release(137, False)
            self.assertEqual(attempts.excluded(out), {"v": {"x"}})
