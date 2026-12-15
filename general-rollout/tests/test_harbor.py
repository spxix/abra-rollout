import json, unittest
from benchmarks import swe_rebench
from benchmarks.deepcoder.runner import verdict


class PublisherEvidence(unittest.TestCase):
    def test_swe_network_and_inplace_evidence(self):
        from unittest.mock import Mock, patch

        cfg = '[environment]\nworkdir="/app"\n[agent]\ntimeout_sec=3000\n[verifier]\ntimeout_sec=2400'
        renderer = Mock()
        renderer.task_toml.return_value = cfg
        renderer.config_json.return_value = '{"FAIL_TO_PASS":["case"], "PASS_TO_PASS":[]}'
        renderer.verifier_files.return_value = {"tests/test.sh": "true"}
        row = {"id": "fixture", "prompt": "test"}
        with (patch.object(swe_rebench, "publisher", return_value=renderer),
              patch.object(swe_rebench, "source", return_value={}),
              patch.object(swe_rebench, "selected", return_value=[row])):
            (_, (files, spec, ref)), = swe_rebench.prepare(None, {}, {"fixture"})
        self.assertIs(spec["allow_internet"], False)
        self.assertEqual(spec["post_verify"]["command"], "bash /tests/test.sh")
        self.assertNotIn("test.sh", files["instruction.md"].decode())
        self.assertEqual(spec["post_verify"]["timeout_sec"], 2400)
        ref = json.loads(ref)
        receipt = dict(network="none", command_exit=0)
        for artifacts, score, tag in (
            (self.files(False, ["case"]), 0, "failed_tests"),
            (self.files(True, ["case"]), 1, None),
            ({"reward.txt": b"0"}, None, "missing_official_files"),
            ({"reward.txt": b"0", "test_patch_apply.log": b"error: patch does not apply"}, None, "test_patch_conflict"),
            (self.files(False, []), None, "no_test_execution"),
            (self.files(False, []) | {"report.json": b"{"}, None, "malformed_publisher_evidence"),
        ):
            seen = swe_rebench.verifier_observation(ref, receipt, artifacts)
            self.assertEqual((seen["network"], seen["score"], seen["failure"]), ("none", score, tag))

    def grade(self, files):
        return swe_rebench.grade(
            dict(FAIL_TO_PASS=["case"], PASS_TO_PASS=[]),
            dict(receipt=dict(verifier_issues=["exit"])),
            files,
            src=None,
            lock=None,
        )

    def test_placeholder(self):
        with self.assertRaises(ValueError):
            self.grade({"reward.txt": b"0"})
        with self.assertRaises(ValueError):
            self.grade(self.files(False, []))

    def files(self, passed, names):
        key = "PASSED" if passed else "FAILED"
        report = dict(
            resolved=passed,
            parsed_counts={key: len(names)},
            fail_to_pass={"case": passed},
            pass_to_pass={},
        )
        return {
            "reward.txt": str(int(passed)).encode(),
            "report.json": json.dumps(report).encode(),
            "test_results.json": json.dumps({key: names}).encode(),
        }

    def test_go_compile_failure(self):
        files = self.files(False, [])
        files["report.json"] = json.dumps(
            dict(json.loads(files["report.json"]), log_parser="parse_log_gotest")
        ).encode()
        files["test_output.log"] = (
            b"pkg/api_test.go:1:2: x.F undefined (type *T has no field or method F)\nFAIL pkg [build failed]"
        )
        self.assertEqual(self.grade(files)["failure"], "missing_go_api")
        files["test_output.log"] = (
            b"cannot download dependency\nFAIL pkg [build failed]"
        )
        with self.assertRaises(ValueError):
            self.grade(files)

    def test_go_undefined_symbol_requires_test_build_failure(self):
        files = self.files(False, [])
        report = dict(json.loads(files["report.json"]), log_parser="parse_log_gotest")
        files["report.json"] = json.dumps(report).encode()
        failure = b"\nFAIL pkg [build failed]"
        diagnostic = b"pkg/api_test.go:4:2: undefined: api.NewClient"
        files["test_output.log"] = diagnostic + failure
        self.assertEqual(self.grade(files)["failure"], "missing_go_api")
        for log in (
            diagnostic,
            diagnostic.replace(b"_test.go", b".go") + failure,
            b"pkg/api_test.go:4:2: undefined: missing dependency" + failure,
            b"undefined: api.NewClient" + failure,
        ):
            files["test_output.log"] = log
            with self.assertRaises(ValueError):
                self.grade(files)
        files["test_output.log"] = diagnostic + failure
        for changes in (dict(log_parser="other"), dict(resolved=True), dict(parsed_counts={})):
            files["report.json"] = json.dumps(report | changes).encode()
            with self.assertRaises(ValueError):
                self.grade(files)

    def test_cargo_setup_is_not_a_model_failure(self):
        files = self.files(False, [])
        files["test_results.json"] = b'{"ERROR":["build"]}'
        files["report.json"] = json.dumps(
            dict(
                json.loads(files["report.json"]),
                log_parser="parse_log_cargo",
                parsed_counts={"ERROR": 1},
            )
        ).encode()
        files["test_output.log"] = b"failed to download dependency"
        with self.assertRaises(ValueError):
            self.grade(files)
        files["test_output.log"] = (
            b"error[E0050]: method signature mismatch; could not compile"
        )
        self.assertEqual(self.grade(files)["score"], 0)

    def test_completed(self):
        for passed in (False, True):
            files = self.files(passed, ["case"])
            self.assertEqual(self.grade(files)["score"], int(passed))
            files["reward.txt"] = str(int(not passed)).encode()
            with self.assertRaises(ValueError):
                self.grade(files)

    def test_all_points(self):
        self.assertEqual(verdict([True] * 16, 16)["score"], 1)
        self.assertEqual(verdict([True] * 15 + [-1], 16)["score"], 0)
        with self.assertRaises(ValueError):
            verdict([True] * 15, 16)

    def test_tmax_requires_execution(self):
        from benchmarks import tmax

        for value in (0, 1):
            files = {
                "reward.txt": str(value).encode(),
                "test.log": b"official checks completed",
            }

            def grade(code):
                return tmax.grade(
                    {}, {"receipt": {"command_exit": code}}, files, src=None, lock=None
                )

            self.assertEqual(grade(0)["score"], value)
            for code in (None, 124, 127):
                with self.assertRaises(ValueError):
                    grade(code)
            from core.errors import InconclusiveVerifier

            files["test.log"] = b"assert 'ERROR collecting' in summary"
            self.assertEqual(grade(0)["score"], value)
            for log in (
                b"____ ERROR collecting test_a.py _____",
                b"collected 0 items / 1 error\n!!! Interrupted: 1 error during collection !!!",
            ):
                files["test.log"] = log
                with self.assertRaises(InconclusiveVerifier) as cm:
                    grade(0)
                self.assertEqual(cm.exception.tag, "test_collection_error")
            files["test.log"] = b"ImportError"
            with self.assertRaises(ValueError):
                grade(0)

    def test_nested_unittest_did_not_load_written_file(self):
        from benchmarks.tmax.replay import traceback_targets
        from core.files import sha

        log = b"""collected 3 items
    assert task.returncode == 0
E   AssertionError: failed
E   ERROR: /home/foo/test (unittest.loader._FailedTest)
E   ImportError: Failed to import test module: /home/foo/test
E     File "/lib/unittest/loader.py"
E   ModuleNotFoundError: No module named '/home/foo/test'
E   CompletedProcess(args=['python3', '-m', 'unittest', '/home/foo/test.py'], returncode=1)
==== 1 failed, 2 passed in 2s ===="""
        self.assertEqual(traceback_targets(log, "/app"), [sha(b"/home/foo/test.py")])
        for bad, cwd in [
            (log, "/home/foo"),
            (log.replace(b"named '/home/foo/test'", b"named 'some_dependency'"), "/app"),
            (log.replace(b"test.py", b"other.py"), "/app"),
            (log.replace(b"loader.py", b"program.py"), "/app"),
            (log.replace(b"2 passed", b"1 passed"), "/app"),
        ]:
            with self.assertRaises(ValueError):
                traceback_targets(bad, cwd)

    def test_nested_subprocess_evidence(self):
        from benchmarks.tmax.replay import traceback_targets, trace_edits
        from core.files import sha
        from types import SimpleNamespace

        log = b"""collected 6 items
    assert task.returncode == 0
E   AssertionError: failed
E   ImportError: Failed to import test module
E     File "/lib/unittest/loader.py"
E     File "/work/test.py"
E     File "/work/app.py"
E   ModuleNotFoundError: No module named 'sample'
E   CompletedProcess()
!!! stopping after 1 failure
==== 1 failed, 4 passed in 2s ===="""
        targets = traceback_targets(log)
        self.assertEqual(targets, [sha(b"/work/test.py"), sha(b"/work/app.py")])
        for before, after in [
            (b"/work/test.py", b"/tests/test.py"),
            (b"stopping after 1 failure", b"ERROR collecting"),
            (b"4 passed", b"0 passed"),
            (b"assert task.returncode == 0", b"assert task"),
            (b"stopping after 1 failure", b"no evidence"),
        ]:
            with self.assertRaises(ValueError):
                traceback_targets(log.replace(before, after))
        for failed in (True, False):
            rows = [
                dict(
                    message=dict(
                        role="assistant",
                        content=[
                            dict(
                                type="toolCall",
                                name="write",
                                id="x",
                                arguments=dict(path="/work/test.py"),
                            )
                        ],
                    )
                ),
                dict(message=dict(role="toolResult", toolCallId="x", isError=failed)),
            ]
            reader = SimpleNamespace(digest=sha, source_rows=lambda x: (rows, None))
            proof = trace_edits(reader, dict(source={}, targets=targets))
            self.assertEqual(
                proof["operations"], [[], []] if failed else [[["write", 1]], []]
            )
