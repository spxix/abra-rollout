"""Protocol boundaries, shared reservations and wire-level failure controls."""

import json, tempfile, threading, unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from backends import collect
from core import allocation, decisions, units
from core.files import encoded, read
from benchmarks._llm_judge import judge, TransportExhausted


class Protocol(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_exhausted_replay_requires_all_and_only_recorded_calls(self):
        from core import ledger, replay
        from core.files import sha, freeze
        from benchmarks._llm_judge import judge_payload, JudgeExhausted
        from unittest.mock import patch

        s = ledger.Sample("aa", "fixture", 1)
        ref = dict(template="{question}", question="q", answer="a")
        freeze(self.root / "schedule.json", dict(judge=dict(model="model")))
        payload = sha(encoded(judge_payload("aa", ref, "x", "model"))).encode()
        for outcome, error in [
            (dict(model="model", finish="length", content=""), JudgeExhausted),
            (dict(http=503), TransportExhausted),
        ]:
            folder = self.root / error.__name__
            folder.mkdir()

            def run():
                return replay.recorded_judge(self.root, s, ref, "x", folder=folder)

            with patch("urllib.request.build_opener") as remote:
                for i in range(4):
                    (folder / f"{i}.request").write_bytes(payload)
                    freeze(folder / f"{i}.json", outcome)
                    with self.assertRaises(error if i == 2 else ValueError) as raised:
                        run()
                    self.assertEqual(isinstance(raised.exception, error), i == 2)
                remote.assert_not_called()

    def test_archived_campaign_checks_the_dispatch_commit(self):
        from core import ledger
        from core.files import freeze
        from unittest.mock import patch

        root = self.root
        source = root / "module.py"
        source.write_bytes(b"old")
        freeze(root / "config.json", dict(campaign="fixture", source_commit="a" * 40))
        freeze(root / "schedule.json", dict(order=["aa"]))
        ledger.check(root, root, [source], {"aa": {"fixture": {}}})
        source.write_bytes(b"new")
        with self.assertRaisesRegex(ValueError, "runtime changed"):
            ledger.manifest(root, root)
        with patch("subprocess.check_output", return_value=b"old") as git:
            self.assertEqual(len(ledger.manifest(root, root, archived=True)), 1)
            self.assertEqual(
                git.call_args.args[0][2], "a" * 40 + ":" + root.name + "/module.py"
            )
            git.return_value = b"wrong"
            with self.assertRaisesRegex(ValueError, "historical source drift"):
                ledger.manifest(root, root, archived=True)

    def test_dotfile_transport(self):
        import subprocess
        from benchmarks.tmax import verifier_paths
        from core.files import sha

        original = dict(path="/tests/.fixture", sha256=sha(b"fixture"))
        post = dict(files={"test-0": dict(original)}, command="test -f /tests/.fixture")
        verifier_paths(post)
        with self.assertRaises(ValueError):
            verifier_paths(
                dict(files={"x": dict(original), "y": post["files"]["test-0"]})
            )
        for path in ("/tests/../etc", "/tmp/.test", "/tests/..", "/tests/.x;echo"):
            with self.assertRaises(ValueError):
                verifier_paths(dict(files={"test-0": dict(original, path=path)}))
        (self.root / "_transfer_0").write_bytes(b"fixture")
        subprocess.run(
            ["bash", "-c", post["command"].replace("/tests/", "./")],
            cwd=self.root,
            check=True,
        )
        self.assertEqual(sha((self.root / ".fixture").read_bytes()), original["sha256"])
        self.assertFalse((self.root / "_transfer_0").exists())

    def test_recovery_is_limited_to_an_unstarted_verifier_path_failure(self):
        from unittest.mock import patch
        from uuid import uuid4
        from core import archive, campaign, ledger, reconcile
        from core.files import freeze, sha

        root = self.root
        s = ledger.Sample("tmax", "fixture", 1)
        rid, cid = str(uuid4()), "case"
        run = root / "runs" / rid
        freeze(root / "manifest.sha256", "manifest")
        freeze(root / "config.json", {})
        freeze(root / "evidence.json", {"run": rid})
        path = root / "release.json"
        freeze(
            path,
            dict(
                sha256=sha((root / "evidence.json").read_bytes()),
                proof="evidence.json",
                run=rid,
                id=cid,
                no_valid_answer=True,
                infra_confirmed=True,
                failure="verifier_path",
            ),
        )
        quarantine = root / "quarantine" / s.path / "incident.json"
        freeze(
            quarantine,
            dict(
                sample=vars(s),
                incident=dict(key=["archive", rid + "/" + cid, s.dataset]),
            ),
        )
        spec = dict(
            execution_env="dind",
            mode="solve",
            prompt_sha256=sha(b"q"),
            allow_internet=True,
            image="img@sha256:" + "0" * 64,
            post_verify=dict(
                files={"test-0": dict(path="/tests/.fixture", sha256=sha(b"x"))},
                command="true",
            ),
        )
        files = {
            "task_spec.json": encoded(spec),
            "instruction.md": b"q",
            "test-0": b"x",
        }
        record = dict(
            sample=vars(s), files={k: sha(v) for k, v in files.items()}, backend="dind"
        )
        freeze(
            run / "receipt.json",
            dict(
                experiment=root.name,
                kind="answer",
                run_id=rid,
                ids=[cid],
                inputs={cid: record},
            ),
        )
        item = dict(
            id=cid,
            state="failed",
            failure=dict(source="sandbox", code="harness_error"),
            error="Invalid verifier path",
            stats=dict(model=dict(calls=1)),
        )
        status = dict(status="COMPLETED", result=[item], runId=rid)
        rows = {s: record}
        with (
            patch.object(archive, "PRIVATE", root / "private"),
            patch.object(ledger, "manifest", return_value=rows),
            patch.object(campaign, "source_version", return_value="a" * 40),
            patch.object(reconcile.abra, "cli", return_value=status),
            patch.object(reconcile.abra, "preflight"),
        ):
            original = archive.inputs(root, s, "answer", "dind")
            original.mkdir(parents=True)
            for k, v in files.items():
                (original / k).write_bytes(v)
            with self.assertRaises(ValueError):
                reconcile.release(root, path)
            self.assertTrue(quarantine.exists())
            self.assertFalse((run / "case.released.json").exists())
            item["stats"]["model"]["calls"] = 0
            reconcile.release(root, path)
            reconcile.release(root, path)
            self.assertFalse(quarantine.exists())
            self.assertTrue((run / "case.quarantine.json").exists())
            updated = dict(rows)
            reconcile.apply_repair(root, updated, archive.repair_path(root, s))
            self.assertEqual(
                [k for k, v in record["files"].items() if updated[s]["files"][k] != v],
                ["task_spec.json"],
            )
            self.assertEqual(read(original / "task_spec.json"), spec)
            (archive.inputs(root, s, "answer", "dind") / "test-0").write_bytes(b"y")
            with self.assertRaises(ValueError):
                reconcile.apply_repair(root, dict(rows), archive.repair_path(root, s))

    def test_unstable_gym_full_score(self):
        from benchmarks._gym import AmbiguousGymVerdict, match_original

        passed = dict(score=1, checks=[True, True])
        failed = dict(score=0, checks=[True, False])
        variants = [failed, passed, failed]
        with self.assertRaises(AmbiguousGymVerdict) as result:
            match_original(variants, passed)
        self.assertEqual(result.exception.first, passed)
        self.assertEqual(result.exception.evidence["matching"], 1)
        self.assertEqual(result.exception.evidence["draws"], 3)
        self.assertEqual(match_original(variants, failed), failed)
        self.assertEqual(match_original([passed, passed], passed), passed)
        with self.assertRaisesRegex(ValueError, "not reproduced"):
            match_original([failed], passed)
        with self.assertRaisesRegex(ValueError, "not reproduced"):
            match_original([], passed)

    def test_selection(self):
        row = dict(
            trace=dict(
                turns=2,
                missing=1,
                normal_missing=1,
                redacted=0,
                thinking_mismatch=0,
                unpaired=0,
                tool_errors=1,
            ),
            k3=dict(
                assistant_turns=2,
                missing_thinking_turns=1,
                redacted=0,
                full_tokens=400000,
            ),
            complete=True,
            score=1,
            archive_verified=True,
            replay_verified=True,
        )
        self.assertTrue(all(decisions.select(row).values()))
        flags = decisions.select(dict(row, replay_verified=False))
        self.assertTrue(flags["full_score"])
        self.assertFalse(flags["original"])
        for field in ("unpaired", "thinking_mismatch", "redacted"):
            self.assertFalse(
                all(
                    decisions.select(
                        dict(row, trace=dict(row["trace"], **{field: 1}))
                    ).values()
                )
            )
        for key, value in (("full_tokens", 400001), ("missing_thinking_turns", 2)):
            self.assertFalse(
                all(
                    decisions.select(
                        dict(row, k3=dict(row["k3"], **{key: value}))
                    ).values()
                )
            )
        row["trace"].update(missing=2, normal_missing=2)
        row["k3"]["missing_thinking_turns"] = 2
        self.assertFalse(decisions.select(row)["thinking"])

    def test_release(self):
        root = self.root
        allocation.init(root, ["a", "b", "c", "d"], units.CAPACITY)
        allocation.grant(root, dict(a=dict(slots=127), b=dict(slots=1)))
        old = allocation.acquire(root / "a")
        allocation.grant(root, dict(a=dict(slots=77)))
        with self.assertRaises(ValueError):
            allocation.grant(root, dict(c=dict(slots=1)))

        def close(n, previous):
            return allocation.acquire(
                root / "a",
                dict(
                    reserved=dict(answer=n),
                    applied_capacity=previous,
                    judge_reserved=0,
                    tool_reserved=0,
                ),
            )

        new = close(114, old)
        self.assertEqual(allocation.acquire(root / "a"), new)

        def race(name):
            try:
                return allocation.grant(root, {name: dict(slots=13)})["slots"]
            except ValueError:
                return None

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(list(pool.map(race, ["c", "d"])), [128, None])
        close(77, new)
        self.assertEqual(
            allocation.grant(root, dict(c=dict(slots=25), d=dict(slots=25)))["slots"],
            128,
        )
        self.assertTrue(
            all(
                json.loads(line)["occupied"]["slots"] <= 128
                for line in (root / "allocations.jsonl").read_text().splitlines()
            )
        )

    def test_resize_across_service_modes(self):
        root = self.root
        limits = dict(
            allocation.ZERO, slots=1, judge_workers=1, sandbox_slots=1, service_slots=2
        )
        allocation.init(root, ["a", "b"], limits)
        separate = dict(limits, service_slots=0)
        allocation.grant(root, {"a": separate, "b": {"service_slots": 2}})
        a = root / "a"
        busy = {"reserved": {"answer": 1}, "judge_reserved": 1, "tool_reserved": 0}
        self.assertEqual(allocation.acquire(a), separate)
        allocation.grant(root, {"a": allocation.ZERO})
        # Restart before acknowledging the shrink. The last grant is still held.
        self.assertEqual(allocation.acquire(a), allocation.ZERO)
        for key in ("slots", "judge_workers", "sandbox_slots"):
            with self.assertRaises(ValueError):
                allocation.grant(root, {"b": {key: 1}})
        snapshot = dict(busy, applied_capacity=allocation.ZERO, shared_service=False)
        allocation.acquire(a, snapshot)
        with self.assertRaises(ValueError):
            allocation.grant(root, {"b": limits})
        allocation.acquire(a, dict(snapshot, reserved={}, judge_reserved=0), done=True)
        self.assertEqual(allocation.grant(root, {"b": limits}), limits)

        b = root / "b"
        applied = allocation.acquire(b)
        allocation.grant(root, {"b": allocation.ZERO})
        allocation.acquire(b, dict(busy, applied_capacity=applied, shared_service=True))
        allocation.acquire(b)
        with self.assertRaises(ValueError):
            allocation.grant(root, {"a": {"service_slots": 1}})
        # A legacy snapshot without the sharing flag still charges both lanes.
        allocation.acquire(b, dict(busy, applied_capacity=allocation.ZERO))
        self.assertEqual(allocation.totals(read(root / "allocation.json")), limits)
        allocation.acquire(
            b,
            dict(snapshot, shared_service=True, reserved={}, judge_reserved=0),
            done=True,
        )
        self.assertEqual(allocation.grant(root, {"a": limits}), limits)

    def test_history_and_gaps(self):
        self.assertEqual(
            collect.http_attempts([dict(customType="abra.http", data={"status": 200})]),
            [],
        )
        meta = dict(
            call=3, attempt=1, started_ms=123, route="endpoint", secret="private"
        )
        rows = [dict(customType="abra.http.start", data=meta)]
        self.assertIsNone(collect.http_attempts(rows)[0]["status"])
        rows.append(
            dict(
                customType="abra.http.headers",
                data=dict(meta, status=401, headers_ms=124, request_id="req-1"),
            )
        )
        self.assertNotIn("private", str(collect.http_attempts(rows)))
        with self.assertRaises(ValueError):
            collect.http_attempts(rows + rows)

    def test_judge_requests(self):
        observed = []
        plan = []

        class Server(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["content-length"]))
                status, identifier, broken = plan.pop(0)
                observed.append((status, identifier))
                self.send_response(status)
                if identifier:
                    self.send_header("x-ReQuEsT-Id", identifier)
                self.send_header("X-Private", "no-leak")
                self.end_headers()
                self.wfile.write(
                    b"data: {"
                    if broken
                    else encoded(
                        dict(
                            model="mock",
                            choices=[
                                dict(finish_reason="stop", message=dict(content="A"))
                            ],
                        )
                    )
                )

        server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for name, statuses in enumerate(
            ([200], [503, 200], [503] * 3, [503, 200], [200])
        ):
            observed.clear()
            path = self.root / str(name)
            for n, status in enumerate(statuses):
                plan.append(
                    (
                        status,
                        None if name == 4 else f"req-{name}-{n}",
                        name == 3 and n == 1,
                    )
                )

            def call():
                return judge(
                    path,
                    "aa",
                    dict(template="{question}", question="q", answer="a"),
                    "x",
                    "mock",
                    dict(
                        baseUrl=f"http://127.0.0.1:{server.server_port}",
                        apiKey="no-leak",
                        stream_recovery=name == 3,
                        audit=dict(service="fixture", run="r", session="s", task="t"),
                    ),
                    lambda: False,
                    self.fail,
                )

            for i, status in enumerate(statuses):
                if status == 200 and name != 3:
                    call()
                else:
                    with self.assertRaises(
                        TransportExhausted if i == 2 else RuntimeError
                    ):
                        call()
            attempts = [read(p) for p in sorted(path.glob("*.http"))]
            self.assertEqual(len(attempts), len(statuses))
            self.assertEqual(
                [(r["status"], r["request_id"]) for r in attempts], observed
            )
            self.assertEqual(
                [(r["call"], r["attempt"]) for r in attempts],
                [(1, i + 1) for i in range(len(statuses))],
            )
            self.assertTrue(
                all(
                    r["headers_ms"] >= r["started_ms"] and r["task"] == "t"
                    for r in attempts
                )
            )
            self.assertNotIn("no-leak", str(attempts))


class CampaignAccountScope(unittest.TestCase):
    def test_shared_default_and_frozen_exclusive(self):
        from core import campaign, inventory
        from core.files import freeze
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertFalse(campaign.exclusive_account(root, {}))
            freeze(root / "preflight.json", dict(active=0))
            self.assertTrue(campaign.exclusive_account(root, {}))
            with patch.object(
                inventory, "scan", return_value=[dict(runId="other", status="RUNNING")]
            ):
                watch = inventory.Inventory(
                    root, dict(isolation_mode="sample", monitor_inventory=True), None
                )
                self.assertEqual(watch.blockers({}), ["other"])

    def test_dind_resources_frozen_across_shards(self):
        from core import campaign
        from core.files import freeze, sha, write
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = dict(
                commit="a" * 40,
                control="teacher",
                teachers=dict(teacher=dict(provider={})),
                judge={},
                scoring={},
                solve_timeout_sec=60,
                resources=dict(cpuMillis=6000, memoryMiB=16384),
                resources_by_dataset=dict(tool=dict(ephemeralStorageGiB=160)),
            )
            freeze(root / "allocation.json", {})
            freeze(root / "experiment.sha256", sha(encoded(cfg)))
            freeze(root / "build.json", {})
            freeze(root / "images/before.json", {})
            with (
                patch.object(campaign, "experiment", return_value={"config": cfg}),
                patch.object(campaign, "private", return_value=root),
                patch.object(campaign, "job_list", return_value=[]),
                patch.object(campaign, "source_version", return_value="b" * 40),
                patch.object(campaign.build, "version", return_value=cfg["commit"]),
                patch.object(campaign.build, "verified", return_value="image"),
                patch.object(campaign.abra, "cli", return_value={"revision": "v"}),
                patch.object(campaign.abra, "preflight", return_value={}),
                patch("core.grade.quota") as quota,
            ):
                quota.return_value.paused.return_value = False
                campaign.control(root, None, None)
                shard = dict(teacher="teacher")
                config = campaign.config_for(root, shard)
                self.assertEqual(
                    campaign.abra.resources(config, "tool"),
                    dict(cfg["resources"], ephemeralStorageGiB=160),
                )
                self.assertEqual(
                    campaign.abra.resources(config, "other"), cfg["resources"]
                )
                config["resources_by_dataset"]["tool"]["ephemeralStorageGiB"] = 50
                write(root / "runtime.json", encoded(config), replace=True)
                with self.assertRaises(ValueError):
                    campaign.config_for(root, shard)

    def test_exclusive_blocks_unowned_run(self):
        from core import campaign
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = dict(
                commit="a" * 40,
                control="model",
                teachers={"model": {"provider": {}}},
                exclusive_account=True,
            )
            with (
                patch.object(campaign, "experiment", return_value={"config": cfg}),
                patch.object(campaign.build, "version", return_value=cfg["commit"]),
                patch.object(campaign, "source_version", return_value="b" * 40),
                patch.object(campaign.abra, "cli", return_value={"revision": "v"}),
                patch.object(campaign.abra, "preflight", return_value={}),
                patch.object(
                    campaign.inventory, "scan", return_value=[dict(runId="other")]
                ),
                patch.object(campaign.build, "default") as submit,
            ):
                with self.assertRaises(ValueError):
                    campaign.control(root, None, None)
                cfg["exclusive_account"] = "false"
                with self.assertRaises(ValueError):
                    campaign.control(root, None, None)
                submit.assert_not_called()


class InventoryGuard(unittest.TestCase):
    def test_shared_local_and_dind_without_mutation(self):
        from core.campaign import check_inventory

        def check(name="collie", jobs=(), exclusive=False, reuse=True, **base):
            shard = dict(units=dict(unit=dict(dataset=name)))
            check_inventory(
                dict(sandboxes={"other": "existing"}),
                jobs,
                dict(shards=dict(one=shard)),
                base,
                exclusive=exclusive,
                reuse=reuse,
            )

        check()
        check(name="finqa")
        for options in [
            dict(jobs=[1]),
            dict(exclusive=True),
            dict(reuse=False),
            dict(name="finqa",jobs=[1]),
            dict(backends={"collie": "fc"}),
        ]:
            with self.assertRaises(ValueError):
                check(**options)


class CollectionReservations(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        from core import campaign

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.enterContext(patch.object(campaign, "PRIVATE", self.base / "private"))

    def reserve(self, name, purpose="collection", case="fixture"):
        from core import campaign
        from core.files import sha

        doc = dict(rows=[dict(dataset="example", item="example", id=case)])
        raw = encoded(doc)
        cfg = dict(training=["example"], index_sha256=sha(raw))
        if purpose != "collection":
            cfg["purpose"] = purpose
        campaign.reserve_index(self.base / name, cfg, doc, raw)

    def test_validation_and_recovery_are_not_formal_reservations(self):
        from core import campaign

        self.reserve("trial", "validation")
        self.reserve("restart", "validation")
        self.assertEqual(campaign.reserved_ids(["example"]), {"example": set()})
        self.assertEqual(
            campaign.reserved_ids(["example"], purpose="validation"),
            {"example": {"fixture"}},
        )
        self.reserve("t28-formal")
        self.reserve("t28-formal")
        with self.assertRaisesRegex(ValueError, "prior collection"):
            self.reserve("other")
        self.assertFalse(
            (campaign.private(self.base / "other") / "index.json").exists()
        )
        self.reserve("another", "collection", "other-case")
        self.assertEqual(
            campaign.reserved_ids(["example"]), {"example": {"fixture", "other-case"}}
        )

    def test_purpose_and_owner_are_immutable(self):
        from core import campaign

        self.reserve("formal")
        with self.assertRaises(ValueError):
            self.reserve("formal", "validation")
        with self.assertRaises(ValueError):
            self.reserve("somewhere/formal")
        self.reserve("probe", "validation", "other")
        with self.assertRaises(ValueError):
            self.reserve("probe")
        (campaign.private(self.base / "probe") / "index.json").write_bytes(
            encoded(dict(rows=[]))
        )
        self.assertEqual(campaign.reserved_ids(["example"]), {"example": {"fixture"}})
        with self.assertRaises(ValueError):
            campaign.reserved_ids(["example"], purpose="validation")

    def test_unlabelled_history_is_never_inferred_from_name(self):
        from core import campaign
        from core.files import freeze

        legacy = campaign.private(self.base / "t28-pilot")
        freeze(
            legacy / "index.json", dict(rows=[dict(dataset="example", id="fixture")])
        )
        with self.assertRaisesRegex(ValueError, "prior collection"):
            self.reserve("production")
        with self.assertRaises(ValueError):
            self.reserve("test", "unsupported")

    def test_concurrent_initializers_cannot_double_book(self):
        from core import campaign

        def reserve(name):
            try:
                self.reserve(name)
                return True
            except ValueError as exc:
                self.assertIn("prior collection", str(exc))
                return False

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(reserve, ["one", "two"])), 1)
        self.assertEqual(len(list(campaign.indexes())), 1)
