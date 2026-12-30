import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backends import abra
from core import build
from core.files import freeze, sha


class LiteTests(unittest.TestCase):
    def setUp(self):
        p = patch.object(
            abra,
            "provider",
            return_value=dict(
                models=[
                    dict(
                        id="fixture",
                        contextWindow=1,
                        maxTokens=2,
                        thinkingLevelMap={"max": "high"},
                    )
                ]
            ),
        )
        p.start()
        self.addCleanup(p.stop)
        self.c = dict(
            commit="a" * 40, service="service", model="fixture", harness="abralite"
        )

    def test_defaults_both_protocols_and_legacy(self):
        for agentic in (True, False):
            model = abra.entry(self.c, {}, "test", tools=agentic)
            self.assertNotIn("maxTokens", model)
            self.assertNotIn("contextWindow", model)
            self.assertEqual(model["thinkingLevelMap"], {"max": "high"})
            self.assertEqual(
                abra.entry({}, {}, "test", tools=agentic)["maxTokens"],
                65536 if agentic else 131072,
            )
        self.assertEqual(abra.target({})["repo"], "abranext")
        for opts in (
            {"memory": 1},
            {"contextWindow": True},
            {"maxTokens": 0},
            {"unknown": False},
        ):
            with self.assertRaises(ValueError):
                abra.entry(dict(self.c, lite_settings=opts), {}, "test")

    def test_explicit_overrides_and_fc_boundary(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            c = dict(
                self.c,
                lite_settings=dict(
                    compaction=False,
                    microcompact=True,
                    warm_cache=False,
                    memory=False,
                    spill=False,
                    fallback=False,
                    time_guard=True,
                    contextWindow=64000,
                    maxTokens=4000,
                    reserveTokens=16000,
                ),
            )
            for backend in ("dind", "fc"):
                path = folder / "task_spec.json"
                path.unlink(missing_ok=True)
                freeze(path, dict(execution_env=backend, mode="solve", tools=["read"]))
                args = (
                    c,
                    {},
                    dict(env={}, secretEnv={}),
                    "test",
                    backend,
                    {"sample": (folder, {path.name: sha(path.read_bytes())})},
                )
                if backend == "fc":
                    with self.assertRaises(ValueError):
                        abra.payload(*args)
                    continue
                body = json.loads(abra.payload(*args))
                self.assertEqual(body["repo"], "abralite")
                self.assertNotIn("buildFlags", body)
                env = body["env"]
                for k, name in abra.LITE_SWITCHES.items():
                    self.assertEqual(env[name], str(int(c["lite_settings"][k])))
                self.assertEqual(env["ABRA_GENERAL_RESERVE_TOKENS"], "16000")
                model = json.loads(env["ABRA_MODELS_JSON"])["providers"]["service"][
                    "models"
                ][0]
                self.assertEqual(
                    (model["contextWindow"], model["maxTokens"]), (64000, 4000)
                )

    def test_build_is_bound_to_repo_and_commit(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            pin = "test/abralite@sha256:" + "b" * 64
            freeze(
                folder / "build.json",
                dict(
                    commit=self.c["commit"],
                    harness="abralite",
                    image=pin,
                    platform="linux/amd64",
                    answer_verified=True,
                ),
            )
            self.assertEqual(build.verified(folder, self.c["commit"], "abralite"), pin)
            with self.assertRaises(ValueError):
                build.verified(folder, self.c["commit"])
            with self.assertRaises(ValueError):
                build.verified(folder, "b" * 40, "abralite")

    def test_grouped_tool_images_require_exact_attachment(self):
        from training import segments

        user = dict(role="user", content="read")
        tools = [dict(type="function", function=dict(name="read"))]
        answer = dict(role="assistant", content="", reasoning_content="")
        calls = [
            dict(id=k, type="function", function=dict(name="read", arguments={}))
            for k in "ab"
        ]
        images = [dict(type="image_url", image_url=dict(url=k)) for k in "ab"]
        results = [
            dict(role="tool", tool_call_id=k, name="read", content=[image])
            for k, image in zip("ab", images)
        ]
        whole = [
            user,
            dict(answer, tool_calls=calls),
            *results,
            dict(answer, content="done"),
        ]
        wire = [
            user,
            dict(
                answer,
                tool_calls=[
                    dict(c, function=dict(name="read", arguments="{}")) for c in calls
                ],
            ),
            *(dict(r, content="(see attached image)") for r in results),
        ]
        label = dict(type="text", text="Attached image(s) from tool result:")

        def split(extra):
            requests = [
                ("answer", dict(messages=ms, tools=tools))
                for ms in ([user], [*wire, *extra])
            ]
            with patch.object(segments, "lite_requests", return_value=requests):
                return segments.lite_split(
                    [], whole, tools, dict(requests=2, turns=2, compactions=0)
                )[0]

        attached = dict(role="user", content=[label, *images])
        self.assertEqual(split([attached]), [(whole, 0, 0, 2)])
        for extra in ([], [dict(attached, content=[label, *reversed(images)])]):
            with self.assertRaisesRegex(ValueError, "trajectory integrity"):
                split(extra)

    def test_carbon_detail_replay_and_empty_tool_roundtrip(self):
        from training import segments

        user = dict(role="user", content="fixture")
        tools = [dict(type="function", function=dict(name="bash"))]
        call = dict(id="a", type="function", function=dict(name="bash", arguments={}))
        assistant = dict(
            role="assistant", reasoning_content="part one", content="", tool_calls=[call]
        )
        tool = dict(role="tool", name="bash", tool_call_id="a", content="")
        answer = dict(role="assistant", reasoning_content="checked", content="done")
        whole = [user, assistant, tool, answer]
        details = [
            {"type": "reasoning.text", "text": "part "},
            {"type": "reasoning.text", "text": "one"},
        ]

        def split(result="(no tool output)", history=details, **extra):
            replay = dict(
                role="assistant",
                content=None,
                reasoning_details=history,
                tool_calls=[dict(call, function=dict(name="bash", arguments="{}"))],
                **extra,
            )
            requests = [
                ("answer", dict(model="google/gemini-4-carbon", messages=ms, tools=tools))
                for ms in ([user], [user, replay, dict(tool, content=result)])
            ]
            with patch.object(segments, "lite_requests", return_value=requests):
                return segments.lite_split(
                    [], whole, tools, dict(requests=2, turns=2, compactions=0)
                )[0]

        self.assertEqual(split(), [(whole, 0, 0, 2)])
        self.assertEqual(len(split(history=details[:1])), 2)
        self.assertEqual(len(split(history=[])), 2)
        self.assertEqual(len(split(result="edited")), 2)
        with self.assertRaisesRegex(ValueError, "trajectory integrity"):
            split(reasoning_content="other")
        tool["content"] = "original"
        self.assertEqual(len(split()), 2)

    def test_tool_change_starts_at_new_request(self):
        from training import segments, occ_gate
        from training.reader import fingerprint

        first, second = ({"role": "user", "content": x} for x in ["first", "second"])
        answer = {
            "role": "assistant",
            "reasoning_content": "checked",
            "content": "done",
        }
        whole = [first, answer, second, dict(answer, content="next")]
        new = [
            dict(
                type="function",
                function=dict(
                    name="lookup",
                    description="Get value",
                    parameters={"type": "object", "properties": {}},
                ),
            )
        ]
        requests = [
            ("answer", dict(messages=[first])),
            ("answer", dict(messages=whole[:3], tools=new)),
        ]
        with patch.object(segments, "lite_requests", return_value=requests):
            parts, _ = segments.lite_split(
                [], whole, [], dict(requests=2, turns=2, compactions=0)
            )
        self.assertEqual(parts, [(whole[:2], 0, 0, 1), (whole, 0, 1, 2, new)])
        self.assertEqual(occ_gate._whole_from_parts(parts), whole)
        result = occ_gate._validate_projected(
            whole,
            [],
            parts,
            info=dict(
                source=dict(id=fingerprint([whole, []])),
                item="tools",
                question="test",
                batch="test",
                policy="fixture",
            ),
        )
        self.assertTrue(result["ok"], result["errors"])
        a, b = map(json.loads, result["raw"].splitlines())
        self.assertNotIn("tools", a)
        self.assertTrue(b["messages"][1]["mask"])
        self.assertEqual(b["tools"], new)
