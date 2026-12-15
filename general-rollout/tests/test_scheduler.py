"""Synthetic capacity handoff, calibration, binding and restart controls."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core import allocation, campaign, scheduler
from core.files import encoded, freeze, read, sha, write
from core.units import CAPACITY


def protocol():
    cfg = dict(
        teachers=dict(
            teacher=dict(
                provider=dict(service="one", model="a", quota="one"),
                batches=[
                    dict(name="first", units=["a"], take=1),
                    dict(name="east", units=["a"], pilot="first"),
                    dict(name="west", units=["b"], pilot="first"),
                ],
            )
        ),
        order=["a", "b"],
        training=[],
        limits=dict(CAPACITY, service_slots=0),
        judge=dict(service="other", quota="two"),
        scheduler=dict(
            calibration=dict(sample=["first"]),
            steps=[16, 32, 64, 128],
            grants={
                n: dict(weight=w, verification_slots=v, judge_workers=j)
                for n, w, v, j in [
                    ("first", 1, 0, 0),
                    ("east", 3, 16, 6),
                    ("west", 1, 0, 10),
                ]
            },
        ),
    )
    index = dict(
        rows=[
            dict(item=k, dataset=k, id=str(i)) for k in cfg["order"] for i in range(180)
        ]
    )
    return dict(config=cfg, shards=campaign.plan(cfg, index))


def status(grant, held=0, waiting=80):
    return dict(
        planned=180,
        scored=0,
        quarantined=0,
        reserved=dict(answer=held),
        unknown=[],
        holds=[],
        idle_reason="readiness",
        quota_paused=False,
        shared_service=False,
        judge_reserved=0,
        tool_reserved=held,
        applied_capacity=grant,
        unit_status=dict(a=dict(waiting=waiting, state="approved", blocked=False)),
    )


class Scheduler(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.p = protocol()
        self.cfg = self.p["config"]
        self.rules = self.cfg["scheduler"]
        allocation.init(self.root, self.p["shards"], self.cfg["limits"])

    def test_weight_and_local_hold(self):
        running = {"west": {}, "east": {}}
        caps = scheduler.targets(self.p, running, 128)
        self.assertEqual((caps["east"]["slots"], caps["west"]["slots"]), (96, 32))
        self.rules["grants"]["east"].update(
            weight=1, judge_workers=2, verification_slots=7
        )
        caps = scheduler.targets(self.p, running, 128)
        self.assertEqual(
            caps["east"],
            dict(
                slots=64,
                verification_slots=7,
                judge_workers=2,
                service_slots=0,
                tool_slots=71,
                sandbox_slots=71,
            ),
        )
        running["east"] = status(caps["east"], 3)
        running["east"]["unit_status"]["a"]["blocked"] = True
        self.assertEqual(scheduler.targets(self.p, running, 128)["west"]["slots"], 125)

    def test_handoff_with_retained_and_crashed_controller(self):
        a = self.root / "east"
        running = ["east", "west"]
        scheduler.rebalance(self.root, self.p, [a.name], 128)
        old = allocation.acquire(a)
        self.assertEqual(old["slots"], 128)
        scheduler.rebalance(self.root, self.p, running, 16)
        self.assertEqual(
            read(self.root / "allocation.json")["west"]["target"]["slots"], 0
        )
        reduced = allocation.acquire(a)
        self.assertEqual(reduced["slots"], 12)
        scheduler.rebalance(self.root, self.p, running, 128)
        self.assertEqual(
            read(self.root / "allocation.json")["west"]["target"]["slots"], 0
        )
        # Even an acknowledged reduction does not transfer a live reservation.
        scheduler.rebalance(self.root, self.p, running, 16)
        allocation.acquire(a, status(reduced, held=18))
        self.assertEqual(
            scheduler.rebalance(self.root, self.p, running, 16)["slots"], 18
        )
        allocation.acquire(a, status(reduced, held=5))
        self.assertEqual(
            scheduler.rebalance(self.root, self.p, running, 16)["slots"], 16
        )
        self.assertEqual(
            read(self.root / "allocation.json")["west"]["target"]["slots"], 4
        )
        for rec in (self.root / "allocations.jsonl").read_text().splitlines():
            import json

            entry = json.loads(rec)
            self.assertEqual(entry["occupied"], allocation.totals(entry["batches"]))
            self.assertTrue(
                all(v <= self.cfg["limits"][k] for k, v in entry["occupied"].items())
            )

    def test_wrong_scope_wrong_campaign_and_jump(self):
        f = self.root / "first/accepted.json"
        proof = dict(
            accepted=True, scope=["east", "west"], campaign=sha(encoded(self.p))
        )
        freeze(f.parent / "report.json", {})
        for override in (dict(scope=["east"]), dict(campaign="other"), {}):
            record = dict(proof, **override)
            write(f, encoded(record), replace=True)
            checks = dict(sample=dict(shard="first", accepted=sha(f.read_bytes())))
            with patch.object(campaign, "accepted", return_value=record):
                if override:
                    with self.assertRaises(ValueError):
                        scheduler.verify(self.root, self.p, checks)
                else:
                    freeze(self.root / "checks/pilots.json", checks)
                    with patch.object(scheduler, "load", return_value=self.p):
                        with self.assertRaises(ValueError):
                            scheduler.scale(self.root, 32)
                        for n in [16, 16, 32, 0]:
                            self.assertEqual(scheduler.scale(self.root, n), n)
                        self.assertEqual(
                            [r["slots"] for r in read(self.root / "scale.json")],
                            [16, 32, 0],
                        )
                        write(f, encoded({}), replace=True)
                        with self.assertRaises(ValueError):
                            scheduler.scale(self.root, 16)

    def test_partial_binding_and_wrong_manifest(self):
        self.cfg["index_sha256"] = "batch"
        for n in ("east", "west"):
            self.p["shards"][n]["units"] = {"x": dict(dataset="tmax", ids=[n])}
        jobs = [
            dict(
                group="tmax",
                case_sha256=sha(n.encode()),
                repo="tmax-v11",
                manifest_sha256="batch",
            )
            for n in ("east", "west")
        ]
        deps = scheduler.dependencies(self.p, jobs)
        self.assertFalse(scheduler.bound(self.root, deps["west"]))
        folder = self.root / "tmax" / jobs[0]["case_sha256"]
        h = "b" * 64
        identity = dict(
            group="tmax",
            case_sha256=jobs[0]["case_sha256"],
            repo="tmax-v11",
            source_sha256=sha(b"docker.io/base"),
            manifest_sha256="batch",
            recipe=None,
        )
        jobs[0]["image"] = "base"
        freeze(
            folder / "source.json",
            dict(**identity, dev=dict(manifest=dict(sha256=h), platform="linux/amd64")),
        )
        freeze(
            folder / "bound.json",
            dict(
                **identity,
                image=dict(
                    repo="spx-sandbox/tmax-v11",
                    tag="sha-" + h[:24],
                    digest="sha256:" + h,
                ),
            ),
        )
        self.assertTrue(scheduler.bound(self.root, deps["east"]))
        self.assertFalse(scheduler.bound(self.root, deps["west"]))
        jobs[0]["manifest_sha256"] = "other"
        with self.assertRaises(ValueError):
            scheduler.dependencies(self.p, jobs)
        with self.assertRaises(ValueError):
            scheduler.bound(self.root, deps["east"])

    def test_bad_references_and_overcommit(self):
        scheduler.validate(self.cfg, self.p["shards"])
        for key, value in (
            ("steps", [16, 16]),
            ("calibration", dict(test=["west"])),
            ("grants", {}),
        ):
            with patch.dict(self.rules, {key: value}), self.assertRaises(ValueError):
                scheduler.validate(self.cfg, self.p["shards"])
        self.rules["grants"]["west"]["judge_workers"] = 11
        with self.assertRaises(ValueError):
            scheduler.validate(self.cfg, self.p["shards"])
