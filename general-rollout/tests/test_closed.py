"""Offline contracts requiring neither private data nor provider access."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from benchmarks import adapter, _closed, _pool, deepcoder
from core.files import sha


class ClosedBook(unittest.TestCase):
    def test_shared_inputs(self):
        from core import prepare
        from core.files import write

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(prepare, "PRIVATE", Path(folder)),
        ):
            home = Path(folder)
            meta = dict(files={"instruction.md": sha(b"q")}, reference=sha(b"r"))

            def create(batch):
                dest = home / batch
                write(dest / "inputs/instruction.md", b"q")
                write(dest / "reference.json", b"r")
                write(dest / "sample_1/result.json", b"state")
                return dest

            a, b, c = map(create, ("a", "b", "c"))
            for p in (a, b, b):
                prepare.share_material(p, "dataset", "case", meta)
            self.assertTrue(
                (a / "inputs/instruction.md").samefile(b / "inputs/instruction.md")
            )
            self.assertTrue((a / "reference.json").samefile(b / "reference.json"))
            self.assertFalse(
                (a / "sample_1/result.json").samefile(b / "sample_1/result.json")
            )
            write(c / "reference.json", b"changed", replace=True)
            with self.assertRaises(ValueError):
                prepare.share_material(c, "dataset", "case", meta)
            self.assertFalse(
                (a / "inputs/instruction.md").samefile(c / "inputs/instruction.md")
            )
            prepare.share_material(
                c, "dataset", "case", dict(meta, reference=sha(b"changed"))
            )
            self.assertFalse(
                (a / "inputs/instruction.md").samefile(c / "inputs/instruction.md")
            )

    def test_public_corpus(self):
        from core import pool
        from benchmarks import browsecomp, automation

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(pool, "DATA", Path(tmp)),
        ):
            data = Path(tmp) / "processed/alternate.jsonl"
            data.parent.mkdir()
            data.write_text(
                json.dumps(dict(query_id="fixture", query="q", answer="a")) + "\n"
            )
            lock = dict(corpus=dict(path=data.name, sha256=sha(data.read_bytes())))
            with patch.object(
                browsecomp,
                "official",
                return_value={"QUERY_TEMPLATE_NO_GET_DOCUMENT": "{Question}"},
            ):
                self.assertEqual(
                    [k for k, _ in browsecomp.prepare(None, lock, {"fixture"})],
                    ["fixture"],
                )
                self.assertFalse(list(browsecomp.prepare(None, lock, set())))
                lock["corpus"]["sha256"] = "changed"
                with self.assertRaises(ValueError):
                    list(browsecomp.prepare(None, lock))
        with (
            patch.object(automation, "load"),
            patch.object(automation, "automation_rows", return_value=[]) as source,
        ):
            list(automation.prepare(None, {"tasks": {}}))
            source.assert_called_once_with(None)
            with self.assertRaises(ValueError):
                list(automation.prepare(None, {"tasks": {}}, {"unknown"}))

    def test_final_text_only(self):
        value = "  <think>XML</think>\n<analysis>content</analysis>  "
        self.assertEqual(_closed.clean_answer(value), value)

    def test_empty_metrics(self):
        mod, lock, _ = adapter("ifbench")
        self.assertEqual(
            mod.score_answer(None, lock, {}, "  "),
            dict(score=0, strict=0, label="empty"),
        )

    def test_judge_evidence(self):
        mod, _, _ = adapter("finevision")
        ref = dict(
            question="color", answer="red", image_url="data:image/png;base64,YQ=="
        )
        request = mod.judge_payload(ref, "<think>secret</think>blue", "judge")
        self.assertIn("<think>secret</think>blue", json.dumps(request))
        self.assertEqual(
            request["messages"][1]["content"][1]["image_url"]["url"], ref["image_url"]
        )
        self.assertEqual(mod.verdict('{"verdict":"INCORRECT"}')["score"], 0)
        with self.assertRaises((KeyError, ValueError)):
            mod.verdict('{"verdict":"unknown"}')

    def test_indexed_pool_binding(self):
        from core.pool import ENTRY
        import hashlib

        with tempfile.TemporaryDirectory() as tmp, patch("core.pool.DATA", Path(tmp)):
            root = Path(tmp)
            blob = root / "processed/records/science_open.bin"
            blob.parent.mkdir(parents=True)
            line = json.dumps(
                dict(id="one", prompt="q", reference=dict(answer="private-answer"))
            ).encode()
            blob.write_bytes(line)
            index = root / "pools/science_open" / (sha(line) + ".idx")
            index.parent.mkdir(parents=True)
            raw = ENTRY.pack(
                0,
                len(line),
                hashlib.sha256(line).digest(),
                hashlib.sha256(b"one").digest(),
            )
            index.write_bytes(raw)
            binding = dict(
                pool="science_open",
                audit_sha256="a"*64,
                count=1,
                rescan_hits=0,
                sha256=sha(line),
                index_sha256=sha(raw),
            )
            published=patch("core.assets.binding",return_value={"pool_index":binding.copy()})
            published.start()
            self.addCleanup(published.stop)
            lock = dict(pool="science_open", pool_index=binding)
            _, (files, spec, ref) = next(_pool.prepare_pool(None, lock, {"one"}))
            self.assertEqual(files, {"instruction.md": b"q"})
            self.assertIn(b"private-answer", ref)
            for bad in (
                dict(audit_sha256=None),
                dict(rescan_hits=1),
                dict(index_sha256="bad"),
                dict(pool="other"),
            ):
                with self.assertRaises(ValueError):
                    list(
                        _closed.selected_pool(
                            "science_open", dict(pool_index=binding | bad)
                        )
                    )
            blob.write_bytes(b"drift")
            with self.assertRaises(ValueError):
                list(_pool.prepare_pool(None, lock))

    def test_code_protocol(self):
        ref = dict(source="taco", tests=dict(inputs=["2"], outputs=["4"]))
        data, v, _ = deepcoder.verify_input(
            None, "fixture", ref, dict(answer="code"), {}
        )
        self.assertEqual(json.loads(data["input.json"])["ref"], ref)
        self.assertEqual(set(data), set(v["files"]))
        env = deepcoder.verification_env(None, "fixture", ref)
        self.assertEqual(env["execution_env"], "dind")
        self.assertFalse(env["allow_internet"])

    def test_weighted_summary_rejects_tampering(self):
        from core import ledger
        from core.files import freeze, encoded
        from unittest.mock import Mock

        mod, _, _ = adapter("dr_tulu2")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            freeze(root / "config.json", {})
            rows = {}
            for i, score in enumerate((0.5, -0.5), 1):
                s = ledger.Sample("dr_tulu2", "case", i)
                rows[s] = {}
                freeze(root / s.path / "answer.json", dict(sample=vars(s)))
                ledger.record_score(
                    root,
                    s,
                    dict(
                        score=score,
                        label="partial",
                        weights=[2, -1],
                        matched=[i == 1, True],
                    ),
                )
            journal = Mock(
                quarantine=set(),
                scores=set(rows),
                count={"dr_tulu2": 2},
                isolated={"dr_tulu2": 0},
            )
            with patch("core.progress.Journal", return_value=journal):

                def summary():
                    return ledger.summary(
                        root, root, {"dr_tulu2": mod.metrics}, rows=rows
                    )

                report = summary()["groups"]["dr_tulu2"]
                self.assertEqual(report["totals"]["score"], 0)
                self.assertEqual(
                    report["sampling"]["cases"]["case"]["metrics"]["score"]["variance"],
                    0.25,
                )
                path = root / s.path / "score.json"
                score = json.loads(path.read_bytes())
                score["result"]["score"] = 0.8
                path.write_bytes(encoded(score))
                with self.assertRaises(ValueError):
                    summary()

    def test_reference_callback_on_judge_replay(self):
        from benchmarks._llm_judge import judge
        from core.files import encoded, freeze

        mod, _, _ = adapter("dr_tulu2")
        if not mod.ROOT.exists():
            self.skipTest("requires pinned upstream")
        for split in ("web", "finance"):
            ref = dict(question="sum", answer="42", split=split)
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                extract = "<extracted_answer>42</extracted_answer>"
                _, second = mod.next_judgment(ref, extract, "model", 0)
                for i, (payload, content) in enumerate(
                    [
                        (mod.judge_payload(ref, "42", "model"), extract),
                        (
                            second,
                            "<explanation>match</explanation><judgement>yes</judgement>",
                        ),
                    ]
                ):
                    (folder / f"{i}.request").write_text(
                        sha(
                            encoded(
                                dict(
                                    payload,
                                    temperature=0,
                                    reasoning_effort="minimal",
                                    max_completion_tokens=32768,
                                )
                            )
                        )
                    )
                    freeze(
                        folder / f"{i}.json",
                        dict(model="model", finish="stop", content=content),
                    )
                result = judge(
                    folder, "dr_tulu2", ref, "42", "model", {}, self.fail, self.fail
                )
                self.assertEqual(result["score"], 1)

    def test_science_tool_partial_retry_and_replay(self):
        from benchmarks._llm_judge import judge, stream_result
        from core.files import encoded, freeze
        import io, time

        mod, _, _ = adapter("dr_tulu2")
        ref = dict(question="fixture", rubrics=["first", "second"])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for i, label in enumerate(("pass", "fail")):
                body = mod.judge_payload(
                    ref, "answer", "model", pending=[1] if i else None
                )
                (folder / f"{i}.request").write_text(
                    sha(
                        encoded(
                            dict(
                                body,
                                temperature=0,
                                reasoning_effort="minimal",
                                max_completion_tokens=32768,
                            )
                        )
                    )
                )
                name = body["tool_choice"]["function"]["name"]
                args = json.dumps(
                    dict(judgments=[dict(rubric_id=i, label=label, feedback="ok")])
                )
                chunks = [
                    dict(
                        index=0,
                        id="call",
                        type="function",
                        function=dict(name=name, arguments=args[:10]),
                    ),
                    dict(index=0, function=dict(arguments=args[10:])),
                ]
                data = (
                    b"".join(
                        b"data: "
                        + json.dumps(
                            dict(
                                model="model",
                                choices=[
                                    dict(
                                        delta=dict(tool_calls=[chunk]),
                                        finish_reason="length" if j else None,
                                    )
                                ],
                            )
                        ).encode()
                        + b"\n\n"
                        for j, chunk in enumerate(chunks)
                    )
                    + b"data: [DONE]\n\n"
                )
                outcome = stream_result(io.BytesIO(data), time.monotonic(), {})
                freeze(folder / f"{i}.json", outcome)
            result = judge(
                folder, "dr_tulu2", ref, "answer", "model", {}, self.fail, self.fail
            )
            self.assertEqual(result["score"], 0.5)
            self.assertEqual(result["matched"], [True, False])
