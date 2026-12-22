import base64, unittest
from core.files import encoded
from benchmarks import appworld, openthoughts, orbit, phys


class TaskMaterials(unittest.TestCase):
    def test_only_current_app_seed_mounted(self):
        seed = base64.b64encode(b"workspace").decode()
        gold = base64.b64encode(b"evaluation").decode()
        row = dict(prompt="demo", seed=seed, gold=gold, reference=dict(tests=3))
        files, spec, _ = appworld.material(
            row, {"base.zip": b"base", "engine.zip": b"apps"}
        )
        self.assertEqual(files["seed.zip"], b"workspace")
        self.assertEqual(files["gold.zip"], b"evaluation")
        self.assertEqual(set(spec["post_verify"]["files"]), {"gold.zip"})
        self.assertNotIn("gold.zip", spec["guest"]["mounts"])
        self.assertLessEqual(len(files) + 1, 10)
        a = dict(calls=[], receipt=dict(command_exit=0))

        def evaluate(n, passed):
            payload = dict(tests=n, passed=passed, success=n == passed, actions=[])
            return appworld.grade(
                row["reference"],
                a,
                {"reward.json": encoded(payload)},
                src=None,
                lock=None,
            )

        self.assertEqual(evaluate(3, 2)["score"], 0)
        self.assertEqual(evaluate(3, 3)["score"], 1)
        with self.assertRaises(ValueError):
            evaluate(0, 0)
        with self.assertRaises(ValueError):
            evaluate(2, 2)

    def test_capture_significant_final_newline(self):
        row = dict(prompt="count", seeds={}, reference=dict(output="MQo="))
        files, _, ref = openthoughts.material(row)
        self.assertNotIn("reference.json", files)

        def result(data):
            return openthoughts.grade(
                row["reference"],
                dict(calls=[{}]),
                {"capture.json": encoded(dict(data=data))},
                src=None,
                lock=None,
            )

        self.assertEqual(result("MQo=")["score"], 1)
        self.assertEqual(result("MQ==")["score"], 0)

    def test_citation_coverage(self):
        ref = dict(facts=["x", "y"])
        v = dict(answer_correct=True, valid_citations=True, supported=[True, False])
        self.assertFalse(orbit.verdict_with_reference(ref, encoded(v))["score"])
        v["supported"] = [True]
        with self.assertRaises(ValueError):
            orbit.verdict_with_reference(ref, encoded(v))

    def test_weighting_and_first_error(self):
        ref = dict(weights=[2, 1])
        v = dict(diagram_needed=True, correct=[True, False], first_error=[0, 2])
        result = phys.verdict_with_reference(ref, encoded(v))
        self.assertEqual(result["weighted"], 2 / 3)
        self.assertEqual(result["score"], 0)
        with self.assertRaises(ValueError):
            phys.verdict_with_reference(ref, encoded(dict(v, first_error=[0])))

    def test_physics_multiple_originals_and_text(self):
        from unittest.mock import patch
        from core.files import sha
        import json

        blobs = [b"a", b"b", b"c"]
        for n in (0, 2, 3):
            pictures = [[base64.b64encode(b).decode(), sha(b)] for b in blobs[:n]]
            row = dict(
                id="cid", prompt="demo", pictures=pictures, reference=dict(weights=[1])
            )
            with (
                patch.object(phys, "selected_pool", return_value=[encoded(row)]),
                patch.object(phys, "image", side_effect=lambda b: ("image/png", b)),
            ):
                [(cid, (files, spec, raw))] = phys.prepare(None, dict(pool="phys"))
            self.assertEqual(
                [files[x["filename"]] for x in spec.get("images", [])], blobs[:n]
            )
            payload = phys.judge_payload(json.loads(raw), "answer", "test")
            content = payload["messages"][1]["content"]
            self.assertEqual(
                [x["image_url"]["url"].split(",")[-1] for x in content[1:]],
                [x for x, _ in pictures],
            )

    def test_publisher_answers(self):
        from benchmarks import finqa, geometry

        for op, correct, wrong in (("numeric", 2.75, 2), ("text", "parallel", "other")):
            ref = dict(operation=op, value=correct)
            for value, expected in ((correct, 1), (wrong, 0), (True, 0)):
                result = geometry.score_answer(
                    None, None, ref, encoded(dict(value=value))
                )
                self.assertEqual(result["score"], expected)
        for answer, expected in (("YES", 1), ("no", 0), ("1", 0)):
            result = finqa.grade(
                dict(answer="yes"), dict(answer=answer), {}, src=None, lock=None
            )
            self.assertEqual(result["score"], expected)

    def test_expanded_function_tests(self):
        from benchmarks._function_tests import verified_with_reference

        for count, failures, score in ((4, 0, 1), (4, 1, 0), (1, 0, 0)):
            result = verified_with_reference(
                {"result.json": encoded([[[count, failures]]])},
                {},
                [],
                dict(count=2, collected=True),
            )
            self.assertEqual(result["score"], score)

    def test_mechanics_angular_units(self):
        import math
        from benchmarks.mechanics import grade

        for unit, expected, answer, actual in [
            ("degree", 180, "rad", math.pi),
            ("rpm", 60, "rad/s", 2 * math.pi),
            ("revolutions", 2, "degrees", 720),
            ("Hz", 2000, "kHz", 2),
            ("Pa s", 3, "Pa s", 3),
        ]:
            for key, score in [(answer, 1), ("wrong", 0)]:
                data = encoded({"unit": key, "value": actual})
                self.assertEqual(
                    grade(
                        dict(answer=expected, unit=unit),
                        dict(answer=data),
                        {},
                        src=None,
                        lock=None,
                    )["score"],
                    score,
                )

    def test_construction_object_format(self):
        from benchmarks.mathconstruct.runner import check

        class Accept:
            def check(self, answer):
                return True

        for form, valid, wrong in [
            ("integers", [1, 2], [True, 2]),
            ("nested", [[1], [2, 3]], [[1], [None]]),
            ("strings", ["a", "bc"], ["a", 1]),
        ]:
            self.assertEqual(check(Accept(), valid, form), "pass")
            self.assertEqual(check(Accept(), wrong, form), "format")
            self.assertEqual(check(Accept(), [], form), "format")

    def test_mathconstruct_json_scalars(self):
        from benchmarks.mathconstruct.parameters import parse
        from fractions import Fraction

        self.assertEqual(parse([["1/3", 2]], "rational"), [[Fraction(1, 3), 2]])
        for obj, kind in [
            (True, "integer"),
            ([], "integer"),
            ("1/0", "rational"),
            (["1.25"], "rational"),
            (float("nan"), "real"),
            (float("inf"), "real"),
            ({"key": 3}, "integer"),
        ]:
            with self.assertRaises(ValueError):
                parse(obj, kind)

    def test_mathconstruct_binds_publisher_parameters(self):
        from benchmarks.mathconstruct.parameters import rebuild
        from core.files import sha

        class Problem:
            def __init__(self, n):
                self.n = n

            def __str__(self):
                return f"synthetic {self.n}"

        digest = sha(b"synthetic 2")
        self.assertEqual(rebuild(Problem, {"n": 2}, digest).n, 2)
        with self.assertRaises(ValueError):
            rebuild(Problem, {"n": 3}, digest)

    def test_geometry_requires_bound_side_ratios(self):
        from benchmarks.geometry import check

        proposal = dict(
            target="AB",
            vertex="A",
            known={"BC": 10, "ACB": 30},
            factors=[0.5, 1],
            value=5,
        )
        ref = dict(proposal, operation="ratio")
        self.assertEqual(check(ref, dict(proposal, target="BA")), "pass")
        for invalid in (
            dict(proposal, vertex="B"),
            dict(proposal, known={"CB": 10, "ABC": 30}),
            dict(proposal, factors=[1, 0.5]),
            dict(proposal, factors=[0.5, True]),
            dict(proposal, value=4.9),
            {"value": 5},
        ):
            self.assertNotEqual(check(ref, invalid), "pass")

    def test_terminal_uses_publisher_exit_status(self):
        from benchmarks import lego, nemotron
        from core.errors import InconclusiveVerifier

        def grade(adapter, **record):
            return adapter.grade(
                {},
                dict(receipt=dict(command_exit=0)),
                {"result.json": encoded(record)},
                src=None,
                lock={},
            )

        for adapter in [lego, nemotron]:
            self.assertEqual(
                grade(adapter, exit=0, tests=1, passed=1, score=1)["score"], 1
            )
            self.assertEqual(
                grade(adapter, exit=1, tests=2, passed=1, score=0)["score"], 0
            )
            with self.assertRaises(InconclusiveVerifier):
                grade(adapter, exit=4, issue="collection")
            with self.assertRaises(InconclusiveVerifier):
                grade(adapter, exit=1, score=1)

    def test_terminal_offline_prelude(self):
        from benchmarks._terminal.prelude import prepare

        pre = prepare(
            "apt-get update\ncurl https://invalid.example/\nmkdir -p /app/dir\ncd /app/dir\nuvx pytest /tests/test_outputs.py\n"
        )
        self.assertEqual(pre, "mkdir -p /app/dir\ncd /app/dir\n")

        self.assertEqual(
            prepare(
                "mkdir -p /app/data\npytest --ctrf report.json /tests/test_outputs.py\n"
            ),
            "mkdir -p /app/data\n",
        )

    def test_sheetcopilot_preserves_official_score(self):
        from benchmarks import sheetcopilot
        from core.errors import InconclusiveVerifier

        for score in (0, 1):
            result = dict(status="ok", score=score, references=2, error=False)
            self.assertEqual(
                sheetcopilot.verified({"result.json": encoded([result])}, {}, [])[
                    "score"
                ],
                score,
            )
        with self.assertRaises(InconclusiveVerifier):
            sheetcopilot.verified(
                {"result.json": encoded([dict(status="error", score=0)])}, {}, []
            )

    def test_compact_feature_image_is_bound_to_original_digest(self):
        from benchmarks import feature
        from core.files import sha

        case = sha(b"synthetic")
        original = dict(digest="sha256:" + "a" * 64)
        slim = dict(digest="sha256:" + "b" * 64)
        lock = {"cases": {case: dict(image=original)}}
        self.assertEqual(feature.image(lock, "synthetic"), original)
        lock["compact"] = {case: dict(base=original, image=slim)}
        self.assertEqual(feature.image(lock, "synthetic"), slim)
        lock["cases"][case]["image"] = dict(digest="sha256:" + "c" * 64)
        with self.assertRaises(ValueError):
            feature.image(lock, "synthetic")
