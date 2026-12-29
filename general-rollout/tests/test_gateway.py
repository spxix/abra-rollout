"""Gateway transport, independent session identity and isolated pool binding."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID
from backends import abra
from benchmarks._llm_judge import configured, stream_body, stream_result
from configs.service import DIGEST_HEADER, GATEWAY_URL, gateway_headers, model_config
from core.assets import binding
from benchmarks import adapter


class Gateway(unittest.TestCase):
    def test_alldata_route(self):
        for service, model in (
            ("ds_flash_1214_gateway_rollout", "deepseek-v4.1-flash-1214"),
            ("dsflash1214_alldata1221_gateway", "dsflash1214-alldata1221"),
            ("dsflash1214_9source1224_gateway", "dsflash1214-9source1224"),
            ("dsflash1214_11source1226_gateway", "dsflash1214-11source1226"),
        ):
            cfg = dict(service=service, model=model, commit="a" * 40)
            clear = dict(env={}, secretEnv={})
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp).resolve()
                (folder / "llm").mkdir(mode=0o700)
                env = folder / "llm" / (service + ".env")
                env.touch(mode=0o600)
                env.write_text("token=test\nurl=https://example.org\n")
                with self.assertRaisesRegex(ValueError, "Gateway endpoint mismatch"):
                    model_config(service, model, folder)
                env.write_text(f"token=test\nurl={GATEWAY_URL}\nmodels={model}\n")
                provider = model_config(service, model, folder)["providers"][service]
                with patch.object(abra, "provider", return_value=provider):
                    for tools, cap in [(False, 131072), (True, 65536)]:
                        spec = dict(execution_env="dind", mode="solve", tools=tools)
                        (folder / "task_spec.json").write_text(json.dumps(spec))
                        data = abra.payload(
                            cfg, {}, clear, "test", "dind", {"x": (folder, {})}
                        )
                        request = json.loads(data)["env"]
                        self.assertEqual(
                            request["ABRA_SESSION_AFFINITY_HEADER"], DIGEST_HEADER
                        )
                        route = json.loads(request["ABRA_MODELS_JSON"])["providers"][
                            service
                        ]
                        (entry,) = route["models"]
                        self.assertEqual((entry["id"], entry["maxTokens"]), (model, cap))
                        self.assertTrue(
                            entry["compat"]["requiresReasoningContentOnAssistantMessages"]
                        )
                        self.assertEqual(
                            entry["samplingParams"], {"temperature": 1, "top_p": 1}
                        )
                    if service == "ds_flash_1214_gateway_rollout":
                        with self.assertRaises(ValueError):
                            abra.entry(
                                dict(cfg, thinking_level="high"),
                                {},
                                "test",
                                tools=False,
                            )

    def test_sessions(self):
        self.assertFalse(gateway_headers({"baseUrl": "https://example.org/v1"}))
        sessions = {
            UUID(gateway_headers({"baseUrl": GATEWAY_URL})[DIGEST_HEADER])
            for _ in range(8)
        }
        self.assertEqual(len(sessions), 8)

    def test_stream(self):
        body = configured({"messages": []})
        data = json.loads(stream_body(json.dumps(body)))
        self.assertTrue(data.pop("stream"))
        self.assertEqual(data.pop("stream_options"), {"include_usage": True})
        self.assertEqual(data, body)
        self.assertEqual(
            (
                body["max_completion_tokens"],
                body["temperature"],
                body["reasoning_effort"],
            ),
            (32768, 0, "minimal"),
        )
        raw = (
            b'data: {"model":"m","choices":[{"delta":{"reasoning_content":"B"}}]}\n\n'
            b'data: {"model":"m","choices":[{"delta":{"content":"A"},"finish_reason":"stop"}]}\n\n'
        )
        result = stream_result(io.BytesIO(raw + b"data: [DONE]\n\n"), 0, {})
        self.assertEqual(result["content"], "A")
        with self.assertRaises(ValueError):
            stream_result(io.BytesIO(raw), 0, {})

    def test_pools(self):
        lock = adapter("sand_math", binding("sand_math"))[1]
        self.assertEqual(lock["pool_index"]["audit_sha256"], lock["audit_sha256"])
        self.assertNotEqual(
            lock["audit_sha256"], binding("deepmath")["pool_index"]["audit_sha256"]
        )

    def test_resources_ok(self):
        from backends.audit import resources_ok

        exp = {"cpuMillis": 4000, "memoryMiB": 12288}
        self.assertTrue(resources_ok(exp, exp))
        self.assertTrue(resources_ok({**exp, "ephemeralStorageGiB": 50}, exp))
        self.assertFalse(resources_ok({**exp, "ephemeralStorageGiB": 0}, exp))
        self.assertFalse(resources_ok({**exp, "cpuMillis": 2000}, exp))
        self.assertFalse(resources_ok({**exp, "gpu": 1}, exp))

        requested = dict(exp, ephemeralStorageGiB=100)
        self.assertTrue(resources_ok(requested, requested))
        self.assertFalse(resources_ok(exp, requested))
        for disk in (50, 100.0, "100", True, None):
            self.assertFalse(
                resources_ok(dict(exp, ephemeralStorageGiB=disk), requested)
            )
        self.assertFalse(resources_ok(dict(requested, gpu=1), requested))

    def test_dind_resource_overrides(self):
        # Existing requests, including their JSON field order, keep their digest.
        original = dict(memoryMiB=8192, cpuMillis=2000)
        self.assertEqual(abra.resources({}, "x"), abra.VM)
        cfg = dict(
            resources=original, resources_by_dataset={"x": dict(ephemeralStorageGiB=15)}
        )
        self.assertEqual(list(abra.resources(cfg, "y").items()), list(original.items()))
        self.assertEqual(
            abra.resources(cfg, "x"), dict(original, ephemeralStorageGiB=15)
        )
        self.assertNotIn("ephemeralStorageGiB", original)
        cfg = dict(
            resources=dict(ephemeralStorageGiB=100),
            resources_by_dataset={"x": original, "y": dict(ephemeralStorageGiB=256)},
        )
        self.assertEqual(
            abra.resources(cfg, "x"), dict(original, ephemeralStorageGiB=100)
        )
        self.assertEqual(
            abra.resources(cfg, "y"), dict(abra.VM, ephemeralStorageGiB=256)
        )
        self.assertEqual(
            abra.resources(cfg, "z"), dict(abra.VM, ephemeralStorageGiB=100)
        )

    def test_resource_validation_before_prepare(self):
        from core.errors import RolloutError
        from core.files import encoded
        from core.prepare import prepare

        invalid = [
            None,
            {},
            [],
            {"cpuMillis": 2000},
            {"memoryMiB": 8192},
            dict(abra.VM, cpuMillis=249),
            dict(abra.VM, memoryMiB=65537),
            dict(abra.VM, ephemeralStorageGB=50),
            *(dict(ephemeralStorageGiB=n) for n in (14, 257, 50.0, True, "50", None)),
        ]
        for spec in invalid:
            with (
                self.subTest(spec=spec),
                self.assertRaisesRegex(RolloutError, "field=resources"),
            ):
                abra.resources(dict(resources=spec), "test")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for invalid_map in ([], None, {"later": dict(ephemeralStorageGiB=0)}):
                (root / "config.json").write_bytes(
                    encoded(dict(resources_by_dataset=invalid_map))
                )
                with self.assertRaisesRegex(RolloutError, "field=resources"):
                    prepare(root)

    def test_single_turn_1m_context(self):
        from backends.audit import check_params, fingerprint

        service = "dsflash1214_11source1226_gateway"
        model = "dsflash1214-11source1226"
        cfg = dict(
            service=service,
            model=model,
            commit="a" * 40,
            single_turn_context_window=1000000,
            single_turn_max_tokens=1000000,
        )
        clear = dict(env={}, secretEnv={})
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            (folder / "llm").mkdir(mode=0o700)
            env = folder / "llm" / (service + ".env")
            env.touch(mode=0o600)
            env.write_text(f"token=test\nurl={GATEWAY_URL}\nmodels={model}\n")
            provider = model_config(service, model, folder)["providers"][service]
            with patch.object(abra, "provider", return_value=provider):
                single = abra.entry(cfg, {}, "hle_diamond", tools=False)
                self.assertEqual(
                    (single["contextWindow"], single["maxTokens"]), (1000000, 1000000)
                )
                multi = abra.entry(cfg, {}, "deepswe", tools=True)
                self.assertEqual(
                    (multi["contextWindow"], multi["maxTokens"]), (320000, 65536)
                )
                clipped = {
                    "model": fingerprint(model),
                    "stream": fingerprint(True),
                    "reasoning_effort": fingerprint("max"),
                    "temperature": fingerprint(1.0),
                    "top_p": fingerprint(1.0),
                    "max_tokens": fingerprint(1000000 - 12345 - 4096),
                }
                check_params(clipped, single, 1000000 - 12345 - 4096, 12345)
                check_params(clipped, single, 1000000 - 12345 - 4096, None)
                with self.assertRaises(ValueError):
                    check_params(clipped, single, 1000000 - 12345 - 4097, 12345)
                with self.assertRaises(ValueError):
                    check_params(
                        {**clipped, "max_tokens": fingerprint(1000000 - 4095)},
                        single,
                        1000000 - 4095,
                        None,
                    )

    def test_skipped_midstream_sse_drop(self):
        from backends.audit import skipped_turns

        a = {
            "assistants": [
                {"stopReason": "error", "usage": {"totalTokens": 0}},
                {"stopReason": "stop", "usage": {"totalTokens": 100}},
            ],
            "wire": [
                ("abra.response", {"reasoning": {"reasoning_content": "abc"}}),
                ("abra.response", {"finish_reason": "stop"}),
            ],
        }
        self.assertEqual(skipped_turns(a), {0})
        a_final_err = {
            "assistants": [
                {"stopReason": "error", "usage": {"totalTokens": 0}},
                {"stopReason": "error", "usage": {"totalTokens": 0}},
            ],
            "wire": [
                ("abra.response", {"reasoning": {}}),
                ("abra.response", {"reasoning": {}}),
            ],
        }
        self.assertEqual(skipped_turns(a_final_err), {0})
