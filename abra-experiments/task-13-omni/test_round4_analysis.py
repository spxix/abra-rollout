"""Synthetic checks for denominators, independent audits, and missing usage."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import round4_analysis as a


def row(i):
    return dict(
        item="deepmath",
        key=str(i),
        sample={"case": str(i)},
        layer=str(i % 2),
        cause="unknown",
        quarantined=False,
        terminal=False,
        scores={},
        flags={},
        measure={},
        extra_sec=None,
        verified=False,
        recovered=False,
        review=None,
        identity=None,
        label=None,
    )


class Analysis(unittest.TestCase):
    def test_outcome_independent_panel(self):
        rows = [row(i) for i in range(12)]
        a.audit(rows)
        selected = {r["key"] for r in rows if r["random"]}
        self.assertEqual(len(selected), 3)
        self.assertEqual({r["layer"] for r in rows if r["random"]}, {"0", "1"})
        for i, r in enumerate(rows):
            r.update(scores={"score": i - 2, "other": i / 12}, terminal=True)
        a.audit(list(reversed(rows)))
        self.assertEqual(selected, {r["key"] for r in rows if r["random"]})
        self.assertIn("high_other", rows[-1]["targeted"])
        self.assertEqual(a.scores(rows)["score"]["total"], 42)

    def test_extension_boundary_and_missing(self):
        rows = [row(i) for i in range(4)]
        for r, t in zip(rows, [7200, 7200.001, 10800]):
            r["extra_sec"] = max(0, t - 7200)
            r["extension"] = dict(
                previous_sec=7200, elapsed_sec=t, extra_sec=r["extra_sec"]
            )
        rows[1]["scores"] = {"score": 0}
        result = a.extension(rows)
        self.assertEqual(result["missing_time"], 1)
        self.assertEqual(result["reached_10800"], 1)
        self.assertEqual(result["exceeded_share_measured"], 2 / 3)
        self.assertEqual(result["exceeded_share_planned_lower_bound"], 0.5)
        self.assertEqual(result["exceeded_missing_score"], 1)
        self.assertEqual(result["exceeded_mean_score"], 0)

    def test_target_and_proxy_separate(self):
        rows = [row(i) for i in range(4)]
        a.audit(rows)
        self.assertEqual(a.training(rows, 20)["weighted_unresolved_bounds"], [0, 1])
        for r in rows:
            r.update(
                scores={"score": 1},
                score_eligible=True,
                verified=True,
                recovered=True,
                measure=dict(trajectory_proxy=1000, input=75),
            )
        out = a.training(rows, 20)
        self.assertEqual(set(out["scenarios"]), {"trajectory_proxy"})
        self.assertFalse(out["scenarios"]["trajectory_proxy"]["within_pool"])
        for r in rows:
            r["measure"].update(full_tokens=100, supervision_tokens=25)
            r.update(training="candidate", review=dict(quality_ok=r["layer"] == "0"))
        out = a.training(rows, 20)
        self.assertEqual(out["weighted_unresolved_bounds"], [0.5, 0.5])
        self.assertEqual(
            out["scenarios"]["supervision_tokens"]["attempts_for_billion"], 80000000
        )
        self.assertEqual(out["per_usable"]["input"]["scaled"], 150)
        self.assertIsNone(out["per_usable"]["cached"]["scaled"])

    def test_judge_retry_and_pending(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for i, key in enumerate(["extract", "extract", "judge"]):
                (root / f"{i}.request").write_text(key)
            a.freeze(root / "0.json", dict(transport="timeout"))
            a.freeze(
                root / "1.json", dict(finish="length", usage=dict(prompt_tokens=1))
            )
            stats, calls = a.judge(root, True)
            self.assertEqual(stats["judge_retries"], 1)
            self.assertEqual([c["stage"] for c in calls], [1, 1, 2])
            self.assertTrue(calls[2]["missing"])
            self.assertIsNone(stats["judge_input"])

    def test_wire_duplicate_and_digest(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(a.archive, "packet", return_value=Path(d)),
        ):
            response = [
                "abra.response",
                dict(total_tokens=13, prompt_tokens=10, completion_tokens=3),
            ]
            path = Path(d) / "r/archive.json"
            a.freeze(
                path,
                dict(
                    receipt={},
                    wire=[["abra.request", dict(output_limit=99)], response, response],
                ),
            )
            proof = dict(
                identity=dict(run="r"),
                archive_sha256=a.sha(path.read_bytes()),
                stop="stop",
                usage={},
                source=dict(compactions=0, sources={"one": "digest"}),
            )
            m, f = a.wire(None, None, proof)
            self.assertTrue(f["duplicate_final_response"])
            self.assertEqual(m["request_tokens"], 13)
            self.assertEqual(m["trajectory_proxy"], 13)
            proof["source"]["compactions"] = 1
            self.assertIsNone(a.wire(None, None, proof)[0]["trajectory_proxy"])
            path.write_text("{}")
            with self.assertRaises(ValueError):
                a.wire(None, None, proof)


class Trace(unittest.TestCase):
    def test_counts_only_and_old_limit(self):
        import json
        import round4_trace

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state/sample.jsonl"
            path.parent.mkdir()
            stamp = "2026-01-01T00:00:00Z"
            call = dict(type="toolCall", name="test", arguments={"private": "hidden"})
            rows = [
                dict(type="session", id="s"),
                dict(customType="abra.request", timestamp=stamp),
                dict(customType="abra.response", data=dict(total_tokens=13)),
                dict(
                    timestamp=stamp,
                    message=dict(
                        role="assistant",
                        content=[dict(type="thinking", thinking="hidden"), call, call],
                    ),
                ),
            ]
            path.write_text("".join(json.dumps(r) + "\n" for r in rows))
            job = dict(
                path=d, sources={path.name: a.sha(path.read_bytes())}, cutoff_ms=1
            )
            result = round4_trace.scan(job)
            self.assertEqual(result["thinking_present"], 1)
            self.assertEqual(result["duplicate_calls"], 1)
            self.assertEqual(result["post_limit_actions"], 2)
            self.assertEqual(result["post_limit_request_tokens"], 13)
            self.assertNotIn("hidden", json.dumps(result))
            job["sources"] = {}
            with self.assertRaises(ValueError):
                round4_trace.scan(job)

    def test_visual_disagreement(self):
        votes = a.visual_difference("Ａ 2", ["A 2", "A 2", "A 3"])
        self.assertEqual(votes["normalized_votes"], 2)
        self.assertFalse(votes["digits_disagree_all"])
        self.assertTrue(a.visual_difference("1,200", ["1200"])["same_alphanumerics"])
        self.assertTrue(a.visual_difference("13", ["14"])["digits_disagree_all"])
        self.assertFalse(a.visual_difference("a", ["b"])["digits_disagree_all"])

    def test_secondary_edit_distance(self):
        self.assertEqual(a.distance("abc", "aBc"), 1)
        self.assertEqual(a.distance("abc", "abc"), 0)


class TokenScenario(unittest.TestCase):
    def test_unpaired_and_image(self):
        import round4_tokens as t

        rows = [
            dict(
                customType="abra.context",
                data=dict(messages=[dict(role="user", content="q")]),
            ),
            dict(
                message=dict(
                    role="assistant",
                    content=[
                        dict(type="toolCall", name="inspect", id="t", arguments={})
                    ],
                )
            ),
        ]
        self.assertEqual(t.project(rows)[-1], 1)
        rows.append(
            dict(
                message=dict(
                    role="toolResult",
                    toolCallId="t",
                    toolName="inspect",
                    content=[dict(type="image", mimeType="image/png", data="xx")],
                )
            )
        )
        messages, _, _, missing = t.project(rows)
        self.assertFalse(missing)
        self.assertEqual(messages[-1]["content"][0]["type"], "image_url")

    def test_exclusions(self):
        rows = [row(i) for i in range(3)]
        for r in rows:
            r.update(
                scores={"score": 1},
                score_eligible=True,
                verified=True,
                recovered=True,
                training="candidate",
                measure=dict(full_tokens=50, supervision_tokens=12),
                flags=dict(incomplete_thinking=False),
            )
        rows[0]["comparison_eligible"] = False
        rows[1]["flags"]["incomplete_thinking"] = True
        out = a.conditional_yield(rows, None, complete_thinking=True)
        self.assertEqual(out["scored_comparable"], 2)
        self.assertEqual(out["kept"], 1)
        self.assertEqual(out["supervision_tokens"]["tokens_per_attempt"], 6)
        self.assertIsNone(out["full_tokens"]["within_pool"])

    def test_native_template(self):
        """Run with the tokenizer-only dependencies and TASK13_K3_TEST=1."""
        import os

        if not os.environ.get("TASK13_K3_TEST"):
            self.skipTest("optional tokenizer dependencies")
        import base64, io, sys
        import round4_tokens as t
        from PIL import Image

        sys.path.insert(0, str(t.MODEL))
        from tokenization_kimi import TikTokenTokenizer

        native = TikTokenTokenizer.from_pretrained(str(t.MODEL), local_files_only=True)
        tok = t.codec(t.MODEL)

        def encode(msg, gen=False, **kw):
            return native.apply_chat_template(
                msg, tokenize=True, add_generation_prompt=gen, **kw
            )

        messages = [
            dict(role="user", content="中文 test <|media_pad|>"),
            dict(role="assistant", reasoning_content="think", content="answer"),
        ]
        result = t.count_chat(tok, messages, None)
        self.assertEqual(result["full_tokens"], len(encode(messages)))
        self.assertEqual(
            result["supervision_tokens"],
            len(encode(messages)) - len(encode(messages[:1], True)),
        )
        tools = [
            dict(
                type="function",
                function=dict(
                    name="f",
                    description="lookup",
                    parameters=dict(type="object", properties={}),
                ),
            )
        ]
        messages[1].update(
            content="",
            tool_calls=[
                dict(id="a", type="function", function=dict(name="f", arguments={}))
            ],
        )
        messages.extend(
            [
                dict(role="tool", name="f", tool_call_id="a", content="ok"),
                dict(role="assistant", reasoning_content="", content="done"),
            ]
        )
        result = t.count_chat(tok, messages, tools)
        self.assertEqual(result["full_tokens"], len(encode(messages, tools=tools)))
        self.assertEqual(
            result["supervision_tokens"],
            sum(
                len(encode(messages[: i + 1], tools=tools))
                - len(encode(messages[:i], True, tools=tools))
                for i in [1, 3]
            ),
        )
        buf = io.BytesIO()
        Image.new("RGB", (29, 57)).save(buf, "PNG")
        messages[0]["content"] = [
            dict(
                type="image_url",
                image_url=dict(
                    url="data:image/png;base64,"
                    + base64.b64encode(buf.getvalue()).decode()
                ),
            )
        ]
        result = t.count_chat(tok, messages, tools)
        self.assertEqual(result["image_tokens"], 6)
        self.assertEqual(
            result["full_tokens"],
            len(encode(messages, tools=tools, image_prompts=[tok.placeholder(29, 57)]))
            + 5,
        )
