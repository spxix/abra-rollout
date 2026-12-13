"""Offline controls use synthetic data only."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import classify
import deepmath
import sample
from core import archive, campaign, ledger, progress, reconcile
from core.files import freeze, read, sha
from benchmarks._closed import score_answer


class BuildControls(unittest.TestCase):
    def test_threshold_and_exclusions(self):
        from types import SimpleNamespace
        import sys

        sys.path.insert(0, str(deepmath.OLD))
        block = SimpleNamespace(hits=lambda s: s.endswith("hit"), documents=set())

        def extract(d, text="calculate"):
            return deepmath.candidate(
                "train",
                "file",
                0,
                dict(question=text, final_answer="1", difficulty=d),
                block,
            )

        self.assertEqual(extract(2.5), "difficulty")
        self.assertEqual(extract(3, "hit"), "blacklist")
        self.assertEqual(
            [
                deepmath.band(extract(d)["difficulty"])
                for d in (3, 4.5, 5, 6.5, 7, 8.5, 10)
            ],
            list("3356789"),
        )
        from dedup import windows

        text = " ".join(map(str, range(13)))
        block.documents.update(windows(text))
        self.assertEqual(extract(7, text), "document")
        self.assertEqual(extract(6.5)["id"], extract(7)["id"])
        self.assertFalse(
            classify.reuse_allowed(
                dict(
                    source=deepmath.OLD_SOURCE,
                    judge=deepmath.JUDGE,
                    policy="1a5ce11f189d58a6c4d3d69ed7126167143d0a698c0bcd832f13ad43ade4f651",
                )
            )
        )
        self.assertEqual(sha(classify.rule.encode()), deepmath.POLICY)
        self.assertEqual(
            classify.parse(
                '["KEEP","CHOICE","RESTRICTED","UNRESOLVED","REFUSAL_TEMPLATE","LIVE_JUDGE"]',
                6,
            ).count("KEEP"),
            1,
        )
        self.assertEqual(classify.parse('["KEEP"]', 2), "audit")
        self.assertEqual(
            classify.parse('[{"label":"KEEP","label":"KEEP"}]', 1), "audit"
        )
        req = json.loads(classify.payload([("case", {"prompt": "calculate"})], False))
        self.assertEqual(
            json.loads(req["messages"][1]["content"]), [dict(prompt="calculate")]
        )
        self.assertEqual(req["reasoning_effort"], "none")

    def test_math(self):
        lock = dict(kind="deepmath")
        for x in (2, 3):
            self.assertEqual(
                score_answer(None, lock, dict(answer="2"), r"\boxed{" + str(x) + "}")[
                    "score"
                ],
                int(x == 2),
            )
        with self.assertRaises(RuntimeError):
            score_answer(None, lock, dict(answer=""), r"\boxed{2}")

    def test_plan(self):
        rows = [
            dict(
                dataset="vqa"
                if item in sample.VISION
                else "dr_tulu2"
                if item in sample.TOOLS[2:]
                else item,
                item=item,
                id=f"{item}-{i}",
            )
            for item, n in sample.SIZES.items()
            for i in range(n)
        ]
        index = dict(rows=rows)
        cfg = sample.config(index)
        shards = campaign.plan(cfg, index)
        members = [
            (s["dataset"], cid)
            for v in shards.values()
            for s in v["units"].values()
            for cid in s["ids"]
        ]
        self.assertEqual(len(members), 1000)
        self.assertEqual(set(members), {(r["dataset"], r["id"]) for r in rows})
        self.assertEqual(cfg["limits"]["service_slots"], 0)
        cfg["teachers"]["gemini"]["batches"][-1]["pilot"][-1] = "t14-text-1"
        with self.assertRaises(ValueError):
            campaign.plan(cfg, index)

    def test_advance(self):
        row = dict(
            complete=True,
            result=dict(score=0),
            identity=dict(task="task"),
            http=dict(answer=[{}]),
            archive_verified=True,
            replay_verified=True,
            k3=dict(full_tokens=4),
            trace=dict(calls=0, unpaired=0, turns=2),
        )
        tools = dict(require_tool=True)
        self.assertTrue(campaign.ready_for_approval({}, row))
        self.assertFalse(campaign.ready_for_approval(tools, row))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shard = dict(pilot=["p1", "p2"])
            p = root / "p2/accepted.json"
            freeze(p, {"accepted": True})
            with (
                patch.object(ledger, "manifest", return_value=["s"]),
                patch.object(campaign.decisions, "effective", return_value={"s": row}),
                patch.object(
                    campaign, "experiment", return_value={"shards": {"p1": tools}}
                ),
            ):
                self.assertEqual(campaign.pilot_path(root, shard), p)
                row["trace"]["calls"] = 1
                self.assertTrue(campaign.ready_for_approval(tools, row))
                with self.assertRaises(ValueError):
                    campaign.pilot_path(root, shard)
                row["trace"]["unpaired"] = 1
                self.assertFalse(campaign.ready_for_approval(tools, row))

    def test_release_then_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            s = ledger.Sample("deepmath", "fixture", 1)
            rid = str(uuid4())
            folder = root / "runs" / rid
            record = dict(sample=vars(s), backend="local")
            freeze(
                folder / "receipt.json",
                dict(
                    experiment=root.name,
                    kind="answer",
                    run_id=rid,
                    ids=["a"],
                    inputs=dict(a=record),
                ),
            )
            freeze(root / "manifest.sha256", "test")
            freeze(root / "proof.json", {"run": rid})
            e = dict(
                run=rid,
                id="a",
                infra_confirmed=True,
                no_valid_answer=True,
                failure="eviction",
                proof="proof.json",
                sha256=sha((root / "proof.json").read_bytes()),
            )
            freeze(root / "evidence.json", e)
            q = root / "quarantine" / s.path / "incident.json"
            freeze(
                q,
                dict(
                    sample=vars(s),
                    sequence=1,
                    after_scores=0,
                    incident=dict(key=["archive", rid + "/a", s.dataset]),
                ),
            )
            rows = {s: record}
            with (
                patch.object(ledger, "manifest", return_value=rows),
                patch.object(archive, "PRIVATE", root / "private"),
                patch.object(
                    reconcile.abra,
                    "cli",
                    return_value=dict(runId=rid, status="COMPLETED"),
                ),
            ):
                reconcile.release(root, root / "evidence.json")
                reconcile.release(root, root / "evidence.json")
                self.assertFalse(q.exists())
                self.assertEqual(read(folder / "a.quarantine.json")["sample"], vars(s))
                recs = reconcile.receipts(root)
                state = progress.Progress(
                    root,
                    rows,
                    dict(order=[s.dataset]),
                    recs,
                    reconcile.owners(root, recs, rows),
                )
                self.assertEqual(state.take(s.dataset, 1), [s])
                new = str(uuid4())
                recs[new] = dict(kind="answer", inputs=dict(a=record))
                used = reconcile.owners(root, recs, rows)
                self.assertEqual(used[("answer", s)], new)
                self.assertFalse(
                    progress.Progress(
                        root, rows, dict(order=[s.dataset]), recs, used
                    ).take(s.dataset, 1)
                )

    def test_stale_or_corrupt_index(self):
        from core import assets

        catalog = read(assets.CATALOG)
        sources = dict(
            active=catalog["audit_sha256"],
            blacklist=catalog["blacklist_sha256"],
            deepmath=catalog["sources"]["deepmath"],
        )
        legacy = read(deepmath.OLD / "active.json")
        self.assertNotEqual(
            legacy["pools"]["deepmath"]["sha256"],
            catalog["pools"]["deepmath"]["sha256"],
        )
        with self.assertRaises(ValueError):
            assets.check_index(
                dict(
                    sources=dict(
                        sources, active=deepmath.digest(deepmath.OLD / "active.json")
                    ),
                    rows=[],
                )
            )
        row = dict(
            dataset="deepmath",
            item="deepmath",
            id="fixture",
            material_sha256=sha(b"altered"),
        )
        with patch.object(assets, "records", return_value=[b'{"id":"fixture"}']):
            with self.assertRaises(ValueError):
                assets.check_index(dict(sources=sources, rows=[row]))

    def test_capacity_wait_and_member_order(self):
        from core import allocation

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cap = dict(allocation.ZERO, slots=2, sandbox_slots=2, tool_slots=2)
            allocation.init(root, ["text", "image"], cap)
            self.assertEqual(allocation.grant(root, {"text": cap}), cap)
            batch = root / "text"
            allocation.acquire(batch)
            allocation.grant(root, {"text": allocation.ZERO})
            with self.assertRaises(ValueError):
                allocation.grant(root, {"image": cap})
            allocation.acquire(
                batch,
                dict(
                    applied_capacity=cap,
                    reserved={"answer": 1},
                    judge_reserved=0,
                    tool_reserved=0,
                    shared_service=False,
                ),
            )
            with self.assertRaises(ValueError):
                allocation.grant(root, {"image": cap})
            allocation.acquire(
                batch,
                dict(
                    applied_capacity=allocation.ZERO,
                    reserved={},
                    judge_reserved=0,
                    tool_reserved=0,
                    shared_service=False,
                ),
                done=True,
            )
            self.assertEqual(allocation.grant(root, {"image": cap}), cap)

    def test_carbon_runtime(self):
        from backends.collect import wire_events

        data = dict(
            enabled=False,
            maxRetries=0,
            providerRetries=0,
            timeoutMs=7200000,
            httpIdleTimeoutMs=7200000,
        )
        event = wire_events(
            [dict(customType="abra.transport", data=dict(data, extra=True))]
        )
        self.assertEqual(event, [("abra.transport", data)])
        row = dict(
            teacher={"model": "google/gemini-4-carbon"}, trace={}, complete=False
        )
        self.assertFalse(campaign.ready_for_approval({}, dict(row, transport=[data])))
        for bad in (
            [],
            [dict(data, enabled=0)],
            [dict(data, providerRetries=1)],
            [dict(data, maxRetries=1)],
            [dict(data, httpIdleTimeoutMs=1800000)],
            [dict(data, timeoutMs=1800000)],
        ):
            with self.assertRaises(ValueError):
                campaign.ready_for_approval({}, dict(row, transport=bad))
