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

    def test_mechanics_angular_units(self):
        import math
        from benchmarks.mechanics import grade

        for unit, expected, answer, actual in [
            ("degree", 180, "rad", math.pi),
            ("rpm", 60, "rad/s", 2 * math.pi),
            ("revolutions", 2, "degrees", 720),
            ("Hz", 2000, "kHz", 2),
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
