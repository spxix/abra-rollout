import io, json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from quota import Quota, exhausted
from summary import summary


class Recovery(unittest.TestCase):
    def test_quota(self):
        with tempfile.TemporaryDirectory() as tmp:

            def q(account, key):
                return Quota(
                    Path(tmp),
                    account,
                    dict(
                        apiKey=key,
                        models=[dict(id="model")],
                        baseUrl="https://example.invalid",
                    ),
                )

            a = q("shared", "first")
            self.assertFalse(exhausted("403 forbidden"))
            self.assertFalse(exhausted("429 retry later"))
            self.assertTrue(exhausted("insufficient_quota"))
            a.stop("run", "answer")
            b = q("shared", "second")
            self.assertTrue(b.paused())
            self.assertFalse(q("independent", "third").paused())

            def probe(model):
                return io.BytesIO(
                    json.dumps(
                        dict(
                            model=model,
                            choices=[
                                dict(finish_reason="stop", message=dict(content="5"))
                            ],
                        )
                    ).encode()
                )

            with (
                patch(
                    "urllib.request.OpenerDirector.open", return_value=probe("wrong")
                ),
                self.assertRaises(ValueError),
            ):
                b.recover()
            self.assertTrue(a.paused())
            with patch(
                "urllib.request.OpenerDirector.open", return_value=probe("model")
            ):
                b.recover()
            self.assertFalse(a.paused())

    def test_missing_keeps_denominator(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            g = summary(root, root, {"x": {"benchmark": "aa"}})["benchmarks"][
                "aa"
            ]
            self.assertEqual(g["possible_pct"], [-100, 100])
            self.assertIsNone(g["score_pct"])

    def test_fixed_hle_budget_and_exhaustion(self):
        from benchmarks import knowledge

        valid = json.dumps(
            dict(
                strict=True,
                correct="yes",
                confidence=80,
                reasoning="ok",
                extracted_final_answer="a",
            )
        )
        with tempfile.TemporaryDirectory() as tmp:

            def response(content, finish):
                return io.BytesIO(
                    json.dumps(
                        dict(
                            model="m",
                            choices=[
                                dict(
                                    finish_reason=finish, message=dict(content=content)
                                )
                            ],
                        )
                    ).encode()
                )

            def judge(name):
                return knowledge.judge(
                    Path(tmp) / name,
                    "hle_diamond",
                    dict(template="{response}", question="q", answer="a"),
                    "a",
                    "m",
                    dict(baseUrl="https://example.invalid", apiKey="fake"),
                    lambda: False,
                    lambda _: None,
                )

            with patch(
                "urllib.request.OpenerDirector.open",
                side_effect=[
                    response("", "length"),
                    response("{}", "stop"),
                    response(valid, "stop"),
                    *[response("", "length") for _ in range(3)],
                ],
            ) as send:
                for _ in range(2):
                    self.assertEqual(judge("ok")["score"], 1)
                    self.assertEqual(
                        judge("bad"), dict(score=0, label="judge_failed", attempts=3)
                    )
                self.assertEqual(send.call_count, 6)
                self.assertEqual(
                    {
                        json.loads(c.args[0].data)["max_completion_tokens"]
                        for c in send.call_args_list
                    },
                    {4096},
                )
                self.assertEqual(len({c.args[0].data for c in send.call_args_list}), 1)
