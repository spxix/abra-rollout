import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from blacklist import repo_name
from clean import reason
from dedup import windows
from filters import has_tools, original_repo, reject
from freeze import digest, dump, verify
from pools import Extract, checked_screen, code_reference, document_filter, publish


class TestOverlap(unittest.TestCase):
    def test_exact_cjk(self):
        s = "甲乙丙丁戊己庚辛壬癸春夏秋"
        self.assertEqual(len(s), 13)
        self.assertEqual(list(windows(s)), [("c", s)])
        self.assertTrue(
            set(windows(s))
            & set(
                windows(
                    "one two three "
                    + s[:4]
                    + "，"
                    + s[4:]
                    + " four five six seven eight nine ten eleven twelve thirteen"
                )
            )
        )
        self.assertFalse(list(windows(s[:-1])))

    def test_mixed(self):
        a = "AＢＣ日012345678"
        self.assertTrue(set(windows("x" + a + "y")) & set(windows("abc 日 012345678")))
        self.assertFalse(set(windows(a)) & set(windows("abc 月 012345678")))
        self.assertFalse(list(windows("abcdefghijklmnop")))

    def test_words(self):
        a = "One two three four five six seven eight nine ten eleven twelve thirteen"
        self.assertTrue(
            set(windows(a))
            & set(windows("prefix " + a.upper().replace(" ", ", ") + " after"))
        )
        self.assertFalse(set(windows(a)) & set(windows(a.replace("twelve", "other"))))

    def test_all_cjk_positions(self):
        for pos in range(35):
            s = "a" * pos + "字" + "b" * (34 - pos)
            expected = [
                ("c", s[i : i + 13])
                for i in range(len(s) - 12)
                if "字" in s[i : i + 13]
            ]
            self.assertEqual(list(windows(s)), expected)

    def test_repo(self):
        self.assertEqual(repo_name("https://github.com/Foo/Bar.git/"), "foo/bar")


class Admission(unittest.TestCase):
    def test_formatted_options(self):
        def check(prompt, answer="42"):
            return reason(
                "deepmath", {"prompt": prompt, "reference": {"answer": answer}}
            )

        self.assertEqual(
            check(r"$\text{(A)}$ red $\text{(B)}$ green $\text{(C)}$ blue"),
            "formatted_options",
        )
        self.assertEqual(check("Choose the option matching the diagram."), "option_cue")
        self.assertEqual(check("A short question", r"\boxed{D}"), "ambiguous_letter")
        self.assertIsNone(check("Find the area of triangle ABC."))

    def test_screen_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "arena_kept.json"
            proof = root / "checks/screen-final.json"
            dump(path, ["a"])
            pending = dict(sha256="input", count=3)
            dump(
                proof,
                dict(
                    source="input",
                    counts={"KEEP": 1, "DROP": 1, "audit": 1},
                    kept_sha256=digest(path),
                ),
            )
            with patch("pools.D", root), patch("pools.HERE", root / "data"):
                self.assertEqual(checked_screen(pending), ({"a"}, digest(proof)))
                with self.assertRaises(ValueError):
                    checked_screen(dict(pending, count=4))
                dump(path, ["b"])
                with self.assertRaises(ValueError):
                    checked_screen(pending)

    def test_code_types(self):
        self.assertEqual(
            code_reference(
                {"tests": [{"type": "stdin_stdout", "input": "3", "output": "6"}]}
            )["inputs"],
            ["3"],
        )
        self.assertEqual(
            code_reference(
                {"tests": {"fn_name": "f", "inputs": [[3]], "outputs": [[[6]]]}}
            )["outputs"],
            [[6]],
        )
        ref = code_reference(
            {
                "metadata": {"func_name": "f"},
                "tests": [
                    {"testtype": "functional", "input": "3\n[2,4]", "output": "[6]"}
                ],
            }
        )
        self.assertEqual(
            ref, {"inputs": [[3, [2, 4]]], "outputs": [[6]], "fn_name": "f"}
        )
        self.assertIsNone(code_reference({"tests": {"inputs": [[]], "outputs": []}}))

    @patch("pools.BLOCK")
    def test_full_input_even_after_positive_screen(self, block):
        phrase = (
            "one two three four five six seven eight nine ten eleven twelve thirteen"
        )
        block.documents = set(windows(phrase))
        block.hits.return_value = False
        with tempfile.TemporaryDirectory() as d, patch("pools.D", Path(d)):
            src = Path(d) / "src"
            tmp = Path(d) / "tmp"
            target = Path(d) / "pool"
            data = [
                {"id": "x", "system_prompt": phrase, "prompt": "brief"},
                {"id": "y", "prompt": "distinct"},
            ]
            src.write_text("".join(json.dumps(x) + "\n" for x in data))
            original = src.read_bytes()
            document_filter("arena", src, tmp, {}, {"x", "y"})
            self.assertEqual(
                json.loads((Path(d) / "arena_document_exclusions.json").read_text()),
                ["x"],
            )
            self.assertEqual(json.loads(tmp.read_text()), data[1])
            self.assertEqual(publish("arena", tmp, target)["document_rescan_hits"], 0)
            self.assertEqual(src.read_bytes(), original)
            with self.assertRaises(ValueError):
                publish("arena", src, target)
            with self.assertRaises(ValueError):
                document_filter("arena", src, tmp, {}, {"unknown"})

    def test_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "blob"
            p.write_bytes(b"abcd")
            with self.assertRaises(ValueError):
                verify(p, {"size": 4, "blobId": "0" * 40})
            with self.assertRaises(ValueError):
                verify(p, {"size": 4, "lfs": {"sha256": "0" * 64}})

    def test_human_chart_priority(self):
        from alignment import select_images

        human = dict(id="h", variant="human", image_sha256="same")
        augmented = dict(id="a", variant="augmented", image_sha256="same")
        for pair in ([human, augmented], [augmented, human]):
            self.assertEqual(list(select_images(pair)), [human])

    @patch("pools.BLOCK")
    def test_round3_boundaries(self, block):
        block.hits.return_value = False
        arena = Extract("arena", indexing=True, round3=True)
        row = dict(
            conversation_a=[
                dict(role="user", content=[dict(type="text", text="Compute 2+2.")])
            ]
        )
        self.assertEqual(arena("train", Path("part"), 0, row)["prompt"], "Compute 2+2.")
        self.assertEqual(
            arena("train", Path("part"), 1, dict(row, tools=[{}])), "tool_definition"
        )
        math = Extract("deepmath", indexing=True, round3=True)
        row = dict(question="Compute 17+25.", final_answer="42", difficulty=6.99)
        self.assertEqual(math("train", Path("part"), 0, row), "difficulty")
        self.assertEqual(
            math("train", Path("part"), 1, dict(row, difficulty=7))["difficulty"], 7
        )

    def test_filters(self):
        self.assertEqual(
            original_repo("swesmith/Owner__My.Project.12345678"), "owner/my.project"
        )
        self.assertTrue(has_tools({"responses_create_params": {"tools": [{}]}}))
        self.assertFalse(has_tools({"tools": []}))
        self.assertEqual(reject("Pick one. (A) red (B) blue"), "choice_or_ambiguous")

    @patch("pools.BLOCK")
    def test_first_turn(self, block):
        block.hits.return_value = False
        f = Extract("arena")
        prompt = "Please write a short story about a rainy day."
        row = {
            "conversation_a": [
                {"role": "user", "content": [{"type": "text", "text": prompt}]},
                {"role": "assistant", "content": "discarded"},
            ]
        }
        obj = f("train", Path("part"), 0, row)
        self.assertEqual(obj["prompt"], prompt)
        self.assertNotIn("discarded", str(obj))
        self.assertEqual(f("train", Path("part"), 1, row), "duplicate")
        block.hits.return_value = True
        self.assertEqual(Extract("arena")("train", Path("part"), 0, row), "blacklist")


if __name__ == "__main__":
    unittest.main()
