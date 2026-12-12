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
            replay_verified=True,
            k3_consistent=True,
            k3=dict(full_tokens=400000, missing_thinking_turns=0, redacted=0),
        )
        self.assertTrue(selection(row)["selected"])
        for key, value in (
            ("incomplete", "timeout"),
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
