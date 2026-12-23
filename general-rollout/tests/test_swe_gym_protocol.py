"""SWE-Gym protocol regressions using only generated fixtures, no rollout or model."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from benchmarks.swe_gym import protocol as p
from benchmarks.swe_gym import runner as r
from core.errors import InconclusiveVerifier


class Groups(unittest.TestCase):
    def test_all_members_not_last_status(self):
        key = "t.py::test_case[a"
        for pair, ok in [
            (("PASSED", "XFAIL"), True),
            (("FAILED", "PASSED"), False),
            (("PASSED", "ERROR"), False),
            (("SKIPPED", "PASSED"), False),
            (("XPASS", "PASSED"), False),
        ]:
            for values in (pair, pair[::-1]):
                traces = [f"{key} {i}] {v} [ 44%]" for i, v in enumerate(values)]
                traces.extend(
                    f"{v} {key} {i}] - explanation" for i, v in enumerate(values)
                )
                nodes = r.parse("\n".join(traces))
                current = r.aggregate(nodes, [[key], []], {key: values[-1]})
                self.assertEqual(current["groups"]["members"], 2)
                self.assertEqual(current["groups"]["one_to_many"], 1)
                self.assertEqual(current["f2p"]["passed"], int(ok))
                self.assertEqual(current["f2p"]["fail"], int(not ok))

    def test_literal_full_and_repeated_lines(self):
        node = "t.py::test[one - value]"
        decoded = r.parse(
            f"{node} PASSED\nPASSED {node}\nPASSED t.py::test[one two]\nFAILED t.py::test[one_two]"
        )
        result = r.aggregate(
            decoded,
            [[node], ["t.py::test[one", "t.py::test[on", "t.py::test[one_two]"]],
            {},
        )
        self.assertEqual(result["p2p"], dict(total=3, missing=1, passed=1, fail=1))
        self.assertEqual(result["groups"]["members"], 2)
        self.assertEqual(result["f2p"]["passed"], 1)

    def test_contradictions_are_not_passes(self):
        nodes = r.parse("t.py::f FAILED\nPASSED t.py::f")
        with self.assertRaises(ValueError):
            r.aggregate(nodes, [["t.py::f"], []], {})
        with self.assertRaises(ValueError):
            r.aggregate(
                {"t.py::g": {"PASSED"}}, [["t.py::g"], []], {"t.py::g": "FAILED"}
            )

    def test_missing_and_collection_are_unresolved(self):
        item = dict(
            protocol=p.VERSION,
            label="pass",
            score=1,
            base_matches=True,
            runs=[0],
            f2p=dict(total=1, missing=0, passed=1, fail=0),
            p2p=dict(total=0, passed=0, missing=0, fail=0),
        )

        def grade(row):
            return p.verified({"result.json": json.dumps({"model": row})}, {}, [])

        self.assertEqual(grade(item)["score"], 1)
        for changed in (
            dict(runs=[2]),
            dict(f2p=dict(total=1, missing=1, passed=0, fail=0)),
            dict(f2p=dict(total=2, missing=0, passed=1, fail=0)),
            dict(error="test_patch"),
        ):
            with self.assertRaises(InconclusiveVerifier):
                grade(dict(item, **changed))

    def test_sandbox_paths(self):
        for path in ("", ".", "../x", "/absolute", "-o", "x/.git/h", "t/../../p"):
            with self.assertRaises(ValueError):
                r.local(path)


class Restoration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.temp.name)
        r.git("init", "-q")
        for name in (
            "tests/main.py",
            "tests/helper.py",
            "tests/config.txt",
            "src/main.py",
            "pytest.ini",
            "pyproject.toml",
        ):
            f = Path(name)
            f.parent.mkdir(exist_ok=True)
            f.write_text("base\n")
        r.git("add", ".")
        r.git(
            "-c",
            "user.name=local",
            "-c",
            "user.email=local@example.invalid",
            "commit",
            "-qm",
            "base",
        )

    def test_full_patch_restore_and_creation_collision(self):
        Path("tests/helper.py").write_text("official\n")
        Path("tests/new.py").write_text("official\n")
        r.git("add", "tests")
        patch = r.git("diff", "--cached").stdout.decode()
        r.git("reset", "--hard", "HEAD")
        Path("tests/helper.py").write_text("changed\n")
        Path("tests/new.py").write_text("occupied\n")
        Path("src/main.py").write_text("model\n")
        Path("pytest.ini").write_text("changed\n")
        plan = dict(
            reads=["tests/helper.py"],
            creates=["tests/new.py"],
            reset=["pytest.ini"],
            configs=[],
        )
        self.assertFalse(r.apply(patch))
        r.restore(plan, ["tests/main.py"], "HEAD", None)
        self.assertTrue(r.apply(patch))
        self.assertEqual(Path("tests/helper.py").read_text(), "official\n")
        self.assertEqual(Path("tests/new.py").read_text(), "official\n")
        self.assertEqual(Path("pytest.ini").read_text(), "base\n")
        self.assertEqual(Path("src/main.py").read_text(), "model\n")

    def test_parent_collision_symlink_and_configuration(self):
        Path("outside").mkdir()
        Path("outside/test.py").write_text("outside\n")
        Path("extra").symlink_to("outside", target_is_directory=True)
        Path("parent").write_text("blocker")
        Path("pyproject.toml").write_text("[tool.pytest.ini_options]\n")
        plan = dict(
            reads=[],
            creates=["extra/test.py", "parent/test.py"],
            reset=[],
            configs=["pyproject.toml"],
        )
        state = r.restore(plan, [], "HEAD", lambda path, old, cur: "pytest" in cur)
        self.assertEqual(state["parent_collisions"], 2)
        self.assertEqual(Path("outside/test.py").read_text(), "outside\n")
        self.assertEqual(Path("pyproject.toml").read_text(), "base\n")

    @unittest.skipUnless(
        (
            p.HERE.parents[2]
            / ".data/raw/task-28-next-data-integration/swe_gym/ecb39c8a.tar.gz"
        ).is_file(),
        "publisher archive not installed",
    )
    def test_publisher_and_fp_paths(self):
        guard, helpers = p.publisher()
        env = {}
        exec(helpers, env)
        self.assertTrue(env["touches_pytest"]("setup.cfg", "", "[tool:pytest]"))
        self.assertFalse(env["touches_pytest"]("setup.cfg", "[other]", "[other]\nx=3"))
        log = "PASSED tests/a::t[x ok]\nFAILED tests/a::t[x fail]\n"
        self.assertEqual(env["parse_pytest"](log), {"tests/a::t[x": "FAILED"})
        ref = dict(
            test_patch="diff --git a/x b/y\nrename from x\nrename to y\n",
            fp=[dict(test_patch="diff --git a/z b/z\nnew file mode 100644\n")],
        )
        self.assertEqual(
            p.reset_plan(ref, "diff --git a/conftest.py b/conftest.py\n"),
            dict(reads=["x"], creates=["y", "z"], reset=["conftest.py"], configs=[]),
        )
        self.assertEqual(guard["test_outcome"](["i"], {"i": "XFAIL"})["pass"], 1)
