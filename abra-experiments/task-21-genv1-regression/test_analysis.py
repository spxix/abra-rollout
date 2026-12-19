"""Run offline against released summaries. No prompt, hidden answer, service or private log required."""

import itertools
import math
import re
import unittest
from collections import Counter

import ablation
import loader_gate as gate
import paired
import presentation
from closure import bare_formula, formula_readouts, readouts, scan_all, signals_in
from contrast import matched_items
from evidence import HERE, LANES, ORDER, REPO, T20, read, sha
from execution import around_cut, follow_through, read_partition
from judgment import candidate_kind, ok_value, simplify
from mechanisms import at_signals, checkpoint_results
from phases import failed_test_window, steps_profile
from protocol import marker_check
from traces import boxed
from trail import test_delta

DOCS = REPO / "abra-tasks" / HERE.name


class Positions(unittest.TestCase):
    def setUp(self):
        a, t, e, z = gate.ASSISTANT, gate.THINK, gate.END_THINK, gate.EOS
        self.seq = [t, e, 7, gate.IMAGE, a, t, 8, e, 9, z, 10, a, t, e, 11, z]
        self.mask = [int(6 <= i < 10 or i >= 13) for i in range(len(self.seq))]
        self.fp = gate.fingerprint(self.seq, self.mask)

    def test_tool_header_empty_thought_and_shift(self):
        f = self.fp
        self.assertEqual((f["full"], f["loss"], f["turns"]), (16, 7, 2))
        self.assertEqual((f["supervised_eos"], f["supervised_think_end"]), (2, 2))
        self.assertEqual(f["spans_sha256"], gate.stable([(6, 7, 10), (13, 13, 16)]))
        self.assertEqual(f["invalid_spans"], 0)
        self.assertTrue(f["masked_input"])
        for shift in [self.mask[1:], self.mask[1:] + [0]]:
            self.assertEqual(f, gate.fingerprint(self.seq, shift, next_token=True))
            self.assertEqual(
                gate.verified_turns(self.seq, shift, next_token=True),
                [(6, 7, 10), (13, 13, 16)],
            )
        for seq, mask in [
            ([], []),
            (self.seq, self.mask[2:]),
            (self.seq, self.mask[1:] + [1]),
        ]:
            with self.assertRaises(ValueError):
                gate.fingerprint(seq, mask, next_token=True)

    def test_injected_failures(self):
        for position in (0, 3, 5, 7, 9, 15):
            mask = self.mask[:]
            mask[position] = 1 - mask[position]
            obs = gate.fingerprint(self.seq, mask)
            with self.assertRaises(ValueError):
                gate.verified_turns(self.seq, mask)
            changes = gate.compare({"ok": self.fp}, {"ok": obs})["ok"]
            self.assertGreater(obs["invalid_spans"], 0)
            self.assertIn("targets_sha256", changes)
            self.assertIn("spans_sha256", changes)
            self.assertNotIn("ids_sha256", changes)
        with self.assertRaises(ValueError):
            gate.verified_turns(self.seq, [0] * 10 + self.mask[10:])
        with self.assertRaises(ValueError):
            gate.verified_turns(self.seq + [22], self.mask + [0])

    def test_population_order_missing_or_modified(self):
        rows = {"a": self.fp, "b": self.fp}
        ref = gate.population(rows)
        self.assertFalse(gate.compare_population(ref, dict(reversed(rows.items()))))
        self.assertIn("rows", gate.compare_population(ref, {"b": self.fp}))
        bad = rows | {"b": self.fp | {"turns": 0}}
        self.assertEqual(gate.compare_population(ref, bad), ["turns"])
        self.assertEqual(gate.compare(rows, {"a": self.fp}), {"b": ["missing"]})
        with self.assertRaises(ValueError):
            gate.population({})

    def test_mass_segments(self):
        factors = {
            "reasoning": 2,
            "control_labels": 3,
            "final_think_end": 4,
            "final_text": 5,
            "call_body": 6,
        }
        spans = lambda t: list(ablation.spans(t, {"weight": factors}))
        self.assertEqual(
            spans([(6, 7, 10), (13, 13, 16)]),
            [
                (6, 7, 2),
                (7, 8, 3),
                (8, 9, 6),
                (9, 10, 3),
                (13, 14, 4),
                (14, 15, 5),
                (15, 16, 3),
            ],
        )
        for invalid in [[], [(6, 9, 10)], [(6, 7, 10), (9, 12, 15)], [(6, 5, 9)]]:
            with self.assertRaises(ValueError):
                spans(invalid)

    def test_shuffle(self):
        ids = [sha(str(i).encode()) for i in range(19)]

        def order(keys, **kw):
            return [keys[i] for i in ablation.mix_indices(keys, **kw)]

        self.assertEqual(order(ids), sorted(ids))
        a = order(ids, seed=7)
        self.assertCountEqual(a, ids)
        self.assertEqual(a, order(ids[::-1], seed=7))
        self.assertNotEqual(a, order(ids, seed=7, epoch=1))
        for bad in [[], ids + ids, ["not a release id"]]:
            with self.assertRaises(ValueError):
                ablation.mix_indices(bad)


class Diagnostics(unittest.TestCase):
    def test_cuts_exclude_parallel_results_and_freeze_earlier_spans(self):
        payload = "\n".join(str(i) + " a synthetic line long enough" for i in range(5))

        def read_at(t, offset, reply=payload):
            return [t, "read", {"path": "example", "offset": offset}, reply, False]

        z = read_partition(
            [
                read_at(1, 0),
                read_at(1, 5),
                read_at(2, 10),
                read_at(3, 0),
                read_at(4, 15),
                read_at(5, 10, "new"),
            ],
            [(2, 3)],
        )
        self.assertEqual(
            z["by_kind"],
            {"new_path": 1, "new_arguments": 3, "different_text": 1, "same_text": 1},
        )
        self.assertEqual(
            z["new_argument_blocks"],
            {"windows": 3, "novel": 1, "retained": 2, "queries": 3, "dropped": 0},
        )
        self.assertEqual(z["counts"]["dropped_origin"], 1)
        self.assertEqual(z["counts"]["new_args_parallel"], 1)
        # Reference = {10}. A block seen only within the first period cannot enter later reference sets.
        obs = [
            (i, {n}) for i, n in enumerate([10, 20, 21, 22, 20, 30, 10, 10, 20, 10], 1)
        ]
        data = around_cut(obs, [(7, 7)])["3"]
        self.assertEqual([r["half"] for r in data], [0, 1, 2])
        self.assertEqual(around_cut(obs, [(7, 7), (9, 8)]), {})
        self.assertEqual(around_cut(obs, []), {})

    def test_ordered_response_to_tests(self):
        def test(t, result, cmd="pytest -q"):
            return [t, "bash", {"command": cmd}, result, False]

        def write(t, test_file):
            return [
                t,
                "edit",
                {"path": "tests/core.py" if test_file else "src/core.py"},
                "",
                False,
            ]

        fail, success = "1 failed, 2 passed", "3 passed"
        steps = [
            test(1, fail),
            write(2, True),
            test(3, success),
            [3, "read", {}, "", False],
            [4, "read", {}, "", False],
            test(5, success),
        ]
        z = follow_through(steps)
        self.assertEqual(z["local_pass"]["calls"], 2)
        self.assertEqual(z["local_pass"]["without_read"], 1)
        self.assertEqual(z["same_command_recovery"]["turn"], 3)
        self.assertEqual(
            (z["pytest_switches"], z["pytest_test_path_only"], z["pytest_first"]),
            (1, 1, [1, 3]),
        )
        for repl in (write(1, True), write(3, True), write(2, False)):
            self.assertFalse(
                follow_through([steps[0], repl, steps[2]])["pytest_test_path_only"]
            )
        for repl in (
            test(3, success, "pytest -k fast"),
            test(3, fail),
            test(3, "0 passed"),
        ):
            self.assertEqual(follow_through([*steps[:2], repl])["pytest_switches"], 0)
        self.assertIsNone(
            follow_through([write(1, False), test(2, success), test(2, fail)])[
                "local_pass"
            ]
        )
        comment, active = test_delta("# eval(repr(x))", "assert eval(repr(x))==x")
        self.assertEqual((comment["comment"], comment["active"]), (1, 0))
        self.assertEqual((active["active"], active["repr_inside"]), (1, 1))

    def test_marker_channels(self):
        before = {"role": "toolResult", "content": "[UNK] [BOS]"}
        answer = {
            "role": "assistant",
            "content": [
                {
                    "type": "thinking",
                    "thinking": "[UNK]</｜DSML｜ parameter>\n</｜DSML｜ invoke>\n</｜DSML｜ calls>",
                },
                {"type": "text", "text": "<|endoftext|>"},
                {"type": "toolCall", "arguments": {"tag": "[BOS]"}},
            ],
        }
        v = marker_check([before, answer], ["[UNK]", "[BOS]"])
        self.assertEqual(
            v,
            {
                "spelling_0": 1,
                "k3_thought": 1,
                "same_prior_tool": 1,
                "dangling": 1,
                "full_triplet": 1,
                "foreign_end_reply": 1,
            },
        )
        answer["content"][0]["thinking"] = "<｜DSML｜ calls>\n</｜DSML｜ calls>"
        self.assertEqual(
            marker_check([before, answer], ["[UNK]", "[BOS]"]), {"foreign_end_reply": 1}
        )

    def test_incremental_recovery(self):
        rows = [
            {
                "windows": {"full": {"n": 1}, "16384": {"n": 2}},
                "replay": {"full/a": 0, "16384/a": 1, "16384/b": 1},
            },
            {
                "windows": {"full": {"n": 1}, "16384": {"n": 1}},
                "replay": {"full/a": 1, "16384/a": None},
            },
            {
                "windows": {"full": {"n": 0}, "trim1024": {"n": 1}},
                "replay": {"trim1024/a": 1},
            },
            {"windows": {"full": {"n": 1}}, "replay": {"full/a": None}},
        ]
        result = checkpoint_results(rows)
        self.assertEqual(result["by_time"]["16384"]["available"], 2)
        self.assertEqual(result["by_time"]["16384"]["hit"], 1)
        self.assertEqual(result["by_time"]["16384"]["error_cases"], 1)
        self.assertEqual(result["fixed"]["extra_over_full"], 1)
        self.assertEqual(result["fixed"]["any_including_full"], 2)
        self.assertEqual(result["with_trims"]["any_including_full"], 3)
        self.assertEqual(result["with_trims"]["multiple_times"], 0)
        self.assertEqual(result["fixed"]["errors"], 2)
        self.assertEqual(result["fixed"]["errors_without_hit"], 1)

    def test_signed_swaps(self):
        for z in [
            [],
            [0],
            [0, 1, -1],
            [1, 1, 1, 1, 1],
            [-2, 1, -1, 0, -2],
            [-2, 2, 1, 1, 1, -2],
        ]:
            total = sum(
                abs(sum(t)) >= abs(sum(z))
                for t in itertools.product(*[(v, -v) for v in z])
            )
            self.assertAlmostEqual(paired.paired_p(z), total / (2 ** len(z)))
        units = {i: {"kd": {"p": p}} for i, p in enumerate([0.5, 0.002, 0.001, 0.0009])}
        paired.holm(units)
        for i, p in enumerate([0.5, 0.004, 0.0036, 0.0036]):
            self.assertAlmostEqual(units[i]["kd"]["holm_p"], p)

    def test_competing_grades_and_missing(self):
        x = {
            "score": 0,
            "term": "stop",
            "label": "incorrect",
            "ready": True,
            "conflict": False,
        }
        self.assertTrue(paired.delivered(x))
        for change in [
            {"term": "length"},
            {"label": "tests_timeout"},
            {"score": None},
            {"conflict": True},
            {"ready": False},
        ]:
            self.assertFalse(paired.delivered(x | change))
        lanes = {
            "genv1": {"a": x | {"score": -1}, "b": x, "c": x},
            "kd": {
                "a": x | {"score": 1},
                "b": x | {"score": -1},
                "c": x | {"score": None},
            },
        }
        c = paired.comparison(lanes, list("abc"), "kd")
        self.assertEqual(
            (c["n"], c["loss"], c["gain"], c["points_down"], c["points_up"], c["diff"]),
            (2, 1, 1, 2, 1, -1),
        )

    def test_answer_candidates(self):
        self.assertFalse(boxed(r"\boxed{\frac{1}{2}"))
        self.assertEqual(len(boxed(r"\boxed{\frac{1}{2}}")), 1)
        text = r"The answer is $7$. x = 21. \boxed{\frac{1}{2}} \boxed{...} \boxed{}"
        out, _, _, _, n = readouts(text)
        self.assertEqual(n, 1)
        self.assertEqual(out["cue_last"], r"\boxed{7}")
        self.assertEqual(out["equality_last"], r"\boxed{21}")
        self.assertEqual(out["box_nonempty_last"], r"\boxed{\frac{1}{2}}")
        self.assertEqual(out["box_nonempty_last"], out["frac_last"])
        self.assertFalse(ok_value(simplify("No Answer")))
        self.assertFalse(ok_value(simplify("123456")))
        self.assertEqual(candidate_kind("not applicable"), "generic")
        self.assertEqual(candidate_kind(simplify("Aéro-12")), "mixed")

    def test_matching_is_optimal_on_small_cases(self):
        costs = {
            "a": 9,
            "b": 10,
            "c": 22,
            "d": 24,
            "e": 8,
            "f": 10,
            "g": 11,
            "h": 20,
            "i": 31,
        }
        left, right = list("abcd"), list("efghi")

        def rank(pairs):
            return len(pairs), -sum(
                abs(math.log(costs[a]) - math.log(costs[b])) for a, b in pairs
            )

        for limit in (1.0, 1.1, 1.25, 1.5):
            allowed = [
                (a, b)
                for a, b in itertools.product(left, right)
                if max(costs[a], costs[b]) <= limit * min(costs[a], costs[b])
            ]
            scores = [
                rank(x)
                for n in range(len(left) + 1)
                for x in itertools.combinations(allowed, n)
                if len({k for pair in x for k in pair}) == 2 * n
            ]
            target = max(scores)
            actual = rank(matched_items([left[::-1], right], costs, limit))
            self.assertEqual(actual[0], target[0])
            self.assertAlmostEqual(actual[1], target[1])

    def test_formula_candidates(self):
        out = formula_readouts(r"Thus $n$. And \[f(x)=\frac{1}{2}\]")
        self.assertEqual(out["conclusion_last"], r"\boxed{n}")
        self.assertEqual(out["display_last"], r"\boxed{\frac{1}{2}}")
        self.assertEqual(out["display_last"], out["formula_last"])
        for bad in ("", r"\frac{n}{2", "nothing to see here", r"\boxed{3}"):
            self.assertIsNone(bare_formula(bad))
        self.assertFalse(formula_readouts(r"\[x+y"))

    def test_signal_timing_and_unresolved(self):
        rec = {
            "chars": 1000,
            "at": {
                "2": {"offset": 950, "channel": "formula"},
                "1": {"offset": 860, "channel": "direct"},
                "3": {"offset": 990, "channel": "direct"},
            },
            "replay": {"1": None, "2": 1, "3": 0},
        }
        seq = at_signals(rec, direct=True)
        self.assertEqual((seq["slots"], seq["hit"], seq["unresolved"]), (2, 0, 1))
        seq = at_signals(rec, {"replay": {"full/a": 1}}, direct=False)
        self.assertEqual((seq["slots"], seq["hit"], seq["unresolved"]), (3, 1, 0))
        self.assertEqual(seq["last_tenth"], 1)
        self.assertEqual(seq["later_failed_candidate"], 1)
        self.assertEqual(seq["extra_over_history"], 0)

    def test_overwritten_cue_candidates(self):
        t = r"We try $x=8$. Therefore $n=3$. Then $\frac{2}{7}$, then $5$. The answer is 127. \boxed{0}. \boxed{...}"
        z = scan_all(t, "8", ["3", "3", "127", "4"])
        self.assertTrue(z["any"]["hit"])
        self.assertFalse(z["signaled"]["hit"])
        self.assertEqual(z["signaled"]["null_hits"], 3)
        self.assertTrue(scan_all(t, "3", ["8"])["signaled"]["hit"])
        events = signals_in(t)
        self.assertEqual(
            [v["channel"] for v in events["at"].values()],
            ["formula", "direct", "direct"],
        )
        self.assertEqual(events["controls"]["1"], r"\boxed{127}")
        self.assertEqual(len(events["controls"]), z["signaled"]["values"])


class Published(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pairs = read(HERE / "pairs.json")
        cls.units = cls.pairs["units"]
        cls.mech = read(HERE / "mechanisms.json")
        cls.audit = read(HERE / "audit.json")
        cls.data = read(HERE / "delivery.json")
        cls.loader = read(HERE / "loader_reference.json")
        cls.report = (DOCS / "report.md").read_text()

    def test_source_and_44_columns(self):
        path = T20 / "comparison.json"
        cfg = self.pairs["config"]
        self.assertTrue(cfg["certified"])
        self.assertEqual(cfg["task20_comparison_sha256"], sha(path.read_bytes()))
        self.assertEqual(
            cfg["task20_comparison_sha256"],
            "bda1e1554dc09f6ccf9d1c72d1948d928b39d89e01f5c0c87c96544f72cdc6e7",
        )
        self.assertEqual(
            cfg["order_sha256"],
            "d693f0ba9e7730d973606693346fef676384883eb0fc3f4ef04b3f24cf650760",
        )
        raw = read(path)["results"]
        self.assertEqual(len(self.units), 11)
        self.assertEqual(sum(u["n"] for u in self.units.values()), 2679)
        self.assertEqual(list(self.units), list(ORDER))
        for u, v in self.units.items():
            self.assertEqual(set(v["lanes"]), set(LANES))
            for lane, col in v["lanes"].items():
                original = raw[u][lane]
                self.assertEqual(col["n"], original["n"])
                self.assertEqual(col["scored"], original["scored"])
                self.assertEqual(col["score"], original["score"])
                self.assertEqual(sum(col["labels"].values()), col["scored"])
                for k, f in [
                    ("output_total", "total"),
                    ("output_n", "n"),
                    ("output_p95", "p95"),
                ]:
                    self.assertEqual(col[k], original["lengths"][f])
                self.assertEqual(col["median"]["output"], original["lengths"]["p50"])
                if lane != "suwen":
                    self.assertEqual(col["replay_unequal"], 0)
                    self.assertEqual(col["scored"], v["n"])
        self.assertEqual(self.pairs["lengths"]["suwen"]["n"], 2676)

    def test_partition_and_signed_balance(self):
        s = self.pairs["summary"]
        self.assertEqual(
            (s["binary_n"], s["losses"], s["gains"], s["net_loss"]),
            (2379, 582, 106, 476),
        )
        self.assertEqual(s["net_loss"], sum(s["lost_by"].values()))
        self.assertEqual(s["net_loss"], sum(s["by_unit"].values()))
        self.assertEqual(s["total"]["kd"] - s["total"]["genv1"], s["net_loss"])
        self.assertEqual(s["regular"]["n"], 1739)
        self.assertEqual(
            s["regular"]["scores"]["kd"] - s["regular"]["scores"]["genv1"], 180
        )
        self.assertEqual(
            s["lost_by"]["tests_failed"] + s["lost_by"]["other_incorrect"], 180
        )
        by_label = Counter(s["loser_buckets"]["genv1"])
        by_label.subtract(s["loser_buckets"]["kd"])
        self.assertEqual(by_label, Counter(s["lost_by"]))
        for u, v in self.units.items():
            p = v["kd"]
            self.assertEqual(p["n"], sum(p[k] for k in ("loss", "gain", "tie")))
            self.assertEqual(p["points_up"] - p["points_down"], p["diff"])
            if u != "aa":
                self.assertEqual(p["gain"] - p["loss"], p["diff"])
        a = self.units["aa"]["kd"]
        for excluded, points in (
            ([], -26.07),
            (["apex"], -17.86),
            (["apex", "arxivmath", "hle_diamond"], -10.12),
        ):
            diffs = [
                100 * u["kd"]["diff"] / u["n"]
                for name, u in self.units.items()
                if name != "aa" and name not in excluded
            ]
            self.assertEqual(round(sum(diffs) / len(diffs), 2), points)
        self.assertEqual(
            [a[name] for name in ("loss", "gain", "points_up", "points_down", "diff")],
            [51, 69, 78, 66, 12],
        )

    def test_independent_controls(self):
        c = self.mech["contrasts"]
        a, b, e = [
            c["topics"][name]
            for name in ("combined_math", "other_hle", "other_benchmarks")
        ]
        self.assertEqual([x["vs_kd"]["diff"] for x in (a, b, e)], [-224, -136, -116])
        self.assertEqual([x["vs_kd"]["n"] for x in (a, b, e)], [409, 754, 1216])
        for l in LANES[:3]:
            self.assertEqual(
                sum(x["all"][l]["correct"] for x in (a, b, e)),
                self.pairs["summary"]["total"][l],
            )
        for record in c["hle_matched"]["ratios"].values():
            for l in ("kd", "suwen"):
                self.assertEqual(len(set(record[l]["correct"])), 1)
            for l in LANES:
                r = record[l]
                self.assertEqual(
                    r["clipped"][0] - r["clipped"][1],
                    r["clipped_one_side"][0] - r["clipped_one_side"][1],
                )
        sample = c["hle_matched"]["ratios"]["1.25"]
        self.assertEqual(sample["pairs"], 181)
        self.assertEqual(sample["genv1"]["clipped"], [128, 81])
        self.assertEqual(sample["genv1"]["correct"], [11, 12])
        for u, v in c["tool_turns"].items():
            for l, w in v["by_lane"].items():
                self.assertEqual(w["output"], self.units[u]["lanes"][l]["output_total"])
                self.assertLessEqual(w["turns"], w["calls"])
        a = c["tool_turns"]["deepswe"]["anchors"]["first_edit"]
        self.assertEqual(a["n"], a["more_after"])
        self.assertEqual(a["genv1"]["between_edits"] - a["kd"]["between_edits"], 19738)

    def test_replay_and_labels(self):
        z = self.mech["math"]["loss_length"]
        for group, size, hit in (
            ("genv1_pass", 12, 12),
            ("genv1_wrong_stop", 6, 0),
            ("genv1_empty_stop", 3, 0),
        ):
            sample = self.mech["math"][group]["genv1"]
            self.assertEqual((sample["n"], sample["all_rule_union"]), (size, hit))
        for l, n, last in [("genv1", 1, 1), ("kd", 99, 97)]:
            self.assertEqual(z[l]["n"], 104)
            self.assertEqual(z[l]["any_correct_box"], n)
            self.assertEqual(z[l]["same_readout"]["box_nonempty_last_pass"], last)
            self.assertEqual(z[l]["original_box_replay"]["box_all_error"], 0)
        self.assertEqual(z["genv1"]["oracle_union"], 11)
        self.assertEqual(z["genv1"]["all_rule_union"], 12)
        self.assertEqual(z["kd"]["all_rule_union"], 101)
        self.assertEqual(z["genv1"]["all_rule_union_no_box"], 8)
        self.assertEqual(z["genv1"]["visible_zero"], 102)
        self.assertEqual(z["genv1"]["visible_total"], 186213)
        self.assertEqual(z["kd"]["visible_total"], 21999)
        solved = self.mech["math"]["genv1_pass"]
        self.assertEqual(solved["genv1"]["visible_longer_than_kd"], 12)
        self.assertEqual(solved["genv1"]["median_visible"], 1950.5)
        self.assertEqual(solved["kd"]["median_visible"], 118)
        ex = self.audit["examples"]["23b592a9"]["genv1"]["milestones"]
        eq = ex["no_box"]["algebra"]["genv1"]
        self.assertEqual((eq["simple_equations"], eq["unique"]), (106, 35))
        self.assertEqual(eq["arithmetically_correct"], eq["simple_equations"])
        for l, n in [("genv1", 1135), ("kd", 1492)]:
            self.assertEqual(
                sum(
                    v["judge"]["replay"][l]["checked"]
                    for v in self.units.values()
                    if "judge" in v
                ),
                n,
            )
        self.assertEqual(
            self.mech["stops"]["genv1"]["dangling"]["reconstructed_parser_reject"], 7
        )
        stop = self.mech["stops"]
        for lane, one in (("genv1", 8), ("kd", 1)):
            empty = stop[lane]["closed_genv1_empty"]
            self.assertEqual((empty["n"], empty["delta"]["1"]), (12, one))
            self.assertEqual(sum(empty["delta"].values()), empty["n"])
        self.assertEqual(stop["genv1"]["closed_delivered"]["delta"]["1"], 52)
        self.assertEqual(stop["genv1"]["reason_only"]["native_extra_one"], 19)
        self.assertEqual(
            sum(
                x["lanes"]["genv1"]["labels"].get("length", 0)
                for x in self.units.values()
            ),
            562,
        )

    def test_compaction_and_repeated_usage(self):
        groups = self.mech["deepswe"]["after_turn"]["reads"]
        g = groups["genv1"]
        self.assertEqual(
            g["categories"],
            {
                "new_path": 6085,
                "new_arguments": 11425,
                "same_text": 742,
                "different_text": 175,
            },
        )
        self.assertEqual(g["events"]["read"], 18427)
        self.assertEqual(g["events"]["dropped_origin"], 718)
        self.assertEqual(g["events"]["retained_origin"], 24)
        self.assertEqual(
            g["blocks"],
            {
                "queries": 10986,
                "windows": 497469,
                "retained": 67063,
                "dropped": 229383,
                "novel": 201023,
            },
        )
        for group in groups.values():
            self.assertEqual(sum(group["categories"].values()), group["events"]["read"])
            for s in group["lines"].values():
                self.assertEqual(s["lines"], s["retained"] + s["dropped"] + s["novel"])
        self.assertFalse(groups["kd"]["near_first_compaction"])
        for lane, size, nums in (
            ("genv1", 82, [103, 95, 249]),
            ("genv1_pass", 36, [54, 49, 98]),
            ("genbio", 50, [45, 58, 114]),
        ):
            t = groups[lane]["near_first_compaction"]
            self.assertEqual(t["5"]["sessions"], size)
            self.assertEqual([r["half"] for r in t["5"]["periods"]], nums)
            for n in ["3", "5", "10"]:
                self.assertGreater(
                    t[n]["periods"][2]["half"], t[n]["periods"][1]["half"]
                )
        record = g["near_first_compaction"]["5"]
        self.assertEqual(
            record["all_eligible"], {"sessions": 44, "half": [67, 54, 141]}
        )
        self.assertEqual(
            [record["half"][k] for k in ("more", "fewer", "equal")], [54, 15, 13]
        )
        case = self.audit["examples"]["e47c4883"]["genv1"]["deepswe_actions"]["follow"][
            "reading"
        ]
        self.assertEqual(
            (case["by_kind"]["same_text"], case["counts"]["dropped_origin"]), (183, 179)
        )

    def test_tool_feedback(self):
        stats = self.mech["deepswe"]["after_turn"]
        a = stats["first_change"]
        self.assertEqual(
            [a["teacher"]["n"], a["teacher"]["median"]["calls"], a["teacher_max"]],
            [344, 8, 70],
        )
        self.assertEqual(
            [a["genv1"]["over_teacher_max"], a["genv1"]["no_read_over_teacher_max"]],
            [83, 67],
        )
        self.assertEqual(
            [a["paired_both_pass"][k] for k in ("n", "more", "no_read_more")],
            [45, 45, 45],
        )
        p = stats["local_pass"]["paired_all"]
        self.assertEqual(
            [
                p["n"],
                p["more"],
                p["genv1"]["median"]["calls"],
                p["kd"]["median"]["calls"],
            ],
            [41, 31, 53, 14],
        )
        t = stats["pytest"]
        self.assertEqual(t["genv1"], {"n": 113, "matched": 18, "test_path_only": 8})
        self.assertEqual(
            [t[k]["test_path_only"] for k in ("genv1_pass", "genv1_test_loss")], [5, 3]
        )
        for tag, idx, counts, failed in (
            ("809e3c8e", (321, 323, 324), (1624, 1626), 2),
            ("b1089797", (88, 89, 90), (1502, 1503), 1),
        ):
            x = self.audit["examples"][tag]["genv1"]["milestones"]
            self.assertEqual(x["last_check"]["index"], idx[1])
            left, right = [o[-1] for o in x["tests"] if o[0] in (idx[0], idx[2])]
            self.assertEqual(left["command_group"], right["command_group"])
            self.assertEqual(
                (left["counts"]["passed"], right["counts"]["passed"]), counts
            )
            self.assertEqual(left["counts"]["failed"], failed)
            self.assertNotIn("failed", right["counts"])
        wrong = self.audit["examples"]["d27c3b13"]["genv1"]["deepswe"]
        self.assertTrue(wrong["unpack_repr"])
        self.assertEqual(wrong["callability_failures"], 2)
        self.assertEqual(
            wrong["local_context"],
            [
                {
                    "bare_datetime_calls": 5,
                    "reads_repr": True,
                    "eval_default_scope": True,
                    "try_blocks": 0,
                    "module_callable": False,
                    "class_callable": True,
                }
            ],
        )
        self.assertEqual(
            self.audit["examples"]["809e3c8e"]["genv1"]["deepswe"][
                "unclosed_assertions"
            ],
            4,
        )

    def test_marker_evidence(self):
        z = self.data["stored_markers"]
        self.assertEqual([z["k3_config"], z["ds_added"]], [16, 1283])
        self.assertEqual(z["token_lengths"]["unrelated_end"], 7)
        self.assertEqual(z["token_lengths"]["eos"], 1)
        for r in z["counts"].values():
            self.assertEqual((r["k3"], r["native"], r["unrelated_end"]), (0, 0, 0))
        stops = self.mech["stops"]
        self.assertEqual(sum(r["spelling_turns"] for r in stops.values()), 87792)
        for l, n, unk, dsml in (
            ("genv1", 2, 4, 7),
            ("kd", 0, 0, 0),
            ("genbio", 2, 13, 3),
        ):
            p = stops[l]
            self.assertEqual(p["spelling_sessions"], 2679)
            counts = Counter(p["spelling_counts"])
            self.assertEqual(p["spelling_cases"].get("k3_thought", 0), n)
            self.assertEqual(
                [counts[k] for k in ("k3_thought", "spelling_14", "k3_reply")],
                [unk, unk, 0],
            )
            self.assertEqual(
                [counts[k] for k in ("dangling", "full_triplet", "loose_open")],
                [dsml, dsml, 0],
            )
        self.assertEqual(stops["genv1"]["spelling_counts"]["foreign_end_thought"], 235)
        self.assertEqual(
            self.audit["examples"]["9bbd7654"]["genv1"]["flow"]["final"]["endoftext"],
            234,
        )
        t = self.mech["contrasts"]["placement"]
        self.assertEqual(
            [
                x["last_tenth"]
                for x in (
                    t["teacher_math"]["long_markers"],
                    t["matched_all_length_loss"]["genv1"]["markers"],
                    t["matched_all_length_loss"]["kd"]["markers"],
                    t["pass_on_genv1"]["genv1"]["markers"],
                )
            ],
            [52, 8, 103, 10],
        )

    def test_tool_granularity(self):
        c = self.mech["contrasts"]
        u = c["tool_turns"]["deepswe"]
        overall = u["read_adjustment"]["all"]
        for l, x in overall["lanes"].items():
            for prefix, key in (
                ("call_", "calls"),
                ("turn_", "turns"),
                ("output_", "tool_turn_output"),
            ):
                self.assertEqual(
                    sum(v for k, v in x.items() if k.startswith(prefix)),
                    u["by_lane"][l][key],
                )
        self.assertEqual(overall["exceeds_all_kd_calls"], 85)
        self.assertEqual(overall["lanes"]["genv1"]["call_remaining"], 12098)
        self.assertEqual(c["software"]["teacher"]["read_calls"], 10812)
        self.assertEqual(c["software"]["teacher_tmax"]["tags"]["commit"]["present"], 12)
        swe = self.mech["deepswe"]
        for l, n, without in (("genv1", 171, 9), ("kd", 8, 0), ("genbio", 73, 0)):
            switches = swe["all"][l]["compression"]
            self.assertEqual(
                (switches["total"], switches["summary_no_hint"]), (n, without)
            )
            self.assertEqual(
                switches["last_missing"],
                switches["first_missing"]
                + switches["lost_on_update"]
                - switches["recovered_on_update"],
            )
        for sample, expected in (
            (swe["genv1_test_loss"], (26, 12)),
            (swe["solo"]["correct"], (51, 22)),
        ):
            self.assertEqual(
                (sample["n"], sample["removed_check_without_replacement"]), expected
            )

    def test_template_and_historical_controls(self):
        for name, n in (("deepswe", 113), ("office", 133)):
            z = self.pairs["wire"][name]
            self.assertEqual(z["same_as_delivery"], n)
            self.assertEqual(set(z["matching_domains"]), {"swe_rebench", "tmax"})
            self.assertEqual(z["schema_sorted_deltas"], {"0": n})
        h = self.pairs["historical_control"]["binary"]
        self.assertEqual(h["n"], 2377)
        self.assertEqual(h["suwen_vs_kd"], {"lower": 159, "higher": 158, "delta": -1})
        self.assertEqual(h["genv1_vs_kd"]["delta"], -475)
        self.assertEqual(h["genv1_vs_suwen"]["delta"], -474)
        self.assertEqual(
            h["genv1_vs_kd"]["delta"],
            h["genv1_vs_suwen"]["delta"] + h["suwen_vs_kd"]["delta"],
        )

    def test_retokenized_output(self):
        contrasts = self.mech["contrasts"]
        book = contrasts["token_cost"]
        all_rows = book["all"]
        self.assertEqual(all_rows["n"], sum(z["n"] for z in self.units.values()))
        self.assertEqual(sum(all_rows[l]["turns"] for l in LANES[:3]), 87792)
        self.assertEqual(all_rows["genv1"]["both_1214"], 168501868)
        self.assertEqual(all_rows["kd"]["both_k3"], 64943971)
        for l in LANES[:3]:
            for kind in ("1214", "k3", "chars", "bytes"):
                a = all_rows[l]
                metric = "both_" + kind
                total = a["thought_" + kind] + a["reply_" + kind]
                self.assertEqual(a[metric], total)
                self.assertEqual(
                    total, sum(u[l][metric] for u in book["units"].values())
                )
                self.assertEqual(
                    total, book["no_tools"][l][metric] + book["tools"][l][metric]
                )
        density = contrasts["notation"]
        for group, label in (
            ("all", "math_benchmarks"),
            ("loss_length", "math_length_loss"),
        ):
            for l in LANES[:3]:
                head = density["head"][group][l]
                whole = density["full"][group][l]
                self.assertEqual(head["n"], book[label]["n"])
                self.assertEqual(head["chars"], 4096 * whole["n"])
                self.assertEqual(whole["tokens"], book[label][l]["thought_1214"])
                self.assertEqual(whole["chars"], book[label][l]["thought_chars"])
                for t in (head, whole):
                    self.assertEqual(t["tokens"], sum(t["pieces"].values()))
        self.assertEqual(density["head"]["deepmath"]["n"], 679)
        self.assertEqual(density["full"]["deepmath"]["n"], 944)
        self.assertEqual(density["head"]["loss_length"]["genv1_denser_than_kd"], 104)

    def test_other_candidate_controls(self):
        a = self.mech["math"]["anchors"]
        loss = a["loss_length"]
        for lane, overall, near in (
            ("genv1", 41, 7),
            ("kd", 67, 66),
            ("genbio", 59, 50),
        ):
            self.assertEqual(loss[lane]["any"]["null_comparisons"], 10 * 9 + 94 * 93)
            self.assertEqual(loss[lane]["any"]["hit"], overall)
            self.assertEqual(loss[lane]["signaled"]["hit"], near)
        self.assertAlmostEqual(loss["genv1"]["any"]["expected_unrelated"], 23.5914)
        self.assertEqual(a["genv1_pass"]["genv1"]["signaled"]["hit"], 7)
        partial = a["visible_partial"]["with_trims"]
        self.assertEqual(
            (partial["candidates"], partial["any_including_full"], partial["errors"]),
            (65, 0, 0),
        )

    def test_visible_truncations(self):
        group = {
            k: entry["genv1"]
            for k, entry in self.audit["examples"].items()
            if "length_channels" in entry["genv1"]["milestones"]
        }
        self.assertEqual(len(group), 5)
        for row in group.values():
            channels = row["milestones"]["length_channels"]
            self.assertTrue(channels["channel_match"])
            self.assertEqual(channels["wire_out"], 131072)
            self.assertEqual(row["term"], "length")
            self.assertEqual(row["last_out"], channels["wire_out"])
            self.assertEqual(channels["visible_box"], 0)
            self.assertGreater(row["visible_tokens"], 0)
        self.assertEqual(group["c8225a49"]["visible_tokens"], 126468)
        self.assertEqual(
            group["7902699b"]["milestones"]["length_channels"]["visible_wait"], 196
        )

    def test_cross_protocol_transfer(self):
        t = self.mech["ifbench"]
        a = t["instruction_transfer"]
        self.assertEqual(
            (a["teacher_classes"], a["eval_classes"], a["shared_class_names"]),
            (50, 58, 1),
        )
        checks = Counter()
        for x in a["teacher"].values():
            checks.update(x["position"])
        self.assertEqual(
            [
                checks[s]
                for s in ("source_pass", "target_pass", "target_with_source_split")
            ],
            [28, 27, 28],
        )
        self.assertEqual(t["position"]["KeywordSpecificPosition"]["genv1"], 4)
        self.assertEqual(t["position"]["NthWordJapanese"]["genv1"], 2)
        v = self.mech["contrasts"]["visual"]
        self.assertEqual(v["short_vqa"]["at_most_eight"], 349)
        self.assertEqual(v["mmmu_delivered"]["genv1"]["n"], 292)
        self.assertEqual(v["mmmu_delivered"]["genv1"]["at_most_eight"], 0)

    def test_math_prefix_replays(self):
        p = self.mech["math"]["prefixes"]
        self.assertEqual(p["rechecked_full"], 326)
        for lane, counts in (
            ("genv1", (12, 16, 17, 7)),
            ("kd", (101, 101, 102, 0)),
            ("shifted", (2, 6, 7, 7)),
        ):
            z = p["loss_length"][lane]
            self.assertEqual(
                (
                    z["by_time"]["full"]["hit"],
                    z["fixed"]["any_including_full"],
                    z["with_trims"]["any_including_full"],
                    z["with_trims"]["errors_without_hit"],
                ),
                counts,
            )
            for entry in z["by_time"].values():
                self.assertLessEqual(
                    entry["hit"] + entry["unresolved"], entry["any_candidate"]
                )
                self.assertLessEqual(entry["any_candidate"], entry["available"])
        for group in p["joint_windows"].values():
            self.assertEqual(group["kd"]["available"], group["genv1"]["available"])
        self.assertEqual(p["joint_windows"]["trim4096"]["kd"]["available"], 102)
        self.assertEqual(p["joint_windows"]["trim4096"]["kd"]["hit"], 29)
        for lane, n in zip(("genv1", "kd", "shifted"), (14, 99, 7), strict=True):
            sub = p["loss_length"][lane]["four_rules_all_windows"]
            self.assertEqual((sub["hit"], sub["errors"]), (n, 0))
        s = self.audit["examples"]["23b592a9"]["genv1"]["anchors"][
            "same_single_symbol_as_genbio"
        ]
        self.assertEqual(
            {tag for tag, v in s.items() if v},
            {"16384/formula_last", "98304/conclusion_last"},
        )

    def test_audit_links(self):
        columns, examples = self.audit["columns"], self.audit["examples"]
        self.assertEqual(set(columns), set(ORDER))
        self.assertEqual(len(examples), 95)
        self.assertEqual(sum(map(len, examples.values())), 234)
        for u, group in columns.items():
            self.assertEqual(set(group), set(LANES))
            self.assertEqual({x["unit"] for x in group.values()}, {u})
        for group in list(columns.values()) + list(examples.values()):
            self.assertEqual(len({x["sample_sha256"] for x in group.values()}), 1)
            self.assertEqual(
                len({x["identity"]["session"] for x in group.values()}), len(group)
            )
            for record in group.values():
                self.assertEqual(record["sample"], 1)
                self.assertTrue(
                    all(
                        record["identity"][field]
                        for field in ("session", "task", "run")
                    )
                )
                self.assertRegex(record["archive_sha256"], "^[a-f0-9]{64}$")
        for key, group in examples.items():
            self.assertTrue({"genv1", "kd"} <= set(group))
            for record in group.values():
                self.assertTrue(record["case_sha256"].startswith(key))
                self.assertTrue(record["reader"]["output_matches"])
                self.assertEqual(record["reader"]["tools"], record["calls"])
        refs = set(re.findall(r"`([0-9a-f]{8})`", self.report))
        self.assertGreaterEqual(len(refs), 40)
        self.assertTrue(refs <= set(examples))

    def test_weights(self):
        labels = self.data["dataset_to_domain"]
        self.assertEqual(len(labels), 16)
        self.assertEqual(set(labels.values()), set(self.data["domains"]))
        self.assertEqual(labels["SWE-rebench"], "swe_rebench")
        self.assertEqual(labels["Nemotron Science（无工具）"], "science_open")
        plans = ablation.design(self.data)
        self.assertEqual(len(plans), 6)
        ablation.verify(plans, self.loader)
        for arm in plans.values():
            self.assertAlmostEqual(sum(arm["fraction"].values()), 1.0)
            self.assertAlmostEqual(
                arm["weight_sum"], self.data["total"]["loss"], places=5
            )
            observed = 0
            for domain, meta in arm["domains"].items():
                data = self.data["domains"][domain]
                m = meta["weight"]
                mass = sum(data[k] * m[k] for k in ablation.PARTS)
                mass += data["rows"] * (m["final_think_end"] - m["control_labels"])
                self.assertAlmostEqual(mass / arm["weight_sum"], meta["mass_fraction"])
                if domain in ablation.SPECIAL:
                    observed += meta["mass_fraction"]
            self.assertAlmostEqual(arm["group_share"], observed)
        for name, target in (("answer_only", 1), ("terminal_boundary", 4)):
            for v in plans[name]["domains"].values():
                w = v["weight"]
                self.assertEqual(
                    (w["call_body"], w["control_labels"], w["final_think_end"]),
                    (1, 1, target),
                )
                if name == "answer_only":
                    self.assertAlmostEqual(w["reasoning"] / w["final_text"], 0.25)
        for alpha in (-1, 0, 1, 2):
            with self.assertRaises(ValueError):
                ablation.design(self.data, alpha)

    def test_delivery(self):
        z = self.data["total"]
        self.assertEqual(
            (z["rows"], z["turns"], z["loss"], z["full"]),
            (7146, 38120, 53549676, 123351908),
        )
        self.assertEqual(z["loss"], sum(z[k] for k in ablation.PARTS))
        for cap, r in z["cuts"].items():
            self.assertEqual(r["old_over"] + r["new_over"] - r["new_under"], r["over"])
            self.assertEqual(z["loss"], r["if_prefix_loss"] + r["if_prefix_retained"])
            self.assertLessEqual(r["if_prefix_loss"], r["if_drop_entire"])
            self.assertEqual(
                sum(v["cuts"][cap]["over"] for v in self.data["domains"].values()),
                r["over"],
            )
        self.assertEqual(z["cuts"]["131072"]["no_visible_start"], 200)
        self.assertEqual(
            self.loader["positive_checks"], self.loader["population"]["rows"]
        )
        self.assertEqual(self.loader["positive_checks"], z["rows"])
        self.assertEqual(
            (len(self.loader["cases"]), self.loader["negative_checks"]), (12, 36)
        )
        self.assertEqual(set(self.loader["population"]["fields"]), set(gate.COMPARE))
        self.assertEqual(self.loader["weight_checks"]["turns"], z["turns"])
        self.assertEqual(self.loader["weight_checks"]["domains"], 16)
        self.assertEqual(self.loader["weight_checks"]["dataset_labels"], 16)
        self.assertEqual(
            self.loader["weight_checks"]["profiles"], list(ablation.design(self.data))
        )
        selection = self.data["selection"]
        self.assertEqual(
            Counter({"GAME": 743, "CREDENTIAL": 34, "BLIND": 21}),
            sum(
                (
                    Counter(v["screen_reasons"]["0"])
                    for v in selection["datasets"].values()
                ),
                Counter(),
            ),
        )
        for name, n in (("deepmath", 19), ("science_open", 26)):
            self.assertEqual(
                selection["datasets"][name]["screen_reasons"]["16384"], {"GAME": n}
            )
        for size, count in self.data["final_positions"].items():
            self.assertEqual(count["late_rows"], sum(count["late_domains"].values()))
            self.assertEqual(count["deep_rows"], sum(count["deep_domains"].values()))
            self.assertLessEqual(count["deep_rows"], count["late_rows"])
            if size == "65536":
                self.assertEqual(
                    count["deep_domains"],
                    {"ifevalg": 1, "science_open": 3, "deepmath": 1},
                )
                self.assertEqual(count["late_rows"], 503)
        self.assertEqual(
            sum(sum(v["all"].values()) for v in selection["datasets"].values()), 10000
        )
        self.assertEqual(
            selection["datasets"]["deepmath"]["k3_loss_at_least"]["16384"]["retained"],
            17,
        )
        frame = self.data["file_order"]["blocks"]["32"]
        self.assertEqual(
            [
                frame[k]["single"]
                for k in ("release", "by_content_digest", "seed1214_epoch0")
            ],
            [110, 0, 0],
        )

    def test_report_table_and_doc_links(self):
        lines = (
            self.report.split("### 11 项同题结果")[1].split("¹ Suwen")[0].splitlines()
        )
        rows = [
            [t.strip() for t in line.strip("|").split("|")]
            for line in lines
            if line.startswith("|")
        ][2:]
        for row, u in zip(rows, ORDER, strict=True):
            convert = lambda x: int(
                x.replace(",", "").replace("−", "-").removesuffix("¹")
            )
            unit = self.units[u]
            d = unit["kd"]
            self.assertEqual(convert(row[1]), unit["n"])
            self.assertEqual(
                [convert(v) for v in row[2:6]],
                [unit["lanes"][l]["score"] for l in LANES],
            )
            self.assertEqual(row[6], f"{d['loss']} / {d['gain']}")
            self.assertAlmostEqual(
                float(row[7].replace("−", "-")), 100 * d["diff"] / d["n"], places=2
            )
            self.assertEqual(
                [convert(v) for v in re.split(r"，| / ", row[8])],
                [d["both_delivered"][f] for f in ("n", "genv1", "other")],
            )
        for f in [HERE / "README.md", *DOCS.glob("*.md")]:
            for link in re.findall(r"\]\(([^)\n]+)\)", f.read_text()):
                path = link.split("#", 1)[0]
                if path and "://" not in path:
                    self.assertTrue((f.parent / path).exists(), f.name)

    def test_offline_report(self):
        self.assertEqual(presentation.report_path(HERE), DOCS / "diagnosis.html")
        html = (DOCS / "diagnosis.html").read_text()
        for service in ("kd", "suwen"):
            self.assertEqual(
                self.pairs["config"]["model_lanes"][service], "deepseek-v4.1-flash-1214"
            )
        for text in (html, self.report):
            self.assertIn("原版 1214", text)
            self.assertNotRegex(text, r"\bKD\b")
        self.assertEqual(html, presentation.rendered(HERE))
        for name, expected in presentation.evidence_files(HERE).items():
            self.assertEqual((HERE / name).read_text(), expected)
        self.assertEqual(len(presentation.PLACEHOLDER.findall(html)), 21)
        self.assertNotRegex(
            html,
            r"(?i)<(?:input|select|option|button|textarea|form|details)\b|fetch\(|localStorage|最长.?最短|模拟窗口",
        )
        self.assertNotRegex(
            html,
            r"(?:ses_|run_)[0-9A-Za-z_-]{12,}|/SPXvePFS/|/mnt/agenticfs/|https?://|<[^>]+ style=",
        )
        ids = re.findall(r' id="([a-z]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        for href in re.findall(r'href="([^"]+)"', html):
            if href.startswith("#"):
                self.assertIn(href[1:], ids)
            else:
                self.assertTrue((DOCS / href).is_file(), href)
        cases = set(re.findall(r"<samp>([a-f0-9]{8})</samp>", html))
        self.assertGreaterEqual(len(cases), 30)
        examples = self.audit["examples"]
        self.assertEqual(
            {examples[k]["genv1"]["unit"] for k in cases if k in examples}, set(ORDER)
        )
        teacher = set(self.mech["phases"]["teacher_examples"]) | {
            r["projection"][:8]
            for r in self.mech["math"]["teacher_candidates"]["examples"]
        }
        self.assertTrue(cases <= set(examples) | teacher)
        self.assertIn("400K", html)
        self.assertIn("53,548,792", html)
        self.assertIn("884/53,549,676", html)
        self.assertIn("实际训练加载器", html)
        self.assertIn("256K", html)
        self.assertIn("独立测试", html)

    def test_actual_window_and_teacher_supervision(self):
        ph = self.mech["phases"]
        cut = ph["truncation"]
        self.assertEqual(
            (cut["full"], cut["k3"], cut["turns"], cut["kept_endpoints"]),
            (415882, 388403, 64, 62),
        )
        self.assertEqual(cut["retained"], 53548792)
        self.assertEqual(
            cut["lost"]["target"],
            sum(cut["lost"][k] for k in ("thought", "tool", "answer", "boundary")),
        )
        self.assertEqual(
            self.data["total"]["cuts"]["400000"]["if_prefix_retained"], cut["retained"]
        )
        self.assertTrue(
            all(
                start > 400000 and start < stop <= end <= cut["full"]
                for start, stop, end in cut["last_two"]
            )
        )
        mark = ph["write"]
        self.assertEqual((mark["n"], mark["target"]["majority_before"]), (344, 313))
        self.assertEqual(mark["target"]["mass"], [10918631, 1196840, 2168345])
        self.assertEqual(mark["thought"]["mass"], [9897089, 551606, 897513])
        self.assertEqual(mark["tool"]["mass"], [1004184, 644546, 1167402])
        for j, total in enumerate(mark["target"]["mass"]):
            self.assertEqual(
                total,
                sum(
                    mark[k]["mass"][j]
                    for k in ("thought", "tool", "answer", "boundary")
                ),
            )
        self.assertEqual(
            sum(mark["target"]["mass"]),
            self.data["domains"]["swe_rebench"]["loss"] - 884,
        )
        self.assertEqual(ph["impl"]["n"], 336)
        self.assertEqual(ph["local_green"]["n"], 172)
        for key, row in ph["teacher_examples"].items():
            self.assertTrue(row["id"].startswith(key))
            self.assertEqual(len(row["thought"]), 3)
            self.assertLess(sum(row["thought"]), sum(row["target"]))
        self.assertEqual(
            ph["teacher_examples"]["e55dcf84"]["implementation"], [32, 38, 40]
        )
        a = ph["selection"]
        self.assertEqual(sum(s["all"]["n"] for s in a.values()), 3321)
        self.assertEqual(a["swe_rebench"]["all"]["write"]["max_after"], 139)
        self.assertEqual(a["swe_rebench"]["kept"]["write"]["max_after"], 70)
        self.assertEqual(
            a["deepmath"]["16384"]["stages"],
            {"zero": 39, "screen_exclusion": 19, "retained": 15},
        )
        for item in ("deepmath", "science_open"):
            s = a[item]["98304"]
            self.assertEqual((s["n"], s["answer"], s["stages"]), (4, 4, {"zero": 4}))

    def test_failed_test_boundaries(self):
        def run(t, log, cmd="pytest -q"):
            return t, "bash", {"command": cmd}, log, False

        def edit(t, path="core.py"):
            return t, "edit", {"path": path}, "", False

        def stats(*extra):
            r = steps_profile(
                [
                    run(1, "1 failed"),
                    edit(2),
                    run(2, "1 failed"),
                    run(3, "failed"),
                    run(4, "0 failed, 3 passed"),
                    run(5, "1 failed"),
                    *extra,
                ]
            )
            r["thought"] = list(range(1, 9))
            return failed_test_window(r)

        self.assertFalse(stats(edit(6), run(6, "4 passed"))["tested"])
        ok = stats(edit(6), run(7, "4 passed"))
        self.assertTrue(ok["verified_without_test_edit"])
        self.assertEqual(
            (ok["calls"], ok["after_thought"], ok["until_test"]), (2, 21, 13)
        )
        self.assertFalse(
            stats(edit(6), run(7, "4 passed", "pytest -k unit"))["same_green"]
        )
        self.assertFalse(stats(edit(6), run(7, "1 failed, 4 passed"))["same_green"])
        self.assertFalse(
            stats(edit(6, "test_core.py"), edit(7), run(8, "4 passed"))[
                "before_test_edit"
            ]
        )
        self.assertTrue(stats(edit(6, "test_core.py"), run(7, "4 passed"))["only_test"])

    def test_feedback_coverage(self):
        z = self.mech["phases"]["failed_tests"]
        for key, expected in [
            ("explicit", (55, 14, 71499)),
            ("impl", (54, 13, 38185)),
            ("pytest", (21, 4, 35835)),
            ("broad", (164, 39, 190604)),
        ]:
            t = z[key]["teacher"]
            self.assertEqual((t["signal"], t["tested"], t["until_test"]), expected)
        a = z["explicit"]
        p = a["matched"]
        self.assertEqual(
            [p["more_genv1"], p["genv1"]["calls"], p["kd"]["calls"]], [16, 88, 9]
        )
        self.assertEqual([p[l]["passed"] for l in ("genv1", "kd")], [10, 12])
        self.assertEqual(
            a["outcome"]["same_green"],
            {"correct": 4, "empty_patch": 1, "tests_failed": 6},
        )
        self.assertEqual(
            a["outcome"]["verified_without_test_edit"],
            {"correct": 3, "tests_failed": 2},
        )

    def test_editing_pairs_and_verdicts(self):
        ph = self.mech["phases"]
        s = ph["pairs"]
        checks = {
            "paired": (106, 105, 99, 98),
            "both_pass": (45, 44, 41, 40),
            "loss": (26, 26, 24, 24),
            "never_compacted": (24, 24, 18, 18),
            "tested_in_patch": (85, 85, 80, 80),
        }
        for group, (n, before, after, both) in checks.items():
            u = s[group]
            self.assertEqual(
                (u["n"], u["more"][0], u["more"][2], u["both_more"]),
                (n, before, after, both),
            )
            for lane in ("kd", "genv1"):
                for i in range(3):
                    self.assertAlmostEqual(
                        u[lane]["thought"][i] / u[lane]["turns"][i],
                        u[lane]["average_by_turn"][i],
                    )
                self.assertEqual(u[lane]["turns"][1], n)
            self.assertEqual(
                u["net"],
                [
                    x - y
                    for x, y in zip(
                        u["genv1"]["thought"], u["kd"]["thought"], strict=True
                    )
                ],
            )
        self.assertEqual(s["paired"]["without_genv1_reads"]["more"], [94, 68, 89])
        self.assertEqual(
            s["paired"]["calls_above_unfiltered_max"], {"genv1": 64, "kd": 1}
        )
        for v in ph["patch"].values():
            self.assertEqual(v["n"], v["test_more"])
            for lane in ("genv1", "kd"):
                row = v[lane]
                self.assertEqual(
                    row["test_plus"]["sum"],
                    row["old_test_plus"]["sum"] + row["new_test_plus"]["sum"],
                )
                self.assertEqual(
                    row["src_plus"]["sum"],
                    row["old_src_plus"]["sum"] + row["new_src_plus"]["sum"],
                )
        v = ph["patch"]["loss"]["genv1"]
        self.assertEqual(
            (v["f2p_miss"], v["both_miss"], v["old_test_minus"]["any"]), (26, 3, 9)
        )
        self.assertEqual(ph["patch"]["tested"]["source_more"], 72)
        self.assertEqual(
            [ph["triple"][l]["correct"] for l in ("kd", "genbio", "genv1")],
            [68, 59, 49],
        )
        for tag, group in self.audit["editing"].items():
            for l, v in group.items():
                r = self.audit["examples"][tag][l]
                if v["at"]:
                    self.assertEqual(sum(v["thought"]), r["thought_tokens"])
                    self.assertEqual(sum(v["turns"]), r["turns"])

    def test_replayed_context_and_partial_dsml(self):
        a = self.mech["phases"]
        c = a["reminders"]["genv1"]
        self.assertEqual(
            (c["generated"], c["subsequent_request"], c["last"]), (171, 169, 83)
        )
        x = c["groups"]["stop"]
        self.assertEqual(x["absent"]["terminal"], {"empty_patch": 4})
        self.assertEqual(
            (
                x["present"]["n"],
                x["present"]["terminal"]["empty_patch"],
                x["absent_with_tool_check"]["n"],
            ),
            (70, 9, 3),
        )
        trace = self.audit["editing"]
        for tag, retained in [
            ("90f5931e", False),
            ("44286c8f", True),
            ("59a1fe75", False),
            ("68815a21", False),
            ("ce74c5fa", False),
        ]:
            case = trace[tag]["genv1"]["last_replayed_cut"]
            self.assertFalse(case["context"])
            self.assertEqual(case["assistant"], retained)
            self.assertEqual(case["in_context"], bool(retained or tag == "68815a21"))
        lanes = a["channels"]
        self.assertEqual(sum(r["all"]["turns"] for r in lanes.values()), 87792)
        for l, n in (("kd", 0), ("genbio", 3), ("genv1", 7)):
            checks = lanes[l]["tool_tasks"]
            for key in ("thought_unmatched", "terminal_thought_unmatched"):
                self.assertEqual(checks["counts"].get(key, 0), n)
            self.assertEqual(checks["suffix"].get("earlier_tool_has_dsml", 0), 0)

    def test_stance_and_rule_interventions(self):
        for u, common, active, loss in (
            ("hle_diamond", 170, 89, 27),
            ("mmmu_pro", 292, 249, 28),
        ):
            t = self.mech[u]["same_proposals"]
            self.assertEqual(
                (t["common"], t["both_marked"], t["loss"], t["loss_split_first"]),
                (common, active, loss, 23),
            )
            for lane in ("genv1", "kd"):
                a = t[lane]
                self.assertEqual(
                    a["first"] + a["changed_to_correct"] - a["changed_to_wrong"],
                    a["final"],
                )
                self.assertGreaterEqual(a["first_fraction"], 0)
                self.assertLessEqual(a["first_fraction"], 1)
        gap = self.mech["ifbench"]["gap_replay"]
        for k, misses in (("4c627ae2", [51, 18, 0, 49]), ("5500e232", [4, 0, 4])):
            r = gap[k]["checks"]
            self.assertEqual([x["miss"] for x in r.values()], misses)
            for x in r.values():
                self.assertEqual(x["strict"], x["loose"])
                self.assertEqual(x["loose"], int(x["miss"] == 0))

    def test_candidate_written_form(self):
        math = self.mech["math"]
        t = math["teacher_candidates"]
        self.assertEqual(
            (t["all"]["n"], t["all"]["full_same"], t["no_box"]["full_same"]),
            (944, 843, 267),
        )
        self.assertEqual(t["long"]["full_same"], 56)
        a = t["all"]
        self.assertEqual(
            a["any_same"] - a["last_same"], a["other_after_same"] - a["same_and_last"]
        )
        self.assertEqual(a["any_same"], 583)
        self.assertEqual(a["mismatch_pairs"], a["n"] * (a["n"] - 1))
        self.assertEqual(t["examples"][0]["projection"][:8], "c4e7ba0d")
        self.assertEqual(t["examples"][0]["n"], 69517)
        self.assertEqual(t["examples"][0]["box_order"][-1][1], True)
        stud = math["student_candidates"]
        self.assertEqual(stud["arxivmath_pass"]["genv1"]["vs_self"], 12)
        for k, n in [("kd", 60), ("genv1", 9)]:
            self.assertEqual(
                sum(stud[tag][k]["vs_kd"] for tag in ("apex_loss", "arxivmath_loss")), n
            )

    def test_budget_run_and_identity(self):
        m = self.mech["budget"]
        root = T20 / "budget-256k"
        report = read(root / "comparison.json")
        self.assertEqual(
            sha((root / "comparison.json").read_bytes()), m["summary_sha256"]
        )
        g = m["groups"]
        n = 0
        for k, c in report["recovery"].items():
            a = g[k]["all"]
            n += a["n"]
            self.assertEqual(a["n"], sum(a["outcomes"].values()))
            self.assertEqual(
                (a["n"], a["new_net"], a["output"]), (c["n"], c["net"], c["output"])
            )
            self.assertEqual(a["correct_above"] + a["fits"], c["correct"])
            self.assertEqual(g[k]["kd_pass"]["n"], c["kd_correct"])
            self.assertEqual(a["also_kd"], c["kd_recovered"])
            self.assertEqual(
                g[k]["kd_pass"]["outcomes"].get("correct", 0), c["kd_recovered"]
            )
        self.assertEqual(n, 543)
        self.assertEqual(
            (g["binary"]["all"]["n"], g["binary"]["kd_pass"]["n"]), (539, 268)
        )
        a = g["contest"]["kd_pass"]
        self.assertEqual(
            (a["n"], a["fits"], a["correct_above"], a["outcomes"]["truncated"]),
            (104, 5, 6, 81),
        )
        self.assertEqual(a["comparison_prefix"]["max"], 51)
        r = m["replay"]
        for lane, v in r["prior"].items():
            self.assertEqual(sum(w["n"] for w in v.values()), 104)
            self.assertEqual(sum(w["new_net"] for w in v.values()), 11)
            orig = presentation.readout_counts(self.mech["math"])
            scores = orig["math"][lane] if lane == "genv1" else orig["accidental"]
            self.assertEqual(v["full"]["n"], scores["all_rule_union"])
            self.assertEqual(v["full"]["n"] + v["other"]["n"], scores["combined"])
        self.assertEqual(
            [
                r["prior"]["genv1"][k]["new_net"]
                for k in ("full", "other", "pending", "none")
            ],
            [5, 1, 2, 3],
        )
        self.assertEqual(r["extended_correct"]["at_128"]["hit"], 3)
        examples = self.audit["budget_examples"]
        self.assertEqual(len(examples), 6)
        self.assertEqual(set(self.audit["budget_columns"]), set(report["recovery"]))
        for group in self.audit["budget_columns"].values():
            self.assertEqual(len({x["identity"]["session"] for x in group.values()}), 3)
            self.assertEqual(len({x["sample_sha256"] for x in group.values()}), 1)
        for tag, fresh in examples.items():
            old = self.audit["examples"][tag]["genv1"]
            self.assertEqual(old["sample_sha256"], fresh["sample_sha256"])
            self.assertEqual(old["archive_sha256"], fresh["readout"]["original"])
            self.assertNotEqual(
                old["identity"]["session"], fresh["identity"]["session"]
            )
            self.assertEqual(fresh["archive_sha256"], fresh["verify"]["archive"])
            self.assertTrue(fresh["verify"]["reader"]["output_matches"])
            self.assertEqual(fresh["final_limit"], 262144)

    def test_early_candidate_audit(self):
        math = self.mech["math"]
        s = math["at_signals"]
        obj = presentation.readout_counts(math)
        total_slots = 0
        for tag, n in (("loss_length", 104), ("genv1_pass", 12)):
            for l, r in s[tag].items():
                direct, all_ = r["direct"], r["all"]
                self.assertEqual(n, direct["n"])
                self.assertEqual(n, all_["n"])
                total_slots += all_["slots"]
                for metric in ("hit", "available", "slots", "errors"):
                    self.assertGreaterEqual(all_[metric], direct[metric])
                for metric in (direct, all_):
                    self.assertLessEqual(
                        metric["hit"] + metric["unresolved"], metric["available"]
                    )
                    self.assertLessEqual(metric["available"], n)
                    self.assertLessEqual(metric["last_tenth"], metric["hit"])
                    if "with_history" in metric:
                        self.assertGreaterEqual(metric["with_history"], metric["hit"])
                        self.assertLessEqual(
                            metric["with_history"] + metric["unresolved_with_history"],
                            n,
                        )
                if tag == "loss_length" and l != "genbio":
                    earlier = math["prefixes"][tag][l]["with_trims"][
                        "any_including_full"
                    ]
                    self.assertEqual(
                        earlier + all_["extra_over_history"], all_["with_history"]
                    )
                    ui = obj["accidental"] if l == "shifted" else obj["math"][l]
                    self.assertEqual(
                        (ui["direct"], ui["wide"], ui["combined"]),
                        (direct["hit"], all_["hit"], all_["with_history"]),
                    )
        self.assertEqual(total_slots, 4048)
        for lane, observed in (
            ("genv1", (5, 11, 20, 9, 3, 11)),
            ("kd", (99, 100, 102, 0, 95, 6)),
            ("shifted", (2, 5, 8, 9, 0, 5)),
        ):
            a = s["loss_length"][lane]
            b = a["all"]
            self.assertEqual(
                (
                    a["direct"]["hit"],
                    b["hit"],
                    b["with_history"],
                    b["unresolved_with_history"],
                    b["last_tenth"],
                    b["later_failed_candidate"],
                ),
                observed,
            )
        self.assertEqual(s["genv1_pass"]["genv1"]["all"]["last_tenth"], 10)
        self.assertIn(
            "| 分段与全文提示处合并去重 | **20** | **102** | **8** | 9 / 0 / 9 |",
            self.report,
        )
        self.assertEqual(
            s["loss_length"]["shifted"]["all"]["slots"],
            s["loss_length"]["genv1"]["all"]["slots"],
        )

    def test_aa_length_contributions(self):
        a = self.mech["aa"]["choices"]
        subset = a["changing"]["genv1_abstention"]
        self.assertEqual(
            (subset["n"], subset["genv1_longer"], subset["kd_median_same_set"]),
            (75, 66, 792),
        )
        total = sum(s["extra_tokens"] for s in a["labels"]["genv1"].values())
        self.assertEqual(total, 4644476)
        self.assertAlmostEqual(subset["extra_tokens"] / total, 0.3127, places=4)
        correct = a["same_outcome"]["A"]
        self.assertEqual((correct["n"], correct["genv1_longer"]), (72, 64))

    def test_no_raw_fields(self):
        forbidden = {
            "arguments",
            "input_ids",
            "gold",
            "credentials",
            "authorization",
            "reasoning_content",
            "access_key",
            "api_key",
            "secret",
            "prompt",
            "completion",
            "request_body",
            "response_body",
        }

        def scrub(x):
            if isinstance(x, dict):
                self.assertFalse(forbidden.intersection(x))
                if "messages" in x:
                    # DeepSWE publishes test diagnostic counts, never the underlying messages.
                    counts = x["messages"]
                    self.assertIsInstance(counts, dict)
                    self.assertTrue(
                        set(counts) <= {"missing", "assertion", "exception", "other"}
                    )
                    self.assertTrue(all(type(v) is int for v in counts.values()))
                if "reference" in x:
                    # Occurrence count for the word "reference" alongside "pressure".
                    self.assertIn("pressure", x)
                    self.assertIs(type(x["reference"]), int)
                for y in x.values():
                    scrub(y)
            elif isinstance(x, list):
                for y in x:
                    scrub(y)
            elif isinstance(x, str):
                self.assertFalse(
                    len(x) > 160
                    or "\n" in x
                    or re.search(
                        r"(?:\.private/|/mnt/agenticfs/|/SPXvePFS/|data:image/|Bearer )",
                        x,
                    )
                )

        for doc in (self.pairs, self.mech, self.audit, self.loader, self.data):
            scrub(doc)


if __name__ == "__main__":
    unittest.main()
