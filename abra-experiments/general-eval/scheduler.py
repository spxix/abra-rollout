"""Continuous, ordered dispatch over the frozen seven-benchmark contracts."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor
from contextlib import ExitStack
import json
import multiprocessing
import os
import re
from pathlib import Path
import signal
import sys
import tempfile
import time
import traceback

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "task-5-frontier-bench"
sys.path.insert(0, str(BASE))
import suite as s
from suite import (
    FC,
    ops,
    probe,
    recovery,
    templates,
    exports,
    read,
    save,
    now,
    sha,
)
from adapter import Runner
from dispatch import allocate, admission, Audit
import filtered, fc_archive, usage

DONE = set(s.DONE) | {"canceled"}


def math_grade(meta, private):
    return s.g1_collect.grade(
        meta,
        read(private / meta["benchmark"] / "answers" / (meta["id"] + ".json")),
        private,
    )


def query(record, cancellation=None):
    if cancellation is not None:
        rid = record["run_id"]
        result = probe.abra_json("status", rid, "--json")
        items = result.get("result") or []
        rows = {x["id"]: x for x in items}
        observed = {
            c: [x.get("state"), x.get("sessionId"), x.get("taskId")]
            for c, x in rows.items()
        }
        if (
            record["benchmark"] in FC
            or result.get("runId") != rid
            or result.get("status") != "CANCELED"
            or len(rows) != len(items)
            or set(rows) != set(record["case_ids"])
            or any(x.get("state") not in DONE for x in items)
            or cancellation["run_id"] != rid
            or cancellation["cases"] != observed
        ):
            raise ValueError("Cancellation evidence mismatch")
        for row in items:
            if row["state"] == "canceled":
                row["verified_cancellation"] = True
        return True, rows, False
    done, rows = recovery.status(record)
    if not set(rows) <= set(record["case_ids"]):
        raise ValueError("Foreign case in Run")
    rejected = False
    if done and not any(x.get("sessionId") for x in rows.values()):
        rejected = s.ci_rejection(
            record, probe.abra_json("status", record["run_id"], "--json")
        )
        if not rejected:
            raise ValueError("Unresolved pre-session failure")
    return done, rows, rejected


def validation_subset(runner, selection):
    if list(selection) != list(runner.ids) or set(selection) & FC:
        raise ValueError(
            "Validation requires the selected closed-book benchmarks in order"
        )
    for b, ids in selection.items():
        if not ids or ids != [c for c in runner.ids[b] if c in ids]:
            raise ValueError("Use distinct catalog cases in original order")
    runner.ids = selection
    runner.owner = {c: b for b, ids in selection.items() for c in ids}
    runner.identity["validation_cases"] = selection


def provider_block(row):
    if row.get("state") != "failed":
        return None
    failure = row.get("failure") or {}
    diagnostic = " ".join(
        str(value)
        for value in (row.get("error"), failure.get("code"), failure.get("type"))
    ).lower()
    if re.search(
        r"\b(insufficient_quota|quota_exceeded|quota (?:is )?exhausted)\b", diagnostic
    ):
        return "provider_quota_exhausted"
    if "this key is not enabled" in diagnostic:
        return "provider_disabled"
    return None


def quota_index(provider):
    # Only the private index links outputs sharing a credential. Public audit
    # records contain the decision token and never the credential fingerprint.
    return (
        probe.ROOT / ".private" / "evaluation-quota" / sha(provider["apiKey"].encode())
    )


def remember_quota(provider, decision):
    path = quota_index(provider)
    sources = read(path) if path.exists() else []
    if str(decision) not in sources:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            stream.write(s.encoded(sources + [str(decision)]))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(stream.name, path)


def reconcile_quota(runner, audit):
    path = quota_index(runner.provider)
    for source in read(path) if path.exists() else []:
        if Path(source).parent == audit.folder:
            continue
        item = read(Path(source))
        if item["status"] == "open":
            audit.record(
                "global",
                runner.service,
                "provider_quota_exhausted",
                PermissionError(),
                source_token=item["token"],
            )
            break


def verify_retry(folder, r, c):
    rid = r["run_id"]
    marker = folder / "retry" / rid / (c + ".json")
    if not marker.exists() or not read(marker).get("eligible"):
        return False
    if read(marker).get("reason") == "required_export_lost":
        proof = read(folder / "exports" / rid / (c + ".json"))
        return (
            proof["outcome"] == "lost"
            and proof["termination_http"] == 404
            and proof["run_id"] == rid
        )
    return (folder / "failures" / rid / (c + ".json")).exists()


def verify_identity(runner):
    probe.account()
    runtime = runner.runtime
    if "model_proof" in runner.identity:
        assert probe.image_identity(runtime["image"]) == runtime["oci"]
        assert runtime["oci"]["revision"] == runner.base["commit"]
        status = probe.abra_json("status", runtime["run_id"], "--json")
        assert status["runId"] == runtime["run_id"] and status["status"] == "COMPLETED"
        (row,) = status["result"]
        assert row["state"] == "completed" and row["image"] == runtime["image"]
        assert (row["sessionId"], row["taskId"]) == (
            runtime["session_id"],
            runtime["task_id"],
        )
        runner.profile(
            dict(run_id=runtime["run_id"], image=runtime["image"], fc_key_present=False)
        )
        if "fc_proof" in runner.identity:
            fc = runner.fc_runtime
            result = probe.abra_json("status", fc["run_id"], "--json")
            (row,) = result["result"]
            assert result["runId"] == fc["run_id"] and result["status"] == "COMPLETED"
            assert row["state"] == "completed" and row["image"] == runtime["image"]
            assert (row["sessionId"], row["taskId"]) == (
                fc["session_id"],
                fc["task_id"],
            )
            runner.profile(
                dict(run_id=fc["run_id"], image=runtime["image"], fc_key_present=True)
            )
        return
    smoke = read(s.RELEASE / "smoke/verified.json")
    assert probe.image_identity(runtime["image"]) == runtime["oci"]
    assert runtime["oci"]["revision"] == runner.base["commit"] == smoke["commit"]
    assert (
        smoke["image"] == runtime["image"]
        and smoke["passed"]
        and smoke["termination_http"] == 404
    )
    assert read(s.RELEASE / "drill/verified.json")["passed"]


def version_identity(out):
    files = [
        HERE / n
        for n in (
            "evaluate",
            "scheduler.py",
            "adapter.py",
            "model_config.py",
            "usage.py",
            "dispatch.py",
            "filtered.py",
            "fc_archive.py",
        )
    ]
    files.extend(
        Path(m.__file__)
        for m in (
            sys.modules["service"],
            sys.modules["runtime"],
            sys.modules["evidence"],
            sys.modules["archive_run"],
        )
    )
    hashes = {str(p.relative_to(probe.ROOT)): sha(p.read_bytes()) for p in files}
    old = out / "operations/decisions/content-filter.json"
    if old.exists():
        decision = read(old)
        assert sha((out / decision["entry"]).read_bytes()) == decision["sha256"]
        assert decision["manifest_sha256"] == sha(
            (out / "experiment.json").read_bytes()
        )
        hashes[decision["entry"]] = decision["sha256"]
    return dict(
        files=hashes, manifest_sha256=sha((out / "experiment.json").read_bytes())
    )


class Loop:
    def __init__(self, e):
        self.e = e
        self.out = e.out
        self.ids = e.ids
        self.owners = {c: e.out / b for c, b in e.owner.items()}
        self.fc = {c for c, b in e.owner.items() if b in FC}
        self.audit = Audit(ops.OPS / "audit")
        self.records = []
        self.by_run = {}
        self.paths = {}
        self.latest = {}
        self.count = Counter()
        self.states = {}
        self.unknown = set()
        self.rejected = set()
        self.profiled = set()
        self.ready = set(e.ids) - FC
        self.retired = set()
        self.summarized = set()
        self.grades = {}
        self.retry = set()
        self.exported = {}
        self.initialized = set()
        self.live = {}
        self.live_ok = not self.fc
        self.jobs = {}
        self.next_poll = {}
        self.drain = False
        self.last_report = 0
        self.next_usage = 0
        self.recent_grades = []
        self.last_plan = None
        self.fc_after = 0
        self.started = time.monotonic()
        self.groups = {}
        self.next_capture = {}
        self.next_export = {}
        self.archived = set()
        self.capture_split = set()
        self.accepted = set()
        self.query_failures = Counter()
        self.scored_checked = set()
        self.denials = {p.stem for p in (ops.OPS / "denials").glob("*.json")}
        self.last_live = 0
        self.fc_terminal = {}
        self.live_observed = 0
        self.capture_terminal = set()
        for i, r in enumerate(e.records(), 1):
            self.register(r, self.out / "runs" / f"{i:06d}")
        self.initial_runs = set(self.by_run)
        self.startup_pending = bool(self.initial_runs)
        for c, folder in self.owners.items():
            path = folder / "scores" / (c + ".json")
            if path.exists():
                assert c in self.latest and c not in self.retry
                self.grades[c] = read(path)
        for b in self.ids:
            folder = self.out / b
            if (folder / "summary.json").exists():
                assert set(self.ids[b]) <= self.grades.keys()
                self.summarized.add(b)
            if (
                b in FC
                and (folder / "templates.json").exists()
                and read(folder / "templates.json")["status"] == "retired"
            ):
                assert b in self.summarized
                self.retired.add(b)
        self.initial = len(self.grades)

    def register(self, r, path):
        rid = r["run_id"]
        b = r["benchmark"]
        assert rid not in self.by_run and read(path / "receipt.json") == r
        assert (
            r["commit"] == self.e.base["commit"]
            and r["model"] == self.e.model
            and r["image"] == self.e.runtime["image"]
        )
        assert r["service"] == self.e.service and set(r["inputs"]) == set(r["case_ids"])
        assert len(set(r["case_ids"])) == len(r["case_ids"])
        if (path / "accepted.json").exists():
            assert read(path / "accepted.json")["run_id"] == rid
            self.accepted.add(rid)
        self.records.append(r)
        self.by_run[rid] = r
        self.paths[rid] = path
        self.unknown.add(rid)
        for c in r["case_ids"]:
            assert self.e.owner[c] == b
            if c in self.latest:
                prev = self.latest[c]
                assert self.count[c] < 3 and c not in self.grades
                proof = self.paths[prev] / "ci-rejection.json"
                assert (
                    proof.exists() and read(proof).get("run_id") == prev
                ) or verify_retry(self.owners[c], self.by_run[prev], c)
            self.latest[c] = rid
            self.count[c] += 1
            self.retry.discard(c)
            self.initialized.discard(c)

    def row(self, c):
        return self.states.get(self.latest[c], (False, {}))[1].get(c, {})

    def identity(self, c):
        row = self.row(c)
        rid = self.latest[c]
        return dict(
            benchmark=self.e.owner[c],
            id=c,
            sample=1,
            attempt=self.count[c],
            run_id=rid,
            session_id=row.get("sessionId"),
            task_id=row.get("taskId"),
            evidence=str(self.paths[rid].relative_to(self.out) / "receipt.json"),
        )

    def hold(self, scope, key, stage, exc):
        info = self.identity(key) if scope == "case" else {}
        if key in self.by_run:
            info.update(
                run_id=key,
                benchmark=self.by_run[key]["benchmark"],
                evidence=str(self.paths[key].relative_to(self.out)),
            )
        if scope == "case":
            row = self.row(key)
            info["platform_state"] = row.get("state")
            classification = provider_block(row)
            if classification:
                info["classification"] = classification
            info["failure_code"] = (
                (row.get("failure") or {}).get("code")
                if (row.get("failure") or {}).get("code")
                in ("harness_error", "ci_request_failed")
                else None
            )
            info["diagnostic_sha256"] = sha(str(exc).encode())
            info["artifact"] = (
                str(
                    (
                        self.owners[key]
                        / "exports"
                        / self.latest[key]
                        / (key + ".json")
                    ).relative_to(self.out)
                )
                if stage == "export"
                else None
            )
        if scope == "case" and stage in ("score", "math"):
            frames = {f.name for f in traceback.extract_tb(exc.__traceback__)}
            if "judge" in frames:
                stage = "judge"
            elif "math_grader" in frames or stage == "math":
                stage = "math"
            info["archived"] = key in self.archived
        self.audit.record(scope, key, stage, exc, **info)

    def start(self, pool, kind, key, fn, *args):
        tag = (kind, key)
        if tag not in self.jobs:
            self.jobs[tag] = self.pools[pool].submit(fn, *args)

    def accept_state(self, rid, result):
        done, rows, rejected = result
        old = self.states.get(rid, (False, {}))[1]
        for c, x in old.items():
            y = rows.get(c, {})
            for field in ("sessionId", "taskId"):
                if x.get(field) and x[field] != y.get(field):
                    raise ValueError("Attempt identity changed")
            if x.get("state") in DONE and x["state"] != y.get("state"):
                raise ValueError("Terminal state changed")
        path = self.paths[rid]
        if rid not in self.accepted:
            if not (path / "accepted.json").exists():
                save(
                    path / "accepted.json", dict(run_id=rid, reconciled_at=now()), True
                )
            assert read(path / "accepted.json")["run_id"] == rid
            self.accepted.add(rid)
        if rejected:
            if not (path / "ci-rejection.json").exists():
                save(path / "ci-rejection.json", dict(run_id=rid, verified=True), True)
            self.rejected.add(rid)
        for c, row in rows.items():
            if c in self.fc and row.get("state") in DONE and self.latest[c] == rid:
                self.fc_terminal.setdefault((rid, c), time.monotonic())
        self.states[rid] = (done, rows)
        for c, row in rows.items():
            if self.latest[c] == rid and row.get("state") == "canceled":
                self.hold("case", c, "user_canceled", InterruptedError())
            reason = provider_block(row)
            if self.latest[c] != rid or not reason:
                continue
            token = sha((rid + "/" + c).encode())
            if token in self.denials:
                continue
            evidence = ops.OPS / "denials" / (token + ".json")
            decision = self.audit.record(
                "global",
                self.e.service,
                reason,
                PermissionError(),
                evidence=str(evidence.relative_to(self.out)),
            )
            if reason == "provider_quota_exhausted":
                remember_quota(
                    self.e.provider, self.audit.folder / (decision + ".json")
                )
            save(
                evidence,
                dict(
                    **self.identity(c),
                    observed_at=now(),
                    reason=reason,
                    diagnostic_sha256=sha(
                        str(row.get("error") or row.get("failure")).encode()
                    ),
                ),
                True,
            )
            self.denials.add(token)
            ops.event("provider_denial", id=c, run_id=rid)
        self.unknown.discard(rid)
        for stage in ("query", "send"):
            self.audit.resolve("run", rid, stage)
        self.query_failures.pop(rid, None)
        self.next_poll[rid] = time.monotonic() + 5

    def commit(self, c, result):
        r = self.by_run[self.latest[c]]
        row = self.row(c)
        self.e.commit_score(c, r, row, result, self.count[c])
        self.recent_grades.append(time.monotonic())
        self.grades[c] = read(self.owners[c] / "scores" / (c + ".json"))
        for item in list(self.audit.items.values()):
            if (
                item["scope"] == "case"
                and item["key"] == c
                and item["status"] == "replay_requested"
            ):
                self.audit.change(dict(item, status="scored_after_review", at=now()))

    def finish(self, kind, key, result):
        if kind == "usage":
            for flag, sid in result.items():
                stage = (
                    "provider_quota_exhausted" if flag == "quota" else "route_mismatch"
                )
                evidence = self.out / "operations" / "usage.json"
                if any(
                    v.get("session_id") == sid and v["stage"] == stage
                    for v in self.audit.items.values()
                ):
                    continue
                token = self.audit.record(
                    "global",
                    self.e.service,
                    stage,
                    PermissionError(),
                    session_id=sid,
                    evidence=str(evidence.relative_to(self.out)),
                )
                if flag == "quota":
                    remember_quota(
                        self.e.provider, self.audit.folder / (token + ".json")
                    )
        elif kind == "query":
            self.accept_state(key, result)
        elif kind == "send":
            self.accepted.add(key)
        elif kind == "profile":
            self.profiled.add(key)
        elif kind == "prepare":
            self.ready.add(key)
        elif kind == "summarize":
            self.summarized.add(key)
        elif kind == "retire":
            self.retired.add(key)
        elif kind == "live":
            if not set(result) <= self.latest.keys():
                raise ValueError("Foreign live instance")
            self.live = result
            self.live_ok = True
            self.live_observed = self.live_started
            self.last_live = time.monotonic()
            self.audit.resolve("pool", "fc", "live")
        elif kind == "export":
            if result == "pending":
                self.next_export[key] = time.monotonic() + 2
            else:
                assert result in ("lost", "verified")
                self.exported[self.latest[key], key] = result
        elif kind == "archive":
            self.archived.add(key)
        elif kind == "attest":
            self.allow_retry(key, "initialization")
        elif kind == "score" and result is None:
            self.start(
                "math", "math", key, math_grade, self.e.meta[key], self.e.private
            )
        elif kind in ("score", "math"):
            self.commit(key, result)
        elif kind == "capture" or kind == "capture_one":
            rid = key if kind == "capture" else self.latest[key]
            self.next_capture[key] = time.monotonic() + 8
            self.groups.pop(rid, None)
        elif kind == "settle":
            self.live_ok = False
        else:
            raise ValueError("Unknown job")

    def harvest(self):
        for (kind, key), job in list(self.jobs.items()):
            if kind == "reserve":
                continue
            if not job.done():
                continue
            del self.jobs[kind, key]
            try:
                result = job.result()
            except Exception as exc:
                if kind == "usage":
                    ops.event("usage_unavailable", reason=type(exc).__name__)
                elif kind in ("query", "send"):
                    self.unknown.add(key)
                    self.query_failures[key] += 1
                    self.next_poll[key] = time.monotonic() + min(
                        120, 5 * 2 ** min(self.query_failures[key], 5)
                    )
                    self.hold("run", key, kind, exc)
                elif kind == "profile":
                    self.hold(
                        "global"
                        if isinstance(exc, (AssertionError, KeyError, ValueError))
                        else "run",
                        key,
                        kind,
                        exc,
                    )
                elif kind == "live":
                    self.live_ok = False
                    self.last_live = time.monotonic()
                    self.hold("pool", "fc", kind, exc)
                elif kind == "capture":
                    self.capture_split.add(key)
                    ops.event("capture_split", run_id=key, reason=type(exc).__name__)
                elif kind in ("prepare", "summarize", "retire"):
                    self.hold("benchmark", key, kind, exc)
                else:
                    self.hold("case", key, kind, exc)
                continue
            try:
                self.finish(kind, key, result)
            except Exception as exc:
                if kind in ("score", "math", "attest", "export"):
                    self.hold(
                        "case",
                        key,
                        "commit" if kind in ("score", "math") else kind,
                        exc,
                    )
                    if isinstance(exc, AssertionError) and kind in ("score", "math"):
                        self.hold("global", key, "score_identity", exc)
                elif kind == "query":
                    self.unknown.add(key)
                    self.hold("global", key, "identity", exc)
                elif kind == "live":
                    self.live_ok = False
                    self.hold("global", "fc", "ownership", exc)
                else:
                    raise

    def allow_retry(self, c, reason):
        rid = self.latest[c]
        folder = self.owners[c]
        assert self.states[rid][0] and c not in self.live and c not in self.grades
        if self.count[c] >= 3:
            self.hold("case", c, "retry_exhausted", RuntimeError())
            path = folder / "excluded.json"
            items = read(path) if path.exists() else []
            if not any(x["id"] == c for x in items):
                save(
                    path,
                    items
                    + [dict(id=c, score=None, reason=reason, attempts=self.count[c])],
                )
            return
        if reason != "ci":
            marker = folder / "retry" / rid / (c + ".json")
            if not marker.exists():
                save(marker, dict(eligible=True, reason=reason), True)
            assert verify_retry(folder, self.by_run[rid], c)
        if c not in self.retry:
            ops.event("outer_retry_eligible", reason=reason, **self.identity(c))
        self.retry.add(c)

    def poll(self):
        clock = time.monotonic()
        if (
            "configuration" in self.e.identity
            and clock >= self.next_usage
            and ("usage", "provider") not in self.jobs
        ):
            rows = {
                r["sessionId"]: r.get("state") in DONE
                for _, items in self.states.values()
                for r in items.values()
                if r.get("sessionId")
            }
            route = self.e.model.get("extra_body", {}).get("provider", {})
            match = {}
            if isinstance(route, dict):
                if route.get("only"):
                    match["only"] = route["only"]
                if route.get("service_tier"):
                    match["tier"] = route["service_tier"]
            if rows:
                self.start(
                    "usage", "usage", "provider", usage.observe, ops.OPS, rows, match
                )
            self.next_usage = clock + 30
        if (
            self.fc
            and clock - self.last_live >= 4
            and not self.audit.keys("global", "ownership")
        ):
            if ("live", "fc") not in self.jobs:
                self.live_started = clock
            self.start(
                "query", "live", "fc", recovery.live_cases, self.owners, self.out
            )

        for rid, r in self.by_run.items():
            done, rows = self.states.get(rid, (False, {}))
            if (
                not done
                and ("send", rid) not in self.jobs
                and clock >= self.next_poll.get(rid, 0)
                and rid not in self.audit.keys("global", "identity")
            ):
                proof = self.paths[rid] / "cancellation.json"
                self.start(
                    "query",
                    "query",
                    rid,
                    query,
                    r,
                    read(proof) if proof.exists() else None,
                )
            if not rows or rid in self.rejected:
                continue
            visible = {c: v for c, v in rows.items() if v.get("sessionId")}
            if (
                visible
                and rid not in self.profiled
                and rid
                not in self.audit.keys("global", "profile")
                | self.audit.keys("run", "profile")
            ):
                self.start("profile", "profile", rid, self.e.profile, r)
            if r["benchmark"] not in FC or r["benchmark"] in self.retired:
                continue
            folder = self.out / r["benchmark"]
            need = {}
            for c, row in visible.items():
                if self.latest[c] != rid:
                    continue
                path = folder / "initialization" / rid / (c + ".json")
                if path.exists():
                    self.initialized.add(c)
                elif (
                    c not in self.audit.keys("case")
                    and c not in self.retry
                    and c not in self.grades
                ):
                    need[c] = row
            if (
                need
                and clock >= self.next_capture.get(rid, 0)
                and ("capture", rid) not in self.jobs
            ):
                if done:
                    self.capture_terminal.update((rid, c) for c in need)
                if rid in self.capture_split:
                    for c, row in need.items():
                        if clock >= self.next_capture.get(c, 0):
                            self.start(
                                "capture",
                                "capture_one",
                                c,
                                ops.capture,
                                folder,
                                r,
                                {c: row},
                            )
                else:
                    self.start("capture", "capture", rid, ops.capture, folder, r, need)

    def process_case(self, c, rid):
        row = self.row(c)
        r = self.by_run[rid]
        folder = self.owners[c]
        b = r["benchmark"]
        done = self.states[rid][0]
        if c in self.retry:
            return
        if rid in self.rejected:
            if c not in self.live and self.live_ok:
                self.allow_retry(c, "ci")
            return
        if row.get("state") not in DONE:
            if done:
                raise ValueError("Unknown terminal case state")
            return
        if not row.get("taskId") or not row.get("sessionId"):
            if done:
                raise ValueError("Missing terminal identity")
            return
        if c in self.grades:
            if c not in self.scored_checked:
                result = self.grades[c]
                assert (
                    result["id"],
                    result["sample"],
                    result["run_id"],
                    result["session_id"],
                    result["task_id"],
                ) == (c, 1, rid, row["sessionId"], row["taskId"])
                self.scored_checked.add(c)
            return
        if rid not in self.profiled:
            return
        if b in FC:
            if not self.live_ok:
                return
            if self.fc_terminal.get((rid, c), 0) > self.live_observed:
                return
            if recovery.candidate(row):
                if done and c not in self.live:
                    self.start("export", "attest", c, recovery.attest, folder, r, [row])
                return
            if b in ("deepswe", "automation"):
                outcome = self.exported.get((rid, c))
                if not outcome:
                    if time.monotonic() >= self.next_export.get(c, 0):
                        self.start(
                            "export",
                            "export",
                            c,
                            exports.reconcile,
                            folder,
                            r,
                            row,
                            self.live.get(c),
                        )
                    return
                if outcome == "lost":
                    if done and c not in self.live:
                        self.allow_retry(c, "required_export_lost")
                    return
            if c in self.live:
                if done:
                    self.start(
                        "export",
                        "settle",
                        c,
                        recovery.settle_terminal,
                        folder,
                        r,
                        row,
                        self.live[c],
                    )
                return
            if c not in self.initialized:
                if (
                    done
                    and ("capture", rid) not in self.jobs
                    and ("capture_one", c) not in self.jobs
                    and (rid, c) in self.capture_terminal
                ):
                    raise ValueError("Missing initialization evidence")
                return
        if c not in self.archived:
            self.start("archive", "archive", c, self.archive, c, r, row)
        elif ("math", c) not in self.jobs:
            self.start("grade", "score", c, self.e.score, r, row)

    def archive(self, c, r, row):
        if self.e.owner[c] in FC:
            s.fc_run.archive(self.owners[c], r, row)
        else:
            meta = self.e.meta[c]
            path = self.e.private / meta["benchmark"] / "answers" / (c + ".json")
            if not path.exists():
                (data,) = s.g1_collect.archive_group([row])
                assert data["case_id"] == c
                filtered.archive_one(r, row, meta, data, self.e.private)
            answer = read(path)
            assert (
                answer["id"],
                answer["run_id"],
                answer["session_id"],
                answer["task_id"],
            ) == (c, r["run_id"], row["sessionId"], row["taskId"])
            assert sha(answer["answer"].encode()) == answer["sha256"]
        ops.event("archive_verified", **self.identity(c))

    def collect(self):
        held = self.audit.keys("case")
        for c, rid in self.latest.items():
            if rid not in self.states:
                continue
            if c in held:
                # A failed diagnostic must not delay a time-limited export.
                if (
                    self.e.owner[c] in ("deepswe", "automation")
                    and self.live_ok
                    and rid in self.profiled
                    and self.row(c).get("state") in DONE
                    and self.row(c).get("taskId")
                    and not recovery.candidate(self.row(c))
                    and (rid, c) not in self.exported
                    and c not in self.audit.keys("case", "export")
                    and time.monotonic() >= self.next_export.get(c, 0)
                ):
                    self.start(
                        "export",
                        "export",
                        c,
                        exports.reconcile,
                        self.owners[c],
                        self.by_run[rid],
                        self.row(c),
                        self.live.get(c),
                    )
                continue
            try:
                self.process_case(c, rid)
            except Exception as exc:
                if c in self.grades or isinstance(exc, AssertionError):
                    self.hold("global", c, "identity", exc)
                self.hold("case", c, "reconcile", exc)

    def maintenance(self):
        blocked = self.audit.keys("benchmark")
        for b, ids in self.ids.items():
            if b in blocked:
                continue
            if b in FC and b not in self.ready and b not in self.retired:
                if self.audit.keys("global"):
                    continue
                self.start("resources", "prepare", b, self.e.prepare, b)
                continue
            if not set(ids) <= self.scored_checked or set(ids) & self.audit.keys(
                "case"
            ):
                continue
            if any(
                not self.states.get(self.latest[c], (False,))[0]
                or self.latest[c] not in self.profiled
                for c in ids
            ):
                continue
            if any(
                v["scope"] == "global"
                and v["stage"] not in ("provider_disabled", "provider_quota_exhausted")
                for v in self.audit.open.values()
            ):
                continue
            if b not in self.summarized:
                self.start("summary", "summarize", b, self.e.summarize, b)
            elif (
                b in FC
                and b not in self.retired
                and self.live_ok
                and not set(ids) & self.live.keys()
                and not self.audit.keys("global")
                and not self.unknown
            ):
                self.start(
                    "resources", "retire", b, templates.retire, self.out / b, self.e
                )

    def capacity(self):
        rows = {c: self.row(c) for c in self.latest}
        unknown = {c for c, rid in self.latest.items() if rid in self.unknown}
        reserved, creating = admission(
            rows, self.live, self.initialized, self.fc, unknown
        )
        # A terminal FC row may arrive just after the last inventory snapshot.
        reserved.update(
            c
            for (rid, c), at in self.fc_terminal.items()
            if self.latest[c] == rid
            and at > self.live_observed
            and c not in self.grades
        )
        groups = []
        for rid, r in self.by_run.items():
            if r["benchmark"] not in FC or rid in self.rejected:
                continue
            if rid not in self.groups:
                self.groups[rid] = ops.observations(
                    self.owners, [r], [self.states.get(rid, (False, {}))]
                )[0]
            groups.append(self.groups[rid])
        policy = ops.adaptive(self.e.policy, groups)
        ready = self.ready - self.audit.keys("benchmark")
        if not self.live_ok:
            ready -= FC
        # While FC inventory is unknown, even terminal FC attempts may own boxes.
        if not self.live_ok:
            reserved |= self.fc & (self.latest.keys() - self.grades.keys())
        planned = set(self.preparing[1]) if self.preparing else set()
        reserved |= planned
        creating |= planned & self.fc
        pending = (self.e.owner.keys() - self.latest.keys()) | self.retry
        held = self.audit.keys("case")
        eligible = {
            c for c in self.scored_checked - held if self.latest[c] in self.profiled
        }
        # Until the first reconciliation, already-scored pilots cannot open a
        # second pilot. Their original UUID is still reserved.
        submitted = (self.latest.keys() - self.retry) | planned
        # Count the first graded pilot in the formal denominator. Keep a single
        # outstanding sample until its archive, profile and grading agree.
        first_grade = "configuration" in self.e.identity and not eligible
        limit = self.e.limit
        cap_file = self.out / "operations" / "concurrency.json"
        if cap_file.exists():
            try:
                value = read(cap_file)["limit"]
                if type(value) is not int or not 1 <= value <= limit:
                    raise ValueError("Invalid concurrency")
                limit = value
            except (OSError, KeyError, ValueError, TypeError):
                self.hold("global", "concurrency", "configuration", ValueError())
        self.effective_limit = 1 if first_grade else limit
        if first_grade:
            limit = 0 if submitted - held else 1
        waves, blocked = allocate(
            self.ids,
            submitted,
            eligible,
            held,
            ready,
            limit - len(reserved),
            len(creating),
            policy["width"],
            fc_spacing=time.monotonic() < self.fc_after,
        )
        if self.audit.keys("global") or self.drain:
            reason = "drain" if self.drain else "global_hold"
        elif self.startup_pending and (
            any(
                rid not in self.states and rid not in self.audit.keys("run")
                for rid in self.initial_runs
            )
            or any(
                rid in self.states
                and any(row.get("sessionId") for row in self.states[rid][1].values())
                and rid not in self.profiled
                and rid not in self.audit.keys("run", "profile")
                for rid in self.initial_runs
            )
        ):
            reason = "takeover_reconciliation"
        elif first_grade and not waves and submitted - held:
            reason = "initial_grade"
        elif len(reserved) >= self.effective_limit:
            reason = (
                "reserved"
                if self.effective_limit == self.e.limit
                else "reduced_concurrency"
            )
        elif self.preparing:
            reason = "preparing_submission"
        elif waves:
            reason = "dispatch"
        elif not pending:
            reason = "tail"
        elif "fc_spacing" in blocked.values():
            reason = "fc_spacing"
        elif self.unknown:
            reason = "reconciliation"
        elif held or self.audit.open:
            reason = "audit_or_resource"
        else:
            reason = "pilot_or_window"
        if (
            not (
                self.initial_runs
                - self.states.keys()
                - self.audit.keys("run")
                - self.audit.keys("global")
            )
            and reason != "takeover_reconciliation"
        ):
            self.startup_pending = False
        if waves and reason == "dispatch":
            b, ids = waves[0]
            self.preparing = (b, ids)
            self.start(
                "reserve", "reserve", b, self.e.reserve, b, ids, list(self.records)
            )
            if b in FC:
                self.fc_after = time.monotonic() + policy["spacing_s"]
        return (
            rows,
            reserved,
            creating,
            pending,
            held,
            policy,
            groups,
            blocked,
            reason,
            waves,
            unknown,
            planned,
        )

    def reservation(self):
        if not self.preparing:
            return
        b, ids = self.preparing
        tag = ("reserve", b)
        job = self.jobs[tag]
        if not job.done():
            return
        del self.jobs[tag]
        self.preparing = None
        try:
            path, r, data = job.result()
        except Exception as exc:
            if isinstance(exc, AssertionError) or str(exc) == "Unexpected Run":
                self.hold("global", b, "reserve", exc)
            else:
                self.hold("benchmark", b, "reserve", exc)
            return
        if self.audit.keys("global") or self.drain or (b in FC and not self.live_ok):
            return
        rid = r["run_id"]
        assert r["case_ids"] == ids and r["payload_sha256"] == sha(data)
        save(path / "receipt.json", r, True)
        self.register(r, path)
        ops.event("submit", run_id=rid, benchmark=b, count=len(ids))
        self.start("send", "send", rid, self.e.send, path, rid, data)

    def report(self, cap, force=False):
        (
            rows,
            reserved,
            creating,
            pending,
            held,
            policy,
            groups,
            blocked,
            reason,
            waves,
            unknown,
            planned,
        ) = cap
        key = (
            len(self.records),
            len(self.grades),
            len(reserved),
            reason,
            len(self.audit.open),
        )
        if (
            not force
            and key == self.last_plan
            and time.monotonic() - self.last_report < 10
        ):
            return
        self.last_plan = key
        self.last_report = time.monotonic()
        terminal = {c for c, x in rows.items() if x.get("state") in DONE}
        queued = {
            c
            for c in reserved
            if c not in unknown | planned | terminal and not rows[c].get("sessionId")
        }
        sessions = {
            c
            for c in reserved
            if c in rows and rows[c].get("sessionId") and c not in terminal | unknown
        }
        waiting = terminal - self.grades.keys() - held - self.retry
        queued_send = {c for c in unknown if ("send", self.latest[c]) in self.jobs}
        elapsed = max(time.monotonic() - self.started, 0.001)
        progress = {}
        for b, ids in self.ids.items():
            cases = set(ids)
            scores = [self.grades[c] for c in ids if c in self.grades]
            progress[b] = dict(
                total=len(ids),
                pending=len(cases & pending),
                submitted=len(cases & self.latest.keys()),
                reserved=len(cases & reserved),
                queued_without_session=len(cases & queued),
                with_session=len(cases & sessions),
                actual_running=None,
                unknown=len(cases & unknown),
                awaiting_grade=len(cases & waiting),
                awaiting_archive=len((cases & waiting) - self.archived),
                archived_waiting_grade=len(cases & waiting & self.archived),
                reserved_unconfirmed=len(cases & unknown),
                recovery_pending=len(
                    cases
                    & {
                        c
                        for (kind, c) in self.jobs
                        if kind in ("export", "attest", "settle")
                    }
                ),
                graded=len(scores),
                prepared=b in self.ready,
                audit=len(cases & held),
                retry_pending=len(cases & self.retry),
                retries=sum(max(0, self.count[c] - 1) for c in ids),
                active_fc=len(cases & self.live.keys()) if self.live_ok else None,
                retired=b in self.retired,
                reasons=dict(Counter(x.get("reason", "unspecified") for x in scores)),
                stops=dict(
                    Counter(x.get("stop_reason") or "unreported" for x in scores)
                ),
            )
        observed = now()
        cutoff = time.monotonic() - 60
        self.recent_grades = [t for t in self.recent_grades if t > cutoff]
        sample = dict(
            graded_last_60s=len(self.recent_grades),
            outer_retries=sum(max(0, n - 1) for n in self.count.values()),
            observed_at=observed,
            reconciled=not self.startup_pending,
            outer_target=self.e.limit,
            effective_limit=getattr(self, "effective_limit", self.e.limit),
            reserved=len(reserved),
            actual_running=None,
            with_session=len(sessions),
            queued_without_session=len(queued),
            unconfirmed=len(unknown),
            submitting=len(queued_send),
            preparing_submission=len(planned),
            remaining_to_dispatch=len(pending),
            terminal_cases=len(terminal),
            graded=len(self.grades),
            awaiting_grade=len(waiting),
            audit=len(self.audit.open),
            audit_by_stage=dict(Counter(v["stage"] for v in self.audit.open.values())),
            audit_cases=len(held),
            retry_pending=len(self.retry),
            active_fc=len(self.live) if self.live_ok else None,
            creation_window=policy["width"],
            awaiting_creation_or_terminal=len(creating),
            dispatchable=sum(len(v) for _, v in waves)
            if reason
            not in ("global_hold", "drain", "takeover_reconciliation", "fc_spacing")
            else 0,
            observed_epoch=time.time(),
            by_benchmark={
                b: {
                    k: v[k]
                    for k in (
                        "pending",
                        "reserved",
                        "graded",
                        "with_session",
                        "queued_without_session",
                        "audit",
                    )
                }
                for b, v in progress.items()
            },
            idle_reason=reason,
            blocked=blocked,
            planned=[[b, len(v)] for b, v in waves],
            graded_per_minute=round(
                60 * (len(self.grades) - self.initial) / elapsed, 3
            ),
            sampling_finished=not pending
            and not reserved
            and not self.preparing
            and all(v[0] for v in self.states.values())
            and not self.unknown,
            grading_finished=len(self.grades) == len(self.e.owner),
            audit_clear=not self.audit.open,
            resources_retired=self.retired == set(self.ids) & FC,
            formal_complete=False,
        )
        save(self.out / "progress.json", progress)
        save(
            ops.OPS / "current.json",
            dict(
                sample,
                runs=list(self.by_run),
                creation=ops.rates([x for _, items, _ in groups for x in items]),
                audit_keys=sorted(self.audit.open),
                unknown_runs=sorted(self.unknown),
                version=self.version,
            ),
        )
        ops.event("capacity", **sample)

    def idle(self, cap):
        (
            rows,
            reserved,
            creating,
            pending,
            held,
            policy,
            groups,
            blocked,
            reason,
            waves,
            unknown,
            planned,
        ) = cap
        if self.preparing or any(k not in ("live", "query") for k, _ in self.jobs):
            return None
        if self.drain:
            return "drained"
        if self.startup_pending:
            return None
        if any(
            not done and rid not in self.unknown
            for rid, (done, _) in self.states.items()
        ):
            return None
        if any(
            rid not in self.audit.keys("run") | self.audit.keys("global")
            for rid in self.unknown
        ):
            return None
        if reason == "fc_spacing" or (waves and not self.audit.keys("global")):
            return None
        if (
            self.live.keys() - held
            and self.live_ok
            and not self.audit.keys("global")
            and not self.audit.keys("run")
        ):
            return None
        if any(
            c not in self.grades
            and c not in held | self.retry
            and rid not in self.unknown
            and rid in self.profiled
            and (self.e.owner[c] not in FC or self.live_ok)
            for c, rid in self.latest.items()
        ):
            return None
        if any(
            (rid, c) not in self.exported
            and c not in self.audit.keys("case", "export")
            and self.e.owner[c] in ("deepswe", "automation")
            and self.live_ok
            and rid in self.profiled
            and self.row(c).get("state") in DONE
            and self.row(c).get("taskId")
            and not recovery.candidate(self.row(c))
            for c, rid in self.latest.items()
            if c in held
        ):
            return None
        if self.audit.open:
            return "needs_review"
        if (
            pending
            or reserved
            or set(self.ids) != self.summarized
            or self.retired != set(self.ids) & FC
        ):
            return None
        if set(self.grades) != set(self.e.owner):
            raise ValueError("Incomplete coverage")
        return "seal"

    def run(self, version):
        self.version = version
        self.preparing = None
        signal.signal(signal.SIGUSR1, lambda *_: setattr(self, "drain", True))
        with ExitStack() as stack:
            # Cloud ledger mutations stay serialized. Preparation overlaps model
            # work. Export recovery has its own workers independent of judges.
            widths = dict(
                usage=1,
                query=12,
                profile=4,
                resources=1,
                summary=1,
                capture=6,
                archive=8,
                export=12,
                grade=12,
                reserve=1,
                send=4,
            )
            self.pools = {
                k: stack.enter_context(ThreadPoolExecutor(n)) for k, n in widths.items()
            }
            self.pools["math"] = stack.enter_context(
                ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn"))
            )
            while True:
                self.harvest()
                self.reservation()
                if not self.drain:
                    self.poll()
                    self.collect()
                    self.maintenance()
                cap = self.capacity()
                outcome = self.idle(cap)
                self.report(cap, bool(outcome))
                if outcome:
                    break
                time.sleep(0.25 if self.preparing else 1)
        if outcome == "seal":
            if sha(s.encoded(version_identity(self.out))) != self.version:
                raise ValueError("Scheduler changed before sealing")
            self.e.seal()
            save(
                ops.OPS / "current.json",
                dict(
                    read(ops.OPS / "current.json"),
                    formal_complete="validation_cases" not in self.e.identity,
                ),
            )
            return (
                "validation_completed"
                if "validation_cases" in self.e.identity
                else "completed"
            )
        return outcome


def pin(out, adopt):
    identity = version_identity(out)
    digest = sha(s.encoded(identity))
    decisions = ops.OPS / "decisions"
    prior = sorted(decisions.glob("scheduler-*.json"))
    previous = read(prior[-1])["version"] if prior else identity["manifest_sha256"]
    if prior and previous == digest:
        assert read(prior[-1])["identity"] == identity
        return digest
    history = list(out.glob("runs/*/receipt.json"))
    if (history or prior) and adopt != previous:
        raise ValueError("Explicit predecessor digest required")
    record = dict(
        version=digest,
        previous=previous,
        identity=identity,
        at=now(),
        prior_receipts=len(history),
        prior_scores=len(list(out.glob("*/scores/*.json"))),
    )
    save(decisions / f"scheduler-{len(prior) + 1:04d}.json", record, True)
    ops.event(
        "scheduler_switch",
        version=digest,
        previous=previous,
        prior_receipts=len(history),
    )
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["run", "resume", "status", "events", "audit", "check"]
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--env", type=Path, help="Legacy six-field configuration for historical runs"
    )
    parser.add_argument("--models", type=Path, help="Public Pi models.json")
    parser.add_argument("--fc-proof", type=Path)
    parser.add_argument("--protect-output", type=Path)
    parser.add_argument("--service")
    parser.add_argument("--model")
    parser.add_argument(
        "--model-proof",
        type=Path,
        help="Verified closed-book probe folder with the exact model configuration",
    )
    parser.add_argument("--benchmarks", nargs="+")
    parser.add_argument(
        "--concurrency", type=int, choices=range(1, 129), metavar="1..128"
    )
    parser.add_argument("--last", type=int, default=20)
    parser.add_argument(
        "--adopt",
        help="Previous scheduler digest, or original manifest SHA-256 for first migration",
    )
    parser.add_argument(
        "--replay",
        action="append",
        default=[],
        help="Recheck an inspected audit token using its original evidence",
    )
    parser.add_argument(
        "--validation-cases",
        type=Path,
        help="Freeze an ordered closed-book subset as an isolated engineering test",
    )
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Assertions required")
    os.umask(0o077)
    out = args.output.resolve()
    env = args.env.absolute() if args.env else None
    proof = args.model_proof.resolve() if args.model_proof else None
    if any(
        out.is_relative_to(p) or p.is_relative_to(out)
        for p in (BASE, HERE, probe.ROOT / ".private")
    ):
        raise ValueError("Independent output required")
    selection = read(args.validation_cases) if args.validation_cases else None
    fc_proof = args.fc_proof.resolve() if args.fc_proof else None
    protect = args.protect_output.resolve() if args.protect_output else None
    spec = args.models.resolve() if args.models else None
    os.chdir(BASE)
    ops.OPS = out / "operations"
    workflow = ops.OPS / "workflow.json"
    if args.action == "audit":
        print(json.dumps(Audit(ops.OPS / "audit").open, indent=2))
        return
    if args.action == "status":
        files = [
            workflow,
            ops.OPS / "current.json",
            ops.OPS / "usage.json",
            out / "progress.json",
            out / "complete.json",
        ]
        print(json.dumps({p.stem: read(p) for p in files if p.exists()}, indent=2))
        return
    if args.action == "events":
        from collections import deque

        with (ops.OPS / "events.jsonl").open() as stream:
            for line in deque(stream, maxlen=max(0, args.last)):
                print(line, end="")
        return
    if any((spec, args.service, args.model)):
        if env or not all((spec, args.service, args.model)):
            parser.error(
                "Supply --models, --service and --model together, without --env"
            )
    elif env is None:
        parser.error("Supply --models, --service and --model")
    manifest = out / "experiment.json"
    if env and not manifest.exists() and args.action == "run":
        parser.error("Use --models, --service and --model for new experiments")
    if manifest.exists():
        frozen = read(manifest)
        order = s.names(args.benchmarks) if args.benchmarks else frozen["order"]
        limit = args.concurrency or frozen["concurrency"]
    else:
        if args.action not in ("run", "check") or (out.exists() and any(out.iterdir())):
            raise ValueError("Missing identity")
        order = s.names(args.benchmarks or list(selection or {}) or ["all"])
        limit = args.concurrency or 128
    e = (
        Runner.configured(out, order, limit, spec, args.service, args.model)
        if spec
        else Runner(out, order, limit, env)
    )
    if manifest.exists() and "model_proof" in frozen and proof is None:
        proof = probe.ROOT / frozen["model_proof"]["folder"]
    if manifest.exists():
        if not fc_proof and "fc_proof" in frozen:
            fc_proof = probe.ROOT / frozen["fc_proof"]["folder"]
        if not protect and "protected_root" in frozen:
            protect = probe.ROOT / frozen["protected_root"]
    if protect:
        e.protect(protect)
    if proof is not None:
        e.use_model_proof(proof, fc_proof)
    elif spec:
        parser.error("New model configurations require --model-proof")
    if manifest.exists() and selection is None:
        selection = frozen.get("validation_cases")
    if selection is not None:
        validation_subset(e, selection)
    if manifest.exists() and manifest.read_bytes() != s.encoded(e.identity):
        raise ValueError("Frozen identity changed")
    if args.action == "check":
        verify_identity(e)
        loop = Loop(e)
        active = set(probe.active_runs())
        assert active <= loop.by_run.keys()
        print(
            json.dumps(
                dict(
                    active=len(active),
                    receipts=len(loop.records),
                    scores=len(loop.grades),
                    manifest=sha(s.encoded(e.identity)),
                    candidate=sha(s.encoded(version_identity(out)))
                    if manifest.exists()
                    else None,
                )
            )
        )
        return
    with s.deep.locked("evaluation"), s.deep.locked("suite-" + e.private.name):
        save(manifest, e.identity, True)
        if (out / "complete.json").exists():
            e.verify_complete()
            return
        verify_identity(e)
        loop = Loop(e)
        if set(probe.active_runs()) - loop.by_run.keys():
            raise ValueError("Foreign active Run")
        digest = pin(out, args.adopt)
        s.fc_replay.private_outputs[out] = e.private
        s.g1_collect.archive_one = filtered.archive_one
        s.fc_run.archive_locked = fc_archive.archive_locked
        if not set(args.replay) <= loop.audit.open.keys():
            raise ValueError("Unknown audit token")
        for token in dict.fromkeys(args.replay):
            loop.audit.close(token, "replay_requested")
        reconcile_quota(e, loop.audit)
        state = dict(
            stage="suite",
            status="running",
            pid=os.getpid(),
            version=digest,
            started_at=now(),
        )
        save(workflow, state)
        ops.event("stage_start", **state)
        try:
            status = loop.run(digest)
        except Exception as exc:
            loop.hold("global", "scheduler", "loop", exc)
            save(
                workflow,
                dict(state, status="blocked", ended_at=now(), error=type(exc).__name__),
            )
            ops.event("stage_failure", error=type(exc).__name__)
            raise
        save(workflow, dict(state, status=status, ended_at=now()))
        ops.event("stage_end", status=status, observed_epoch=time.time())
        if status == "needs_review":
            sys.exit(2)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)[-8:]
            ],
            file=sys.stderr,
        )
        sys.exit(1)
