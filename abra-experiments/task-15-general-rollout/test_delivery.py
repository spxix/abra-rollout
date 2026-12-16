"""Counterexamples for candidate identity, trial cache linkage and zero-selection delivery."""

import tempfile
import gzip
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
from series import encoded, freeze, sha
from proof import post, transfer_cache, rebuild
from release import partition, lengths
from screen import request_sha, blind, journal
from transport import packed


class Attachment(unittest.TestCase):
    def test_filtered_terminal_keeps_test_separate(self):
        from core import ledger
        from release import filtered_delivery

        sample = ledger.Sample("tmax", "fixture", 1)
        row = dict(
            complete=False,
            selected=False,
            score=0,
            delivery=[],
            sample=1,
            case_sha256="case",
            identity={},
            item="tmax",
            termination="error",
            archive_sha256="archive",
        )
        raw = dict(
            wire=[("abra.response", dict(finish_reason="content_filter"))],
            ready_matches=False,
            calls=[],
            answer_sha256=sha(b""),
            receipt=dict(command_exit=0),
        )
        log = b"E    ModuleNotFoundError: missing dependency"
        files = {"test.log": log, "reward.txt": b"0"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            freeze(root / "config.json", {})
            freeze(root / sample.path / "answer.json", dict(artifacts={}))
            freeze(root / "reference.json", {})
            manifest = {sample: dict(reference=sha(encoded({})))}
            with (
                patch("backends.analysis_host.configure"),
                patch("core.grade.original", return_value=(raw, files)),
                patch("core.archive.material", return_value=root),
                patch("core.ledger.manifest", return_value=manifest),
            ):
                result = filtered_delivery(root, sample, row)
                self.assertEqual(result["score"], 0)
                self.assertEqual(
                    result["test"],
                    dict(
                        score=None, issue="tmax_environment_signal", log_sha256=sha(log)
                    ),
                )
                files["test.log"] = b"1 failed"
                self.assertEqual(
                    filtered_delivery(root, sample, row)["test"]["score"], 0
                )
                files["test.log"] = log
                for reward in (b"1", b"invalid"):
                    files["reward.txt"] = reward
                    with self.assertRaises(ValueError):
                        filtered_delivery(root, sample, row)
                files["reward.txt"] = b"0"
                raw["ready_matches"] = True
                with self.assertRaises(ValueError):
                    filtered_delivery(root, sample, row)

    def test_verified_offset_normalization(self):
        from pending import offset_turns

        data = dict(
            turns=1, evidence=[[1, "thinking@2484", ""], [1, "thinking@6666", ""]]
        )
        diag = dict(
            input_sha256="id",
            accepted=False,
            turns=1,
            category="GAME",
            grounds="dominant",
            types=["int", "int"],
            response=sha(b'["GAME","dominant",2484,6666]'),
        )
        self.assertEqual(
            offset_turns(data, diag, "id"), (["GAME", "dominant", 1, 1], [2484, 6666])
        )
        for wrong in (
            dict(diag, response=sha(b"other")),
            dict(diag, input_sha256="other"),
            dict(diag, category="LOOP"),
            dict(diag, accepted=True),
        ):
            with self.assertRaises(ValueError):
                offset_turns(data, wrong, "id")
        with self.assertRaises(ValueError):
            offset_turns(dict(data, evidence=2 * data["evidence"]), diag, "id")
        only = dict(diag, bounds=[1, 2], response=sha(b'["GAME","dominant",1,2]'))
        self.assertEqual(offset_turns(data, only, "id")[0], ["GAME", "dominant", 1, 1])
        with self.assertRaises(ValueError):
            offset_turns(dict(data, turns=2), dict(only, turns=2), "id")

    def test_filter_after_tool(self):
        from core import decisions, ledger

        sample = ledger.Sample("science_python", "fixture", 1)
        events = ["run.started", "run.failed"]
        meta = dict(trace=dict(turns=2, calls=1, unpaired=0), delivery=events)
        pair = dict(id="c", name="stateful_python_code_exec")
        raw = dict(
            ready_matches=False,
            receipt=dict(stop_reason="error"),
            answer_sha256=sha(b"fragment"),
            wire=[
                ("abra.response", dict(finish_reason=k))
                for k in ("tool_calls", "content_filter")
            ],
            calls=[pair],
            tools=[dict(pair, error=False)],
            stops=[],
            assistants=[dict(stopReason=k) for k in ("toolUse", "error")],
        )
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(decisions.archive, "material", return_value=Path(d)),
        ):

            def score(a, m):
                with patch.object(decisions.grade, "original", return_value=(a, {})):
                    return decisions.independent(
                        Path(d), sample, {}, dict(stop="error", platform="failed"), m
                    )

            self.assertEqual(score(raw, meta)[0]["score"], 0)
            for a, m in [
                (dict(raw, tools=[]), meta),
                (dict(raw, ready_matches=True), meta),
                (dict(raw, ready_conflict=True), meta),
                (raw, dict(meta, delivery=[*events, "answer"])),
                (raw, dict(meta, trace=dict(meta["trace"], unpaired=1))),
                (dict(raw, tools=[dict(pair, id="different")]), meta),
            ]:
                with self.assertRaises(ValueError):
                    score(a, m)

    def test_strict_format_recovery(self):
        from inspection import numeric_ids, focus_ids

        self.assertEqual(focus_ids('{"1":"N","12":"C"}', {}), {"12": "C"})
        for x in ['{"0":"C"}', '{"12":"G"}', '{"1":"N","1":"K"}', '{"1":["C"]}']:
            with self.assertRaises(ValueError):
                focus_ids(x, {})

        self.assertEqual(numeric_ids('[1, "2", "12"]'), [1, 2, 12])
        for wrong in (
            "[true]",
            "[0]",
            '["13"]',
            "[1.0]",
            '["01"]',
            '["3-4"]',
            '["N"]',
            '[" 2"]',
            "[{}]",
            '{"1":1}',
            "invalid",
        ):
            with self.assertRaises(ValueError):
                numeric_ids(wrong)

    def test_original_or_abort(self):
        from benchmarks import deepcoder

        data = {"input.json": b'{"n":12}', "runner.py": b'print("ok")'}
        spec = dict(
            command="python3 /tests/runner.py",
            files={k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()},
        )
        shipped, verify, timeout = packed(data, spec, 1800)
        self.assertEqual(deepcoder.packed(data, spec, 1800), (shipped, verify, timeout))
        with self.assertRaises(ValueError):
            deepcoder.packed(dict(data, **{"input.json": b"changed"}), spec, 1800)
        self.assertEqual(timeout, 1800)
        self.assertEqual(shipped["runner.py"], data["runner.py"])
        for valid in (True, False):
            with tempfile.TemporaryDirectory() as d:
                tmp = Path(d)
                for k, raw in shipped.items():
                    (tmp / k).write_bytes(raw)
                if not valid:
                    (tmp / "input.json.gz").write_bytes(gzip.compress(b"{}"))
                run = subprocess.run(
                    ["sh", "-c", verify["command"].replace("/tests/", d + "/")],
                    capture_output=True,
                )
                self.assertEqual(run.returncode, 0 if valid else 73)
                self.assertEqual(run.stdout, b"ok\n" if valid else b"")
                if valid:
                    self.assertEqual(
                        (tmp / "input.json").read_bytes(), data["input.json"]
                    )
                else:
                    self.assertFalse((tmp / "input.json").exists())


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.trial = Path(tmp.name) / "trial"
        self.final = Path(tmp.name) / "final"
        self.policy = post.policy(
            {"model": "fixture", "service": "mock", "quota": "mock"}
        )
        self.row = dict(
            sample_sha256="a",
            projection_sha256="p",
            item="deepmath",
            teacher={"model": "demo"},
        )
        self.vote = dict(**self.row, reasons=[], action="KEEP", votes={})
        for mode in post.PROMPTS:

            def fake(path, judge, body, m):
                prefix = path / "attempts" / m
                freeze(prefix.with_suffix(".start"), dict(request=sha(body), mode=m))
                freeze(prefix.with_suffix(".end"), dict(status="ok"))
                return dict(receipt=m, status="ok", labels="N" * 12)

            with patch.object(post, "fetch", side_effect=fake):
                self.vote["votes"][mode] = post.classify(
                    self.trial, self.policy, self.row, mode, ["mock"] * 12, False
                )

    def test_receipt_linkage(self):
        self.assertEqual(
            transfer_cache(
                self.trial, self.final, self.policy, [self.row], [self.vote]
            ),
            3,
        )
        for mode in post.PROMPTS:
            self.assertEqual(
                post.classify(
                    self.final, self.policy, self.row, mode, ["mock"] * 12, True
                ),
                self.vote["votes"][mode],
            )
        (self.trial / "attempts/a.start").write_bytes(
            encoded(dict(request="wrong", mode="a"))
        )
        with self.assertRaises(ValueError):
            transfer_cache(self.trial, self.final, self.policy, [self.row], [self.vote])

    def test_variant_and_missing_line(self):
        self.assertEqual(rebuild([], []), (sha(b""), []))
        self.assertEqual(lengths([])["supervision_tokens"]["total"], 0)
        with self.assertRaises(ValueError):
            transfer_cache(self.trial, self.final, self.policy, [self.row], [])
        with self.assertRaises(ValueError):
            transfer_cache(
                self.trial, self.final, self.policy, [self.row] * 2, [self.vote] * 2
            )
        with self.assertRaises(ValueError):
            transfer_cache(
                self.trial,
                self.final,
                self.policy,
                [dict(self.row, projection_sha256="z")],
                [self.vote],
            )
        self.assertEqual(
            partition({"score": 1, "selected": True}, self.vote), "retained"
        )
        self.assertEqual(
            partition({"score": 1, "selected": True}, dict(action="DROP")),
            "screen_exclusion",
        )

    def test_cache_not_reusable_on_different_request(self):
        self.vote["votes"]["a"]["input_sha256"] = "0" * 64
        with self.assertRaises(FileNotFoundError):
            transfer_cache(self.trial, self.final, self.policy, [self.row], [self.vote])
        self.assertFalse(self.final.exists())

    def test_blind_protocol(self):
        item = dict(turns=2, evidence=[])
        self.assertNotEqual(request_sha(item, "a"), request_sha(item, "b"))
        self.assertNotEqual(
            request_sha(item, "a"), request_sha(dict(item, turns=3), "a")
        )
        self.assertEqual(blind.parse('["KEEP","none",0,0]', 2)[0], "KEEP")
        with self.assertRaises(ValueError):
            blind.parse('["GAME","dominant",1,3]', 2)
        f = self.trial / "votes"
        f.write_text('{"status":"ok","seq":1,"mode":"a"}\n' * 2)
        with self.assertRaises(ValueError):
            journal(f)
