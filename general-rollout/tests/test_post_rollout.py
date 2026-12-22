"""Offline controls for the three whole-trajectory gates and immutable replay."""

import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core.files import encoded, freeze, sha
from core.quota import QuotaPaused
from training import post_rollout as post
from training import post_scan as scan


def assistant(thought="", answer="", calls=()):
    return {
        "role": "assistant",
        "reasoning_content": thought,
        "content": answer,
        "tool_calls": list(calls),
    }


def web(n=3, width=4):
    rows = []
    for i in range(n):
        ids = [str(i * width + j) for j in range(width)]
        rows.append(
            assistant(
                calls=[
                    {
                        "id": k,
                        "function": {
                            "name": "webterminal",
                            "arguments": {
                                "command": "get https://example.invalid/" + k
                            },
                        },
                    }
                    for k in ids
                ]
            )
        )
        rows.extend(
            {
                "role": "tool",
                "tool_call_id": k,
                "content": json.dumps({"stderr": "404 missing", "success": False}),
            }
            for k in ids
        )
    return rows


class Screening(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.row = {
            "sample_sha256": "a" * 64,
            "projection_sha256": "b" * 64,
            "teacher": {"model": "t"},
            "item": "demo",
        }
        self.judge = {"service": "mock", "model": "model", "quota": "trial"}
        self.version = post.policy(self.judge)

    def test_credential_boundaries(self):
        key = (
            "-----BEGIN PRIVATE KEY-----\n"
            + base64.b64encode(bytes(range(80))).decode()
            + "\n-----END PRIVATE KEY-----"
        )
        self.assertEqual(scan.credential("fixture " + key), "private_key")
        self.assertIsNone(scan.credential("-----BEGIN PRIVATE KEY-----"))
        self.assertIsNone(scan.credential("sk-ssh-ed25519-abcdefghijklmnopqrstuvwxyz"))
        self.assertIsNone(scan.credential('api_key="YOUR_API_KEY_PLACEHOLDER"'))
        near = 'secret_access_key="' + "A" * 30 + 'EXAMPLEKEY"'
        self.assertEqual(scan.credential("dummy example " + near), "opaque_assignment")
        self.assertIsNone(scan.credential('access_token="old_access_token"'))
        self.assertEqual(
            scan.credential("eyJ" + "x" * 16 + ".eyJ" + "a" * 12 + ".abc"),
            "signed_token",
        )
        sample = 'test prefix_api_key="x4Ly7k2ZF4hZo1TW"'
        self.assertEqual(scan.credential(sample), "opaque_assignment")
        for data in (
            assistant(sample),
            assistant(answer=sample),
            {"role": "tool", "content": sample},
            assistant(
                calls=[{"function": {"arguments": {"api_key": "x4Ly7k2ZF4hZo1TW"}}}]
            ),
        ):
            result = scan.scan([assistant("grader " * 30), data], "demo")
            self.assertTrue(result["credential"])
            self.assertNotIn("views", result)
            self.assertNotIn("x4Ly", json.dumps(result))

    def test_blind_only_on_web_and_unseen_all_failure_rounds(self):
        self.assertEqual(scan.scan(web(), "other")["all_unseen_404"], [])
        self.assertTrue(scan.blind(scan.blind_rounds(web())))
        self.assertFalse(scan.blind(scan.blind_rounds(web(2, 6))))
        self.assertFalse(scan.blind(scan.blind_rounds(web(3, 3))))
        for response in [
            "ok",
            "{}",
            '{"success":true,"stderr":"404"}',
            '{"success":false,"stderr":"4040"}',
        ]:
            rows = web()
            rows[1]["content"] = response
            self.assertFalse(scan.blind(scan.blind_rounds(rows)))
        known = {"role": "user", "content": "https://www.example.invalid/0/"}
        self.assertFalse(scan.blind(scan.blind_rounds([known] + web())))
        rows = web()
        rows[1]["content"] = json.dumps(
            {"stderr": "404", "success": False, "ref": "https://example.invalid/9"}
        )
        self.assertEqual(scan.blind_rounds(rows), [[1, 4], [2, 4]])

    def test_route_and_redaction(self):
        user = {
            "role": "user",
            "content": [{"type": "text", "text": "dataset originalpromptword"}],
        }
        result = scan.scan([user, assistant("dataset " * 20 + "grader " * 14)], "demo")
        self.assertEqual(result["meta"], 14)
        self.assertNotIn("views", result)
        v = scan.scan(
            [
                user,
                assistant(
                    "originalpromptword grader " * 15 + " https://example.invalid/test"
                ),
            ],
            "demo",
        )["views"]
        self.assertEqual(set(v), set(post.PROMPTS))
        self.assertNotIn("originalpromptword", json.dumps(v))
        self.assertNotIn("example.invalid", json.dumps(v))

    def test_whole_trajectory_thresholds_and_distinct_bins(self):
        for meta, n, drop in [
            (15, 2, False),
            (15, 3, True),
            (29, 2, False),
            (30, 1, False),
            (30, 2, True),
        ]:
            f = {
                "meta": meta,
                "projection": "b" * 64,
                "credential": None,
                "all_unseen_404": [],
                "views": dict.fromkeys(post.PROMPTS, ["grader"] * 12),
            }

            def vote(folder, version, row, m, parts, offline, n=n):
                return {"labels": ("K" if m == "focus" else "G") * n + "N" * (12 - n)}

            with patch.object(post, "classify", side_effect=vote):
                d = post.decide(self.folder, self.version, self.row, f, True)
                self.assertEqual(d["confirmed_bins"], list(range(1, n + 1)))
                self.assertEqual(bool(d["reasons"]), drop)
                f["views"]["a"] = f["views"]["b"] = [
                    "dataset" if i >= n else "ordinary reasoning" for i in range(12)
                ]
                self.assertEqual(
                    post.decide(self.folder, self.version, self.row, f, True)[
                        "confirmed_bins"
                    ],
                    [],
                )

    def test_bad_label_and_missing_cache_never_turn_into_sample_decisions(self):
        self.assertEqual(
            post.labels("focus", '{"1":"K","12":"V"}'), "K" + "N" * 10 + "V"
        )
        self.assertEqual(post.labels("a", "[2]"), "NG" + "N" * 10)
        for m, v in (
            ("a", "[true]"),
            ("a", "[0]"),
            ("focus", '{"13":"K"}'),
            ("focus", '{"1":"G"}'),
        ):
            with self.assertRaises(ValueError):
                post.labels(m, v)
        args = (self.folder, self.version, self.row, "a", ["grader"] * 12)
        with patch.object(
            post, "fetch", return_value={"status": "ok", "labels": "N" * 12}
        ) as fetch:
            with self.assertRaises(ValueError):
                post.classify(*args, True)
            first = post.classify(*args, False)
            self.assertEqual(first, post.classify(*args, True))
            self.row["projection_sha256"] = "c" * 64
            with self.assertRaises(ValueError):
                post.classify(*args, True)
            self.assertEqual(fetch.call_count, 1)

    def test_quota_and_malformed_service_response(self):
        quota = Mock()
        quota.paused.return_value = False
        obj = {
            "model": "model",
            "choices": [{"finish_reason": "stop", "message": {"content": "[1]"}}],
        }
        with (
            patch.object(post.grade, "quota", return_value=quota),
            patch.object(
                post.abra,
                "provider",
                return_value={
                    "baseUrl": "https://example.invalid",
                    "apiKey": "fixture",
                },
            ),
            patch.object(post.urllib.request, "build_opener") as build,
            patch.object(post.time, "sleep"),
        ):
            response = build.return_value.open.return_value.__enter__.return_value
            response.read.side_effect = [
                b"{}",
                encoded(obj),
                encoded({"error": "insufficient_quota"}),
            ]
            v = post.fetch(self.folder, self.judge, b"{}", "a")
            self.assertEqual(v["labels"], "G" + "N" * 11)
            with self.assertRaises(QuotaPaused):
                post.fetch(self.folder, self.judge, b"{}", "b")
            quota.stop.assert_called_once()
            self.assertEqual(build.return_value.open.call_count, 3)

    def test_bound_findings(self):
        row = dict(
            self.row, archive_sha256="c" * 64, source_sha256="d" * 64, evidence={}
        )
        proof = {
            k: row[k] for k in ("sample_sha256", "projection_sha256", "archive_sha256")
        }
        findings = [
            dict(
                proof,
                reason="REFERENCE_EXPOSURE",
                evidence_sha256=row["archive_sha256"],
            )
        ]
        freeze(self.folder / "confirmed.json", findings)
        freeze(self.folder / "confirmed.sha256", sha(encoded(findings)))
        self.assertEqual(len(post.confirmed(self.folder, [(None, None, row)])), 1)
        row["projection_sha256"] = "e" * 64
        with self.assertRaises(ValueError):
            post.confirmed(self.folder, [(None, None, row)])


class ReviewDispatch(unittest.TestCase):
    def test_independent_pool_and_offline_replay(self):
        from training import review

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            policy = post.policy(dict(service="test", model="judge", quota="judge"))
            cfg = dict(
                initial=16,
                probe=32,
                window=64,
                view_batch=120,
                baseline_rps={"screen": 0, "a": 0, "b": 0},
            )
            freeze(folder / "review-workers.json", dict(config=cfg))
            with (
                patch.object(review, "dispatch", wraps=review.dispatch) as dispatch,
                patch.object(post.grade, "quota") as quota,
            ):
                quota.return_value.paused.return_value = False
                online = post.screen(folder, policy, [])
                self.assertEqual(online, post.screen(folder, policy, [], offline=True))
                dispatch.assert_called_once()
                self.assertEqual(review.settings(folder), cfg)
