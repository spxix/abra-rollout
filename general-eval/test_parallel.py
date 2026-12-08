"""Concurrent controllers use independent capacity and never borrow unknown Runs."""

import concurrent.futures
import contextlib
import io
import runpy
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

from dispatch import external_runs, grading_workers


def controller(out, stack, workers=None):
    ns = runpy.run_path(str(Path(__file__).with_name("evaluate")))["tick"].__globals__
    config = dict(owner="user", tenant="tenant", image="image", commit="pin", slots=128)
    if workers is not None:
        config["grading_workers"] = workers
    ns["save"](out / "config.json", config)
    pool = concurrent.futures.ThreadPoolExecutor
    ns.update(
        out=out,
        private=out,
        c=config,
        quota=Mock(paused=lambda: False),
        rows={
            str(i): dict(benchmark="aa", files={"input": "hash"}) for i in range(144)
        },
        accepted_versions={"v"},
        schedule=dict(order=["aa"], validated={"aa": "tested"}),
        review=set(),
        poll=stack.enter_context(pool(1)),
        pool=stack.enter_context(pool(grading_workers(config))),
        jobs={},
        observe=Mock(),
        identity=Mock(return_value={}),
        submit=Mock(),
        summarize=Mock(return_value={}),
    )
    return ns


def record(ns, rid):
    folder = ns["out"] / "runs" / rid
    ids = list(ns["rows"])[:16]
    ns["save"](
        folder / "receipt.json",
        dict(
            **ns["c"],
            experiment=ns["out"].name,
            run_id=rid,
            identity="v",
            ids=ids,
            inputs={i: ns["rows"][i] for i in ids},
        ),
    )
    ns["save"](folder / "profile.json", {})


class Parallel(unittest.TestCase):
    def test_limits(self):
        self.assertEqual(grading_workers({}), 16)
        self.assertEqual(grading_workers({"grading_workers": 3}), 3)
        for value in (0, -1, True, 1.5, "8", None):
            with self.assertRaises(ValueError):
                grading_workers({"grading_workers": value})

    def test_two_full_queues_and_independent_grading(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.ExitStack() as stack,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            root = Path(tmp).resolve()
            pair = [controller(root / k, stack) for k in ("a", "b")]
            # Each controller has finished answers to grade and another 128 ready.
            barrier = threading.Barrier(32, timeout=10)
            for ns, rid in zip(pair, ("first", "second")):
                record(ns, rid)
                ns["collect_one"] = lambda *_: barrier.wait()

            def cli(action, *args):
                if action == "list":
                    return [
                        dict(runId=k, status="RUNNING") for k in ("first", "second")
                    ]
                return dict(
                    runId=args[0],
                    status="RUNNING",
                    progress=dict(
                        cases=[
                            dict(id=str(i), state="completed", stats={"tools": {}})
                            for i in range(16)
                        ]
                    ),
                )

            for ns in pair:
                ns["cli"] = cli
                ns["tick"](True)
                ns["submit"].assert_called_once_with(
                    [str(i) for i in range(16, 144)], {}
                )
            for ns in pair:
                self.assertEqual(len(ns["jobs"]), 16)
                for job in ns["jobs"].values():
                    job.result(timeout=12)

    def test_unknown_or_ambiguous_peer_blocks_only_submission(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.ExitStack() as stack,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            root = Path(tmp).resolve()
            a = controller(root / "a", stack, 2)
            b = controller(root / "b", stack)
            runs = [dict(runId="peer", status="RUNNING")]
            a["cli"] = lambda *_: runs
            a["tick"](True)
            a["submit"].assert_not_called()
            self.assertEqual(
                a["read"](a["out"] / "status.json")["blocked_by"], "external"
            )
            record(b, "peer")
            a["tick"](True)
            self.assertEqual(a["submit"].call_count, 1)
            record(controller(root / "duplicate", stack), "peer")
            self.assertEqual(external_runs(a["out"], a["c"], {}, runs), ({}, ["peer"]))


class SharedCache(unittest.TestCase):
    def test_simultaneous_first_download(self):
        import hashlib

        material = runpy.run_path(str(Path(__file__).parent / "setup/sources.py"))[
            "material"
        ]
        data = b"same publisher file"
        digest = hashlib.sha256(data).hexdigest()
        barrier = threading.Barrier(2, timeout=5)

        def load():
            barrier.wait()
            return data

        with (
            tempfile.TemporaryDirectory() as folder,
            concurrent.futures.ThreadPoolExecutor(2) as pool,
        ):
            path = Path(folder) / "cache" / "source"
            jobs = [pool.submit(material, path, digest, load) for _ in range(2)]
            for job in jobs:
                job.result()
            self.assertEqual(path.read_bytes(), data)
            with self.assertRaises(ValueError):
                material(path, "wrong digest", load)


class SandboxBudgets(unittest.TestCase):
    def test_full_load_and_physical_budget(self):
        from dispatch import capacities, dispatch

        config = dict(slots=128, grading_workers=1)
        groups = [("aa", list(range(200)), True, False, 0)]
        pending = list(range(40))
        for cap, busy, held, answers, checks in [
            (None, 0, 0, 128, 16),
            (144, 128, 0, 0, 16),
            (144, 0, 16, 128, 0),
            (135, 0, 0, 128, 7),
            (128, 0, 0, 127, 1),
            (128, 126, 1, 1, 0),
            (128, 128, 1, 0, 0),
            (1, 0, 0, 0, 1),
        ]:
            limits = capacities(dict(config, sandbox_slots=cap))
            waves, graders = dispatch(groups, pending, limits, busy, held)
            self.assertEqual(
                (sum(len(ids) for _, ids in waves), len(graders)), (answers, checks)
            )
        self.assertEqual(capacities(config, 8), (8, 16, 144))
        self.assertEqual(capacities(dict(config, verification_slots=3)), (128, 3, 131))
        self.assertEqual(
            dispatch(groups, pending, capacities(config, 8), 128, 0), ([], pending[:16])
        )
        for key in ("slots", "verification_slots", "sandbox_slots"):
            for invalid in (False, 0, -1, 1.5, "2"):
                with self.assertRaises(ValueError):
                    capacities(dict(config, **{key: invalid}))

    def test_controller_full_load_quota_and_unknown_inventory(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.ExitStack() as stack,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            out = Path(tmp)
            ns = controller(out, stack, 1)
            record(ns, "answer")
            ns["collect_one"] = Mock()
            ns["cloud"] = Mock(return_value=dict(archive_sha256="digest"))
            inventory = []
            ns["cli"] = lambda op, *a: (
                inventory
                if op == "list"
                else dict(
                    runId=a[0],
                    status="RUNNING",
                    progress=dict(
                        cases=[
                            dict(id=str(i), state="completed", stats={"tools": {}})
                            for i in range(16)
                        ]
                    ),
                )
            )
            for i in range(16):
                ns["save"](
                    out / f"pending-verification/{i}.json",
                    dict(archive_sha256="digest"),
                )
            for paused, unknown, expected in [
                (False, False, (128, 16)),
                (True, False, (0, 16)),
                (False, True, (0, 0)),
            ]:
                ns["quota"].paused = lambda: paused
                inventory[:] = (
                    [dict(runId="foreign", status="RUNNING")] if unknown else []
                )
                ns["submit"].reset_mock()
                ns["tick"](True)
                status = ns["read"](out / "status.json")
                self.assertEqual(
                    (status["eligible"], status["verification_eligible"]), expected
                )
                self.assertEqual(status["capacity"], 144)
                self.assertEqual(status["verification_paused"], unknown)
                calls = ns["submit"].call_args_list
                self.assertEqual(
                    tuple(
                        sum(len(c.args[0]) for c in calls if len(c.args) == n)
                        for n in (2, 3)
                    ),
                    expected,
                )
