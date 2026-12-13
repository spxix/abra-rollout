import unittest
from experiment import binding, D, G, read, sha
from selection import selection
from backends import abra
from benchmarks import adapter
from benchmarks._llm_judge import configured
from core.grade import metric


class Contracts(unittest.TestCase):
    def test_selection(self):
        a = dict(
            run="x",
            archive_verified=True,
            trace=dict(turns=2, missing=0, unpaired=0, redacted=0),
        )
        row = dict(
            archive_run="x",
            attempts=[a],
            score=1,
            incomplete=None,
            ready_matches=True,
            termination="stop",
            replay_verified=True,
            k3_consistent=True,
            k3=dict(full_tokens=400000, missing_thinking_turns=0, redacted=0),
        )
        self.assertTrue(selection(row)["selected"])

        def with_thinking(missing, **extra):
            trace = dict(a["trace"], missing=missing, normal_missing=missing) | extra
            return dict(
                row,
                attempts=[dict(a, trace=trace)],
                k3=dict(row["k3"], assistant_turns=2, missing_thinking_turns=missing),
            )

        partial = with_thinking(1)
        self.assertTrue(selection(partial)["selected"])
        for rejected in (
            with_thinking(2),
            with_thinking(-1),
            with_thinking(1, normal_missing=0, error_missing=1),
            with_thinking(1, normal_missing=0, length_missing=1),
            with_thinking(1, thinking_mismatch=1),
            with_thinking(1, pi_missing=0),
            with_thinking(1, projection_missing=0),
            with_thinking(1, redacted=1),
            dict(partial, k3=dict(partial["k3"], redacted=1)),
            dict(partial, k3=dict(partial["k3"], missing_thinking_turns=0)),
            dict(partial, k3=dict(partial["k3"], assistant_turns=1)),
            dict(partial, score=0),
            dict(partial, incomplete="length"),
        ):
            self.assertFalse(selection(rejected)["selected"])
        for key, value in (
            ("incomplete", "timeout"),
            ("termination", "error"),
            ("ready_matches", False),
            ("score", None),
            ("score", 0),
            ("replay_verified", False),
            ("k3", dict(row["k3"], full_tokens=400001)),
        ):
            self.assertFalse(selection(dict(row, **{key: value}))["selected"])
        for key in ("missing", "redacted", "unpaired"):
            self.assertFalse(
                selection(
                    dict(row, attempts=[dict(a, trace=dict(a["trace"], **{key: 1}))])
                )["selected"]
            )

    def test_thinking_evidence(self):
        from collections import Counter

        from k3 import observe

        def measure(stop, source, visible):
            response = (
                {} if source is None else {"reasoning_content": sha(source.encode())}
            )
            rows = [
                {"customType": "abra.request"},
                {"customType": "abra.response", "data": {"reasoning": response}},
                {
                    "message": {
                        "role": "assistant",
                        "stopReason": stop,
                        "content": [{"type": "thinking", "thinking": visible}],
                    }
                },
            ]
            stats = Counter()
            list(observe(rows, stats))
            return stats

        for stop, group in (
            ("toolUse", "normal"),
            ("stop", "normal"),
            ("error", "error"),
            ("length", "length"),
        ):
            stats = measure(stop, None, "")
            self.assertEqual(
                (
                    stats[group + "_turns"],
                    stats[group + "_missing"],
                    stats["thinking_mismatch"],
                ),
                (1, 1, 0),
            )
        self.assertEqual(measure("stop", "abc", "abc")["thinking_mismatch"], 0)
        for visible in ("", "ab"):
            self.assertEqual(measure("toolUse", "abc", visible)["thinking_mismatch"], 1)

    def test_request_accounting(self):
        from collections import Counter
        from k3 import observe
        from report import counts

        request = dict(customType="abra.request")
        response = dict(
            customType="abra.response", data=dict(prompt_tokens=2, completion_tokens=3)
        )
        tool = dict(
            message=dict(role="toolResult", toolName="stateful_python_code_exec")
        )
        step = dict(message=dict(role="assistant", stopReason="toolUse"))
        end = dict(message=dict(role="assistant", stopReason="error"))

        def run(events):
            stats = Counter()
            list(observe(events, stats))
            return stats

        for events in (
            [request, response, step, tool, response, end],
            [request, response, step, tool, end],
        ):
            stats = run(events)
            self.assertEqual(
                (stats["responses"], stats["turns"], stats["python_calls"]), (1, 2, 1)
            )
            self.assertEqual(stats["duplicate_responses"], len(events) - 5)
        self.assertEqual(
            run([request, response, step, request, response, step])["responses"], 2
        )
        for bad in (
            [response],
            [request],
            [request, response, response, step],
            [request, response, dict(response, data={}), end],
        ):
            with self.assertRaises(ValueError):
                run(bad)
        for detail, field in [
            ("upstream timed out", "upstream_timeouts"),
            ("internal error", "stream_errors"),
        ]:
            last = dict(
                message=dict(
                    end["message"], model="google/gemini-4-carbon", errorMessage=detail
                )
            )
            stats = run(
                [request, response, step, tool, request, dict(response, data={}), last]
            )
            result = counts(
                [dict(trace=stats, complete=False, score=0, assigned=True, runs=[])]
            )
            self.assertEqual(
                (
                    result["calls_without_token_report"],
                    result["complete_token_coverage"],
                    result[field],
                    result["completed"],
                ),
                (1, 0, 1, 0),
            )

    def test_routes(self):
        c = read(D / "round6.json")
        for key, level in [("gemini", "high"), ("deepseek", "max")]:
            cfg = c[key]
            for tools in (True, False):
                model = abra.entry(cfg, {}, "fixture", tools=tools)
                self.assertEqual(
                    (model["contextWindow"], model["maxTokens"]),
                    (320000, 65536) if tools else (400000, 131072),
                )
                self.assertEqual(model["thinkingLevelMap"], {level: level})
        url = abra.provider(c["gemini"], sandbox=True)["baseUrl"]
        self.assertTrue(url.startswith("https://") and url.endswith("/onerouter/v2"))
        self.assertNotEqual(
            abra.provider(c["deepseek"], sandbox=True)["baseUrl"],
            abra.provider(c["judge"])["baseUrl"],
        )
        self.assertEqual(
            configured({}),
            dict(
                reasoning_effort="minimal", temperature=0, max_completion_tokens=32768
            ),
        )

    def test_independent(self):
        p = G / "benchmarks/tmax/source.json"
        before = sha(p.read_bytes())
        key = sha(b"synthetic")
        for i in [1, 2]:
            entry = dict(image={"digest": "sha256:" + str(i) * 64})
            link = binding("tmax", ["synthetic"], {"tmax": {key: entry}})
            link["pool_index"]["sha256"] = str(i) * 64
            mod, lock, _ = adapter("tmax", link)
            self.assertEqual(mod.image(lock, "synthetic"), entry["image"])
            self.assertEqual(lock["pool_index"]["sha256"], str(i) * 64)
            self.assertEqual(
                metric(dict(score=0.8), "x", ["x"] if i == 1 else [])["score"],
                0 if i == 1 else 0.8,
            )
        self.assertEqual(before, sha(p.read_bytes()))


if __name__ == "__main__":
    unittest.main()
