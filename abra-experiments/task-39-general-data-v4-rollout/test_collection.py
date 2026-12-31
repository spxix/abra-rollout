"""No provider calls. Exercise the locked reservation and grading paths on synthetic data."""

import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import isolate
from core import campaign
from core.files import encoded, sha


class Controls(unittest.TestCase):
    def test_exchanging_tools_requires_same_outputs_and_effects(self):
        from behavior import commute

        events = [dict(turn=1, error=False, name=k, args={}) for k in ("left", "right")]

        def run(mode, actions):
            order = [a["name"] for a in actions]
            if mode == "drift" and order[0] == "right":
                raise ValueError("replay drift")
            outputs = [
                dict(ok=True, name=name, value=i if mode == "result" else 1)
                for i, name in enumerate(order)
            ]
            return (order if mode == "state" else sorted(order)), outputs

        self.assertTrue(commute("independent", events, [(0, 1)], run))
        for mode in ("drift", "result", "state"):
            self.assertFalse(commute(mode, events, [(0, 1)], run))
        self.assertFalse(commute("independent", events[:1] * 2, [(0, 1)], run))

    def test_evidence_order_and_distinct_sources(self):
        from behavior import evidence

        rows = []

        def tool(name, args, text):
            n = str(len(rows))
            call = dict(id=n, type="toolCall", name=name, arguments=args)
            rows.extend(
                [
                    dict(message=dict(role="assistant", content=[call])),
                    dict(message=dict(role="toolResult", toolCallId=n, content=text)),
                ]
            )

        tool("webterminal", {"command": "browse https://a.invalid"}, "Demand 5,112")
        tool("search", {"query": "Demand"}, "new page")
        tool(
            "webterminal",
            {"command": "browse https://a.invalid#anchor"},
            "Demand 4,105",
        )
        self.assertFalse(evidence(rows, "web")["page_query_page"])
        tool("webterminal", {"command": "browse https://b.invalid"}, "Supply 3,216")
        self.assertFalse(evidence(rows, "web")["cross_numbers"])
        rows.append(dict(message=dict(role="assistant", content="5112 minus 3216")))
        flags = evidence(rows, "web")
        self.assertTrue(flags["cross_numbers"] and flags["page_query_page"])

    def test_envfactory_round_trips_numeric_keys_between_calls(self):
        import importlib
        import json
        import sys
        from benchmarks.envfactory_rl import bridge

        with patch.dict(sys.modules, {"bridge": bridge}):
            replay = importlib.import_module("benchmarks.envfactory_rl.replay")

        def step(code, state, short, args):
            # invoke has converted the integer keys to text, in numeric order.
            saved = json.loads(bridge.encode({2: "two", 10: "ten"}))
            return bridge.encode(list(state)), saved, True

        event = dict(name="mock__lookup", args={})
        cfg = dict(initial={"mock": {}}, servers={"mock": ""})
        expected = sha(bridge.encode(["10", "2"]).encode())
        with patch.object(replay, "invoke", step):
            _, log = replay.run(cfg, [event, dict(event, error=False, result=expected)])
            self.assertEqual(log[-1]["result"], ["10", "2"])
            with self.assertRaises(ValueError):
                replay.run(cfg, [event, dict(event, error=False, result=sha(b"[]"))])

    def test_screened_and_delivered_are_separate_stages(self):
        from collections import Counter
        from scoring_audit import retention

        raw = Counter(correct=1, over_40k=1)
        measurement = {"full_tokens": 44000, "supervision_tokens": 43000}
        retention(raw, measurement, {"compactions": 1}, True, False)
        self.assertEqual(raw["correct_over_40k"], 1)
        self.assertEqual(raw["screened_compressed"], 1)
        self.assertEqual(raw["screened_supervision_tokens"], 43000)
        self.assertEqual(raw["delivered"], 0)
        unknown = Counter()
        retention(unknown, None, None, None, None)
        self.assertFalse(unknown)
        for resolved, kept, exported in ((0, True, True), (1, False, True)):
            with self.assertRaises(ValueError):
                retention(Counter(correct=resolved), measurement, {}, kept, exported)

    def test_catalog_matches_only_imported_batches(self):
        from scoring_audit import delivery_scope

        roots = [Path("/first"), Path("/later")]
        version = "2026-12-30-v4"
        catalog = Path("/work/catalog") / version
        config = dict(campaigns=["/first"], version=version)
        with patch("scoring_audit.read", return_value=config):
            self.assertEqual(delivery_scope(catalog, roots), {roots[0]})
            for names in ([], ["/first", "/first"], ["/other"]):
                config["campaigns"] = names
                with self.assertRaises(ValueError):
                    delivery_scope(catalog, roots)

    def test_scoped_ordinals_preserve_content_checks(self):
        import selection

        blocked = {"17", "envfactory_rl:18"}
        keys = {isolate.iso.identity(value) for value in blocked}
        keys.update(isolate.keys("evaluation prompt"))

        def match(rows):
            return [(None, False, "restricted" in materials) for _, materials in rows]

        with (
            TemporaryDirectory() as tmp,
            patch.object(selection, "POOL", Path(tmp)),
            patch.object(selection, "collected", return_value=False),
            patch.object(isolate, "evalkeys", return_value=keys),
            patch.object(isolate, "match", return_value=match),
        ):
            for source in ("envfactory", "poly", "researcher"):
                pool = selection.Selection(source)
                row = dict(prompt="standalone question", source_id="17")
                with self.assertRaises(ValueError):
                    pool.screen(row)
                row["source_id"] = pool.ds + ":17"
                self.assertFalse(pool.screen(dict(row, prompt="evaluation prompt")))
                self.assertFalse(pool.screen(row, original=["evaluation prompt"]))
                self.assertFalse(pool.screen(row, materials=["restricted"]))
                self.assertTrue(pool.screen(row))
                self.assertFalse(pool.screen(dict(row, source_id=pool.ds + ":19")))
                other = dict(prompt="different item", source_id=pool.ds + ":18")
                self.assertEqual(bool(pool.screen(other)), source != "envfactory")

    def test_reservation(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(campaign, "PRIVATE", Path(tmp)),
            patch.object(isolate, "HERE", Path(tmp)),
            patch.object(
                isolate, "collected", side_effect=lambda k: k == ("old", "input")
            ),
        ):

            def register(name, key):
                root = Path(tmp) / ("t39-" + name)
                obj = dict(rows=[dict(input_key=key, item="d", dataset="d", id="1")])
                cfg = dict(
                    index_sha256=sha(encoded(obj)),
                    training=["d"],
                    teachers=dict(teacher=dict(provider=dict(model=isolate.CARBON))),
                )
                campaign.reserve_index(
                    root, cfg, obj, encoded(obj), check_training=isolate.check_training
                )

            register("one", ("q", "x"))
            register("one", ("q", "x"))
            register("two", ("q", "y"))
            with self.assertRaises(ValueError):
                register("three", ("q", "x"))
            with self.assertRaises(ValueError):
                register("four", ("old", "input"))

    def test_cross_model(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(campaign, "PRIVATE", Path(tmp)),
            patch.object(isolate, "HERE", Path(tmp)),
            patch.object(isolate, "collected", return_value=False),
        ):
            obj = dict(rows=[dict(item="d", dataset="d", id="1")])
            cfg = dict(index_sha256=sha(encoded(obj)), training=["d"])
            campaign.reserve_index(Path(tmp) / "other_model", cfg, obj, encoded(obj))
            self.assertEqual(campaign.reserved_ids(["d"]), {"d": {"1"}})
            obj["rows"][0]["input_key"] = ["original", "inputs"]
            cfg.update(
                index_sha256=sha(encoded(obj)),
                teachers=dict(teacher=dict(provider=dict(model=isolate.CARBON))),
            )
            campaign.reserve_index(
                Path(tmp) / "t39-same",
                cfg,
                obj,
                encoded(obj),
                check_training=isolate.check_training,
            )


class ScienceSampling(unittest.TestCase):
    def test_proportions_use_original_inventory(self):
        from science import within, hamilton, SUBJECTS

        self.assertEqual([sum(r[i] for r in SUBJECTS) for i in (2, 4)], [600, 600])
        self.assertEqual(
            hamilton({"rubric": 2087, "verifiable": 925}, 180),
            {"rubric": 125, "verifiable": 55},
        )
        self.assertEqual(
            hamilton({"rubric": 664, "verifiable": 23}, 220),
            {"rubric": 213, "verifiable": 7},
        )
        expected, actual = within(
            {"rubric": 80, "verifiable": 20}, {"rubric": 21, "verifiable": 20}, 25
        )
        self.assertEqual(expected, {"rubric": 20, "verifiable": 5})
        self.assertEqual(expected, actual)

    def test_substitution_only_after_local_supply(self):
        from science import distribute

        def plan(m):
            return distribute(
                [10, 10],
                [
                    ({"rubric": 40, "verifiable": 10}, {"rubric": 4, "verifiable": m}),
                    ({"instruction": 40}, {"instruction": 12}),
                ],
            )

        a, b = plan(7)
        self.assertEqual(a["actual"], {"rubric": 4, "verifiable": 6})
        self.assertEqual(b["incoming"], 0)
        a, b = plan(3)
        self.assertEqual((a["outgoing"], b["incoming"], a["shortage"]), (2, 2, 1))
        self.assertEqual(b["actual"]["instruction"], 12)

    def test_subject_quotas_and_seed(self):
        from science import sample, SUBJECTS, SOURCES

        def data(name, at):
            groups = []
            for row in SUBJECTS:
                domain = row[at]
                if not domain:
                    continue
                for kind in ("rubric", "verifiable") if at == 1 else ("instruction",):
                    groups.append(
                        dict(
                            domain=domain,
                            format=kind,
                            counts=dict(raw=240, eligible=240),
                            population=[
                                [n, (name, domain, kind, n)] for n in range(240)
                            ],
                        )
                    )
            return {"groups": groups}

        stats = {k: data(k, i) for k, i in zip(SOURCES, [1, 3])}
        first, table = sample(stats)
        self.assertEqual((first, table), sample(stats))
        for k, i in zip(SOURCES, [2, 4]):
            self.assertEqual(len(set(x[1] for x in first[k])), 600)
            self.assertEqual([r["sampled"] for r in table[k]], [r[i] for r in SUBJECTS])


if __name__ == "__main__":
    unittest.main()
