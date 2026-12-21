import unittest
from backends.audit import check_users
from training.reader import project, fingerprint
from benchmarks import sequor


class DialogueTests(unittest.TestCase):
    def test_user_order_and_early_termination(self):
        spec = dict(
            prompt_sha256="one",
            followups=dict(turns=["two", "three"]),
            execution_env="local",
            tools=[],
        )
        data = dict(
            users=["one", "two"],
            assistants=[dict(stopReason="stop"), dict(stopReason="length")],
            receipt={},
        )
        self.assertTrue(check_users(data, spec))
        self.assertFalse(check_users(dict(data, users=["two", "one"]), spec))
        data["assistants"][-1]["stopReason"] = "stop"
        with self.assertRaises(ValueError):
            check_users(data, spec)

    def test_rounds(self):
        for count in (3, 50):
            context = dict(messages=[dict(role="user", content="0")], tools=[])
            rows = [
                dict(
                    customType="abra.context",
                    data=dict(context, hash=fingerprint(context)),
                )
            ]
            for i in range(count):
                rows.extend(
                    [
                        dict(
                            message=dict(
                                role="user", content=[dict(type="text", text=str(i))]
                            )
                        ),
                        dict(customType="abra.request"),
                        dict(
                            customType="abra.response",
                            data={
                                "finish_reason": "stop",
                                "prompt_tokens": 2,
                                "completion_tokens": 1,
                            },
                        ),
                        dict(
                            message=dict(
                                role="assistant", content="ok", stopReason="stop"
                            )
                        ),
                    ]
                )
            messages, _, trace = project(rows)
            self.assertEqual(
                [x["role"] for x in messages], ["user", "assistant"] * count
            )
            self.assertEqual(
                [x["content"] for x in messages[::2]], list(map(str, range(count)))
            )
            self.assertEqual(trace["turns"], count)

    def test_strict_vector(self):
        ref = {"checks": [[1], [2, 3]]}
        self.assertEqual(
            sequor.verdict_with_reference(ref, '{"satisfied":[[true],[true,false]]}')[
                "score"
            ],
            0,
        )
        for raw in ('{"satisfied":[[true]]}', '{"satisfied":[[true],[1,true]]}'):
            with self.assertRaises(ValueError):
                sequor.verdict_with_reference(ref, raw)
