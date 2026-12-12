import io, json, tempfile, threading, unittest, urllib.error
from pathlib import Path
from unittest.mock import patch
from core import ledger as l
from core.files import freeze, read
from core.dispatch import capacities, dispatch
from core.workers import pools
from core.quota import Quota, QuotaPaused
from benchmarks._llm_judge import JudgeExhausted, judge


class Contracts(unittest.TestCase):
    def test_transport_does_not_spend_verdict_budget(self):
        folder = self.root / "judge"

        def call():
            return judge(
                folder,
                "hle_diamond",
                dict(template="{question}", question="q", answer="a"),
                "x",
                "model",
                dict(baseUrl="https://invalid.invalid", apiKey="fixture"),
                lambda: False,
                self.fail,
            )

        def reply(content, finish):
            return io.BytesIO(
                json.dumps(
                    dict(
                        model="model",
                        choices=[
                            dict(finish_reason=finish, message=dict(content=content))
                        ],
                    )
                ).encode()
            )

        valid = json.dumps(
            dict(
                strict=True,
                confidence=80,
                correct="yes",
                reasoning="ok",
                extracted_final_answer="a",
            )
        )
        with patch("urllib.request.build_opener") as opener:
            send = opener.return_value.open
            send.side_effect = [
                reply("{", "length"),
                urllib.error.HTTPError("url", 504, "", {}, io.BytesIO()),
                TimeoutError(),
                reply("{", "length"),
                reply(valid, "max_tokens"),
            ]
            # Each transport failure returns control to the scheduler for backoff.
            for _ in range(2):
                with self.assertRaises(RuntimeError):
                    call()
            self.assertEqual(call()["label"], "yes")
            self.assertEqual(call()["label"], "yes")
            self.assertEqual(send.call_count, 5)
            for call_args in send.call_args_list:
                payload = json.loads(call_args.args[0].data)
                self.assertEqual(payload["reasoning_effort"], "minimal")
                self.assertEqual(payload["temperature"], 0)
                self.assertEqual(payload["max_completion_tokens"], 32768)
            self.assertGreaterEqual(read(folder / "0.json")["timing"]["elapsed_s"], 0)
            self.assertEqual(read(folder / "1.json")["http"], 504)
            self.assertEqual(read(folder / "2.json")["transport"], "read_timeout")
            self.assertEqual(len({p.read_bytes() for p in folder.glob("*.request")}), 1)

            folder = self.root / "invalid"
            send.side_effect = [reply("{", "length") for _ in range(3)]
            for _ in range(2):
                with self.assertRaises(JudgeExhausted):
                    call()
            self.assertEqual(send.call_count, 8)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_manifest(self):
        r = self.root
        freeze(r / "config.json", {})
        freeze(r / "schedule.json", dict(order=["aa", "other"], samples_per_case=2))
        source = r / "selected.py"
        source.write_text("a")
        l.check(r, r, [source], dict(aa={"1": {}}, other={"1": {}}))
        m = dict(aa={"score": (-1, 0, 1)}, other={"score": (0, 1)})
        for i, s in enumerate(l.manifest(r, r)):
            if i == 2:
                with self.assertRaises(ValueError):
                    l.require_scored(r, r, m)
            l.record_answer(
                r, s, dict(run="r", session="s", task="t", execution=str(i)), {}, "stop"
            )
            l.record_score(r, s, dict(score=int(i == 0), label="test"))
            with self.assertRaises(ValueError):
                l.record_score(r, s, dict(score=-1, label="changed"))
        (r / "unselected.py").touch()
        self.assertEqual(l.summary(r, r, m)["groups"]["aa"]["percent"]["score"], 50)
        l.require_scored(r, r, m)
        path = r / "schedule.json"
        schedule = read(path)
        path.write_text(json.dumps(dict(schedule, generation_slots=1)))
        l.require_scored(r, r, m)
        path.write_text(json.dumps(dict(schedule, order=["aa"])))
        with self.assertRaises(ValueError):
            l.summary(r, r, m)
        path.write_text(json.dumps(schedule))
        source.write_text("changed")
        with self.assertRaises(ValueError):
            l.manifest(r, r)

    def test_runtime_isolation(self):
        from core.controller import activate_mode, mode_history
        from core.inventory import strict
        from core.reconcile import retire

        r = self.root
        freeze(r / "config.json", {})
        freeze(r / "schedule.json", dict(order=["aa"]))
        l.check(r, r, [], dict(aa={"1": {}}))
        before = l.manifest(r, r)
        for mode in ("strict", "sample", "sample", "strict"):
            c = dict(isolation_mode=mode)
            (r / "config.json").write_text(json.dumps(c))
            self.assertEqual(strict(c), mode == "strict")
            self.assertEqual(l.manifest(r, r), before)
            activate_mode(r, c)
        self.assertEqual(
            [(e["previous"], e["current"]) for e in mode_history(r)],
            [(None, "strict"), ("strict", "sample"), ("sample", "strict")],
        )
        freeze(r / "quarantine" / next(iter(before)).path / "incident.json", {})
        for mode in ("sample", "strict"):
            (r / "config.json").write_text(json.dumps(dict(isolation_mode=mode)))
            with self.assertRaises(ValueError):
                retire(r, {})
        for c in [
            dict(isolation_mode="typo"),
            dict(isolation_mode="sample", mode="strict"),
        ]:
            (r / "config.json").write_text(json.dumps(c))
            with self.assertRaises(ValueError):
                l.manifest(r, r)

    def test_declared(self):
        from core.files import declared, sha

        folder = self.root / "inputs"
        folder.mkdir()
        file = folder / "patch"
        file.write_bytes(b"")
        hashes = {"patch": sha(b"")}
        self.assertEqual(declared(folder, hashes), {"patch": b""})
        (folder / "extra").touch()
        with self.assertRaises(ValueError):
            declared(folder, hashes)
        (folder / "extra").unlink()
        file.rename(self.root / "other")
        file.symlink_to(self.root / "other")
        with self.assertRaises(ValueError):
            declared(folder, hashes)
        with self.assertRaises(ValueError):
            declared(folder, {"../other": sha(b"")})

    def test_capacity(self):
        groups = [("a", list(range(128)), True, False, 0)]
        for total, busy, expected in [
            (None, 128, 16),
            (130, 128, 2),
            (128, 128, 0),
            (128, 0, 1),
        ]:
            a, v = dispatch(
                groups,
                list(range(16)),
                capacities(dict(slots=128, sandbox_slots=total)),
                busy,
                0,
            )
            self.assertEqual(len(v), expected)
            self.assertLessEqual(
                sum(len(ids) for _, ids in a) + busy + len(v), total or 144
            )

    def test_archive(self):
        stop = threading.Event()
        with pools(dict(grading_workers=1, archive_workers=1)) as p:
            try:
                for key, n in [("submit", 4), ("fast_grade", 1)]:
                    for _ in range(n):
                        p[key].submit(stop.wait, 5)
                self.assertEqual(p["archive"].submit(int, "1").result(timeout=1), 1)
            finally:
                stop.set()

    def test_quota(self):
        provider = dict(
            apiKey="fixture",
            baseUrl="https://invalid.invalid",
            models=[dict(id="model")],
        )
        q = Quota(self.root, "shared", provider)

        def call():
            return judge(
                self.root / "judge",
                "aa",
                dict(template="{question}", question="q", answer="a"),
                "x",
                "model",
                provider,
                q.paused,
                lambda: q.stop("run", "judge"),
            )

        def reply(content):
            return io.BytesIO(
                json.dumps(
                    dict(
                        model="model",
                        choices=[
                            dict(finish_reason="stop", message=dict(content=content))
                        ],
                    )
                ).encode()
            )

        error = urllib.error.HTTPError(
            "url", 403, "", {}, io.BytesIO(b"quota_exceeded")
        )
        with patch("urllib.request.build_opener") as opener:
            send = opener.return_value.open
            send.side_effect = [error, reply("5"), reply("A")]
            with self.assertRaises(QuotaPaused):
                call()
            self.assertTrue(Quota(self.root, "shared", provider).paused())
            with self.assertRaises(QuotaPaused):
                call()
            q.recover()
            self.assertEqual(call()["score"], 1)
            self.assertEqual(call()["score"], 1)
            self.assertEqual(send.call_count, 3)


class JournalRotation(unittest.TestCase):
    def test_chain_and_conflicts(self):
        from pathlib import Path
        from backends.collect import join_sessions

        header = dict(type="session", id="s")
        first = dict(id="a", parentId=None)
        second = dict(id="b", parentId="a")
        logs = [
            (Path("late"), "2", [header, first, second]),
            (Path("early"), "1", [header, first]),
        ]
        (merged,) = join_sessions(logs)
        self.assertEqual(merged[2], [header, first, second])
        self.assertEqual(len(merged[3]), 2)
        for extra in (
            dict(id="b", parentId="a", changed=True),
            dict(id="c", parentId="a"),
            dict(id="c", parentId="missing"),
        ):
            with self.assertRaises(ValueError):
                list(join_sessions(logs + [(Path("other"), "3", [header, extra])]))
