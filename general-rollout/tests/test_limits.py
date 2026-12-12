import json, tempfile, unittest
from pathlib import Path
from core.dispatch import capacities, dispatch
from core.timing import timeline
from core.grade import stop
from core.prepare import dependencies
from core.ledger import Sample


class Limits(unittest.TestCase):
    def test_order_and_resize(self):
        groups = [
            ("first", [1, 2], False, True, 1),
            ("second", [3, 4, 5], True, False, 1),
        ]
        self.assertEqual(
            dispatch(groups, [], capacities({"slots": 128}, 2), 0, 0),
            ([("second", [3, 4])], []),
        )
        self.assertEqual(
            dispatch(groups, [], capacities({"slots": 128}, 1), 2, 0), ([], [])
        )
        groups[0] = ("first", [1, 2], True, False, 1)
        self.assertEqual(
            dispatch(groups, [], capacities({"slots": 3}), 0, 0)[0],
            [("first", [1, 2]), ("second", [3])],
        )

    def test_weights(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [
                dict(
                    at=f"2026-12-07T00:00:{i:02}+00:00",
                    limits=[cap, 1, cap + 1],
                    reserved={"answer": used},
                    states={},
                    unobserved=0,
                    idle_reason="tail",
                )
                for i, cap, used in [(0, 1, 1), (10, 3, 1), (20, 3, 0)]
            ]
            (root / "events.jsonl").write_text(
                "".join(
                    json.dumps(dict(kind="snapshot", snapshot=r)) + "\n" for r in rows
                )
            )
            self.assertEqual(timeline(root)["reservation_fraction"]["answer"], 0.5)
            from core.timing import integrate

            current = integrate([(dict(rows[1], free=1), 10)], 30)
            self.assertEqual(current["totals"]["tail_idle"], 10)
            self.assertEqual(current["reservation_fraction"]["answer"], 1 / 3)

    def test_dependencies(self):
        files = list(dependencies(["gpqa_diamond"]))
        self.assertFalse(
            any(
                "tests" in f.parts or "fc" in f.parts or "_matharena" in f.name
                for f in files
            )
        )
        self.assertTrue(any("gpqa_diamond" in f.parts for f in files))
        with self.assertRaises(ValueError):
            Sample("a", "../b", 1)

    def test_stop(self):
        a = dict(
            receipt=dict(stop_reason="error"),
            stops=[],
            assistants=[],
            wire=[("abra.response", dict(finish_reason="content_filter"))],
            answer="",
        )
        self.assertEqual(stop(a), "content_filter")
        a["wire"] = []
        with self.assertRaises(ValueError):
            stop(a)
        a["stops"] = ["length"]
        with self.assertRaises(ValueError):
            stop(a)
        for reason in ("length", "max_tokens"):
            a.update(
                receipt=dict(stop_reason=reason),
                assistants=[dict(stopReason="length")],
                answer="42",
            )
            self.assertIsNone(stop(a))
            with self.assertRaises(ValueError):
                stop(dict(a, ready_conflict=True))

    def test_step_limit(self):
        a = dict(
            receipt=dict(
                stop_reason="toolUse", step_limit_reached=True, steps=100, max_steps=100
            ),
            stops=[],
            assistants=[dict(stopReason="error")],
            wire=[],
            answer="",
        )
        self.assertEqual(stop(a), "step_limit")
        a["receipt"]["steps"] = 99
        with self.assertRaises(ValueError):
            stop(a)
        a["receipt"]["steps"] = 100
        self.assertIsNone(stop(dict(a, answer="42")))
        a["receipt"].update(required_artifact=True, export_ok=True)
        self.assertIsNone(stop(a))

    def test_scoring_completeness(self):
        from unittest.mock import patch
        from core import grade
        from core.files import encoded, freeze, sha

        sample = Sample("arena", "control", 1)
        archive = dict(answer="complete", receipt={}, assistants=[], wire=[])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            freeze(root / "config.json", dict(scoring=dict(require_complete=True)))
            freeze(root / sample.path / "answer.json", dict(artifacts={}))
            ref = {}
            freeze(root / "reference.json", ref)
            meta = dict(reference=sha(encoded(ref)), backend="local")
            with (
                patch.object(grade, "material", return_value=root),
                patch.object(grade, "original", return_value=(archive, {})),
            ):
                for reason, limit, expected in (
                    ("stop", 131072, 1),
                    ("stop", 512, 1),
                    ("length", 512, 0),
                    ("max_tokens", 512, 0),
                ):
                    archive.update(
                        receipt=dict(stop_reason=reason),
                        assistants=[dict(stopReason=reason)],
                        wire=[("abra.request", dict(output_limit=limit))],
                    )
                    result = grade.evaluate(root, sample, meta, verify=None)
                    self.assertEqual(result["score"], expected)
                    if not expected:
                        self.assertIs(result["training_eligible"], False)
                        self.assertEqual(result["incomplete"], "length")
                archive["receipt"].update(
                    stop_reason="toolUse",
                    step_limit_reached=True,
                    steps=50,
                    max_steps=50,
                    exports={"state": {}},
                )
                archive["assistants"] = [
                    dict(stopReason="toolUse"),
                    dict(stopReason="error"),
                ]
                self.assertEqual(
                    grade.evaluate(root, sample, meta, verify=None)["incomplete"],
                    "step_limit",
                )
                archive["receipt"]["stop_reason"] = "stop"
                archive["assistants"] = [dict(stopReason="stop")]
                self.assertEqual(
                    grade.evaluate(root, sample, meta, verify=None)["score"], 1
                )

                archive["receipt"].update(
                    budget_exhausted=True,
                    stop_reason="aborted",
                    post_verify_sha256="recorded",
                    step_limit_reached=False,
                )
                archive["assistants"] = [dict(stopReason="aborted")]
                meta["backend"] = "dind"
                with patch.object(
                    grade.adapter("arena")[0],
                    "grade",
                    create=True,
                    return_value={"score": 1},
                ) as inplace:
                    result = grade.evaluate(root, sample, meta, verify=None)
                    self.assertEqual(
                        (result["score"], result["incomplete"]), (0, "timeout")
                    )
                    inplace.assert_not_called()
                    self.assertEqual(
                        grade.evaluate(root, sample, meta, verify=None, scoring={})[
                            "score"
                        ],
                        1,
                    )

    def test_scoring_binary(self):
        from core.grade import metric

        binary = ["ifevalg", "docvqa", "infographicvqa", "textvqa"]

        for dataset, subset in (
            ("ifevalg", None),
            ("vqa", "docvqa"),
            ("vqa", "infographicvqa"),
            ("vqa", "textvqa"),
        ):
            for value in (0, 0.99, 1):
                result = metric({"score": value}, subset or dataset, binary)
                self.assertEqual(result, {"score": int(value == 1), "raw_score": value})
        for dataset, subset, value in (("aa", None, -1), ("vqa", "chartqa", 1)):
            self.assertEqual(
                metric({"score": value}, subset or dataset, binary), {"score": value}
            )

    def test_empty_transport_is_not_replayed(self):
        from backends.collect import assistant_summary
        from backends.audit import audit_wire
        from unittest.mock import patch

        error = dict(
            stopReason="error", content=[], errorMessage="502 stream timed out"
        )
        self.assertTrue(assistant_summary(error)["empty_transport"])
        self.assertNotIn(
            "empty_transport",
            assistant_summary(
                dict(error, content=[{"type": "text", "text": "partial"}])
            ),
        )
        self.assertNotIn(
            "empty_transport", assistant_summary(dict(error, errorMessage="invalid"))
        )
        entry = dict(
            thinkingLevelMap={"max": "max"},
            compat=dict(requiresReasoningContentOnAssistantMessages=True),
        )
        req = ("abra.request", dict(tools=0, params={}, replay=[]))
        wire = [
            req,
            ("abra.response", {}),
            req,
            ("abra.response", {"finish_reason": "stop"}),
            ("abra.http", {"status": 200}),
        ]
        with patch("backends.audit.check_params", return_value={}):
            audit_wire(wire, entry, [], {0})
            with self.assertRaises(ValueError):
                audit_wire(wire, entry, [])
            with self.assertRaises(ValueError):
                audit_wire(wire + [("abra.compaction", [0])], entry, [], {0})
