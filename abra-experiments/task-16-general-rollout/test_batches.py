"""Synthetic controls for continuation, disjoint indices, and final acceptance."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import batches
from batches import series, encoded, freeze, sha
from core import timing, campaign
from core.files import write
import release
import retention


class Continuation(unittest.TestCase):
    def test_preflight_respects_campaign_scope(self):
        import launch

        with (
            TemporaryDirectory() as tmp,
            patch.object(launch.inventory, "scan") as scan,
        ):
            root = Path(tmp)
            self.assertIsNone(launch.in_flight(root, {})["active"])
            scan.assert_not_called()
            scan.return_value = [dict(runId="external")]
            self.assertEqual(
                launch.in_flight(root, dict(exclusive_account=True))["active"], 1
            )
            freeze(root / "preflight.json", dict(active=0))
            self.assertEqual(launch.in_flight(root, {})["scope"], "account")
            self.assertEqual(scan.call_count, 2)

    def test_independent_tags_require_evidence(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            stamp = "2026-12-16T00:00:00+00:00"
            freeze(folder / "bindings/g/x/bound.json", dict(at=stamp))
            before = dict(
                at="2026-12-15T23:59:00+00:00",
                repos=dict(repo=dict(rid="r", tags={})),
            )
            freeze(folder / "before.json", before)
            dest = folder / "mirror/repo/mine"
            freeze(dest / "receipt.json", dict(tag="mine"))
            freeze(dest / "publishing.json", {})
            freeze(dest / "published.json", dict(digest="sha256:a"))
            current = dict(
                at="2026-12-16T00:01:00+00:00",
                repos=dict(
                    repo=dict(rid="r", tags=dict(mine="sha256:a", new="sha256:b"))
                ),
            )
            stats = dict(
                before=sha(encoded(before)),
                after=sha(encoded(current)),
                repos=dict(repo=dict(created=1, retained=1, unowned=1)),
            )
            acr = Mock()
            tag = SimpleNamespace(
                code="success",
                tag="new",
                status="NORMAL",
                digest="b",
                image_create=int(
                    release.datetime.fromisoformat(stamp).timestamp() * 1000
                )
                + 1000,
            )
            acr.call.return_value = tag
            proof = release.external_tags(folder, current, stats, acr)
            self.assertEqual(proof["outside"]["repo"]["count"], 1)
            acr.call.assert_called_once_with("get_repo_tag", repo_id="r", tag="new")
            for key, value in (
                ("digest", "mismatch"),
                ("image_create", tag.image_create - 1000),
                ("tag", "mine"),
            ):
                with patch.object(tag, key, value), self.assertRaises(ValueError):
                    release.external_tags(folder, current, stats, acr)
            freeze(folder / "mirror/repo/new/receipt.json", dict(tag="new"))
            with self.assertRaises(ValueError):
                release.external_tags(folder, current, stats, acr)
            (folder / "mirror/repo/new/receipt.json").unlink()
            tag.image_create -= 2000
            for value in ("sha256:b", "changed"):
                prior = {"new": value}
                write(
                    dest / "receipt.json",
                    encoded(
                        dict(
                            tag="mine",
                            time=stamp,
                            tags_before=prior,
                            tags_sha256=sha(encoded(prior)),
                        )
                    ),
                    replace=True,
                )
                if value == "changed":
                    with self.assertRaises(ValueError):
                        release.external_tags(folder, current, stats, acr)
                else:
                    proof = release.external_tags(folder, current, stats, acr)
                    self.assertEqual(proof["outside"]["repo"]["in_writer_snapshots"], 1)

    def test_retention_denominators_and_missing(self):
        stats = retention.summarize(
            [
                ("x", False, "zero", (1, 2, None)),
                ("x", True, "pending", (1, None, 10)),
                ("x", True, "base_exclusion", (1, 3, 12)),
                ("x", True, "screen_exclusion", (1, 4, 30)),
                ("x", True, "retained", (1, 6, 50)),
            ]
        )
        self.assertEqual(stats["amount"]["complete"], [4, 13, 102])
        self.assertEqual(stats["amount"]["scored"], [4, 15, 92])
        self.assertEqual(stats["missing_rows"]["collected"], [0, 1, 1])
        self.assertEqual(stats["amount"]["pending"], [1, None, 10])
        self.assertEqual(stats["fraction_entering"]["retained"], [0.5, 0.6, 0.625])
        self.assertEqual(stats["fraction_collected"]["retained"], [0.2, 0.4, 50 / 102])
        empty = retention.summarize([])
        self.assertEqual(empty["fraction_entering"]["retained"], [None] * 3)
        self.assertEqual(empty["amount"]["retained"], [0] * 3)

    def test_boundaries_and_duplicated_prompt(self):
        self.assertEqual(batches.root_for(5).name, batches.NAMES[-1])
        for invalid in (0, 6, True, -1):
            with self.assertRaises(ValueError):
                batches.root_for(invalid)
        history = series.dimensions([])
        for i in range(2):
            row = dict(item="deepmath", fingerprint=str(i), prompt_sha256="repeated")
            if i:
                with self.assertRaises(ValueError):
                    series.extend(history, [row])
            else:
                series.extend(history, [row])

    def test_cap_limit_and_shortfall(self):
        self.assertEqual(
            series.apportion(dict(a=8, b=1, c=1), dict(a=2, b=10, c=10), 10)[1],
            dict(a=2, b=4, c=4),
        )
        with self.assertRaises(ValueError):
            series.apportion(dict(a=8, b=1), dict(a=2, b=3), 6)

    def test_no_implicit_scoring_switch(self):
        take = dict(zip(series.ITEMS, batches.FIRST, strict=True))
        cfg = batches.config("orchard", {}, take)
        self.assertEqual(cfg["scoring"]["deepcoder_compress_above"], 50_383_588)
        self.assertIs(cfg["scoring"]["arena_refusal_zero"], True)
        self.assertEqual(
            list(series.targets(take)["deepmath"].values()), [17, 22, 28, 28, 13, 3]
        )

    def test_unreached_limit(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            p = dict(
                config=dict(
                    limits=dict(slots=128), scheduler=dict(steps=[16, 32, 128])
                ),
                shards=dict(x=dict(units={})),
            )

            def stamp(i):
                return f"2026-12-15T00:00:{i:02d}+00:00"

            scale = [
                dict(
                    slots=n,
                    at=stamp(i),
                    campaign=sha(encoded(p)),
                    pilots=sha(encoded({})),
                )
                for i, n in [(1, 16), (2, 32)]
            ]
            freeze(root / "scale.json", scale)
            freeze(root / "checks/pilots.json", {})
            freeze(
                root / "x/runs/r/receipt.json", dict(kind="answer", prepared=stamp(4))
            )
            raw = b'{"at":"2026-12-15T00:00:00+00:00","occupied":{"slots":1}}\n'
            write(root / "allocations.jsonl", raw)
            schedule = dict(
                first=stamp(0),
                last=stamp(5),
                ledger=sha(raw),
                allocation_slot_seconds=dict(unallocated=635),
            )
            with (
                patch.object(campaign, "experiment", return_value=p),
                patch.object(campaign, "job_list", return_value=[]),
            ):
                result = timing.campaign_phases(root, schedule)
            self.assertEqual(
                result["stage_seconds"], dict(acceptance=1, **{"16": 1, "32": 3})
            )
            self.assertEqual(
                result["phase_seconds"], dict(acceptance=1, ramp=1, dispatch=2, tail=1)
            )

    def test_fifth_closeout_and_zero_new_kept(self):
        with TemporaryDirectory() as d:
            dest = Path(d)
            roots = [dest / str(i) for i in range(10)]
            info = {}
            old = dest / "history/checks/frozen.jsonl"
            write(old, b"original")
            for i, p in enumerate(roots):
                rows = [
                    dict(
                        item=series.ITEMS[k if k < 16 else 0],
                        fingerprint=f"{i}_{k}",
                        prompt_sha256=f"{i}_{k}",
                        image_sha256=f"{i}_{k}",
                        layer="5",
                    )
                    for k in range(1000)
                ]
                counts = Counter(z["item"] for z in rows)
                values = {k: [] for k in series.ITEMS}
                payload = b""
                if i < 5:
                    values[series.ITEMS[0]] = [5]
                    payload = (
                        encoded(
                            dict(
                                sample_sha256=rows[0]["fingerprint"],
                                item=rows[0]["item"],
                                sample=1,
                                k3=dict(full_tokens=10, supervision_tokens=5, images=0),
                                trace={},
                            )
                        ).replace(b"\n", b"")
                        + b"\n"
                    )
                path = p / "index"
                write(path, payload)
                n = int(i < 5)
                info[p.name] = dict(
                    rows=rows,
                    counts=counts,
                    values=values,
                    delivery="receipt",
                    screen="test",
                    info=dict(
                        campaign=p.name,
                        sha256=sha(payload),
                        path=str(path),
                        rows=n,
                        full_tokens=n * 10,
                        supervision_tokens=n * 5,
                        images=0,
                    ),
                )
                freeze(
                    p / "checks/metrics.json",
                    dict(
                        schedule={},
                        groups={k: dict(demonstrations={}) for k in series.ITEMS},
                    ),
                )
                freeze(p / "checks/config.json", dict(scheduler={}))
            freeze(
                roots[1] / "checks/draw.json",
                dict(items=dict(deepmath=dict(available=5000))),
            )
            with (
                patch.object(
                    release,
                    "prior_tools",
                    return_value=dict(
                        index=info["0"]["info"]["sha256"],
                        summary={k: {} for k in series.ITEMS},
                    ),
                ),
                patch.object(timing, "campaign_phases", return_value={}),
            ):
                for _ in range(2):
                    out = release.summarize_batches(info, roots[:5], roots[5:], dest, 5)
                    self.assertEqual(out["new"]["readback"]["rows"], 0)
                    self.assertEqual(out["cumulative"]["readback"]["rows"], 5)
                    self.assertEqual(set(out["capacity"]), set("56789"))
            self.assertEqual(old.read_bytes(), b"original")
            self.assertEqual(
                len((dest / "checks/new.jsonl").read_bytes().splitlines()), 5000
            )
            self.assertEqual(
                len((dest / "checks/frozen.jsonl").read_bytes().splitlines()), 10000
            )
