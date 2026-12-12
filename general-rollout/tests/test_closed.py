"""Offline contracts requiring neither private data nor provider access."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from benchmarks import adapter, _closed, _pool, deepcoder
from core.files import sha


class ClosedBook(unittest.TestCase):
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

    def test_pool_requires_matching_audit_and_separates_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            audit = root / "abra-experiments/task-13-omni/data/clean.json"
            audit.parent.mkdir(parents=True)
            pool = root / "pools/clean/science_open.jsonl"
            pool.parent.mkdir(parents=True)
            pool.write_text(
                json.dumps(
                    dict(id="one", prompt="q", reference=dict(answer="private-answer"))
                )
            )
            with (
                patch.object(_closed, "BASE", root),
                patch.object(_closed, "TASK", root),
            ):
                for status, digest, valid in [
                    ("pending", sha(pool.read_bytes()), False),
                    ("accepted", "bad", False),
                    ("accepted", sha(pool.read_bytes()), True),
                ]:
                    audit.write_text(
                        json.dumps(
                            dict(
                                science_open=dict(
                                    status=status,
                                    sha256=digest,
                                    document_rescan_hits=0,
                                    rescan_hits=0,
                                    choice_filter_hits=0,
                                )
                            )
                        )
                    )
                    if not valid:
                        with self.assertRaises(ValueError):
                            _closed.clean_pool("science_open")
                        continue
                    with self.assertRaises(ValueError):
                        _closed.clean_pool("science_open", "stale")
                    self.assertEqual(_closed.clean_pool("science_open"), pool)
                    aligned = (
                        root
                        / "pools/alignment"
                        / f"science_open-accepted-{digest}.jsonl"
                    )
                    aligned.parent.mkdir()
                    aligned.write_bytes(pool.read_bytes())
                    with self.assertRaises(ValueError):
                        list(_pool.prepare_pool(None, dict(pool="science_open")))
                    rows = _pool.prepare_pool(
                        None, dict(pool="science_open", accepted_sha256=digest)
                    )
                    _, (files, spec, ref) = next(rows)
                    aligned.write_bytes(b"changed")
                    with self.assertRaises(ValueError):
                        _closed.selected_pool(
                            "science_open", dict(accepted_sha256=digest)
                        )
                    self.assertEqual(files, {"instruction.md": b"q"})
                    self.assertEqual(spec["tools"], [])
                    self.assertIn(b"private-answer", ref)
                    proof = json.loads(audit.read_text())
                    for key in (
                        "choice_filter_hits",
                        "rescan_hits",
                        "document_rescan_hits",
                    ):
                        with self.subTest(key=key):
                            record = dict(proof["science_open"], **{key: 1})
                            audit.write_text(json.dumps({"science_open": record}))
                            with self.assertRaises(ValueError):
                                _closed.clean_pool("science_open")
                    audit.unlink()
                    audit.with_name("audit.json").write_text(json.dumps(proof))
                    with self.assertRaises(FileNotFoundError):
                        _closed.clean_pool("science_open")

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
