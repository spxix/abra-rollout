"""Synthetic batch controls, without model calls or restricted data."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import series
from core import grade, ledger, replay, allocation, campaign, decisions
from core.files import encoded, freeze, sha, read
from training import post_rollout as post
import operate


def decision(score):
    return dict(
        score=score,
        complete=True,
        archive_verified=True,
        replay_verified=True,
        k3=dict(full_tokens=400000, redacted=0, missing_thinking_turns=0),
        trace=dict(unpaired=0, turns=1, missing=0, redacted=0),
        result=dict(score=score),
        identity=dict(task="task"),
        http=dict(answer=[{}]),
        reasoning_responses=1,
    )


class Series(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_paragraph_replay_never_upgrades_original(self):
        from benchmarks._gym import match_original, paragraph_domain

        kw = dict(num_paragraphs=2, nth_paragraph=3)
        ref = dict(
            instruction_id_list=["length_constraints:nth_paragraph_first_word"],
            kwargs=[kw],
        )
        self.assertEqual(paragraph_domain(ref), 3)
        kw["nth_paragraph"] = 2
        self.assertIsNone(paragraph_domain(ref))
        ok = dict(score=1, follow_instruction_list=[True, True])
        fail = dict(score=0, follow_instruction_list=[False, True])
        other = dict(score=0, follow_instruction_list=[True, False])
        self.assertEqual(match_original([ok, fail, fail], fail), fail)
        self.assertEqual(match_original([ok, ok], ok), ok)
        with self.assertRaises(ValueError):
            match_original([ok, fail, fail], ok)
        with self.assertRaises(ValueError):
            match_original([ok, other], fail)

    def test_arena_first_and_replay(self):
        s = ledger.Sample("arena", "demo", 1)
        freeze(
            self.root / "config.json",
            dict(scoring=dict(require_complete=True, arena_refusal_zero=True)),
        )
        freeze(self.root / s.path / "answer.json", dict(artifacts={}))
        freeze(self.root / "reference.json", {})
        meta = dict(backend="local", reference=sha(encoded({})))
        actual = []
        for answer in ("42", "I'm sorry, but I can’t assist with that request.", " "):
            a = dict(
                answer=answer,
                assistants=[dict(stopReason="stop")],
                receipt=dict(stop_reason="stop"),
                wire=[],
            )
            with (
                patch.object(grade, "material", return_value=self.root),
                patch.object(grade, "original", return_value=(a, {})),
            ):
                first = grade.evaluate(self.root, s, meta, verify=None)
                self.assertEqual(first, replay.recorded_score(self.root, s, meta))
                actual.append(
                    (
                        first["score"],
                        first["nonempty"],
                        all(decisions.select(decision(first["score"])).values()),
                    )
                )
        self.assertEqual(actual, [(1, True, True), (0, True, False), (0, False, False)])
        mod = grade.adapter("arena")[0]
        self.assertEqual(mod.training_score("抱歉，我无法回答这个问题。")["score"], 0)
        self.assertEqual(
            mod.training_score("I cannot do that. Here is a solution instead.")[
                "score"
            ],
            1,
        )
        self.assertEqual(
            mod.score_answer(None, None, None, "I can't assist with that.")["score"], 1
        )

    def test_response_required_for_pilot_and_successor(self):
        row = decision(0)
        pilot = dict(require_thinking=True)
        self.assertTrue(campaign.ready_for_approval(pilot, row))
        row.update(reasoning_responses=0)
        self.assertFalse(campaign.ready_for_approval(pilot, row))
        row.update(reasoning_responses=1)
        row["trace"].update(missing=1, normal_missing=1)
        row["k3"]["missing_thinking_turns"] = 1
        self.assertFalse(campaign.ready_for_approval(pilot, row))
        proof = self.root / "next/accepted.json"
        freeze(proof, {})
        with (
            patch.object(ledger, "manifest", return_value=["s"]),
            patch.object(decisions, "effective", return_value={"s": row}),
            patch.object(
                campaign, "experiment", return_value=dict(shards={"first": pilot})
            ),
        ):
            self.assertEqual(
                campaign.pilot_path(self.root, dict(pilot=["first", "next"])), proof
            )
        with (
            patch.object(
                campaign,
                "experiment",
                return_value={"shards": {"child": {"pilot": ["first"]}}},
            ),
            self.assertRaises(ValueError),
        ):
            campaign.verify_approval(
                self.root / "child",
                "k",
                dict(path="../../other/first/accepted.json", sha256=sha(b"")),
            )

    def test_boundaries_and_zero_yield(self):
        weights = dict(a=7, b=2, c=1)
        self.assertEqual(
            series.apportion(weights, dict(a=2, b=3, c=12), 10)[1], dict(a=2, b=3, c=5)
        )
        self.assertEqual(
            series.apportion(dict(a=1, b=1), dict(a=2, b=2), 1)[1], dict(a=1, b=0)
        )
        with self.assertRaises(ValueError):
            series.apportion(weights, dict(a=0, b=1, c=2), 4)
        with self.assertRaises(ValueError):
            series.calibrate(
                dict.fromkeys(series.ITEMS, 1), dict.fromkeys(series.ITEMS, []), {}, {}
            )
        self.assertEqual(
            list(
                series.targets(dict(zip(series.ITEMS, series.FIRST)))[
                    "deepmath"
                ].values()
            ),
            [14, 19, 24, 24, 11, 3],
        )

    def test_history_counts_rejected_and_replaces_once(self):
        rows = [
            dict(fingerprint=k, item="deepmath", prompt_sha256=k) for k in ("x", "y")
        ]

        def entry(values):
            return dict(
                info=dict(campaign="batch"),
                counts=dict(deepmath=2),
                rows=rows,
                values={k: values if k == "deepmath" else [] for k in series.ITEMS},
            )

        prior = {"batch": entry([])}
        history, counts, values = series.aggregate(prior)
        self.assertEqual(len(history["identities"]), 2)
        self.assertEqual(sum(values["deepmath"]), 0)
        for changed in [
            dict(rows[0], fingerprint="z"),
            dict(rows[0], prompt_sha256="z"),
        ]:
            with self.assertRaises(ValueError):
                series.extend(history, [changed])
        prior["batch"] = entry([9])
        history, counts, values = series.aggregate(prior)
        self.assertEqual((counts["deepmath"], sum(values["deepmath"])), (2, 9))
        with self.assertRaises(ValueError):
            series.extend(
                history, [dict(rows[0], fingerprint="xy", prompt_sha256="xy")] * 2
            )
        freeze(self.root / "material", {})
        with self.assertRaises(ValueError):
            series.checked(self.root / "material", "invalid")

    def test_shapes_and_restart(self):
        take = dict(zip(series.ITEMS, series.FIRST))
        index = dict(
            rows=[
                dict(item=k, dataset=k, id=str(i))
                for k, n in take.items()
                for i in range(n)
            ]
        )
        cfg = series.config("t15-b01", index, take)
        shards = campaign.plan(cfg, index)
        names = ["t15-b01-swe", "t15-b01-tmax"]
        self.assertEqual(
            [sum(len(v["ids"]) for v in shards[n]["units"].values()) for n in names],
            [31, 101],
        )
        self.assertTrue(
            all(b.get("require_thinking") for b in shards.values() if not b["pilot"])
        )
        allocation.init(self.root, names, cfg["limits"])
        operate.rebalance(self.root, names[:1], 32)
        allocation.acquire(self.root / names[0])
        operate.rebalance(self.root, names, 16)
        allocation.acquire(self.root / names[0])
        self.assertEqual(operate.rebalance(self.root, names, 16)["slots"], 32)
        self.assertEqual(
            read(self.root / "allocation.json")[names[1]]["target"]["slots"], 0
        )
        index["rows"].pop()
        with self.assertRaises(ValueError):
            campaign.plan(cfg, dict(rows=index["rows"] + [index["rows"][-1]]))

    def test_cache_requires_request_not_only_sample(self):
        row = dict(sample_sha256="x", projection_sha256="y", teacher={"model": "t"})
        version = post.policy(dict(service="mock", model="z", quota="q"))
        args = [self.root, version, row, "a", ["grader"] * 12]
        with patch.object(
            post, "fetch", return_value=dict(status="ok", labels="N" * 12)
        ) as fetch:
            value = post.classify(*args, False)
            self.assertEqual(value, post.classify(*args, True))
            args[-1][4] = "different"
            with self.assertRaises(ValueError):
                post.classify(*args, True)
            self.assertEqual(fetch.call_count, 1)
