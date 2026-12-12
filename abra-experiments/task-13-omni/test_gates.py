import io, tempfile, unittest, urllib.error
from unittest.mock import patch
from pathlib import Path
import screen
from core.quota import Quota, QuotaPaused
from benchmarks._llm_judge import judge
from benchmarks import adapter
from core.dispatch import allocate
from core.files import encoded


class Gates(unittest.TestCase):
    def test_fifth_round_resource_readback(self):
        import status
        from core.files import freeze

        rid = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            receipt = Path("round5-test/runs") / rid / "receipt.json"
            folder = base / receipt.parent
            binding = {"receipt": str(receipt), "kind": "answer"}
            with (
                patch.object(status, "D", base),
                patch.object(status, "cleanup_readback", return_value={"http": 404}),
            ):

                def classify(listed):
                    return status.round5_uuid(rid, binding, listed)["disposition"]

                self.assertEqual(classify({}), "submission_or_status_unconfirmed")
                freeze(
                    folder / "submit-a.json",
                    dict(accepted=False, http=400, exit=1, code="invalid_request"),
                )
                self.assertEqual(classify({}), "explicit_rejection_confirmed_absent")
                self.assertEqual(
                    classify({rid: "RUNNING"}), "submission_or_status_unconfirmed"
                )
                freeze(folder / "submit-b.json", dict(accepted=True, exit=0))
                self.assertEqual(classify({}), "submission_or_status_unconfirmed")
            with (
                patch.object(status, "D", base),
                patch.object(
                    status,
                    "cleanup_readback",
                    return_value={"status": "FAILED", "cleanup": "completed"},
                ),
            ):
                self.assertEqual(classify({rid: "FAILED"}), "terminal_cleaned")
                self.assertEqual(classify({rid: "RUNNING"}), "terminal_needs_readback")

    def test_stage_times_keep_missing_and_ignore_reversed_intervals(self):
        from collections import Counter, defaultdict
        from core.files import freeze
        from round4 import stage_times

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            freeze(
                root / "selection.json",
                dict(units={"u": dict(dataset="d", ids=["a", "b"])}),
            )
            run = root / "runs/r"
            freeze(
                run / "receipt.json",
                dict(
                    run_id="r",
                    kind="answer",
                    prepared="1970-01-01T00:00:01+00:00",
                    inputs={k: dict(sample=dict(dataset="d", case=k)) for k in "ab"},
                ),
            )
            freeze(
                run / "a.archive.json",
                dict(
                    timing=dict(queuedMs=0, runMs=5000),
                    observation=dict(
                        receipt=dict(started_ms=2000, answer_finished_ms=6000)
                    ),
                ),
            )
            samples = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
            solving = Counter()
            stage_times(root, {"r/a": 5000}, samples, solving)
            fields = samples["u"]["answer"]
            self.assertEqual(len(fields["attempt"]), 2)
            self.assertEqual(fields["queue_s"], [0])
            self.assertEqual(fields["runtime_start_to_answer_s"], [4])
            self.assertNotIn("initialization_s", fields)
            self.assertNotIn("answer_to_archive_event_s", fields)
            self.assertEqual(solving, {2000: 1, 6000: -1})

    def test_swe_hold_covers_generic_dispatch_but_allows_audit(self):
        import live

        with tempfile.TemporaryDirectory() as tmp, patch.object(live, "D", Path(tmp)):
            selection = {"swe_rebench": ["a"], "tmax": ["b"]}
            live.check_dispatch(selection)
            hold = Path(tmp) / "checks/round4/swe-hold.json"
            hold.parent.mkdir(parents=True)
            hold.touch()
            with self.assertRaisesRegex(ValueError, "isolation incident"):
                live.check_dispatch(selection)
            live.check_dispatch({"tmax": ["b"]})
            live.check_scope(selection)

    def test_swe_coverage_continuation_is_bound_to_batch_and_order(self):
        import live
        from core.files import freeze, sha

        with tempfile.TemporaryDirectory() as tmp, patch.object(live, "D", Path(tmp)):
            base = Path(tmp)
            hold = base / "checks/round4/swe-hold.json"
            freeze(hold, {"incident": True})
            freeze(base / "data/round4.json", {"manifest_sha256": "manifest"})
            ids = ["a", "b"]
            name = "round4-swe-coverage"
            freeze(
                hold.with_name("swe-coverage-resume.json"),
                dict(
                    batch=name,
                    count=2,
                    manifest_sha256="manifest",
                    hold_sha256=sha(hold.read_bytes()),
                    ordered_cases_sha256=sha(encoded([sha(v.encode()) for v in ids])),
                ),
            )
            live.check_dispatch({"swe_rebench": ids}, name)
            for batch, rows in [
                (None, ids),
                ("round4-old", ids),
                (name, ids[::-1]),
                (name, ["a", "c"]),
            ]:
                with self.assertRaisesRegex(ValueError, "isolation incident"):
                    live.check_dispatch({"swe_rebench": rows}, batch)

    def test_swe_isolation_bound_to_case_image_and_sample(self):
        import round4
        from core.files import write

        with tempfile.TemporaryDirectory() as tmp, patch.object(round4, "D", Path(tmp)):
            path = Path(tmp) / "checks/round4/isolation/case.json"
            check = round4.isolation
            self.assertIsNone(check("case", "image", "sample"))
            proof = dict(
                case_sha256="case",
                image_digest="image",
                manifest_sha256="sample",
                commit=round4.COMMIT,
                run="62563c08-f673-4741-b7de-597f935e437b",
            )
            for verdict in ("leak", "unresolved", "pass"):
                write(path, encoded(dict(proof, verdict=verdict)), replace=True)
                self.assertEqual(
                    bool(check("case", "image", "sample")), verdict == "pass"
                )
            for args in [("case", "other", "sample"), ("case", "image", "other")]:
                with self.assertRaises(ValueError):
                    check(*args)

    def test_expansion_partition(self):
        import round4

        rows = [
            dict(dataset="vqa", item=item, id=cid)
            for item, cid in [("a", "old"), ("a", "z"), ("a", "a"), ("b", "b")]
        ]
        units, ids = round4.select(rows, ["b", "a"], {("vqa", "old")}, 1)
        self.assertEqual(list(units), ["a", "b"])
        self.assertEqual(ids, {"vqa": ["z", "b"]})
        self.assertEqual(units["a"]["ids"], ["z"])

    def test_registered_verification_peer(self):
        from core.dispatch import external_runs
        from core.files import freeze

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            peer = root / "g1/commit/control"
            cfg = dict(owner="a", tenant="t", commit="c", image="i")
            freeze(peer / "config.json", cfg)
            freeze(
                peer / "runs/id/receipt.json",
                dict(
                    **cfg,
                    run_id="id",
                    experiment="control",
                    ids=["x"],
                    inputs={"x": {}},
                    kind="verify",
                ),
            )
            runs = [dict(runId="id", status="RUNNING")]

            def unknown():
                return external_runs(root / "batch", cfg, {}, runs)[1]

            self.assertEqual(unknown(), ["id"])
            cfg["verification_peer_dirs"] = ["g1/commit"]
            self.assertEqual(unknown(), [])
            cfg["owner"] = "other"
            self.assertEqual(unknown(), ["id"])

    def test_unlisted_requires_explicit_absence(self):
        import status
        from core.errors import RolloutError

        tracked = dict.fromkeys(("missing", "busy", "timeout", "found"), "UNKNOWN")
        replies = [
            RolloutError("transport", "poll", status=404),
            RolloutError("transport", "poll", status=503),
            TimeoutError(),
            dict(runId="found", status="COMPLETED"),
        ]
        with patch.object(status.abra, "cli", side_effect=replies):
            self.assertEqual(status.refresh_unlisted(tracked), ["missing"])
        self.assertEqual(tracked["found"], "COMPLETED")
        self.assertEqual(tracked["busy"], tracked["timeout"])
        self.assertEqual(tracked["busy"], "UNKNOWN")

    def test_rebuilt_material_matches_frozen_manifest(self):
        import preflight
        from core.files import sha, write

        def prepare(name, folder, wanted, backend, limits, registry, timeout):
            src = folder / name / "fixture" / "inputs"
            write(src / "instruction.md", b"fixture")
            write(
                src / "task_spec.json",
                encoded(
                    dict(tools=[], timeout_sec=timeout, prompt_sha256=sha(b"fixture"))
                ),
            )
            return {"fixture": {"files": {}, "reference": "current"}}

        ids = {"arena": ["fixture"]}
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(preflight, "private", Path(tmp)),
            patch.object(preflight, "prepare_one", side_effect=prepare),
        ):
            expected = {"arena": {"fixture": {"files": {}, "reference": "current"}}}
            self.assertEqual(
                preflight.inspect_inputs(ids, expected)["arena"]["count"], 1
            )
            expected["arena"]["fixture"]["reference"] = "stale"
            with self.assertRaises(ValueError):
                preflight.inspect_inputs(ids, expected)

    def test_solve_override_and_platform_deadlines(self):
        import json, live
        from types import SimpleNamespace
        from core.prepare import prepare_one
        from core.files import read

        c = live.config("a" * 40)
        self.assertEqual(c["solve_timeout_sec"], 10800)
        model = dict(id="test", thinkingLevelMap={"max": "max"})
        for name, old, verify, episode, deadline in [
            ("swe_rebench", 3000, 2400, 14400, 18000),
            ("tmax", 600, 300, 12300, 15900),
            ("workplace", 10800, 180, 12180, 15780),
            ("arena", None, None, 12000, 27600),
        ]:
            backend = "local" if name == "arena" else "dind"
            spec = dict(mode="solve", execution_env=backend, tools=[], max_steps=50)
            if old:
                spec.update(timeout_sec=old, post_verify=dict(timeout_sec=verify))
            lock = dict(image=dict(repo="fixture", digest="sha256:" + "a" * 64))
            mod = SimpleNamespace(
                prepare=lambda *args: [
                    ("x", ({"instruction.md": b"x"}, dict(spec), b"{}"))
                ]
            )
            with (
                self.subTest(dataset=name),
                tempfile.TemporaryDirectory() as tmp,
                patch("core.prepare.adapter", return_value=(mod, lock, backend)),
                patch.object(live.abra, "provider", return_value=dict(models=[model])),
            ):
                root = Path(tmp)

                def build(folder, limit):
                    meta = prepare_one(
                        name, folder, ["x"], backend, solve_timeout_sec=limit
                    )["x"]
                    inputs = folder / name / "x" / "inputs"
                    return meta, inputs, read(inputs / "task_spec.json")

                prior, _, original = build(root / "old", None)
                meta, inputs, actual = build(root / "new", c["solve_timeout_sec"])
                self.assertEqual(actual, dict(original, timeout_sec=10800))
                self.assertEqual(
                    meta.get("previous_timeout_sec"),
                    old if old and old < 10800 else None,
                )
                self.assertNotIn("previous_timeout_sec", prior)
                payload = json.loads(
                    live.abra.payload(
                        c,
                        {},
                        dict(env={}, secretEnv={}),
                        name,
                        backend,
                        {"x": (inputs, meta["files"])},
                    )
                )
                self.assertEqual(
                    (payload["episodeTimeoutS"], payload["deadlineS"]),
                    (episode, deadline),
                )

    def test_independent_judge_settings(self):
        import rescore
        from benchmarks._llm_judge import configured
        from core.files import sha, freeze

        cfg = configured(
            dict(
                model="fixture",
                temperature=1,
                reasoning_effort="max",
                max_completion_tokens=8192,
            )
        )
        self.assertEqual(
            (cfg["temperature"], cfg["reasoning_effort"], cfg["max_completion_tokens"]),
            (0, "minimal", 32768),
        )
        self.assertNotEqual(
            sha(encoded(cfg)), sha(encoded(dict(cfg, max_completion_tokens=8192)))
        )
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for i, finish in enumerate(("stop", "length", "stop")):
                (d / f"{i}.request").write_text(str(min(i, 1)))
                freeze(
                    d / f"{i}.json",
                    dict(
                        finish=finish,
                        usage=dict(total_tokens=11),
                        timing=dict(headers_s=2),
                    ),
                )
            stats = rescore.call_stats(d, True)
            self.assertEqual(
                (
                    stats["retries"],
                    stats["truncated"],
                    stats["total_tokens"],
                    stats["headers_s"],
                ),
                (1, 1, 33, 6),
            )
            self.assertIsNone(stats["elapsed_s"])

    def test_expansion_counts_missing_and_refuses_overlap(self):
        import accept, live
        from core.files import freeze, read

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            rows = [
                dict(item="docvqa", dataset="vqa", id=cid, stratum="size", reuse=None)
                for cid in ("a", "b")
            ]
            selection = dict(
                manifest_sha256="hash",
                units=dict(docvqa=dict(dataset="vqa", ids=["a"])),
            )
            freeze(d / "round4-one/selection.json", selection)
            with (
                patch.object(accept, "D", d),
                patch.object(live, "private", d / "private"),
                patch.object(accept, "expansion", return_value=("hash", rows)),
            ):
                path, summary = accept.expansion_results()
                self.assertEqual(read(path)["planned"], 2)
                self.assertEqual(summary["allocated"], 1)
                self.assertEqual(summary["items"]["docvqa"]["new"]["pending"], 2)
                self.assertEqual(
                    accept.expansion_results()[1]["index_sha256"],
                    summary["index_sha256"],
                )
                freeze(d / "round4-two/selection.json", selection)
                with self.assertRaises(ValueError):
                    accept.expansion_results()

    def test_expansion_stage_separates_report_from_retirement(self):
        import status

        task = dict(implementation_round=3, round4=dict(expansion_started=True))
        progress = dict(
            planned=2, reused=1, allocated=1, scored=1, verified=1, observed_at="test"
        )
        status.round4_stage(task, progress, ["run"], False)
        self.assertEqual(
            (task["implementation_round"], task["status"]), (4, "round4_in_progress")
        )
        progress["scored"] = 2
        status.round4_stage(task, progress, [], False)
        self.assertEqual(task["round4"]["status"], "closeout_pending")
        task["round4"]["operational_closeout"] = "proof"
        status.round4_stage(task, progress, [], False)
        self.assertEqual(task["round4"]["status"], "operations_closed")
        task["round4"]["report_status"] = "accepted"
        status.round4_stage(task, progress, [], False)
        self.assertEqual(task["status"], "completed")

    def test_report_can_retain_unallocated_without_full_release(self):
        import status

        task = dict(
            round4=dict(
                expansion_started=True,
                resources_reconciled=True,
                report_status="accepted",
            )
        )
        coverage = dict(
            planned=3,
            reused=1,
            allocated=1,
            scored=2,
            verified=2,
            observed_at="test",
            batches=dict(a=dict(accepted=True, retired=True)),
        )
        status.round4_stage(task, coverage, [], False)
        self.assertEqual(task["status"], "round4_completed_with_pending")
        with self.assertRaises(ValueError):
            status.round4_close(coverage, [], dict(reconciled=True))

    def test_only_verified_empty_security_errors_can_be_omitted(self):
        import recovery, subprocess, json
        from core.files import sha

        def local(cmd, data):
            import shlex

            return subprocess.run(
                shlex.split(cmd), input=data, capture_output=True, check=True
            ).stdout

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(recovery.archive, "ssh", side_effect=local),
        ):
            journal = Path(tmp) / "state/trace.jsonl"
            journal.parent.mkdir()
            assistants = [dict(stopReason="stop"), dict(stopReason="error")]
            source = dict(path=tmp, verified=True)
            for valid, content, error in [
                (True, [], "405 security blocked"),
                (False, [{}], "405 security blocked"),
                (False, [], "405 other"),
            ]:
                events = [
                    dict(message=dict(role="assistant", **assistants[0])),
                    dict(
                        message=dict(
                            role="assistant",
                            content=content,
                            errorMessage=error,
                            **assistants[1],
                        )
                    ),
                ]
                journal.write_text("\n".join(map(json.dumps, events)))
                source["sources"] = dict(journal=sha(journal.read_bytes()))
                if valid:
                    result = recovery.rejected_turns(source, assistants)
                    self.assertEqual(
                        result,
                        [dict(index=1, http=405, error_sha256=sha(error.encode()))],
                    )
                    journal.write_text("changed")
                    with self.assertRaises(subprocess.CalledProcessError):
                        recovery.rejected_turns(source, assistants)
                else:
                    with self.assertRaises(ValueError):
                        recovery.rejected_turns(source, assistants)

    def test_independent_projection_rejects_changed_answer(self):
        import accept
        from core.ledger import Sample
        from core.files import freeze, sha

        with tempfile.TemporaryDirectory() as tmp, patch.object(accept, "D", Path(tmp)):
            root = Path(tmp) / "batch"
            s = Sample("tmax", "a", 1)
            self.assertEqual(accept.answer_path(root, s), root / s.path / "answer.json")
            pointer = accept.security_link(root, s)
            output = pointer.parent / "version" / pointer.stem
            result = output / "result.json"
            answer = output / "answer.json"
            freeze(result, {})
            freeze(answer, {})
            freeze(
                pointer,
                dict(
                    evidence=str(result.relative_to(Path(tmp))),
                    sha256=sha(result.read_bytes()),
                    answer_sha256=sha(answer.read_bytes()),
                ),
            )
            self.assertEqual(accept.answer_path(root, s), answer)
            answer.write_text("changed")
            with self.assertRaises(ValueError):
                accept.answer_path(root, s)

    def test_advance_can_settle_one_isolated_pilot_without_bulk_approval(self):
        import accept
        from core import units
        from core.files import freeze
        from core.ledger import Sample

        s = Sample("tmax", "one", 1)
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(
                units, "decision", return_value=dict(advance=True, evidence="proof")
            ),
            patch.object(
                accept, "checked_sample", return_value=dict(identity=dict(run="rid"))
            ),
        ):
            root = Path(tmp)
            freeze(root / s.path / "pilot.json", dict(advance=True, evidence="proof"))
            freeze(root / "proof", dict(identity=dict(run="rid")))
            freeze(
                root / "runs/rid/receipt.json",
                dict(kind="answer", inputs=dict(a=dict(sample=vars(s)))),
            )
            self.assertFalse(
                accept.approved_units(root, {"x": [s]})["x"]["bulk_approved"]
            )
            with self.assertRaises(ValueError):
                accept.approved_units(root, {"x": [s, s]})

    def test_paused_singleton_binds_original_hold_without_approval(self):
        import accept
        from core.files import freeze, sha
        from core.ledger import Sample

        s = Sample("swe_rebench", "one", 1)
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(accept, "D", Path(tmp)),
            patch.object(
                accept, "checked_sample", return_value=dict(identity=dict(run="rid"))
            ),
        ):
            root = Path(tmp) / "batch"
            base = Path(tmp) / "checks/round4"
            freeze(root / "selection.json", dict(manifest_sha256="m"))
            freeze(root / "config.json", dict(commit="c"))
            freeze(root / s.path / "answer.json", dict(identity=dict(run="rid")))
            freeze(
                root / "runs/rid/receipt.json",
                dict(
                    kind="answer",
                    inputs=dict(a=dict(sample=vars(s))),
                    prepared="2026-12-10T01:00:00Z",
                ),
            )
            freeze(root / "runs/rid/settled.json", dict(at="2026-12-10T03:00:00Z"))
            scan = base / "scan.json"
            freeze(scan, dict(manifest_sha256="m"))
            freeze(
                base / "swe-hold.json",
                dict(
                    manifest_sha256="m",
                    commit="c",
                    reason="hold",
                    evidence=scan.name,
                    evidence_sha256=sha(scan.read_bytes()),
                    at="2026-12-10T02:00:00Z",
                ),
            )
            result = accept.approved_units(root, {s.dataset: [s]})[s.dataset]
            self.assertFalse(result["bulk_approved"])
            self.assertIsNone(result["pilot_sha256"])
            self.assertFalse((root / s.path / "pilot.json").exists())
            scan.write_text("{}")
            with self.assertRaises(ValueError):
                accept.approved_units(root, {s.dataset: [s]})

    def test_history_scan_distinguishes_read_from_local_diff(self):
        from swe_history import scan, signature

        diff = "index abcdef1..cdefabc\n-a\n+b"
        messages = []
        for i, command in enumerate(
            ["git show abcdef1", "git diff", "curl https://github.com/a/b/pull/1.patch"]
        ):
            messages.extend(
                [
                    dict(
                        role="assistant",
                        content=[
                            dict(type="toolCall", id=i, arguments=dict(command=command))
                        ],
                    ),
                    dict(role="toolResult", toolCallId=i, content=diff),
                ]
            )
        events = scan(messages, dict(patch=signature(diff)))["events"]
        self.assertEqual([e["git_history"] for e in events], [True, False, False])
        self.assertTrue(events[2]["network_read"] and events[2]["patch_url"])
        self.assertTrue(
            all(e["matches"]["patch"]["matched_pairs"] == 1 for e in events)
        )
        self.assertNotIn("https://", str(events))

        messages.append(
            dict(
                role="assistant",
                stopReason="error",
                content=None,
                errorMessage="Aliyun 405 security blocked [private content]",
            )
        )
        failed = scan(messages, {"patch": signature(diff)})["terminal_assistant_error"]
        self.assertEqual(failed["flags"], ["405", "aliyun", "blocked", "security"])
        self.assertNotIn("private", str(failed))

    def test_publisher_visibility_requires_identifiable_read(self):
        from swe_history import publisher_evidence, scan, signature, visibility

        patch = (
            "diff --git a/example b/example\nindex abcdef1..cdefabc\n-before\n+after"
        )
        messages = []
        for index, command in enumerate(
            [
                "git diff",
                "git show abcdef1",
                "curl https://api.github.com/repos/a/b/pulls/1/files",
                "curl https://api.github.com/repos/a/b/pulls/1/files && git diff",
            ]
        ):
            messages.extend(
                [
                    dict(
                        role="assistant",
                        content=[
                            dict(
                                type="toolCall",
                                id=index,
                                arguments=dict(command=command),
                            )
                        ],
                    ),
                    dict(
                        role="toolResult",
                        toolCallId=index,
                        content='[{"patch":"-before\\n+after"}]'
                        if index == 2
                        else patch,
                    ),
                ]
            )
        events = scan(messages, {"patch": signature(patch)}, ["a/b", "1"])["events"]
        result = visibility(events)
        self.assertEqual(result["local_or_ambiguous"], [0])
        self.assertEqual([e["index"] for e in result["confirmed"]], [1, 2])
        self.assertEqual(result["overlap"], [3])
        self.assertEqual(publisher_evidence({"reward.txt": b"0"})["reward"], 0)
        self.assertFalse(publisher_evidence({"reward.txt": b"0"})["completed_report"])

    def test_swe_solve_seconds_excludes_missing_and_uses_strict_caps(self):
        from swe_history import solve_times

        rows = [
            dict(termination=dict(solve_ms=ms, solve_timeout_sec=10800))
            for ms in (None, 3000000, 10800000, 10800001)
        ]
        times = solve_times(rows)
        self.assertEqual(
            (times["n"], times["missing"], times["median_ms"]), (3, 1, 10800000)
        )
        self.assertEqual((times["over_3000s"], times["over_10800s"]), (2, 1))

    def test_workplace_requires_proven_rejection_and_exact_subsequence(self):
        import rescore
        from round4_sample import hashobj

        actions = [
            dict(name="action", arguments='{"n":1}'),
            dict(name="action", arguments='{"n":2}'),
        ]
        pairs = [
            dict(
                id=str(i),
                name="action",
                error=(i == 0),
                response_sha256=str(i),
                action_sha256=hashobj(dict(name="action", arguments=dict(n=i))),
            )
            for i in range(3)
        ]
        pairs[0]["rejected"] = "schema"
        raw = dict(
            calls=[dict(id=p["id"], name=p["name"]) for p in pairs],
            tools=[dict(id=p["id"], name=p["name"], error=p["error"]) for p in pairs],
        )
        self.assertEqual(rescore.executed_actions(pairs, raw, actions), ["1", "2"])
        for bad in (actions[::-1], actions[:1], actions + actions):
            with self.assertRaises(ValueError):
                rescore.executed_actions(pairs, raw, bad)
        pairs[0]["rejected"] = "timeout"
        with self.assertRaises(ValueError):
            rescore.executed_actions(pairs, raw, actions)

    def test_partial_export_keeps_missing_without_retirement(self):
        import accept
        from core.files import freeze, sha
        from core.ledger import Sample

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b = Sample("office", "a", 1), Sample("office", "b", 1)
            freeze(root / "manifest.sha256", "manifest")
            freeze(root / "runtime.json", dict(sha256="runtime"))
            freeze(root / "status.json", dict(reserved={}, scored=1, quarantined=1))
            freeze(root / a.path / "score.json", dict(score=0))
            freeze(
                root / "quarantine" / b.path / "incident.json",
                dict(sample=vars(b), incident=dict(stage="grade", error="failed")),
            )
            freeze(
                root / "report.json",
                dict(
                    retired=False,
                    quarantined=1,
                    groups=dict(office=dict(scored=1, pending=1, totals=dict(score=0))),
                ),
            )
            path = root / "exports/index.jsonl"
            freeze(path, {})
            export = dict(
                planned=2, exported=1, file=path.name, sha256=sha(path.read_bytes())
            )
            freeze(
                root / "checks" / (export["sha256"] + "-source.json"),
                dict(remote=True, file=path.name, verified=1),
            )
            rows = {a: {}, b: {}}
            with (
                patch.object(accept, "audit_ready"),
                patch.object(
                    accept,
                    "checked_sample",
                    return_value=dict(dataset="office", metrics=dict(score=0)),
                ),
                patch.object(
                    accept.archive, "material", return_value=root / "office/a"
                ),
            ):
                accept.partial_export(root, rows, export)
                self.assertEqual(accept.verified_partial(root, rows)["pending"], 1)
                self.assertFalse((root / "retirement.json").exists())
                path.write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    accept.verified_partial(root, rows)

    def test_resource_readback_independent_of_scores_and_other_failures(self):
        import status
        from core.files import freeze

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stamp = "2026-12-11T01:00:00+00:00"
            freeze(
                root / "cloud.json",
                dict(
                    manifest_sha256="m",
                    active_fc=[],
                    deleted=0,
                    batches=["batch"],
                    observed_at=stamp,
                ),
            )
            runs = {rid: dict(receipt=rid, status="COMPLETED") for rid in ("a", "b")}
            for rid in runs:
                freeze(root / rid, dict(prepared=stamp))
            coverage = dict(
                manifest_sha256="m",
                planned=2,
                allocated=2,
                reused=0,
                scored=1,
                verified=1,
                observed_at=stamp,
                batches=dict(
                    batch=dict(accepted=False, retired=False, partial=dict(pending=1))
                ),
            )
            resources = dict(temporary_fc=[], temporary_tags=[], evidence="cloud.json")

            def reply(action, rid, flag):
                return dict(
                    runId=rid, status="COMPLETED", cleanup=dict(state="completed")
                )

            with (
                patch.object(status, "ROOT", root),
                patch.object(status, "D", root),
                patch.object(
                    status, "round4_receipts", return_value={k: k for k in runs}
                ),
                patch.object(status.abra, "cli", side_effect=reply) as cli,
            ):
                audit = status.resource_audit(coverage, [], runs, resources)
                self.assertTrue(audit["reconciled"])
                with self.assertRaises(ValueError):
                    status.round4_close(coverage, [], audit)
                task = dict(
                    round4=dict(expansion_started=True, resources_reconciled=True)
                )
                status.round4_stage(task, coverage, [], False)
                self.assertEqual(
                    task["round4"]["status"], "resources_closed_with_pending"
                )
                cli.side_effect = lambda a, r, f: (
                    reply(a, r, f)
                    if r == "b"
                    else (_ for _ in ()).throw(TimeoutError())
                )
                audit = status.resource_audit(coverage, [], runs, resources)
                self.assertFalse(audit["reconciled"])
                self.assertEqual(audit["missing"], ["a"])
                self.assertTrue(audit["cleanup"]["b"]["verified"])

    def test_expansion_mirror_and_close_fail_closed(self):
        import cloud, status
        from core.files import freeze, sha

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            folder = d / "runtime/mirror/repo/test"
            freeze(
                folder / "receipt.json",
                dict(
                    uuid="u",
                    tag="test",
                    repo="ns/repo",
                    manifest="m",
                    tags_before={},
                    tags_sha256=sha(encoded({})),
                ),
            )
            freeze(folder / "publishing.json", dict(uuid="u", repo_id="id"))
            freeze(folder / "published.json", dict(repo_id="id", digest="m"))
            repo = dict(id="id", private=True, immutable=True)
            with patch.object(cloud, "D", d), patch.object(status.abra, "cli") as cli:
                cloud.mirror_ownership("repo", repo, {"test": "m"})
                for tags in ({"test": "wrong"}, {"test": "m", "foreign": "x"}, {}):
                    with self.assertRaises(ValueError):
                        cloud.mirror_ownership("repo", repo, tags)
                coverage = dict(verified=1, scored=1, planned=1, allocated=1, reused=0)
                for pending in (["run"], []):
                    with self.assertRaises(ValueError):
                        status.round4_close(coverage, pending, dict(reconciled=False))
                cli.assert_not_called()

    def test_recorded_judge_is_offline_and_keeps_original(self):
        import rescore as r
        from core.files import freeze, sha
        from benchmarks._llm_judge import judge_payload

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            s = r.ledger.Sample("aa", "fixture", 1)
            folder = root / s.path.name / "judge"
            freeze(root / "schedule.json", dict(judge=dict(model="model")))
            ref = dict(
                template="{question} {target} {predicted_answer}",
                question="fixture",
                answer="42",
            )
            digest = sha(encoded(judge_payload(s.dataset, ref, "42", "model")))
            freeze(folder / "0.json", dict(model="model", finish="length", content="A"))
            (folder / "0.request").write_text(digest)
            before = {p.name: p.read_bytes() for p in folder.iterdir()}
            with (
                patch.object(r, "material", return_value=root),
                patch("urllib.request.build_opener") as opener,
            ):
                self.assertEqual(r.recorded_judge(root, s, ref, "42")["score"], 1)
                with self.assertRaises(ValueError):
                    r.recorded_judge(root, s, ref, "changed")
                opener.assert_not_called()
            self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)

    def test_rejudge_after_configuration_change(self):
        import rescore as r
        from benchmarks import _llm_judge as llm
        from core.files import freeze, read, sha

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "experiments/task"
            sample = r.ledger.Sample("aa", "fixture", 1)
            path = d / "batch" / sample.path
            freeze(
                path / "answer.json",
                dict(
                    artifacts=dict(
                        identity=dict(run="original"), archive_sha256="archive"
                    )
                ),
            )
            freeze(
                path / "score.json",
                dict(
                    sample=vars(sample),
                    answer_sha256=sha((path / "answer.json").read_bytes()),
                    result=dict(score=0),
                ),
            )
            ref = dict(
                template="{question} {target} {predicted_answer}",
                question="sum",
                answer="42",
            )
            freeze(path / "reference.json", ref)
            manifest = {sample: dict(reference=sha(encoded(ref)))}
            cfg = read(r.G / "configs/schedule.json")["judge"]
            provider = dict(baseUrl="https://invalid.invalid", apiKey="fixture")
            quota = Quota(d / "quota", "test", provider)

            def reply(label):
                return io.BytesIO(
                    encoded(
                        dict(
                            model=cfg["model"],
                            choices=[
                                dict(finish_reason="stop", message=dict(content=label))
                            ],
                        )
                    )
                )

            with (
                patch.object(r, "D", d),
                patch.object(r.ledger, "manifest", return_value=manifest),
                patch.object(r.grade, "original", return_value=(dict(answer="42"), {})),
                patch.object(r.grade, "stop", return_value=None),
                patch.object(r.grade, "quota", return_value=quota),
                patch.object(r, "material", return_value=path),
                patch.object(r.abra, "provider", return_value=provider),
                patch("urllib.request.build_opener") as opener,
            ):
                send = opener.return_value.open
                send.side_effect = [reply("A"), reply("B"), reply("C")]
                r.rejudge(["batch"], check_only=True)
                self.assertEqual(send.call_count, 0)
                r.rejudge(["batch"])
                r.rejudge(["batch"])
                self.assertEqual(send.call_count, 1)
                configure = llm.configured
                with patch.object(
                    llm,
                    "configured",
                    side_effect=lambda x: dict(
                        configure(x), max_completion_tokens=12345
                    ),
                ):
                    r.rejudge(["batch"])
                self.assertEqual(send.call_count, 2)
                with patch.object(
                    r, "scoring_version", return_value={"adapter": "changed"}
                ):
                    r.rejudge(["batch"])
                    r.rejudge(["batch"])
                self.assertEqual(send.call_count, 3)
                self.assertEqual(read(path / "score.json")["result"]["score"], 0)
                scores = [
                    read(f)["result"]["score"]
                    for f in (d / "checks/rejudge").rglob("result.json")
                ]
                self.assertCountEqual(scores, [1, -1, 0])

    def test_active_dr_pool(self):
        from data.active import restrict
        from live import check_scope
        import json

        mod, lock, _ = adapter("dr_tulu2")
        self.assertEqual(set(lock["active_splits"]), {"web", "finance"})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows"
            rows = [
                dict(id=str(i), split=k)
                for i, k in enumerate(("web", "science", "finance"))
            ]
            lines = [(json.dumps(r) + "\n").encode() for r in rows]
            path.write_bytes(b"".join(lines))
            kept, counts = restrict(
                path, {r["split"]: 1 for r in rows}, lock["active_splits"]
            )
            self.assertEqual(kept, lines[0] + lines[2])
            self.assertEqual(counts, {"web": 1, "finance": 1})
            with (
                patch.object(mod._closed, "selected_pool", return_value=path),
                patch.object(mod, "material", side_effect=lambda r: r["split"]),
            ):
                self.assertEqual(
                    list(mod.prepare(None, lock)), [("0", "web"), ("2", "finance")]
                )
                with self.assertRaises(ValueError):
                    list(mod.prepare(None, lock, {"0", "1"}))
                with self.assertRaises(ValueError):
                    check_scope({"dr_tulu2": ["1"]})

    def test_suspended_judge(self):
        import rescore as r
        from core.files import freeze, read, sha

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "experiments/task"
            ref = dict(split="science")
            with patch("benchmarks._llm_judge.judge_payload", return_value={}):
                with self.assertRaisesRegex(ValueError, "inactive DR"):
                    judge(
                        d / "judge",
                        "dr_tulu2",
                        ref,
                        "fixture",
                        "model",
                        {},
                        self.fail,
                        self.fail,
                    )
            self.assertFalse(list(d.rglob("*.request")))
            sample = r.ledger.Sample("dr_tulu2", "fixture", 1)
            path = d / "batch" / sample.path
            freeze(path / "answer.json", {})
            freeze(path / "reference.json", ref)
            with (
                patch.object(r, "D", d),
                patch.object(
                    r.ledger,
                    "manifest",
                    return_value={sample: dict(reference=sha(encoded(ref)))},
                ),
                patch.object(r.grade, "original", side_effect=self.fail),
                patch.object(r.grade, "quota"),
                patch.object(r, "material", return_value=path),
            ):
                r.rejudge(["batch"])
                result = read(next(d.rglob("batches-*.json")))
                self.assertEqual(result["rows"][0]["skipped"], "suspended")

    def test_label_shapes(self):
        from data.admit import parse

        self.assertEqual(parse('[{"label":"KEEP"},"CHOICE"]', 2), ["KEEP", "CHOICE"])
        for raw in (
            '[{"label":"KEEP","label":"CHOICE"}]',
            '[{"label":"KEEP","extra":1}]',
            '[{"label":"other"}]',
            '[{"label":{"label":"KEEP"}}]',
            '["KEEP","KEEP"]',
            '{"label":"KEEP"}',
        ):
            self.assertEqual(parse(raw, 1), "audit")

    def test_training_review(self):
        from accept import training_review as review

        self.assertEqual(review("ifevalg", 0.75, None, 12), "exclude_partial_or_zero")
        self.assertEqual(review("ifevalg", 1, None, 400000), "candidate")
        self.assertEqual(review("ifevalg", 1, None, 400001), "exclude_length")
        self.assertEqual(review("dr_tulu2", 0.2, "science", None), "suspended")
        self.assertEqual(review("dr_tulu2", 0.2, "science", 400000), "suspended")
        for kind in ("docvqa", "infographicvqa", "textvqa"):
            self.assertEqual(review("vqa", 0.25, kind, 1), "candidate")
        self.assertEqual(review("vqa", 0.25, "chartqa", 1), "retain_score")

    def test_shared_restart(self):
        provider = dict(
            apiKey="fixture",
            baseUrl="https://invalid.invalid",
            models=[dict(id="fixture")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)

            def quota(account="shared"):
                return Quota(path, account, dict(provider, apiKey=account))

            with patch(
                "urllib.request.OpenerDirector.open",
                side_effect=urllib.error.HTTPError(
                    "fixture", 403, "denied", {}, io.BytesIO(b"insufficient_quota")
                ),
            ):
                self.assertEqual(
                    screen.request(provider, b"{}", quota(), "fixture"), "quota"
                )
            self.assertTrue(quota().paused())
            self.assertEqual(
                screen.request(provider, b"{}", quota(), "fixture"), "paused"
            )
            ref = dict(
                template="{question} {target} {predicted_answer}",
                question="sum",
                answer="5",
            )
            with self.assertRaises(QuotaPaused):
                judge(
                    path / "judge",
                    "aa",
                    ref,
                    "5",
                    "fixture",
                    provider,
                    quota().paused,
                    self.fail,
                )
            self.assertFalse(quota("other").paused())
            self.assertEqual(adapter("deepswe")[0].grade(0, dict(reward=1))["score"], 1)
            with patch(
                "urllib.request.OpenerDirector.open",
                side_effect=urllib.error.HTTPError(
                    "fixture", 403, "denied", {}, io.BytesIO(b"forbidden")
                ),
            ):
                self.assertEqual(
                    screen.request(provider, b"{}", quota("other"), "fixture"), "audit"
                )
            self.assertFalse(quota("other").paused())

    def test_fill(self):
        self.assertEqual(
            allocate(
                [
                    ("first", [1, 2], False, True, 1),
                    ("second", [3, 4], False, False, 0),
                    ("third", [5, 6], True, False, 1),
                ],
                3,
            ),
            [("second", [3]), ("third", [5, 6])],
        )


if __name__ == "__main__":
    unittest.main()
