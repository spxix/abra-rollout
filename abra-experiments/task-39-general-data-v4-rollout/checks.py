"""Offline checks for input isolation and verified AbraLite builds."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import operate
from sources import HERE
from isolate import input_key, windows
from core import build


class Controls(unittest.TestCase):
    def test_exact_input(self):
        files = {"pages.json": "a"}
        original = input_key("Calculate 2 + 3", files)
        self.assertEqual(original, input_key("Calculate 2 + 3", dict(files)))
        self.assertNotEqual(original, input_key("Calculate 2 + 4", files))
        self.assertNotEqual(original, input_key("Calculate 2 + 3", {"pages.json": "b"}))

    def test_empty_scheduler(self):
        import share

        with TemporaryDirectory() as tmp, patch.object(share, "HERE", Path(tmp)):
            self.assertEqual(share.enrolled(), [])

    def test_review_grant_waits_for_release(self):
        import share
        import fcntl
        from core import allocation
        from core.files import freeze, read

        with TemporaryDirectory() as tmp, patch.object(share, "HERE", Path(tmp)):
            root = Path(tmp) / "t39-example"
            batch = root / (root.name + "-carbon")
            freeze(root / "offline.json", {"rows": 800})
            freeze(root / "admission.json", {})
            allocation.init(root, [batch.name], share.LIMITS)
            share.balance()
            before = allocation.acquire(batch)
            self.assertEqual(before["judge_workers"], 32)
            with (Path(tmp) / "balance/review.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.assertEqual(share.balance(), 0)
                target = read(root / "allocation.json")[batch.name]["target"]
                self.assertEqual(target["slots"], 256)
                self.assertEqual(target["judge_workers"], 16)

                def apply(grant, n):
                    return allocation.acquire(
                        batch,
                        {
                            "applied_capacity": grant,
                            "reserved": {},
                            "judge_reserved": n,
                            "shared_service": False,
                        },
                    )

                after = apply(before, 22)
                self.assertEqual(share.balance(), 0)
                apply(after, 14)
                self.assertEqual(share.balance(), 16)
                total = read(Path(tmp) / "balance/current.json")
                self.assertEqual(
                    sum(row["judge_workers"] for row in total.values()), 32
                )
            self.assertFalse(share.review_active())
            share.balance()
            self.assertEqual(
                read(root / "allocation.json")[batch.name]["target"], before
            )
            with self.assertRaises(FileNotFoundError), share.review_lease():
                self.fail("old scheduler admitted")
            freeze(Path(tmp) / "balance" / (root.name + ".scheduler"), share.SCHEDULER)
            with share.review_lease() as fds:
                self.assertEqual(len(fds), 1)
                self.assertTrue(share.review_active())
            self.assertFalse(share.review_active())

    def test_contamination(self):
        a = "a quick brown animal jumps over a wooden fence and hides under the nearest tree"
        self.assertFalse(set(windows(a)).isdisjoint(windows("Part 3. " + a.upper())))
        self.assertFalse(
            set(windows("甲乙丙丁戊己庚辛壬癸壹贰叁肆")).isdisjoint(
                windows("甲，乙丙丁戊己庚辛壬癸壹贰叁。")
            )
        )

    def test_reuse(self):
        dest = HERE.parent / "task-36-abralite-general/c3532280db"
        commit = "c3532280db9ecc7c5e259faed59a33feb907f58c"
        with TemporaryDirectory() as tmp:
            pin, actual, digest = operate.verified_pin(Path(tmp))
        self.assertEqual(pin, dest / "build.json")
        self.assertEqual(actual, commit)
        self.assertEqual(
            digest, "fe1e2fc4730cadf36687b9ad45e501f4e78445b0e710750aae76b83135820e15"
        )
        self.assertEqual(
            build.verified(dest, commit, "abralite"),
            "acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com/spx-sandbox/"
            "abralite@sha256:558c22f070bc854e92e84272fb98035384521d9096594d85d8a4c1f24617895c",
        )
        with self.assertRaises(ValueError):
            build.verified(dest, "0" * 40, "abralite")

    def test_receipt_drift(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pin = root / "build.json"
            pin.write_bytes(operate.PIN.read_bytes() + b"\n")
            (root / "evidence.json").write_bytes(
                operate.PIN.with_name("evidence.json").read_bytes()
            )
            with patch.object(operate, "PIN", pin), self.assertRaises(ValueError):
                operate.verified_pin(root)

    def test_frozen_collection_keeps_its_build(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pin = root / "build.json"
            commit = "a" * 40
            pin.write_text(json.dumps(dict(operate.read(operate.PIN), commit=commit)))
            digest = operate.sha(pin)
            (root / "collection.json").write_text(
                json.dumps(dict(commit=commit, reuse_build_sha256=digest))
            )
            self.assertEqual(operate.verified_pin(root), (pin, commit, digest))
            pin.write_bytes(operate.PIN.read_bytes())
            with self.assertRaises(ValueError):
                operate.verified_pin(root)


if __name__ == "__main__":
    unittest.main()
