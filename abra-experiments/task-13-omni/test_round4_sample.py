"""Synthetic regression cases, independent of the private benchmark corpora."""

import unittest
from copy import deepcopy

import round4_sample as sample


class Sampling(unittest.TestCase):
    def test_largest_remainder_and_short_layer(self):
        self.assertEqual(
            sample.quotas({"a": 1, "b": 8, "c": 5}, 8, {}, str),
            {"a": 1, "b": 4, "c": 3},
        )
        self.assertEqual(
            sample.quotas({"a": 1, "b": 8}, 5, {}, str, {"a": 3, "b": 2}),
            {"a": 1, "b": 4},
        )
        with self.assertRaises(ValueError):
            sample.quotas({"a": 2}, 1, {"a": 2}, str)

    def test_prior_and_historical(self):
        rows = [sample.record(i) for i in range(60)]
        reuse = {("aa", "0"): {"batch": "old"}}
        seen = {("aa", str(i)) for i in range(8)}
        selected, stats = sample.select("aa", rows, reuse, seen)
        self.assertEqual(stats["historical_new"], 0)
        self.assertEqual(stats["reused"], 1)
        self.assertEqual(len({r["id"] for r in selected}), 50)
        self.assertIn("0", {r["id"] for r in selected})

    def test_fifth_round_exhausted_strata_and_historical_backfill(self):
        rows = [sample.record(i, "old" if i < 50 else "fresh") for i in range(100)]
        previous = {("aa", str(i)) for i in range(50)}
        chosen, stats = sample.select(
            "aa", rows, {}, previous, seed=20261215, previous=previous
        )
        self.assertEqual({r["group"] for r in chosen}, {"fresh"})
        self.assertEqual(stats["first_seen"], 50)

        finance = [sample.record(i, value=i) for i in range(100)]
        fourth = {("dr_tulu2", str(i)) for i in range(50)}
        history = fourth | {("dr_tulu2", "50")}
        chosen, stats = sample.select(
            "dr_tulu2_finance", finance, {}, history, seed=20261215, previous=fourth
        )
        self.assertEqual(stats["round4_overlap"], 0)
        self.assertEqual(stats["first_seen"], 49)
        self.assertEqual([r["id"] for r in chosen if r["historical"]], ["50"])
        self.assertTrue(all(r["reuse"] is None for r in chosen))

    def test_equal_and_repositories(self):
        rows = [
            sample.record(f"{lang}/{repo}/{i}", lang, repo)
            for lang in range(5)
            for repo in range(12)
            for i in range(3)
        ]
        selected, _ = sample.select(
            "swe_rebench", rows, {("swe_rebench", "0/0/0"): True}, set()
        )
        self.assertEqual(len({r["stratum"] for r in selected}), 50)
        for lang in range(5):
            self.assertEqual(sum(r["group"] == str(lang) for r in selected), 10)

    def test_tied_quintiles_rebuild_and_missing(self):
        rows = [sample.record(i, value=5) for i in range(100)] + [sample.record(101)]
        other = deepcopy(rows[::-1])
        result, stats = sample.select("office", rows, {}, set())
        self.assertEqual((result, stats), sample.select("office", other, {}, set()))
        self.assertEqual(stats["missing"], 1)
        self.assertEqual(
            sorted(x["population"] for x in stats["layers"]), [1] + [20] * 5
        )
        with self.assertRaises(ValueError):
            sample.select("office", rows + rows[:1], {}, set())

    def test_explicit_quota_includes_reuse(self):
        rows = [
            sample.record(f"{g}/{i}", g, value=i)
            for g in ("human", "augmented")
            for i in range(60)
        ]
        chosen, stats = sample.select(
            "chartqa", rows, {("vqa", "human/0"): True}, set()
        )
        self.assertEqual(sum(r["group"] == "human" for r in chosen), 40)
        self.assertEqual(stats["reused"], 1)
        self.assertEqual(stats["deviations"], {})
        self.assertTrue(all(layer["selected"] for layer in stats["layers"]))

    def test_changed_scorer_rejected(self):
        with self.assertRaises(ValueError):
            sample.check_versions(
                None, {"versions": {"benchmarks/material.py": "0" * 64}}
            )

    def test_protocol_scope(self):
        self.assertEqual(len(sample.PUBLIC) + len(sample.TRAIN), 27)
        self.assertNotIn("dr_tulu2_science", sample.TRAIN)
        self.assertNotIn("terminal", sample.PUBLIC)
        self.assertEqual(sample.dataset("chartqa"), "vqa")
        self.assertEqual(sample.dataset("dr_tulu2_finance"), "dr_tulu2")
        self.assertNotEqual(sample.rank("aa", "a", "bc"), sample.rank("aa", "ab", "c"))


if __name__ == "__main__":
    unittest.main()
