"""Independent seven-benchmark runs on the frozen Task-5 runtime."""

import argparse
import collections
import concurrent.futures as futures
import json
import os
import re
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import deep
import frontier
import g1
import probe
import shared_image
from probe import HERE, PRIVATE, ROOT, abra_json, encoded, now, read, save, sha

import exports
import fc_replay
import fc_run
import g1_collect
import operations as ops
import recovery
import shared
import templates

SIZES = dict(
    arxivmath=151, apex=12, hle=1000, aa=300, deepswe=113, office=133, automation=600
)
FC = {"deepswe", "office", "automation"}
NAMES = {
    "arxiv": "arxivmath",
    "arxiv_june": "arxivmath",
    "hle_diamond": "hle",
    "aa": "aa",
    "apex": "apex",
}
RELEASE = deep.FORMAL / "export-runtime"
DONE = {"completed", "failed"}


def names(values):
    items = [s.lower() for arg in values for s in arg.split(",")]
    if items == ["all"]:
        return list(SIZES)
    if not items or len(set(items)) != len(items) or not set(items) <= SIZES.keys():
        raise ValueError("Unknown or duplicate benchmark")
    return items


def config(path):
    path = path.absolute()
    if (
        path.resolve() != path
        or not path.is_relative_to(ROOT / ".private")
        or not path.is_file()
        or path.stat().st_mode & 0o777 != 0o600
        or any(
            d.stat().st_mode & 0o077
            for d in path.parents
            if d.is_relative_to(ROOT / ".private")
        )
    ):
        raise ValueError("Use a private model file")
    cfg = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        k, sep, v = line.partition("=")
        if not sep or k in cfg or not re.fullmatch("[A-Za-z0-9_./:+-]+", v):
            raise ValueError("Invalid setting")
        cfg[k] = v
    if set(cfg) != set(
        "SERVICE MODEL CONTEXT_WINDOW MAX_TOKENS REASONING_EFFORT RETURN_REASONING".split()
    ):
        raise ValueError("Unexpected model fields")
    service = cfg["SERVICE"]
    limit, budget = int(cfg["CONTEXT_WINDOW"]), int(cfg["MAX_TOKENS"])
    if not 0 < budget <= limit or cfg["RETURN_REASONING"] not in ("true", "false"):
        raise ValueError("Invalid budgets")
    if cfg["REASONING_EFFORT"] not in ("low", "medium", "high", "xhigh", "max"):
        raise ValueError("Invalid effort")
    model = dict(
        id=cfg["MODEL"],
        reasoning=True,
        contextWindow=limit,
        maxTokens=budget,
        thinkingLevelMap={"max": cfg["REASONING_EFFORT"]},
        compat=dict(
            requiresReasoningContentOnAssistantMessages=cfg["RETURN_REASONING"]
            == "true"
        ),
    )
    # The logical Pi level remains max. Its wire value is model-specific.
    provider = read(ROOT / "examples/deepseek/models.json")["providers"]["suwen"]
    provider["models"] = [model]
    with tempfile.TemporaryDirectory(dir=PRIVATE) as temp:
        spec = Path(temp) / "spec.json"
        spec.write_bytes(encoded(dict(providers={service: provider})))
        models = probe.model_config(service, model["id"], specs=spec)
    return service, model, models


def catalog(order):
    meta = {}
    ids = {b: [] for b in order}
    if set(order) - FC:
        for row in read(g1.G1 / "manifest.json")["rows"]:
            b = NAMES[row["benchmark"]]
            if b in ids:
                ids[b].append(row["id"])
                meta[row["id"]] = row
    for b in order:
        if b == "deepswe":
            ids[b] = list(deep.approved())
        elif b in FC:
            ids[b] = read(shared.G3 / b / "sources.json")["order"]
        if len(ids[b]) != SIZES[b]:
            raise ValueError("Coverage changed")
    flat = sum(ids.values(), [])
    if len(set(flat)) != len(flat):
        raise ValueError("Overlapping case identities")
    return ids, meta


def controls(order):
    paths = [
        RELEASE / "receipt.json",
        RELEASE / "verified.json",
        RELEASE / "smoke/verified.json",
        RELEASE / "drill/verified.json",
        deep.AB / "policy.json",
    ]
    if set(order) - FC:
        paths.extend(
            g1.G1 / name
            for name in ("manifest.json", "calibration.json", "protocol.json")
        )
        ref = read(g1.G1 / "calibration.json")
        assert ref["passed"] and (ref["service"], ref["model"]) == (
            probe.SERVICE,
            probe.MODEL,
        )
    for b in order:
        if b == "deepswe":
            paths.extend(
                deep.G2 / name
                for name in (
                    "sources.json",
                    "images.json",
                    "image-baselines.json",
                    "scope.json",
                    "import/verified.json",
                )
            )
            assert read(paths[-1])["verified"] == deep.retained()
        elif b in FC:
            paths.extend(
                shared.G3 / b / name
                for name in ("image.json", "sources.json", "calibration.json")
            )
            assert read(paths[-1])["passed"]
    return {str(p.relative_to(HERE)): sha(p.read_bytes()) for p in paths}


def choose(ids, submitted, graded, free, creating, width, ready):
    """One ordered wave. Pending submissions reserve both slots until admission."""
    if free <= 0:
        return None
    # Preflight one first sample per ready benchmark in order. These samples
    # count toward both the evaluation cap and each benchmark's denominator.
    for b, order in ids.items():
        if b not in ready:
            break
        if order[0] not in submitted and (b not in FC or creating < width):
            return b, [order[0]]
    for b, order in ids.items():
        pending = [c for c in order if c not in submitted]
        if not pending:
            continue
        if b not in ready:
            return None
        n = min(free, max(0, width - creating)) if b in FC else free
        if order[0] not in graded:
            if order[0] in submitted:
                return None
            n = min(n, 1)
        return (b, pending[:n]) if n else None
    return None


def ci_rejection(record, remote):
    # A positive terminal acknowledgement is required even when no session exists.
    failure = remote.get("failure") or {}
    rows = remote.get("result") or []
    return (
        remote.get("runId") == record["run_id"]
        and remote.get("status") == "FAILED"
        and (remote.get("cleanup") or {}).get("state") == "completed"
        and failure.get("code") == "ci_request_failed"
        and (failure.get("refs") or {}).get("upstreamCode") == "SYSTEM_NOT_FOUND_ERROR"
        and len(rows) == len(record["case_ids"])
        and {v.get("id") for v in rows} == set(record["case_ids"])
        and all(
            not v.get("sessionId")
            and not v.get("taskId")
            and not any(
                ((v.get("stats") or {}).get(k) or {}).get("calls")
                for k in ("model", "tools")
            )
            for v in rows
        )
    )


class Experiment:
    def __init__(self, out, order, limit, env):
        self.out = out
        self.limit = limit
        self.ids, self.meta = catalog(order)
        self.owner = {c: b for b in order for c in self.ids[b]}
        self.service, self.model, self.models = config(env)
        self.provider = self.models["providers"][self.service]
        self.base = read(RELEASE / "receipt.json")
        self.runtime = read(RELEASE / "verified.json")
        self.private = PRIVATE / "experiments" / sha(str(out).encode())
        self.policy = recovery.schedule_policy()
        self.identity = dict(
            output=str(out),
            order=order,
            concurrency=limit,
            service=self.service,
            model=self.model,
            endpoint_sha256=sha(self.provider["baseUrl"].encode()),
            judge=dict(
                service=probe.SERVICE, model=probe.MODEL, effort="medium", temperature=0
            ),
            commit=self.base["commit"],
            image=self.runtime["image"],
            inputs=controls(order),
            scripts={p.name: sha(p.read_bytes()) for p in HERE.glob("*.py")},
        )
        self.identity["private_reference_sha256"] = {
            b: sha((PRIVATE / b / "references.json").read_bytes())
            for b in sorted({m["benchmark"] for m in self.meta.values()})
        }
        self.checked = set()
        if set(order) & {"aa", "hle"}:
            judge = probe.model_config(probe.SERVICE, probe.MODEL)["providers"][
                probe.SERVICE
            ]
            self.identity["judge"]["endpoint_sha256"] = sha(judge["baseUrl"].encode())

    def records(self):
        return [read(p) for p in sorted(self.out.glob("runs/*/receipt.json"))]

    def scope(self, folder):
        b = folder.name
        assert folder == self.out / b and b in self.ids and b in FC
        if b == "deepswe":
            return deep.REPO, deep.retained(), self.ids[b]
        image = read(shared.G3 / b / "image.json")
        return shared_image.REPOS[b], {image["tag"]: image["digest"]}, [image["tag"]]

    def protected(self, folder):
        ids = set(templates.PROTECTED)
        for b in self.ids.keys() & FC:
            path = self.out / b / "templates.json"
            if path.parent == folder or not path.exists():
                continue
            m = read(path)
            if m["status"] != "retired":
                ids.update(
                    r["template_id"]
                    for r in m["items"]
                    if "template_id" in r and not r.get("template_deleted")
                )
        return ids

    def references(self, folder, runs, boxes):
        # Only unrelated, identified peer work may overlap a ledger operation.
        allowed = {r["run_id"] for r in self.records() if r["benchmark"] != folder.name}
        peers = self.protected(folder) - set(templates.PROTECTED)
        return set(runs) - allowed, {
            sid: t for sid, t in boxes.items() if t not in peers
        }

    def prepare(self, b):
        folder = self.out / b
        path = folder / "templates.json"
        if not path.exists() or read(path)["status"] == "preparing":
            templates.build(folder, self)
        if read(path)["status"] != "ready":
            return
        if b == "deepswe":
            fc_replay.calibrate(folder)
        else:
            shared_image.guest_check(folder)
        ops.event("prepared", benchmark=b)

    def attachments(self, b, ids):
        folder = self.out / b
        if b in FC:
            m = read(folder / "templates.json")
            assert m["status"] == "ready"
            tids = {r["instance_id"]: r["template_id"] for r in m["items"]}
            current = templates.inventory()
            for r in m["items"]:
                t = current[r["template_id"]]
                assert (
                    not t["public"]
                    and t["build_id"] == r["build_id"]
                    and r["template_alias"] in t["aliases"]
                )
            if b == "deepswe":
                assert read(folder / "calibration.json")["passed"]
                rows = [(c, tids[c], fc_run.deep_case(c, tids[c])) for c in ids]
            else:
                (tid,) = tids.values()
                assert read(folder / "guest.json")["template_id"] == tid
                rows = shared.case_rows(shared.G3 / b, tid, ids)
            return fc_run.attachments(
                folder, rows, len(ids), 12000 if b == "deepswe" else 4800
            )
        uploads = []
        hashes = {}
        for c in ids:
            row = self.meta[c]
            files = []
            for name, h in row["files"].items():
                p = PRIVATE / row["benchmark"] / "cases" / c / name
                assert (
                    not p.is_symlink()
                    and not p.stat().st_mode & 0o077
                    and sha(p.read_bytes()) == h
                )
                files.append(dict(src=str(p), dest=name))
            uploads.append(
                dict(id=c, query="Use the attached instruction.md.", files=files)
            )
            hashes[c] = row["files"]
        return uploads, hashes, len(ids), 12000

    def submit(self, b, ids, history):
        known = {r["run_id"] for r in history}
        if set(probe.active_runs()) - known:
            raise ValueError("Unexpected Run")
        uploads, hashes, n, timeout = self.attachments(b, ids)
        assert list(hashes) == ids and 0 < n <= self.limit
        if ids != self.ids[b][:1]:
            assert (self.out / b / "scores" / (self.ids[b][0] + ".json")).exists()
        profile = abra_json("profile", "--json")
        clear = {
            k: dict.fromkeys(profile["agentConfig"][k]) for k in ("env", "secretEnv")
        }
        assert clear == self.base["submission"]["config"][
            "agentConfig"
        ] and not profile.get("startupEnv")
        payload = dict(
            self.base["submission"],
            cases=uploads,
            concurrency=n,
            episodeTimeoutS=timeout,
            deadlineS=timeout + 3600,
        )
        payload["env"] = dict(
            ABRA_HARNESS_MODE="general",
            ABRA_GENERAL_IMAGE_MODEL=self.model["id"],
            ABRA_MODELS_JSON=json.dumps(self.models, separators=(",", ":")),
        )
        if b in FC:
            payload["env"]["E2B_SANDBOX_API_KEY"] = fc_run.secret("direct-e2b.key")
        data = encoded(payload)
        rid = str(uuid.uuid4())
        dest = self.out / "runs" / ("%06d" % (len(history) + 1))
        save(
            dest / "receipt.json",
            dict(
                run_id=rid,
                prepared_at=now(),
                benchmark=b,
                case_ids=ids,
                inputs=hashes,
                service=self.service,
                model=self.model,
                commit=self.base["commit"],
                image=self.runtime["image"],
                template_revision=profile["revision"],
                concurrency=n,
                fc_key_present=b in FC,
                episode_timeout_s=timeout,
                payload_sha256=sha(data),
            ),
            True,
        )
        ops.event("submit", run_id=rid, benchmark=b, count=n)
        with tempfile.TemporaryFile(dir="/dev/shm") as stream:
            stream.write(data)
            stream.seek(0)
            result = subprocess.run(
                ["abra", "submit", rid, f"/proc/self/fd/{stream.fileno()}"],
                pass_fds=(stream.fileno(),),
                capture_output=True,
                timeout=900,
            )
        if result.returncode or result.stdout.decode().strip() != rid:
            raise RuntimeError("Submission unconfirmed")
        save(dest / "accepted.json", dict(run_id=rid, accepted_at=now()), True)

    def profile(self, r):
        rid = r["run_id"]
        if rid in self.checked:
            return
        p = abra_json("profile", "--run", rid, "--json")
        a = p["agentConfig"]
        assert (
            p["image"] == r["image"]
            and a["model"]["id"] == self.model["id"]
            and a["model"]["baseUrl"] == self.provider["baseUrl"]
        )
        model = next(
            x for x in a["harnessSettings"]["models"] if x["id"] == self.model["id"]
        )
        for key in ("contextWindow", "maxTokens", "thinkingLevelMap", "reasoning"):
            assert model[key] == self.model[key]
        assert (
            bool(
                model.get("compat", {}).get(
                    "requiresReasoningContentOnAssistantMessages"
                )
            )
            == self.model["compat"]["requiresReasoningContentOnAssistantMessages"]
        )
        envs = [a.get("env") or {}, a.get("secretEnv") or {}, p.get("startupEnv") or {}]
        for k, fields in self.base["submission"]["config"]["agentConfig"].items():
            assert all(
                (a.get(k) or {}).get(n) is None
                for n in fields
                if n != "E2B_SANDBOX_API_KEY"
            )
        assert any(e.get("ABRA_GENERAL_IMAGE_MODEL") == self.model["id"] for e in envs)
        assert any(e.get("E2B_SANDBOX_API_KEY") for e in envs) == r["fc_key_present"]
        self.checked.add(rid)

    def score(self, r, row):
        b = r["benchmark"]
        c = row["id"]
        folder = self.out / b
        start = time.monotonic()
        if b in FC:
            answer = fc_run.archive(folder, r, row)
            if b == "deepswe":
                result = frontier.grade_deep(folder, answer)
                path = folder / "replays" / c
                if result["replay_retries"]:
                    path = path / ("retry-" + str(result["replay_retries"]))
                assert (
                    read(path / "grade.json")["image_path_sha256"]
                    == answer["image_path_sha256"]
                )
            else:
                (result,) = shared.grade_batch(shared.G3 / b, folder, [answer])
        else:
            meta = self.meta[c]
            path = self.private / meta["benchmark"] / "answers" / (c + ".json")
            if not path.exists():
                (data,) = g1_collect.archive_group([row])
                assert data["case_id"] == c
                g1_collect.archive_one(r, row, meta, data, self.private)
            answer = read(path)
            assert (answer["run_id"], answer["session_id"], answer["task_id"]) == (
                r["run_id"],
                row["sessionId"],
                row["taskId"],
            )
            ops.event(
                "archived",
                id=c,
                run_id=r["run_id"],
                run_ms=answer["run_ms"],
                archive_ms=round(1000 * (time.monotonic() - start)),
            )
            if meta["benchmark"] in g1.MATH:
                return None
            result = g1_collect.grade(meta, answer, self.private)
            journal = path.parent.parent / "judge_attempts" / c
            result["judge_replays"] = max(
                0, len(list(journal.glob("*-request.json"))) - 1
            )
        ops.event("scored", id=c, elapsed_ms=round(1000 * (time.monotonic() - start)))
        return result

    def commit_score(self, c, r, row, result, count):
        b = self.owner[c]
        if result is None:
            # MathArena uses POSIX signals and must execute on the main thread.
            meta = self.meta[c]
            result = g1_collect.grade(
                meta,
                read(self.private / meta["benchmark"] / "answers" / (c + ".json")),
                self.private,
            )
        assert result["id"] == c and result["sample"] == 1
        assert (result["run_id"], result["session_id"], result["task_id"]) == (
            r["run_id"],
            row["sessionId"],
            row["taskId"],
        )
        assert result["score"] in ((-1, 0, 1) if b == "aa" else (0, 1))
        result = dict(result, outer_retries=count - 1)
        save(self.out / b / "scores" / (c + ".json"), result, True)
        ops.event(
            "case_final",
            benchmark=b,
            id=c,
            run_id=r["run_id"],
            score=result["score"],
            reason=result["reason"],
            outer_retries=count - 1,
            grade_replays=result.get("replay_retries", result.get("judge_replays", 0)),
        )

    def summarize(self, b):
        folder = self.out / b
        rows = [read(folder / "scores" / (c + ".json")) for c in self.ids[b]]
        if b in FC:
            frontier.verify(folder, rows, self.ids[b])
        else:
            save(folder / "results.json", rows, True)
        n = len(rows)
        points = sum(r["score"] for r in rows)
        report = dict(
            evaluated=n,
            denominator=113 if b == "deepswe" else n,
            points=points,
            measured_percent=100 * points / n,
            reasons=dict(collections.Counter(r["reason"] for r in rows)),
            outer_retries=sum(r["outer_retries"] for r in rows),
            grade_replays=sum(
                r.get("replay_retries", r.get("judge_replays", 0)) for r in rows
            ),
            results_sha256=sha((folder / "results.json").read_bytes()),
        )
        if b in FC:
            report["creation"] = ops.rates(
                [read(p) for p in (folder / "initialization").glob("*/*.json")]
            )
            report["confirmed_404"] = sum(r["termination_http"] == 404 for r in rows)
        if b in ("deepswe", "automation"):
            proofs = [read(p) for p in (folder / "exports").glob("*/*.json")]
            assert {r["id"] for r in proofs if r["outcome"] == "verified"} == set(
                self.ids[b]
            )
            report["required_export"] = exports.rates(proofs)
        if b == "office":
            report["exact"] = sum(r["exact"] for r in rows)
        if b == "deepswe" and deep.SKIP:
            report.update(
                excluded=len(deep.SKIP),
                fixed_interval=[100 * points / 113, 100 * (points + len(deep.SKIP)) / 113],
            )
            save(
                folder / "excluded.json",
                [dict(id=c, score=None) for c in sorted(deep.SKIP)],
                True,
            )
        save(folder / "summary.json", report, True)

    def run(self):
        probe.account()
        assert probe.image_identity(self.runtime["image"]) == self.runtime["oci"]
        smoke = read(RELEASE / "smoke/verified.json")
        assert (
            self.runtime["oci"]["revision"] == self.base["commit"] == smoke["commit"]
            and smoke["image"] == self.runtime["image"]
            and smoke["passed"]
            and smoke["termination_http"] == 404
            and read(RELEASE / "drill/verified.json")["passed"]
        )
        if (self.out / "complete.json").exists():
            self.verify_complete()
            return
        if set(probe.active_runs()) - {r["run_id"] for r in self.records()}:
            raise ValueError("Foreign active Run")
        with (
            futures.ThreadPoolExecutor(1) as resources,
            futures.ThreadPoolExecutor(12) as grades,
            futures.ThreadPoolExecutor(6) as queries,
        ):
            prepare = {
                b: resources.submit(self.prepare, b) for b in self.ids if b in FC
            }
            retiring = {}
            jobs = {}
            finished = {}
            export_jobs = {}
            seen = set()
            rejected = set()
            owners = {c: self.out / b for c, b in self.owner.items()}
            while True:
                ready = set(self.ids) - FC
                for b, job in prepare.items():
                    if job.done():
                        job.result()
                        ready.add(b)
                for job in retiring.values():
                    if job.done():
                        job.result()
                history = self.records()
                states = list(
                    queries.map(
                        lambda r: finished.get(r["run_id"]) or recovery.status(r),
                        history,
                    )
                )
                latest = {}
                counts = collections.Counter()
                open_runs = set()
                live = recovery.live_cases(owners, self.out) if prepare else {}
                if not set(live) <= set(self.owner):
                    raise ValueError("Foreign instance")
                for i, (r, (done, rows)) in enumerate(
                    zip(history, states, strict=True), 1
                ):
                    rid = r["run_id"]
                    b = r["benchmark"]
                    folder = self.out / b
                    assert (
                        r["commit"] == self.base["commit"]
                        and r["model"] == self.model
                        and r["image"] == self.runtime["image"]
                    )
                    ack = self.out / "runs" / ("%06d" % i) / "accepted.json"
                    if not ack.exists():
                        save(ack, dict(run_id=rid, reconciled_at=now()), True)
                    assert read(ack)["run_id"] == rid
                    if done:
                        finished[rid] = (done, rows)
                    else:
                        open_runs.add(b)
                    visible = {c: v for c, v in rows.items() if v.get("sessionId")}
                    if done and not visible and rid not in rejected:
                        proof = ack.with_name("ci-rejection.json")
                        if not proof.exists():
                            if not ci_rejection(r, abra_json("status", rid, "--json")):
                                raise RuntimeError("Unresolved pre-session failure")
                            save(
                                proof,
                                dict(
                                    run_id=rid,
                                    reason="SYSTEM_NOT_FOUND_ERROR",
                                    no_sessions=True,
                                    cleanup="completed",
                                ),
                                True,
                            )
                            ops.event("ci_rejection", run_id=rid, count=len(rows))
                        assert read(proof)["run_id"] == rid
                        rejected.add(rid)
                    if visible or (done and rid not in rejected):
                        self.profile(r)
                    if b in FC:
                        ops.capture(folder, r, visible)
                    for c in r["case_ids"]:
                        assert self.owner[c] == b
                        if c in latest:
                            old, prev = latest[c]
                            loss = folder / "exports" / old["run_id"] / (c + ".json")
                            assert (
                                old["run_id"] in rejected
                                or (
                                    loss.exists()
                                    and read(loss).get("outcome") == "lost"
                                    and read(loss).get("termination_http") == 404
                                )
                                or (
                                    recovery.candidate(prev)
                                    and (
                                        folder
                                        / "failures"
                                        / old["run_id"]
                                        / (c + ".json")
                                    ).exists()
                                )
                            )
                        counts[c] += 1
                        latest[c] = (r, rows.get(c, {}))
                if not set(live) <= latest.keys():
                    raise ValueError("Unsubmitted live case")
                fc_pairs = [
                    (r, s)
                    for r, s in zip(history, states, strict=True)
                    if r["benchmark"] in FC and r["run_id"] not in rejected
                ]
                groups = ops.observations(
                    owners, [r for r, _ in fc_pairs], [s for _, s in fc_pairs]
                )
                policy = ops.adaptive(self.policy, groups)
                graded = set()
                retry = set()
                busy = set()
                starting = set()
                admitted = set()
                for c, (r, row) in latest.items():
                    rid = r["run_id"]
                    b = self.owner[c]
                    folder = self.out / b
                    path = folder / "scores" / (c + ".json")
                    init = folder / "initialization" / rid / (c + ".json")
                    if rid in rejected:
                        if counts[c] >= 3 or path.exists() or c in live:
                            raise RuntimeError("Blocked CI retry")
                        retry.add(c)
                        continue
                    if (
                        b in ("deepswe", "automation")
                        and row.get("state") in DONE
                        and row.get("taskId")
                        and not recovery.candidate(row)
                    ):
                        key = (rid, c)
                        if key not in export_jobs:
                            export_jobs[key] = queries.submit(
                                exports.reconcile, folder, r, row, live.get(c)
                            )
                        job = export_jobs[key]
                        if not job.done():
                            continue
                        outcome = job.result()
                        if outcome == "pending":
                            del export_jobs[key]
                            continue
                        if outcome == "lost":
                            if rid not in finished or c in live:
                                continue
                            if counts[c] >= 3 or path.exists():
                                raise RuntimeError(
                                    "Export loss retry cap or score conflict"
                                )
                            if not (folder / "retry" / rid / (c + ".json")).exists():
                                save(
                                    folder / "retry" / rid / (c + ".json"),
                                    dict(eligible=True, reason="required_export_lost"),
                                    True,
                                )
                                ops.event(
                                    "outer_retry_eligible",
                                    id=c,
                                    run_id=rid,
                                    attempt=counts[c],
                                    reason="required_export_lost",
                                )
                            retry.add(c)
                            continue
                        assert outcome == "verified"
                        if c in live:
                            continue
                    if c in live:
                        seen.add((rid, c))
                        if rid in finished:
                            recovery.settle_terminal(folder, r, row, live[c])
                    if row.get("state") not in DONE:
                        busy.add(c)
                        if b in FC and (rid, c) not in seen and not init.exists():
                            starting.add(c)
                        continue
                    if b in FC and not init.exists():
                        if rid in finished:
                            raise TimeoutError("Missing initialization evidence")
                        continue
                    if c in live:
                        continue
                    if not row.get("taskId") and rid not in finished:
                        continue
                    if recovery.candidate(row):
                        if rid not in finished:
                            continue
                        if b not in FC or path.exists() or counts[c] >= 3:
                            raise RuntimeError("Blocked recovery")
                        if not (folder / "retry" / rid / (c + ".json")).exists():
                            recovery.attest(folder, r, [row])
                            save(
                                folder / "retry" / rid / (c + ".json"),
                                dict(eligible=True),
                                True,
                            )
                            ops.event(
                                "outer_retry_eligible",
                                id=c,
                                run_id=rid,
                                attempt=counts[c],
                            )
                        retry.add(c)
                        continue
                    if c in jobs and jobs[c].done():
                        self.commit_score(c, r, row, jobs.pop(c).result(), counts[c])
                    if path.exists():
                        result = read(path)
                        assert (
                            result["id"],
                            result["run_id"],
                            result["session_id"],
                            result["task_id"],
                        ) == (c, rid, row["sessionId"], row["taskId"])
                        graded.add(c)
                        if rid in finished:
                            admitted.add(c)
                    elif c not in jobs:
                        jobs[c] = grades.submit(self.score, r, row)
                for b, ids in self.ids.items():
                    if b in open_runs or not set(ids) <= graded:
                        continue
                    folder = self.out / b
                    if not (folder / "summary.json").exists():
                        self.summarize(b)
                    if (
                        b in FC
                        and b not in retiring
                        and read(folder / "templates.json")["status"] != "retired"
                    ):
                        retiring[b] = resources.submit(templates.retire, folder, self)
                submitted = set(latest) - retry
                pending = self.owner.keys() - submitted
                reserved = len(busy | set(live))
                ops.current(
                    owners,
                    history,
                    states,
                    live,
                    policy,
                    reserved,
                    len(starting),
                    pending,
                    groups,
                    self.limit,
                )
                save(
                    self.out / "progress.json",
                    {
                        b: dict(
                            total=len(ids),
                            pending=len(set(ids) & pending),
                            reserved=len(set(ids) & (busy | set(live))),
                            graded=len(set(ids) & graded),
                            prepared=b in ready,
                        )
                        for b, ids in self.ids.items()
                    },
                )
                if len(graded) == len(self.owner) and not open_runs and not live:
                    for job in retiring.values():
                        job.result()
                    break
                wave = choose(
                    self.ids,
                    submitted,
                    admitted,
                    self.limit - reserved,
                    len(starting),
                    policy["width"],
                    ready,
                )
                if wave:
                    b, ids = wave
                    if b in FC:
                        time.sleep(policy["spacing_s"])
                    self.submit(b, ids, history)
                else:
                    time.sleep(10)
        if probe.active_runs() or (
            prepare
            and (
                templates.live_sandboxes()
                or set(templates.inventory()) != set(templates.PROTECTED)
            )
        ):
            raise ValueError("Unsettled inventory")
        summaries = {b: read(self.out / b / "summary.json") for b in self.ids}
        for b in prepare:
            assert read(self.out / b / "templates.json")["status"] == "retired"
        save(self.out / "results.json", summaries, True)
        files = [
            self.out / "experiment.json",
            self.out / "results.json",
            *self.out.glob("runs/*/receipt.json"),
            *self.out.glob("*/results.json"),
            *self.out.glob("*/summary.json"),
            *self.out.glob("*/templates.json"),
            *self.out.glob("*/excluded.json"),
            *self.out.glob("*/scores/*.json"),
            *self.out.glob("*/exports/*/*.json"),
            *self.out.glob("*/initialization/*/*.json"),
            *self.out.glob("*/retry/*/*.json"),
            *self.out.glob("*/failures/*/*.json"),
            *self.out.glob("*/shutdown/*.json"),
            *self.out.glob("*/replays/**/grade.json"),
            *self.out.glob("*/**/sandbox.json"),
            *self.out.glob("operations/decisions/*.json"),
        ]
        lines = [
            sha(p.read_bytes()) + "  " + str(p.relative_to(self.out))
            for p in sorted(files)
        ]
        save(self.out / "checksums.sha256", ("\n".join(lines) + "\n").encode(), True)
        save(
            self.out / "complete.json",
            dict(
                at=now(),
                manifest_sha256=sha((self.out / "checksums.sha256").read_bytes()),
                results_sha256=sha((self.out / "results.json").read_bytes()),
            ),
            True,
        )
        self.verify_complete()

    def verify_complete(self):
        assert read(self.out / "complete.json")["results_sha256"] == sha(
            (self.out / "results.json").read_bytes()
        )
        checks = self.out / "checksums.sha256"
        assert (
            sha(checks.read_bytes())
            == read(self.out / "complete.json")["manifest_sha256"]
        )
        for line in checks.read_text().splitlines():
            digest, name = line.split("  ", 1)
            assert (self.out / name).resolve().is_relative_to(self.out) and sha(
                (self.out / name).read_bytes()
            ) == digest
        summaries = read(self.out / "results.json")
        assert set(summaries) == set(self.ids)
        for b, summary in summaries.items():
            assert summary["results_sha256"] == sha(
                (self.out / b / "results.json").read_bytes()
            )


def main(stage):
    parser = argparse.ArgumentParser(
        description=__doc__, epilog="Order: " + ", ".join(SIZES)
    )
    parser.add_argument("--suite-help", action="help")
    parser.add_argument("action", choices=["run", "resume", "status", "events"])
    parser.add_argument("--env", type=Path)
    parser.add_argument("--benchmarks", nargs="+")
    parser.add_argument(
        "--concurrency", type=int, choices=range(1, 129), metavar="1..128"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--last", type=int, default=12)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Assertions required")
    os.umask(0o077)
    caller = Path(os.environ.get("ABRA_EVAL_CALLER", Path.cwd()))
    out = (caller / args.output).resolve()
    if args.env:
        args.env = caller / args.env
    if (
        out.is_relative_to(HERE)
        or HERE.is_relative_to(out)
        or out.is_relative_to(ROOT / ".private")
    ):
        raise ValueError("Use an independent public experiment directory")
    ops.OPS = out / "operations"
    manifest = out / "experiment.json"
    if args.action == "events":
        from collections import deque

        with (ops.OPS / "events.jsonl").open() as f:
            for line in deque(f, maxlen=max(0, args.last)):
                if line.endswith("\n"):
                    print(line, end="")
        return
    if args.action == "status":
        files = [
            ops.OPS / "workflow.json",
            ops.OPS / "current.json",
            out / "progress.json",
            out / "complete.json",
        ]
        print(json.dumps({p.stem: read(p) for p in files if p.exists()}, indent=2))
        return
    if args.env is None:
        parser.error("--env is required for run and resume")
    with deep.locked("evaluation"):
        if manifest.exists():
            frozen = read(manifest)
            order = names(args.benchmarks) if args.benchmarks else frozen["order"]
            limit = args.concurrency or frozen["concurrency"]
        else:
            if args.action != "run" or (out.exists() and any(out.iterdir())):
                raise ValueError("Missing identity or nonempty output")
            order = names(args.benchmarks or ["all"])
            limit = args.concurrency or 128
        exp = Experiment(out, order, limit, args.env)
        save(manifest, exp.identity, True)
        fc_replay.private_outputs[out] = exp.private
        with deep.locked("suite-" + exp.private.name):
            stage("suite", exp.run, ops.OPS)
