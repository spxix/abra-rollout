import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from evidence import (
    check_public,
    closed_archive_outcome,
    closed_disposition,
    encoded,
    model_config,
    MODEL,
)
from cloud import PROTECTED, fc_build_tag, retire


class Gates(unittest.TestCase):
    def test_service_specs_and_all_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "llm").mkdir(mode=0o700)
            p = root / "llm/s.env"
            p.write_text(
                "url=https://example.invalid/openai/\ntoken=special-access-token\n"
            )
            p.chmod(0o600)
            q = root / "llm/t.env"
            q.write_text("url=https://b.invalid/v1\ntoken=rotated-test-key\n")
            q.chmod(0o600)
            c = root / "fresh.key"
            c.write_text("independent-fixture")
            c.chmod(0o600)
            d = root / "fresh.csv"
            d.write_text("id,secret\ncsv-key-id,csv-key-secret\n")
            d.chmod(0o600)
            prov = model_config("s", MODEL, root)["providers"]["s"]
            self.assertEqual(prov["baseUrl"], "https://example.invalid/openai/v1")
            self.assertTrue(prov["compat"]["supportsReasoningEffort"])
            self.assertTrue(
                prov["models"][0]["compat"][
                    "requiresReasoningContentOnAssistantMessages"
                ]
            )
            for value in [
                "special-access-token",
                "rotated-test-key",
                "independent-fixture",
                "csv-key-id",
                "csv-key-secret",
            ]:
                with self.assertRaises(ValueError):
                    check_public(encoded({"x": value}), root)
            with tempfile.NamedTemporaryFile(mode="w") as other:
                json.dump(
                    {
                        "providers": {
                            "spec": {
                                "models": [
                                    {
                                        "id": "alternative",
                                        "reasoning": False,
                                        "maxTokens": 42,
                                    }
                                ]
                            }
                        }
                    },
                    other,
                )
                other.flush()
                self.assertEqual(
                    model_config("s", "alternative", root, Path(other.name))[
                        "providers"
                    ]["s"]["models"][0]["maxTokens"],
                    42,
                )
            p.chmod(0o644)
            with self.assertRaises(ValueError):
                model_config("s", MODEL, root)

    def test_model_termination_precedes_grading_or_retry(self):
        for stops, receipt, answer, expected in [
            (["length"], "length", "correct", "length"),
            (["stop"], "max_tokens", "correct", "length"),
            (["length"], None, "", "length"),
            (["stop"], "stop", "", "empty"),
            ([], "end_turn", " ", "empty"),
        ]:
            self.assertEqual(
                closed_disposition(stops, receipt, answer, True, "platform_error"),
                ("model_zero", expected),
            )
        self.assertEqual(
            closed_disposition(["stop"], "stop", "A", True), ("grade", "ready")
        )
        self.assertEqual(
            closed_disposition([], None, "", False, "gateway_error")[0],
            "infrastructure",
        )
        self.assertEqual(closed_disposition([], None, "", False)[0], "review")

    def test_pi_visible_text_and_puck_fallback(self):
        for pi, receipt, puck, visible, answer, expected in [
            (["stop"], "end_turn", "stop", "", "wrapper text", ("model_zero", "empty")),
            (["length"], "stop", "stop", "A", "B", ("model_zero", "length")),
            (["stop"], "stop", "length", "A", "B", ("model_zero", "length")),
            (
                ["stop"],
                "stop",
                "stop",
                "A",
                "",
                ("review", "inconsistent_final_answer"),
            ),
            (["stop"], "stop", "stop", "B", "B\n", ("grade", "ready")),
        ]:
            decision, reason, text = closed_archive_outcome(
                pi, receipt, puck, visible, answer, True, "platform_error"
            )
            self.assertEqual((decision, reason, text), (*expected, visible))

    def test_retry_reservation_uses_first_valid_model_end(self):
        from evaluate import prior_attempts
        import evaluate

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "runs" / "first"
            folder.mkdir(parents=True)
            cases = [{"id": "test-id"}]
            rec = {
                "prepared_at": "2026-12-01",
                "commit": "a" * 40,
                "stage": "closed",
                "model_id": "m",
                "submission": {"cases": cases},
                "run_id": "r",
            }
            (folder / "receipt.json").write_bytes(encoded(rec))
            with (
                patch.object(evaluate, "HERE", root),
                patch.object(
                    evaluate, "abra_json", return_value={"status": "COMPLETED"}
                ),
            ):
                with self.assertRaises(ValueError):
                    prior_attempts("closed", "m", "a" * 40, cases, None)
                for why, decision in [
                    ("empty", "model_zero"),
                    ("length", "model_zero"),
                    ("ready", "grade"),
                    ("no_verified_termination", "review"),
                    ("gateway_error", "infrastructure"),
                ]:
                    (folder / "verified.json").write_bytes(
                        encoded(
                            {
                                "run_id": "r",
                                "cases": [
                                    {
                                        "id": "test-id",
                                        "disposition": decision,
                                        "reason": why,
                                    }
                                ],
                            }
                        )
                    )
                    if decision == "infrastructure":
                        self.assertEqual(
                            prior_attempts("closed", "m", "a" * 40, cases, "r")[
                                "attempts"
                            ],
                            {"test-id": 2},
                        )
                    else:
                        with self.assertRaises(ValueError):
                            prior_attempts("closed", "m", "a" * 40, cases, "r")

    def test_build_retry_budget_and_pre_session_evidence(self):
        import evaluate

        commit = "c" * 40
        status = {
            "status": "FAILED",
            "cleanup": {"state": "completed"},
            "progress": {"cases": [{"id": "deprecated-mode"}]},
            "failure": {
                "code": "ci_run_fail",
                "excerpt": ["build timeout has been terminated"],
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (
                patch.object(evaluate, "HERE", root),
                patch.object(evaluate, "abra_json", return_value=status),
            ):
                for attempt in range(4):
                    parent = f"r{attempt}"
                    folder = root / "runs" / parent
                    folder.mkdir(parents=True)
                    (folder / "receipt.json").write_bytes(
                        encoded(
                            {
                                "stage": "negative",
                                "commit": commit,
                                "run_id": parent,
                                "payload_sha256": "d" * 64,
                                "prepared_at": str(attempt),
                            }
                        )
                    )
                    for invalid in (None, "other"):
                        with self.assertRaises(ValueError):
                            evaluate.prior_attempts(
                                "negative", None, commit, [], invalid
                            )
                    if attempt < 2:
                        self.assertEqual(
                            evaluate.prior_attempts(
                                "negative", None, commit, [], parent
                            )["control_retry"],
                            attempt + 1,
                        )
                        status["progress"]["cases"][0]["sessionId"] = "existing-session"
                        with self.assertRaises(ValueError):
                            evaluate.prior_attempts(
                                "negative", None, commit, [], parent
                            )
                        del status["progress"]["cases"][0]["sessionId"]
                    else:
                        with self.assertRaises(ValueError):
                            evaluate.prior_attempts(
                                "negative", None, commit, [], parent
                            )
                        if attempt == 2:
                            approval = dict(
                                parent_run_id=parent,
                                commit=commit,
                                control_retry=3,
                                payload_sha256="d" * 64,
                            )
                            (folder / "ci-retry-authorization.json").write_bytes(
                                encoded(approval)
                            )
                            self.assertEqual(
                                evaluate.prior_attempts(
                                    "negative", None, commit, [], parent
                                )["authorization"],
                                approval,
                            )

    def test_whole_batch_before_first_delete(self):
        m = dict(
            batch_id="a",
            requested_instances=["case0", "case1"],
            repo_id="repo",
            pre_existing_tids=list(PROTECTED),
            pre_existing_tags=["case0", "case1"],
            items=[],
        )
        refs = {}
        templates = {s: {} for s in PROTECTED}
        images = {}
        for i in range(2):
            h = "sha256:" + str(i) * 64
            t = "v2r1-" + h[7:19] + "-a"
            b = str(i) * 8 + "-0000-0000-0000-000000000000"
            auto = fc_build_tag(b)
            row = dict(
                batch_id="a",
                repo_id="repo",
                template_id=str(i),
                template_alias="alias" + str(i),
                private_confirmed_at="now",
                tag=t,
                build_id=b,
                source_digest=h,
                instance_id="case" + str(i),
                derived_digest=h,
                fc_build_digest=h,
                tag_before=dict(code="IMAGE_NOT_EXIST", digest=None),
                fc_build_tag=auto,
            )
            m["items"].append(row)
            templates[str(i)] = dict(
                public=False, build_id=b, aliases=[row["template_alias"]]
            )
            images[row["instance_id"]] = h
            refs.update(
                {
                    k: dict(code="success", digest=h)
                    for k in [t, auto, row["instance_id"]]
                }
            )
        for fault in [
            "missing_batch",
            "wrong_batch",
            "public",
            "protected",
            "preexisting",
            "missing_original",
            "changed_original",
            "last_derived",
            "last_auto",
            "runs",
            "sandboxes",
            "retry",
            None,
        ]:
            with self.subTest(fault=fault):
                ledger = copy.deepcopy(m)
                ts = copy.deepcopy(templates)
                tags = copy.deepcopy(refs)
                r = ledger["items"][-1]
                name = "a"
                if fault == "missing_batch":
                    name = ""
                if fault == "wrong_batch":
                    r["batch_id"] = "b"
                if fault == "public":
                    ts["1"]["public"] = True
                if fault == "protected":
                    r["template_id"] = next(iter(PROTECTED))
                if fault == "preexisting":
                    ledger["pre_existing_tids"].append("1")
                if fault == "missing_original":
                    del tags["case1"]
                for flag, key in [
                    ("changed_original", "case1"),
                    ("last_derived", r["tag"]),
                    ("last_auto", r["fc_build_tag"]),
                ]:
                    if fault == flag:
                        tags[key] = {"code": "success", "digest": "sha256:" + "f" * 64}
                dt = Mock(return_value=204)
                dg = Mock(return_value="success")
                args = (
                    ledger,
                    name,
                    ts,
                    images,
                    tags.get,
                    ["r"] if fault == "runs" else [],
                    ["s"] if fault == "sandboxes" else [],
                    ["p"] if fault == "retry" else [],
                    dt,
                    dg,
                    lambda: None,
                )
                if fault:
                    with self.assertRaises(ValueError):
                        retire(*args)
                    dt.assert_not_called()
                    dg.assert_not_called()
                else:
                    retire(*args)
                    self.assertEqual((dt.call_count, dg.call_count), (2, 4))
