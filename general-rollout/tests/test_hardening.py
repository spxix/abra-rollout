"""Unit tests for general-rollout mainline hardening and front-loaded OCC/traj-filter gates."""

import json
import subprocess
import tempfile
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from backends import abra, mirror
from core import assets, campaign, controller, decisions, ledger, native, transport
from core.files import encoded, freeze, read, sha, write
from core.prepare import validate_material
from training import occ_gate, post_rollout, reader, segments


def _declared_tools():
    return [
        {
            "type": "function",
            "function": {
                "name": "echo",
                "description": "Echo a short string.",
                "parameters": {
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                    "additionalProperties": False,
                },
            },
        }
    ]


def _make_journal(
    *,
    tool_name="echo",
    tool_args=None,
    answer_text="Final verified answer.",
    thinking_text="Step by step derivation of the answer.",
    use_tool=True,
    sse_error_before=False,
):
    """Build synthetic Abra journal rows for clean and bad track classes."""
    tools = _declared_tools() if use_tool else []
    ctx = dict(messages=[dict(role="user", content="Solve the task.")], tools=tools)
    ctx["hash"] = reader.fingerprint(ctx)
    rows = [dict(type="custom", customType="abra.context", data=ctx)]

    def add_req_resp(replay_list, thought, finish="stop"):
        rows.append(
            dict(
                type="custom",
                customType="abra.request",
                data=dict(context=ctx["hash"], replay=list(replay_list), tools=len(tools)),
            )
        )
        rows.append(
            dict(
                type="custom",
                customType="abra.response",
                data=dict(
                    finish_reason=finish,
                    reasoning=dict(reasoning_content=reader.digest(thought.encode())),
                ),
            )
        )

    replay = []
    if sse_error_before:
        # Mid-stream SSE drop leaves an error assistant turn omitted by Pi on replay.
        add_req_resp(replay, "", finish=None)
        rows.append(
            dict(
                id="err0",
                type="message",
                message=dict(
                    role="assistant",
                    stopReason="error",
                    usage=dict(totalTokens=0),
                    content=[dict(type="text", text="partial dropped")],
                ),
            )
        )
        # Note: Pi omits the dropped error turn from subsequent replay!

    if use_tool:
        args = {"text": "hello"} if tool_args is None else tool_args
        add_req_resp(replay, "Checking tool input.", finish="tool_calls")
        rows.append(
            dict(
                id="t1",
                type="message",
                message=dict(
                    role="assistant",
                    stopReason="toolUse",
                    content=[
                        dict(type="thinking", thinking="Checking tool input."),
                        dict(
                            type="toolCall",
                            id="call_1",
                            name=tool_name,
                            arguments=args,
                        ),
                    ],
                ),
            )
        )
        rows.append(
            dict(
                id="r1",
                type="message",
                message=dict(
                    role="toolResult",
                    toolName=tool_name,
                    toolCallId="call_1",
                    isError=False,
                    content=[dict(type="text", text="ok")],
                ),
            )
        )
        replay.append(
            dict(reasoning_content=reader.digest(b"Checking tool input."))
        )

    add_req_resp(replay, thinking_text, finish="stop")
    rows.append(
        dict(
            id="t2",
            type="message",
            message=dict(
                role="assistant",
                stopReason="stop",
                content=[
                    dict(type="thinking", thinking=thinking_text),
                    dict(type="text", text=answer_text),
                ],
            ),
        )
    )
    return rows


def _project_for_fetcher(rows):
    """Run the exact same logic as REMOTE_BOOT in-process for offline tests."""
    try:
        ms, tools, trace = reader.project(rows)
        for flag in (
            "unpaired",
            "redacted",
            "thinking_mismatch",
            "error_turns",
        ):
            if trace.get(flag):
                raise ValueError(flag)
        parts, _ = segments.split(rows, ms, tools, trace)
        flags, cuts = [], []
        pos = len(
            next(
                r["data"]["messages"]
                for r in rows
                if r.get("customType") == "abra.context"
            )
        )
        replied = False
        for event in rows:
            msg = event.get("message") or {}
            if event.get("type") == "compaction":
                cuts.append(pos)
            role = msg.get("role")
            if role == "toolResult":
                flags.append(bool(msg.get("isError")))
            if role == "assistant":
                replied = True
            if role in ("assistant", "toolResult") or (role == "user" and replied):
                pos += 1
        h = reader.fingerprint([ms, tools])
        return h, {
            "ok": True,
            "tools": tools,
            "parts": parts,
            "flags": flags,
            "cuts": cuts,
        }
    except Exception as exc:
        ms, tools, _ = reader.project(rows)
        h = reader.fingerprint([ms, tools])
        detail = str(exc) or type(exc).__name__
        if detail == "trajectory integrity":
            detail = occ_gate._classify_pairing_error(ms, tools)
        return h, {"ok": False, "error": type(exc).__name__, "detail": detail}


def _fake_decision_row(batch, sample, rows_journal, *, tokens=100, selected=True):
    ms, tools, trace = reader.project(rows_journal)
    proj_sha = reader.fingerprint([ms, tools])
    source = dict(layout="session", path=f"sessions/{batch.name}/{sample.case}", verified=True)
    source_sha = sha(encoded(source))
    freeze(
        batch / sample.path / "answer.json",
        dict(
            sample=vars(sample),
            identity=dict(run="r", session="s", task="t", layout="session"),
            artifacts=dict(source=source),
            termination="stop",
        ),
    )
    row = dict(
        sample_sha256=sha(encoded(vars(sample))),
        case_sha256=sha(sample.case.encode()),
        sample=sample.index,
        batch=batch.name,
        item=sample.dataset,
        identity=dict(run="r", session="s", task="t", layout="session"),
        termination="stop",
        complete=selected,
        teacher=dict(
            service="ds_flash_1214_gateway_rollout",
            model="deepseek-v4.1-flash-1214",
        ),
        protocol="p",
        evidence={},
        archive_sha256=sha(b"archive"),
        archive_verified=True,
        replay_verified=True,
        recorded_score=1 if selected else 0,
        result=dict(score=1 if selected else 0),
        score=1 if selected else 0,
        raw=None,
        state="scored",
        review={},
        source_sha256=source_sha,
        projection_sha256=proj_sha,
        version=post_rollout.training.version(),
        trace=dict(
            turns=trace["turns"],
            missing=0,
            normal_missing=0,
            redacted=0,
            thinking_mismatch=0,
            unpaired=0,
        ),
        k3=dict(
            assistant_turns=trace["turns"],
            missing_thinking_turns=0,
            redacted=0,
            full_tokens=tokens + 20,
            supervision_tokens=tokens,
        ),
    )
    row["stages"] = decisions.select(row)
    row["selected"] = all(row["stages"].values())
    assert row["selected"] is selected
    return row


class OccGateBadTrackTests(unittest.TestCase):
    """Verify all 4 bad-track classes are intercepted in BOTH collection and native settlement."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.private = self.base / "private"
        self.enterContext(patch.object(campaign, "PRIVATE", self.private))
        self.enterContext(patch.object(native, "PRIVATE", self.private))
        self.enterContext(patch.object(decisions, "PRIVATE", self.private))

    def _build_five_tracks(self):
        loop_line = "Wait, let me double-check every single step of this exact calculation again."
        return {
            "q_clean": _make_journal(tool_name="echo", tool_args={"text": "ok"}),
            "q_bad_tool_name": _make_journal(tool_name="browse", tool_args={"text": "ok"}),
            "q_bad_tool_arg": _make_journal(
                tool_name="echo", tool_args={"text": "ok", "page_size": 20}
            ),
            "q_think_leak": _make_journal(
                use_tool=False, answer_text="<think>leaked internal thought</think>42"
            ),
            "q_reasoning_loop": _make_journal(
                use_tool=False,
                thinking_text="\n".join([loop_line] * 30),
                answer_text="The final verified answer is 42.",
            ),
        }

    def test_structural_gate_catches_all_three_structural_classes_directly(self):
        tracks = self._build_five_tracks()
        res_clean = occ_gate.check_structural_track(tracks["q_clean"])
        self.assertTrue(res_clean["ok"], res_clean)

        res_name = occ_gate.check_structural_track(tracks["q_bad_tool_name"])
        self.assertFalse(res_name["ok"])
        self.assertIn("OCC_STRUCTURAL:undeclared_tool_name", res_name["reasons"])

        res_arg = occ_gate.check_structural_track(tracks["q_bad_tool_arg"])
        self.assertFalse(res_arg["ok"])
        self.assertTrue(
            any("undeclared_tool_argument" in r for r in res_arg["reasons"]),
            res_arg["reasons"],
        )

        res_think = occ_gate.check_structural_track(tracks["q_think_leak"])
        self.assertFalse(res_think["ok"])
        self.assertTrue(
            any("think" in r.lower() for r in res_think["reasons"]),
            res_think["reasons"],
        )

        # Reasoning loop is structurally valid; caught by traj-filter quality gate.
        res_loop = occ_gate.check_structural_track(tracks["q_reasoning_loop"])
        self.assertTrue(res_loop["ok"], res_loop)

    def test_collection_deliver_intercepts_all_four_classes_and_deducts_budget(self):
        root = self.base / "col-occ"
        tracks = self._build_five_tracks()
        ids = list(tracks)
        index_doc = dict(
            sources=dict(active="a", blacklist="b"),
            rows=[
                dict(dataset="workplace", item="workplace", id=cid, material_sha256="1" * 64)
                for cid in ids
            ],
        )
        index_path = self.base / "col.index.json"
        write(index_path, encoded(index_doc))
        cfg = dict(
            name="col-occ",
            purpose="collection",
            commit="a" * 40,
            index_sha256=sha(index_path.read_bytes()),
            order=["workplace"],
            training=["workplace"],
            control="t1",
            teachers=dict(
                t1=dict(
                    provider=dict(
                        service="ds_flash_1214_gateway_rollout",
                        model="deepseek-v4.1-flash-1214",
                        quota="ds_flash_1214_gateway",
                    ),
                    batches=[dict(name="b01")],
                )
            ),
            judge=dict(
                service="ds_flash_1214_gateway",
                model="deepseek-v4.1-flash-1214",
                quota="ds_flash_1214_gateway",
            ),
            scoring=dict(require_complete=True),
            solve_timeout_sec=10800,
            limits=dict(
                slots=16,
                service_slots=32,
                verification_slots=4,
                judge_workers=4,
                sandbox_slots=20,
            ),
        )
        cfg_path = self.base / "col.cfg.json"
        write(cfg_path, encoded(cfg))

        def fake_check_index(idx):
            return {"workplace": {r["id"]: r for r in idx["rows"]}}

        with (
            patch.object(assets, "check_index", side_effect=fake_check_index),
            patch.object(assets, "jobs_for", return_value=[]),
        ):
            campaign.initialize(root, index_path, cfg_path)
        self.assertEqual(read(root / "experiment.json")["pass_policy"], "occ_ready")

        batch = root / "b01"
        samples = [ledger.Sample("workplace", cid, 1) for cid in ids]
        eff = {
            s: _fake_decision_row(batch, s, tracks[s.case], tokens=100)
            for s in samples
        }
        by_h = {eff[s]["projection_sha256"]: tracks[s.case] for s in samples}
        freeze(batch / "evaluation.json", dict(rows=len(samples)))

        seen_by_pr = []

        def fake_pr_screen(folder, version, ordered, *, offline=False):
            seen_by_pr.extend(e[1].case for e in ordered)
            decs = [
                dict(
                    sample_sha256=r["sample_sha256"],
                    projection_sha256=r["projection_sha256"],
                    action="KEEP",
                    votes={},
                    tokens=r["k3"]["supervision_tokens"],
                )
                for _, _, r in ordered
            ]
            freeze(folder / "decisions.json", decs)
            freeze(folder / "decisions.sha256", sha(encoded(decs)))
            rep = dict(eligible=len(ordered), kept=len(ordered), dropped=0)
            return list(ordered), rep

        flagged_seen = []

        def fake_quality_judge(flagged_jobs, judge_dir, judge_cfg, *, offline=False):
            out = {}
            for a, ctx, *_ in flagged_jobs:
                flagged_seen.append((a["id"], ctx["checks"]))
                out[a["id"]] = dict(
                    id=a["id"],
                    action="DROP",
                    reasons=["reasoning_loop"],
                    source="judge",
                )
            return out

        def fake_fetcher(refs):
            return [_project_for_fetcher(by_h[h]) for h, _ in refs]

        def fake_verify(path, digest):
            lines = [json.loads(x) for x in path.read_bytes().splitlines()]
            return dict(
                rows=len(lines),
                supervision_tokens=sum(x["k3"]["supervision_tokens"] for x in lines),
                sha256=digest,
            )

        with (
            patch.object(ledger, "manifest", return_value={s: {} for s in samples}),
            patch.object(decisions, "effective", return_value=eff),
            patch("core.trajectories.verify_index"),
            patch.object(occ_gate, "remote_project", side_effect=fake_fetcher),
            patch.object(post_rollout, "screen", side_effect=fake_pr_screen),
            patch(
                "training.occ_gate.verdict.screen",
                side_effect=lambda jobs, folder, cfg, **kw: (
                    fake_quality_judge(jobs, folder, cfg),
                    {},
                ),
            ),
            patch("training.verify_index", side_effect=fake_verify),
        ):
            summary = campaign.deliver(root)

        # Deterministic structural gate ran BEFORE post-rollout: only q_clean and q_reasoning_loop reached post-rollout!
        self.assertEqual(seen_by_pr, ["q_clean", "q_reasoning_loop"])
        self.assertEqual(summary["occ_structural"]["eligible"], 5)
        self.assertEqual(summary["occ_structural"]["dropped"], 3)
        self.assertEqual(summary["occ_structural"]["dropped_tokens"], 300)

        # Upstream traj-filter flagged q_reasoning_loop and judge dropped it!
        self.assertEqual(len(flagged_seen), 1)
        self.assertIn("thinking_verbatim_line_loop", flagged_seen[0][1])
        self.assertEqual(summary["occ_quality"]["flagged"], 1)
        self.assertEqual(summary["occ_quality"]["dropped"], 1)
        self.assertEqual(summary["occ_quality"]["dropped_tokens"], 100)

        # Final supervision budget reflects ONLY the 1 OCC-ready clean track!
        self.assertEqual(summary["rows"], 1)
        self.assertEqual(summary["supervision_tokens"], 100)

    def test_native_occ_ready_retries_all_four_bad_classes_in_round_2(self):
        root = self.base / "nat-occ"
        build_data = encoded(dict(run="b1", image="img@sha256:" + "a" * 64))
        write(root / "build.json", build_data)
        tracks = self._build_five_tracks()
        ids = list(tracks)
        index_doc = dict(
            sources=dict(active="a", blacklist="b"),
            rows=[
                dict(dataset="workplace", item="workplace", id=cid, material_sha256="1" * 64)
                for cid in ids
            ],
        )
        index_path = self.base / "nat.index.json"
        write(index_path, encoded(index_doc))
        cfg = dict(
            name="nat-occ",
            purpose="native",
            source_manifest_sha256="9" * 64,
            index_sha256=sha(index_path.read_bytes()),
            max_attempts=4,
            # Omit pass_policy to verify default is "occ_ready"!
            commit="a" * 40,
            reuse_build_sha256=sha(build_data),
            direct_dispatch=True,
            independent_tool_runs=True,
            order=["workplace"],
            training=["workplace"],
            control="student",
            teachers=dict(
                student=dict(
                    provider=dict(
                        service="ds_flash_1214_gateway_rollout",
                        model="deepseek-v4.1-flash-1214",
                        quota="ds_flash_1214_gateway",
                        thinking_level="max",
                    )
                )
            ),
            judge=dict(
                service="ds_flash_1214_gateway",
                model="deepseek-v4.1-flash-1214",
                quota="ds_flash_1214_gateway",
            ),
            scoring=dict(require_complete=True),
            solve_timeout_sec=10800,
            limits=dict(
                slots=64,
                service_slots=96,
                verification_slots=8,
                judge_workers=8,
                sandbox_slots=72,
            ),
        )
        cfg_path = self.base / "nat.cfg.json"
        write(cfg_path, encoded(cfg))

        def fake_check_index(idx):
            return {"workplace": {r["id"]: r for r in idx["rows"]}}

        with (
            patch.object(assets, "check_index", side_effect=fake_check_index),
            patch.object(assets, "jobs_for", return_value=[]),
        ):
            init = native.initialize(root, index_path, cfg_path)
            self.assertEqual(init["pass_policy"], "occ_ready")
            self.assertEqual(init["max_attempts"], 4)
            r1 = native.prepare_round(root, 1)
            self.assertEqual(r1["pass_policy"], "occ_ready")

            r1_dir = native.round_dir(root, 1)
            r1_batch = r1_dir / f"{r1_dir.name}-main"
            samples = [ledger.Sample("workplace", cid, 1) for cid in ids]
            eff = {
                s: _fake_decision_row(r1_batch, s, tracks[s.case], tokens=100)
                for s in samples
            }
            by_h = {eff[s]["projection_sha256"]: tracks[s.case] for s in samples}
            freeze(r1_batch / "evaluation.json", dict(rows=len(samples)))

            def fake_pr_screen(folder, version, ordered, *, offline=False):
                decs = [
                    dict(
                        sample_sha256=r["sample_sha256"],
                        projection_sha256=r["projection_sha256"],
                        action="KEEP",
                        votes={},
                        tokens=r["k3"]["supervision_tokens"],
                    )
                    for _, _, r in ordered
                ]
                freeze(folder / "decisions.json", decs)
                freeze(folder / "decisions.sha256", sha(encoded(decs)))
                return list(ordered), dict(eligible=len(ordered), kept=len(ordered), dropped=0)

            def fake_verdict_screen(jobs, folder, judge_cfg, **kw):
                return {
                    a["id"]: dict(
                        id=a["id"],
                        action="DROP",
                        reasons=["reasoning_loop"],
                        source="judge",
                    )
                    for a, *_ in jobs
                }, {}

            def fake_verify(path, digest):
                lines = [json.loads(x) for x in path.read_bytes().splitlines()]
                return dict(
                    rows=len(lines),
                    supervision_tokens=sum(x["k3"]["supervision_tokens"] for x in lines),
                    sha256=digest,
                )

            with (
                patch.object(ledger, "manifest", return_value={s: {} for s in samples}),
                patch.object(decisions, "effective", return_value=eff),
                patch("core.trajectories.verify_index"),
                patch.object(
                    occ_gate,
                    "remote_project",
                    side_effect=lambda refs: [_project_for_fetcher(by_h[h]) for h, _ in refs],
                ),
                patch.object(post_rollout, "screen", side_effect=fake_pr_screen),
                patch("training.occ_gate.verdict.screen", side_effect=fake_verdict_screen),
                patch("training.verify_index", side_effect=fake_verify),
            ):
                r1_summary = campaign.deliver(r1_dir)
                self.assertEqual(r1_summary["rows"], 1)
                passed, failed, out_summary = native.round_outcomes(root, 1)
                self.assertEqual(list(passed.keys()), [("workplace", "q_clean")])
                self.assertEqual(
                    failed,
                    {
                        ("workplace", "q_bad_tool_name"),
                        ("workplace", "q_bad_tool_arg"),
                        ("workplace", "q_think_leak"),
                        ("workplace", "q_reasoning_loop"),
                    },
                )
                self.assertEqual(out_summary["passed"], 1)
                self.assertEqual(out_summary["failed"], 4)

                # Round 2 automatically receives all 4 bad-track queries for retry!
                r2 = native.prepare_round(root, 2)
                self.assertEqual(r2["rows"], 4)
                r2_idx = read(self.private / "campaigns" / r2["dir"] / "index.json")
                self.assertEqual(
                    [r["id"] for r in r2_idx["rows"]],
                    ["q_bad_tool_name", "q_bad_tool_arg", "q_think_leak", "q_reasoning_loop"],
                )


class StabilityHardeningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_unaccepted_submit_404_bounded_retry_and_holds(self):
        rid = str(uuid.uuid4())
        c = dict(owner="o", tenant="t", commit="a" * 40, image="img", revision="rev")
        rec = dict(
            run_id=rid,
            experiment=self.root.name,
            kind="answer",
            ids=["c1"],
            inputs=dict(c1=dict(sample=dict(dataset="tatqa", case="q1", index=1))),
            payload_sha256=sha(b"{}"),
            **c,
        )
        folder = self.root / "runs" / rid
        freeze(folder / "receipt.json", rec)
        freeze(folder / "submit-01.json", dict(at="t0", accepted=False, exit=1, http=500))

        class FakeQuota:
            def paused(self):
                return False

        # Case 1: Platform actually accepted the run -> verified, no duplicate submit.
        with (
            patch.object(abra, "check_unaccepted", return_value=("exists", {"runId": rid})),
            patch.object(abra, "send") as send,
        ):
            self.assertEqual(
                controller.recover_unaccepted(self.root, c, rec, b"{}", FakeQuota()),
                "exists",
            )
            send.assert_not_called()

        # Case 2: Confirmed 404 -> retries under same original UUID, bounded to max_retries=2.
        def fake_send_fail(root, r, data, q):
            self.assertEqual(r["run_id"], rid)
            n = len(abra.submit_history(root, rid)) + 1
            freeze(
                folder / f"submit-{n:02d}.json",
                dict(at=f"t{n}", accepted=False, exit=1),
            )
            return False

        with (
            patch.object(abra, "check_unaccepted", return_value=("absent", None)),
            patch.object(abra, "send", side_effect=fake_send_fail) as send,
        ):
            # Attempt 2 (retry 1)
            self.assertEqual(
                controller.recover_unaccepted(self.root, c, rec, b"{}", FakeQuota()),
                "retry",
            )
            # Attempt 3 (retry 2)
            self.assertEqual(
                controller.recover_unaccepted(self.root, c, rec, b"{}", FakeQuota()),
                "retry",
            )
            self.assertEqual(send.call_count, 2)
            # Exhausted (>2 retries) -> explicit hold!
            outcome = controller.recover_unaccepted(self.root, c, rec, b"{}", FakeQuota())
            self.assertEqual(outcome[0], "hold")
            self.assertEqual(outcome[1]["reason"], "unaccepted_submit_exhausted")
            self.assertEqual(send.call_count, 2)

        # Case 3: HTTP 413 escalates immediately to hold without futile retry.
        rid2 = str(uuid.uuid4())
        rec2 = dict(rec, run_id=rid2)
        f2 = self.root / "runs" / rid2
        freeze(f2 / "receipt.json", rec2)
        freeze(f2 / "submit-01.json", dict(at="t0", accepted=False, exit=1, http=413))
        with (
            patch.object(abra, "check_unaccepted", return_value=("absent", None)),
            patch.object(abra, "send") as send,
        ):
            outcome = controller.recover_unaccepted(self.root, c, rec2, b"{}", FakeQuota())
            self.assertEqual(outcome[0], "hold")
            self.assertEqual(outcome[1]["reason"], "http_413_payload_too_large")
            send.assert_not_called()

        # Case 4: Non-404 status error escalates cleanly to hold.
        with patch.object(
            abra, "check_unaccepted", return_value=("error", {"error": "TimeoutError"})
        ):
            outcome = controller.recover_unaccepted(self.root, c, rec2, b"{}", FakeQuota())
            self.assertEqual(outcome[0], "hold")
            self.assertEqual(outcome[1]["reason"], "unaccepted_submit_status_error")

    def test_generic_large_attachment_chunking_and_in_guest_sha256(self):
        # Verify mode chunking (e.g. contests input.gz)
        payload = bytes(range(256)) * 400  # 102,400 bytes
        data = {"input.gz": payload, "runner.py": b"print('ok')"}
        spec = dict(
            command="test -f /tests/input.gz",
            files={
                k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()
            },
        )
        packed_data, packed_spec = transport.pack_verification_files(
            data, spec, threshold=40_000, part_size=35_000
        )
        self.assertNotIn("input.gz", packed_data)
        chunk_keys = [k for k in packed_data if k.startswith("_chunk_")]
        self.assertEqual(len(chunk_keys), 3)
        self.assertEqual(set(packed_data), set(packed_spec["files"]))

        # Execute the generated reassembly command in a temp dir (remapping /tests -> tmp).
        work = self.root / "tests_dir"
        work.mkdir()
        for k, v in packed_data.items():
            (work / k).write_bytes(v)
        cmd = packed_spec["command"].replace("/tests/", str(work) + "/")
        subprocess.run(["bash", "-c", cmd], check=True)
        self.assertEqual((work / "input.gz").read_bytes(), payload)
        self.assertTrue(all(not (work / k).exists() for k in chunk_keys))

        # Corrupt one chunk -> SHA-256 verification fails with exit code 73!
        (work / "input.gz").unlink()
        for k, v in packed_data.items():
            (work / k).write_bytes(v)
        (work / chunk_keys[0]).write_bytes(b"corrupted" + packed_data[chunk_keys[0]][9:])
        proc = subprocess.run(["bash", "-c", cmd])
        self.assertEqual(proc.returncode, 73)
        self.assertFalse((work / "input.gz").exists())

        # Solve mode guest.mounts chunking (e.g. openthoughts seeds.json)
        seeds = b'{"k":"' + b"x" * 90_000 + b'"}'
        files = {
            "seeds.json": seeds,
            "bridge.py": b"print('init')",
            "tools.json": b"[]",
            "instruction.md": b"Solve",
            "system_prompt.md": b"",
        }
        solve_spec = dict(
            mode="solve",
            execution_env="dind",
            allow_internet=False,
            image="img@sha256:" + "0" * 64,
            prompt_sha256=sha(files["instruction.md"]),
            system_prompt_sha256=sha(b""),
            guest=dict(
                mounts={
                    "seeds.json": dict(name="seeds.json", mode="400", sha256=sha(seeds)),
                    "bridge.py": dict(
                        name="bridge.py", mode="400", sha256=sha(files["bridge.py"])
                    ),
                },
                custom_tools=dict(
                    file="tools.json",
                    sha256=sha(b"[]"),
                    init="test -f /tmp/abra-guest/seeds.json",
                    invoke="python3 /tmp/abra-guest/bridge.py",
                ),
            ),
        )
        p_files, p_spec = transport.pack_guest_mounts(
            files, solve_spec, threshold=40_000, part_size=35_000
        )
        p_files["task_spec.json"] = encoded(p_spec)
        validate_material(p_files, p_spec, "dind")
        self.assertLessEqual(len(p_files), 10)
        guest_dir = self.root / "guest_dir"
        guest_dir.mkdir()
        for k, v in p_files.items():
            if k in p_spec["guest"]["mounts"]:
                (guest_dir / k).write_bytes(v)
        init_cmd = p_spec["guest"]["custom_tools"]["init"].replace(
            "/tmp/abra-guest/", str(guest_dir) + "/"
        )
        subprocess.run(["bash", "-c", init_cmd], check=True)
        self.assertEqual((guest_dir / "seeds.json").read_bytes(), seeds)
        self.assertEqual((guest_dir / "seeds.json").stat().st_mode & 0o777, 0o400)

    def test_multi_if_langdetect_thread_lock_serializes_concurrent_scoring(self):
        from benchmarks import multi_if

        active = 0
        peak = 0
        probe_lock = threading.Lock()

        def fake_check(payload):
            nonlocal active, peak
            with probe_lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.02)
            with probe_lock:
                active -= 1
            return {"follow_instruction_list": [True]}

        ref = dict(
            turns=["hello"],
            checks=[dict(instructions=["language:response_language"], arguments=[{}])],
        )
        lock_cfg = dict(checker_revision="rev", archive_sha256="sha")
        with patch.object(multi_if, "evaluator", return_value=fake_check):
            with ThreadPoolExecutor(6) as pool:
                results = list(
                    pool.map(
                        lambda _: multi_if.score_answer(
                            None, lock_cfg, ref, json.dumps(["hi"])
                        ),
                        range(6),
                    )
                )
        self.assertEqual(peak, 1)
        self.assertTrue(all(r["score"] == 1 for r in results))

    def test_post_rollout_focus_explicit_n_and_review_unresolved_isolation(self):
        # Lossless explicit 'N' normalization preserving all K/C/V labels.
        self.assertEqual(
            post_rollout.labels("focus", '{"1":"K","2":"N","8":"C","12":"V"}'),
            "KN" + "N" * 5 + "CNNNV",
        )
        with self.assertRaises(ValueError):
            post_rollout.labels("focus", '{"1":"G"}')

        # 3x exhausted attempts isolate cleanly into REVIEW_UNRESOLVED (action=DROP, never training).
        folder = self.root / "pr"
        judge = {"service": "mock", "model": "deepseek-v4.1-flash-1214", "quota": "q"}
        version = post_rollout.policy(judge)
        row = dict(
            sample_sha256="a" * 64,
            projection_sha256="b" * 64,
            teacher={"model": "t"},
            item="demo",
            identity={"run": "r1"},
        )
        features = dict(
            meta=35,
            projection="b" * 64,
            credential=None,
            all_unseen_404=[],
            views=dict.fromkeys(post_rollout.PROMPTS, ["grader"] * 12),
        )
        body_digest = sha(post_rollout.request(judge["model"], "a", ["grader"] * 12))
        for i in range(3):
            freeze(
                folder / "attempts" / f"u{i}.start",
                dict(time=i, mode="a", request=body_digest),
            )
            freeze(folder / "attempts" / f"u{i}.end", dict(status="invalid"))

        with patch.object(post_rollout, "fetch") as fetch:
            result = post_rollout.decide(folder, version, row, features, offline=False)
            fetch.assert_not_called()
        self.assertEqual(result["reasons"], ["REVIEW_UNRESOLVED"])
        self.assertTrue((folder / "unresolved" / ("a" * 64 + ".json")).is_file())
        # Offline replay reproduces identical REVIEW_UNRESOLVED isolation.
        offline_res = post_rollout.decide(folder, version, row, features, offline=True)
        self.assertEqual(offline_res["reasons"], ["REVIEW_UNRESOLVED"])

    def test_unverified_source_and_sse_error_turn_safety(self):
        # Mid-stream SSE stopReason="error" turn is flagged by reader.project and rejected by select + segments.split.
        bad_rows = _make_journal(use_tool=False, sse_error_before=True)
        ms, tools, trace = reader.project(bad_rows)
        self.assertEqual(trace["error_turns"], 1)
        row = dict(
            complete=True,
            score=1,
            archive_verified=True,
            replay_verified=True,
            trace=dict(
                turns=trace["turns"],
                missing=0,
                normal_missing=0,
                redacted=0,
                thinking_mismatch=0,
                unpaired=0,
                error_turns=trace["error_turns"],
            ),
            k3=dict(
                assistant_turns=trace["turns"],
                missing_thinking_turns=0,
                redacted=0,
                full_tokens=100,
            ),
        )
        self.assertFalse(decisions.select(row)["complete"])
        with self.assertRaisesRegex(ValueError, "corrupted_error_turn"):
            segments.split(bad_rows, ms, tools, trace)
        gate_res = occ_gate.check_structural_track(bad_rows)
        self.assertFalse(gate_res["ok"])
        self.assertIn("OCC_STRUCTURAL:error_turns", gate_res["reasons"])

        # Clean track has zero error_turns keys in trace.
        clean_rows = _make_journal(use_tool=False, sse_error_before=False)
        _, _, clean_trace = reader.project(clean_rows)
        self.assertNotIn("error_turns", clean_trace)

        # decisions.assess safely isolates source["verified"] == False without crashing reader.py:114!
        batch = self.root / "b_unverified"
        s = ledger.Sample("deepmath", "q1", 1)
        freeze(batch / "config.json", dict(service="svc", model="m"))
        freeze(batch / "manifest.sha256", "msha")
        freeze(batch / "schedule.json", dict(units=dict(deepmath=dict(dataset="deepmath", ids=["q1"]))))
        freeze(
            batch / s.path / "answer.json",
            dict(
                sample=vars(s),
                identity=dict(run="r1", session="s1", task="t1"),
                termination="stop",
                artifacts=dict(
                    archive_sha256="a" * 64,
                    source=dict(verified=False, path="/tmp/x", session="s1", task="t1"),
                ),
            ),
        )
        with (
            patch("backends.analysis_host.configure"),
            patch.object(ledger, "manifest", return_value={s: {}}),
            patch("training.measure") as measure_mock,
        ):
            out = decisions.assess(batch, batch / "checks", {"deepmath"})
            measure_mock.assert_not_called()
        self.assertEqual(out[s]["state"], "audited_pending")
        self.assertEqual(out[s]["review"]["issue"], "unverified_source")
        self.assertFalse(out[s]["selected"])

    def test_native_r2_reuses_r1_bindings_and_nested_tmax_reused_json(self):
        private = self.root / "private"
        r1 = self.root / "nat-r01"
        r2 = self.root / "nat-r02"
        freeze(r1 / "experiment.json", dict(config=dict(purpose="native")))
        freeze(r2 / "experiment.json", dict(config=dict(purpose="native")))

        h_plain = "1" * 64
        h_wrap_base = "2" * 64
        h_wrap_final = "3" * 64
        c_plain = sha(b"case-plain")
        c_tmax = sha(b"case-tmax")
        base_tag_plain = "sha-" + h_plain[:24]
        base_tag_tmax = "sha-" + h_wrap_base[:24]
        wrap_tag_tmax = "task-" + c_tmax[:24] + "-" + h_wrap_base[:12]

        job_plain_r1 = dict(
            group="swe_gym",
            repo="swe-gym",
            case_sha256=c_plain,
            image="docker.io/org/plain:latest",
            manifest_sha256="a" * 64,
        )
        job_tmax_r1 = dict(
            group="tmax",
            repo="tmax-v11",
            case_sha256=c_tmax,
            image="docker.io/org/tmax:latest",
            recipe="wrap-v1",
            manifest_sha256="a" * 64,
        )
        job_plain_r2 = dict(job_plain_r1, manifest_sha256="b" * 64)
        job_tmax_r2 = dict(job_tmax_r1, manifest_sha256="b" * 64)

        # Populate R1 verified bindings and mirror reused.json.
        r1_img = private / "campaigns" / r1.name / "images"
        for job, h_base, tag, digest in (
            (job_plain_r1, h_plain, base_tag_plain, "sha256:" + h_plain),
            (job_tmax_r1, h_wrap_base, wrap_tag_tmax, "sha256:" + h_wrap_final),
        ):
            ident = assets.identity(job)
            loc = r1_img / "bindings" / job["group"] / job["case_sha256"]
            freeze(
                loc / "source.json",
                dict(ident, dev=dict(platform="linux/amd64", manifest=dict(sha256=h_base))),
            )
            freeze(
                loc / "bound.json",
                dict(
                    ident,
                    at="t0",
                    image=dict(repo="spx-sandbox/" + job["repo"], tag=tag, digest=digest),
                ),
            )

        # Populate R2 before.json matching ACR tags.
        r2_jobs = [job_plain_r2, job_tmax_r2]
        r2_img = private / "campaigns" / r2.name / "images"
        before = dict(
            at="t1",
            jobs_sha256=sha(encoded(r2_jobs)),
            repos={
                "swe-gym": dict(
                    rid="rid-1", tags={base_tag_plain: "sha256:" + h_plain}
                ),
                "tmax-v11": dict(
                    rid="rid-2",
                    tags={
                        base_tag_tmax: "sha256:" + h_wrap_base,
                        wrap_tag_tmax: "sha256:" + h_wrap_final,
                    },
                ),
            },
            templates={},
            sandboxes={},
        )
        freeze(r2_img / "before.json", before)

        with (
            patch.object(campaign, "PRIVATE", private),
            patch.object(campaign, "job_list", return_value=r2_jobs),
        ):
            reused = native.reuse_prior_bindings(r2)
            self.assertEqual(
                reused, {("swe_gym", c_plain), ("tmax", c_tmax)}
            )
            # Both base and nested TMax reused.json exist and pass mirror.reconcile() cleanly!
            self.assertTrue(
                (r2_img / "mirror/swe-gym" / base_tag_plain / "reused.json").is_file()
            )
            self.assertTrue(
                (r2_img / "mirror/tmax-v11" / base_tag_tmax / "reused.json").is_file()
            )
            self.assertTrue(
                (
                    r2_img
                    / "mirror/tmax-v11"
                    / base_tag_tmax
                    / wrap_tag_tmax
                    / "reused.json"
                ).is_file()
            )
            report = mirror.reconcile(r2_img, r2_jobs, before)
            self.assertEqual(report["cloud_delete_calls"], 0)
            self.assertTrue(report["templates_unchanged"])
            self.assertEqual(report["repos"]["swe-gym"]["reused"], 1)
            self.assertEqual(report["repos"]["tmax-v11"]["reused"], 2)


if __name__ == "__main__":
    unittest.main()
