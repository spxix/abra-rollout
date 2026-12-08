"""Exercise the actual submission and reconciliation boundary without network calls."""

import concurrent.futures, io, json, runpy, tempfile, unittest
from pathlib import Path
from unittest.mock import Mock, patch
from benchmarks import knowledge
from activity import scan


class Controller(unittest.TestCase):
    def test_lost_ack_keeps_slot_and_identity(self):
        ns = runpy.run_path(str(Path(__file__).with_name("evaluate")))[
            "tick"
        ].__globals__
        with (
            tempfile.TemporaryDirectory() as folder,
            concurrent.futures.ThreadPoolExecutor(1) as pool,
        ):
            out = Path(folder)
            quota = Mock()
            quota.paused.return_value = False
            rows = {
                "x": dict(benchmark="aa", files={}),
                "y": dict(benchmark="aa", files={"a": "h"}),
            }
            ns.update(
                out=out,
                private=out,
                quota=quota,
                rows=rows,
                c=dict(
                    commit="pin",
                    image="image",
                    revision="revision",
                    model="model",
                    service="test",
                    slots=1,
                ),
                provider={}, entry={"maxTokens": 262144}, limits={},
                version="v",
                accepted_versions={"v"},
                schedule=dict(order=["aa"]),
                poll=pool,
                pool=pool,
                jobs={},
                observe=Mock(),
            )
            with (
                patch("subprocess.run", side_effect=TimeoutError()),
                self.assertRaises(TimeoutError),
            ):
                ns["submit"](["x"], {})
            (receipt,) = out.glob("runs/*/receipt.json")
            rid = receipt.parent.name
            ns["save"](receipt.parent / "profile.json", {})
            ns["cli"] = Mock(side_effect=TimeoutError())
            ns["submit"] = Mock()
            ns["tick"](True)
            self.assertEqual(ns["read"](out / "status.json")["reserved"], 1)
            ns["cli"].assert_called_once_with("status", rid, "--json")
            ns["cli"] = Mock(
                return_value=dict(
                    runId=rid,
                    status="RUNNING",
                    progress=dict(cases=[dict(id="x", state="queued")]),
                )
            )
            ns["tick"](True)
            ns["submit"].assert_not_called()
            ns["cli"] = Mock(
                return_value=dict(
                    runId=rid,
                    status="CANCELED",
                    result=[dict(id="x", sample=1, state="canceled")],
                )
            )
            ns["tick"](False)
            ns["jobs"]["x"].result()
            self.assertEqual(ns["read"](out / "audit/x.json")["state"], "canceled")
            self.assertFalse((out / "scores/x.json").exists())
            self.assertEqual(len(list(out.glob("runs/*/receipt.json"))), 1)

    def test_judge_replays_only_same_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = [
                Path(tmp),
                "aa",
                dict(template="{predicted_answer}", question="q", answer="t"),
                "a",
                "m",
                dict(baseUrl="https://example.invalid", apiKey="fake"),
                lambda: False,
                lambda _: None,
            ]

            def response(label):
                return io.BytesIO(
                    json.dumps(
                        dict(
                            model="m",
                            choices=[
                                dict(finish_reason="stop", message=dict(content=label))
                            ],
                        )
                    ).encode()
                )

            with patch(
                "urllib.request.OpenerDirector.open",
                side_effect=[response("invalid"), response("A")],
            ) as send:
                for _ in range(2):
                    self.assertEqual(knowledge.judge(*args)["score"], 1)
                args[3] = "changed"
                with self.assertRaises(ValueError):
                    knowledge.judge(*args)
                self.assertEqual(send.call_count, 2)

    def test_activity_incremental_and_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = root / "ses_x/state/j.jsonl"
            f.parent.mkdir(parents=True)
            f.write_text(
                '{"customType":"abra.request"}\n{"customType":"abra.http","data":{"status":429}}'
            )
            v = scan(root, "ses_x", {}, "quota_exceeded")
            self.assertTrue(v["pending"])
            with f.open("a") as stream:
                stream.write(
                    '\n{"message":{"role":"assistant","errorMessage":"quota_exceeded"}}\n'
                )
            for _ in range(2):
                v = scan(root, "ses_x", v, "quota_exceeded")
            self.assertEqual(
                (v["requests"], v["limited"], v["quota"], v["pending"]),
                (1, 1, True, False),
            )


class Protocol(unittest.TestCase):
    def test_completed_while_dispatching(self):
        ns = runpy.run_path(str(Path(__file__).with_name("evaluate")))[
            "collect_one"
        ].__globals__
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "scores").mkdir()
            (out / "scores/x.json").write_text("{}")
            ns.update(out=out, grade=Mock())
            ns["collect_one"]("run", dict(id="x"))
            ns["grade"].assert_not_called()

    def test_wire_contract(self):
        from archive import check_params, fingerprint

        m = dict(
            id="model",
            maxTokens=42,
            thinkingLevelMap={"max": "xhigh"},
            compat=dict(thinkingFormat="openrouter", maxTokensField="max_tokens"),
            samplingParams=dict(
                temperature=1.0,
                extra_body=dict(provider=dict(only=["a"], allow_fallbacks=False)),
            ),
        )
        raw = dict(
            model="model",
            stream=True,
            max_tokens=42,
            reasoning=dict(effort="xhigh"),
            temperature=1,
            provider=dict(only=["a"], allow_fallbacks=False),
        )
        params = {k: fingerprint(v) for k, v in raw.items()}
        self.assertEqual(check_params(params, m)["only"], ["a"])
        for change in (
            dict(reasoning_effort="also"),
            dict(max_completion_tokens="also"),
            dict(provider="wrong"),
            dict(reasoning="wrong"),
        ):
            with self.assertRaises(ValueError):
                check_params(dict(params, **change), m)

    def test_filter_conflict(self):
        from archive import filtered

        m = dict(
            errorMessage="Provider finish_reason: content_filter", stopReason="error"
        )
        receipt = dict(stop_reason="error")
        self.assertTrue(filtered(m, receipt, "", []))
        self.assertFalse(filtered(dict(m, errorMessage="unknown"), receipt, "", []))
        with self.assertRaises(ValueError):
            filtered(m, receipt, "answer", [])


class OutputLimits(unittest.TestCase):
    def test_invalid_limits(self):
        validate = runpy.run_path(str(Path(__file__).with_name("evaluate")))["output_limits"]
        self.assertEqual(validate({}, 262144), {})
        for v in (True, 0, -1, 262145, "131072", 1.5):
            with self.assertRaises(ValueError):
                validate({"max_tokens_by_benchmark": {"apex": v}}, 262144)
        with self.assertRaises(ValueError):
            validate({"max_tokens_by_benchmark": {"typo": 1}}, 262144)

    def test_serialized_limits_across_mixed_schedule(self):
        from contextlib import redirect_stdout
        import archive

        root = Path(__file__).resolve().parent
        ns = runpy.run_path(str(root / "evaluate"))["submit"].__globals__
        schedule = ns["read"](root / "setup/schedule.json")
        rows = {b: dict(benchmark=b, files={}) for b in schedule["order"]}
        sent = []

        def capture(args, **kwargs):
            payload = json.loads(Path(args[-1]).read_bytes())
            table = json.loads(payload["env"]["ABRA_MODELS_JSON"])
            sent.append(table["providers"]["test"]["models"][0])
            return Mock(returncode=0, stdout=args[2].encode(), stderr=b"")

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("subprocess.run", side_effect=capture),
            patch.object(ns["service"], "private_text", return_value="dummy"),
            redirect_stdout(io.StringIO()),
        ):
            for spec in ns["read"](root / "models.json")["providers"].values():
                original = ns["service"].transport_model(spec["models"][0])
                ns.update(
                    out=Path(tmp), private=Path(tmp), rows=rows, version="v",
                    c=dict(service="test", model=original["id"], commit="pin",
                           image="image", revision="rev"),
                    quota=Mock(paused=lambda: False), entry=original,
                    provider=dict(spec, models=[original]),
                    limits=ns["output_limits"](schedule, original["maxTokens"]),
                )
                with self.assertRaises(ValueError):
                    ns["submit"](["aa", "apex"], {})
                for b in [*rows, "apex", "aa"]:
                    ns["submit"]([b], {})
                    expected = 131072 if b in ("arxivmath", "apex", "hle_diamond") else 262144
                    self.assertEqual(sent[-1], dict(original, maxTokens=expected))
                    self.assertEqual(original["maxTokens"], 262144)
                    verify = ns["effective_entry"]
                    effective = verify(ns["answer_entry"](b), sent[-1])
                    with self.assertRaises(ValueError):
                        verify(ns["answer_entry"](b), dict(sent[-1], maxTokens=1))
                    compat = effective.get("compat", {})
                    key = compat.get("maxTokensField", "max_completion_tokens")
                    params = dict(model=original["id"], stream=True)
                    params[key] = expected
                    effort = effective["thinkingLevelMap"]["max"]
                    if compat.get("thinkingFormat") == "openrouter":
                        params["reasoning"] = dict(effort=effort)
                    else:
                        params["reasoning_effort"] = effort
                    sampling = dict(effective.get("samplingParams", {}))
                    params.update(sampling.pop("extra_body", {}), **sampling)
                    wire = {k: archive.fingerprint(v) for k, v in params.items()}
                    archive.check_params(wire, effective)
                    wire[key] = archive.fingerprint(1)
                    with self.assertRaises(ValueError):
                        archive.check_params(wire, effective)
