"""Recompute fixed-denominator transitions, archive identities and sampled resource evidence."""

import concurrent.futures
import base64, collections, datetime, json, os, statistics, sys, traceback
from pathlib import Path
from batch import D, OLD, P, ORDER, read, api, answer, cases, verify, require, save
from dispatch import enabled


def distribution(values):
    data = sorted(x for x in values if isinstance(x, (int, float)))
    return dict(
        n=len(data),
        missing=len(values) - len(data),
        median=statistics.median(data) if data else None,
        p95=data[(95 * len(data) - 1) // 100] if data else None,
        maximum=max(data, default=None),
        minimum=min(data, default=None),
    )


def utilization(out):
    rows = [
        x
        for line in (out / "events.jsonl").read_bytes().splitlines()
        if line and (x := json.loads(line))["kind"] in ("snapshot", "reserve")
    ]
    seconds = collections.Counter()
    a = {}
    for event, b in zip(rows, rows[1:]):
        if event["kind"] == "snapshot":
            a = dict(event)
        else:
            n = event["count"]
            a["reserved"] += n
            a["free"] -= n
            if event["verification"]:
                a["verification_reserved"] += n
        require(a["free"] >= 0)
        dt = (
            datetime.datetime.fromisoformat(b["time"])
            - datetime.datetime.fromisoformat(event["time"])
        ).total_seconds()
        require(dt >= 0)
        reserved = a["reserved"]
        grading = a.get("verification_reserved", 0)
        seconds["capacity"] += dt * a["capacity"]
        seconds["answers"] += dt * (reserved - grading)
        seconds["verification"] += dt * grading
        seconds["queued"] += dt * a["queued"]
        seconds["running"] += dt * a["running"]
        seconds["unobserved_or_other"] += dt * max(
            0, reserved - a["queued"] - a["running"]
        )
        reason = a.get("blocked_by") or (
            "dispatch"
            if a["eligible"]
            else "pilot"
            if a["pilot"]
            else "tail"
            if not any(v["pending"] for v in a["benchmarks"].values())
            else "unattributed"
        )
        seconds["idle_" + reason] += dt * a["free"]
    events = [
        json.loads(line)
        for line in (out / "events.jsonl").read_bytes().splitlines()
        if line
    ]
    activity = [x for x in events if x["kind"] == "activity"]
    cross = {}
    current = None
    for x in events:
        if x["kind"] == "snapshot":
            current = x
        if x["kind"] != "reserve" or x["verification"] or not current:
            continue
        rec = read(out / "runs" / x["run"] / "receipt.json")
        b = rec["benchmark"]
        if (
            not current["pilot"]
            and b not in cross
            and any(
                current["benchmarks"][k]["reserved"] for k in ORDER[: ORDER.index(b)]
            )
        ):
            cross[b] = dict(
                time=x["time"],
                run=x["run"],
                count=x["count"],
                observed_at=current["at"],
                benchmarks=current["benchmarks"],
                verification_reserved=current["verification_reserved"],
            )
    require(
        abs(
            seconds["capacity"]
            - seconds["answers"]
            - seconds["verification"]
            - sum(v for k, v in seconds.items() if k.startswith("idle_"))
        )
        < 0.01
    )
    return dict(
        cross_dispatch=cross,
        activity_samples=len(activity),
        observed_running=distribution(
            [r.get("guest_states", {}).get("running", 0) for r in activity]
        ),
        unknown_guest=distribution(
            [r.get("guest_states", {}).get("unknown", 0) for r in activity]
        ),
        pending_response=distribution([r["pending_response"] for r in activity]),
        activity_read_errors=sum(x["kind"] == "activity_unknown" for x in events),
        peak_observed_limit_count=max((r["limited"] for r in activity), default=None),
        snapshots=sum(r["kind"] == "snapshot" for r in rows),
        slot_seconds=seconds,
    )


def checked(out, private, cid):
    score = read(out / "scores" / (cid + ".json"))
    path = private / "answers" / (cid + ".json")
    require(
        api.sha(path.read_bytes())
        == score["sha256"]
        == path.with_suffix(".sha256").read_text()
    )
    a = read(path)
    require(
        all(score[k] == v for k, v in a["identity"].items())
        and score["sample"] == 1
        and score["id"] == cid
    )
    run = out / "runs" / score["run_id"]
    require(
        cid in read(run / "receipt.json")["ids"] and (run / "settled.json").exists()
    )
    return score, a["archive"]


def recompute(out, private, cid, score, a):
    b = score["benchmark"]
    if a["length"]:
        require(
            score["score"] == 0
            and score["reason"] == "length"
            and (b != "office" or score["exact"] == 0)
        )
    elif b != "deepswe":
        rr = answer.external(private, cid, b, a)
        require(all(score[k] == rr[k] for k in ("score", "exact") if k in rr))
    else:
        patch = base64.b64decode(a["artifact"], validate=True)
        record = read(out / "deep" / cid / "formal/result.json")
        require(api.sha(patch) == record["patch"] == a["receipt"]["patch_sha256"])
        if score.get("verification_run"):
            rid = score["verification_run"]
            proof = read(out / "runs" / rid / "settled.json")
            require(
                proof["result"] == record
                and proof["model_requests"] == 0
                and record["archive_sha256"] == score["sha256"]
            )
            folder = private / "verify-results" / rid
            code = int((folder / "exit-code").read_text())
            require(code == record["exit_code"])
        else:
            folder = private / "deep" / cid / "formal"
            code = record["exit"]
        for name, h in record["files"].items():
            require(api.sha((folder / name).read_bytes()) == h)
        rr = verify.evaluate_files(
            private / "sources/deep", cid, folder, code, record["files"]
        )
        require(
            rr["reward"] == score["score"]
            and all(record[k] == v for k, v in rr.items())
        )


def metrics(r):
    def span(a, b):
        return (
            (r[b] - r[a]) / 1000
            if all(isinstance(r.get(k), int) for k in (a, b))
            else None
        )

    return dict(
        init_after_pull_s=span("pull_finished_ms", "started_ms"),
        pull_s=span("pull_started_ms", "pull_finished_ms"),
        answer_or_test_s=span("started_ms", "answer_finished_ms"),
        export_s=span("answer_finished_ms", "export_finished_ms"),
        cleanup_s=span("kill_started_ms", "kill_finished_ms"),
        memory_peak_bytes=r.get("memory_peak_bytes"),
        sampled_memory_bytes=r.get("sampled_memory_bytes"),
        outer_min_free_bytes=r.get("disk_free_bytes", {}).get("minimum"),
        guest_min_free_bytes=r.get("guest_disk_free_bytes", {}).get("minimum"),
    )


def pilot(out):
    private = api.PRIVATE / out.name
    evidence = {}
    for path in sorted((out / "scores").glob("*.json")):
        cid = path.stem
        s, a = checked(out, private, cid)
        b = s["benchmark"]
        require(b not in evidence)
        r = a["receipt"]
        run = out / "runs" / s["run_id"]
        profile = read(run / "profile.json")
        require(
            profile["context"] == 1048576
            and profile["max_tokens"] == 262144
            and profile["model"] == "deepseek-v4.1-flash-1017"
        )
        require(
            r["kill_ok"]
            and r["archive_verified"]
            and a["requests"]
            and a["tool_results"]
            and a["replay_checks"]
        )
        recompute(out, private, cid, s, a)
        again = answer.score(out, cid, b)
        require(all(s[k] == v for k, v in again.items()))
        proof = {
            k: s[k]
            for k in (
                "id",
                "sample",
                "run_id",
                "session_id",
                "task_id",
                "score",
                "reason",
                "sha256",
                "requests",
                "replay_checks",
                "verification_run",
            )
            if k in s
        }
        proof.update(
            tool_results=a["tool_results"], same_archive_rescored=True, kill_ok=True
        )
        if b == "deepswe":
            (replayed,) = (D / "probes/pilot").glob("runs/*/settled.json")
            rr = read(replayed)["result"]
            require(rr["archive_sha256"] == s["sha256"] and rr["reward"] == s["score"])
            proof.update(independent_replay=rr["run_id"])
        evidence[b] = proof
    require(list(b for b in ORDER if b in evidence) == ORDER[: len(evidence)])
    save(out / "validated.json", evidence)


def compare(out):
    private = api.PRIVATE / out.name
    schedule = read(out / "schedule.json")
    summary = {}
    pairs = []
    resources = collections.defaultdict(list)
    images = set()
    for b in ORDER:
        ids = enabled(
            schedule, verify.LOCK if b == "deepswe" else cases.lock(b)["order"]
        )
        records = []

        def one(cid):
            old, historical_archive = checked(OLD, P, cid)
            if not (out / "scores" / (cid + ".json")).exists():
                return None
            new, a = checked(out, private, cid)
            recompute(out, private, cid, new, a)
            row_metrics = []
            row_metrics.append(
                dict(
                    **metrics(a["receipt"]),
                    **{
                        k: new.get(k)
                        for k in (
                            "queued_ms",
                            "run_ms",
                            "model_ms",
                            "input_tokens",
                            "output_tokens",
                            "requests",
                            "replay_checks",
                        )
                    },
                )
            )
            if new.get("verification_run"):
                r = read(
                    private
                    / "verify-results"
                    / new["verification_run"]
                    / "archive.json"
                )["receipt"]
                proof = read(out / "runs" / new["verification_run"] / "settled.json")
                row_metrics.append(
                    dict(
                        **metrics(r),
                        **{k: proof.get(k) for k in ("queued_ms", "run_ms")},
                    )
                )
            record = dict(id=cid, benchmark=b)
            for key, score in (("fc", old), ("current", new)):
                record[key] = {
                    k: score[k]
                    for k in (
                        "sample",
                        "run_id",
                        "session_id",
                        "task_id",
                        "score",
                        "exact",
                        "reason",
                        "stop",
                        "verification_run",
                    )
                    if k in score
                }
            for key, archive in (("fc", historical_archive), ("current", a)):
                item = record[key]
                if not item["score"] and item["reason"] != "length":
                    if b == "office" and not archive["answer"].strip():
                        item["reason"] = (
                            "budget_empty"
                            if archive["receipt"].get("budget_exhausted")
                            else "empty_answer"
                        )
                    if b == "automation":
                        item["reason"] = "assertions_failed"
                    if b == "deepswe" and archive.get("artifact") == "":
                        item["reason"] = "empty_patch"
            record["flags"] = [
                key
                for key in (
                    "oom_observed",
                    "budget_exhausted",
                    "step_limit_reached",
                    "active_timeout",
                )
                if a["receipt"].get(key)
            ]
            return record, row_metrics

        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            for value in pool.map(one, ids):
                if value is None:
                    continue
                record, measurements = value
                images.add(cases.image(b, record["id"]))
                resources[b].append(measurements[0])
                if len(measurements) > 1:
                    resources["verify"].append(measurements[1])
                records.append(record)
        pairs.extend(records)
        for col in ["exact", "score"] if b == "office" else ["score"]:
            transitions = collections.Counter(
                dict.fromkeys(("both_right", "both_wrong", "fc_only", "new_only"), 0)
            )
            historical = collections.Counter()
            reasons = collections.Counter()
            examples = {}
            for r in records:
                x, y = r["fc"][col], r["current"][col]
                require(x in (0, 1) and y in (0, 1))
                key = ["both_wrong", "new_only", "fc_only", "both_right"][2 * x + y]
                transitions[key] += 1
                examples.setdefault(key, r)
                for flag in r["flags"]:
                    examples.setdefault(flag, r)
                if not x:
                    historic = (
                        "outside_exact"
                        if col == "exact" and r["fc"]["score"]
                        else r["fc"]["reason"]
                    )
                    historical[historic] += 1
                    examples.setdefault("fc_" + historic, r)
                if not x:
                    examples.setdefault("fc_negative", r)
                if not y:
                    examples.setdefault("current_" + r["current"]["reason"], r)
                    reasons[
                        "outside_exact"
                        if col == "exact" and r["current"]["score"]
                        else r["current"]["reason"]
                    ] += 1
            before = transitions["both_right"] + transitions["fc_only"]
            after = transitions["both_right"] + transitions["new_only"]
            summary[b + "_" + col] = dict(
                n=len(ids),
                settled=len(records),
                missing=len(ids) - len(records),
                paired_fc=before,
                paired_current=after,
                delta_pp=(after - before) * 100 / len(ids)
                if len(records) == len(ids) and ids
                else None,
                transitions=transitions,
                failures=reasons,
                fc_failures=historical,
                examples=examples,
            )
    save(out / "pairs.json", pairs)
    save(
        out / "comparison.json",
        dict(
            columns=summary,
            images=len(images),
            utilization=utilization(out),
            resources={
                b: {k: distribution([r[k] for r in rows]) for k in rows[0]}
                for b, rows in resources.items()
            },
        ),
    )


def quill(out):
    import subprocess, tempfile

    cid = "quill-shared-toolbar-focus"
    src = P / "sources/deep" / cid / "tests"
    cfg = read(src / "config.json")
    groups = {k: set(cfg[k + "_node_ids"]) for k in ("f2p", "p2p")}
    expected = {f"[{k}] {n}": k for k, names in groups.items() for n in names}
    require(
        len(groups["f2p"]) == 13
        and len(groups["p2p"]) == 22
        and groups["f2p"].isdisjoint(groups["p2p"])
    )
    p = api.PRIVATE / out.name
    patches = {}
    for name, o, priv, extra in [
        ("old", OLD, P, "toolbarShared.spec.ts"),
        ("current", out, p, "shared-toolbar.spec.ts"),
    ]:
        raw = base64.b64decode(checked(o, priv, cid)[1]["artifact"], validate=True)
        paths = [
            t.decode()[2:]
            for line in raw.splitlines()
            if line.startswith(b"diff --git ")
            for t in line.split()[2:]
        ]
        require(
            paths
            and all(
                ".." not in path
                and (
                    path.startswith("packages/quill/src/")
                    or path == "packages/quill/test/unit/modules/" + extra
                )
                for path in paths
            )
        )
        patches[name] = api.sha(raw)
    results = {}
    for label, o, priv, key in [
        ("formal", out, p, "current"),
        ("historical", D / "task10-quill", None, "old"),
        ("negative", D / "probes/quill-nop", None, None),
        ("repeat", D / "probes/quill-current", None, "current"),
        ("feedback_positive", D / "task10-feedback-quill", None, "current"),
        ("feedback_negative", D / "task10-feedback-quill-nop", None, None),
    ]:
        r = read(o / "deep" / cid / "formal/result.json")
        rid = r["run_id"]
        settled = read(o / "runs" / rid / "settled.json")
        folder = (
            (priv or api.PRIVATE / D.name / "probes" / o.name) / "verify-results" / rid
        )
        require(
            r["base"] == cfg["base_commit"]
            and r["patch"] == (patches[key] if key else api.sha(b""))
            and r["image"] == cases.image("deepswe", cid)
            and r["exit_code"] == 0
            and not r["apply_failed"]
        )
        require(
            all(api.sha((folder / k).read_bytes()) == v for k, v in r["files"].items())
        )
        names = ("config.json", "test.sh", "test.patch", "grader.py")
        pinned = {
            k: api.sha(verify.checked(P / "sources/deep", cid, "tests/" + k))
            for k in names
        }
        submitted = read(o / "runs" / rid / "receipt.json")["inputs"][cid]["files"]
        actual = read(folder / "archive.json")["receipt"]
        require(
            actual["model_requests"] == 0
            and actual["kill_ok"]
            and actual["archive_verified"]
        )
        for k, h in dict(pinned, **{"model.patch": r["patch"]}).items():
            require(submitted[k] == actual["verification"]["files"][k] == h)
        output = (folder / "test-stdout.txt").read_text()
        require(
            all(
                ("JUNIT report written to /logs/verifier/" + n + ".xml") in output
                and ("[verifier] " + n + "-ctrf.json ok") in output
                for n in ("base", "new")
            )
        )
        tests = read(folder / "ctrf.json")["results"]["tests"]
        statuses = {x["name"]: x["status"] for x in tests}
        require(
            len(tests) == 35
            and statuses.keys() == expected.keys()
            and all("missing from report" not in x.get("message", "") for x in tests)
        )
        counts = {
            k: collections.Counter(statuses[n] for n in expected if expected[n] == k)
            for k in groups
        }
        require(
            all(counts[k]["passed"] == r[k + "_passed"] for k in groups)
            and int(all(v == "passed" for v in statuses.values()))
            == r["reward"]
            == int(bool(key))
        )
        require(counts["p2p"]["passed"] == 22 and (key or counts["f2p"]["failed"] > 0))
        results[label] = dict(
            run=rid,
            patch=r["patch"],
            reward=r["reward"],
            counts=counts,
            exact_node_set=True,
            official_input_hashes_match=True,
            model_requests=0,
            missing=0,
            duplicate=0,
            official_reports=["base", "new"],
            ctrf=r["files"]["ctrf.json"],
            settled=bool(settled),
        )
    # Exercise the publisher's unmodified grade command using synthetic reports.
    # Only redirect input/output paths in the copied config.
    trials = {}
    with tempfile.TemporaryDirectory(dir=api.PRIVATE / D.name) as td:
        tmp = Path(td)
        cfg["grade"]["reports"] = [str(tmp / "input.json")]
        (tmp / "config.json").write_text(json.dumps(cfg))
        for mode in (
            "all",
            "missing_f2p",
            "missing_p2p",
            "skipped",
            "duplicate_failure",
            "empty",
        ):
            rows = [
                dict(name=n, status="passed") for k in groups for n in sorted(groups[k])
            ]
            if mode == "empty":
                rows = []
            if mode == "missing_f2p":
                rows.pop(0)
            if mode == "missing_p2p":
                rows.pop()
            if mode == "skipped":
                rows[0]["status"] = "skipped"
            if mode == "duplicate_failure":
                rows.append(dict(rows[0], status="failed"))
            (tmp / "input.json").write_text(json.dumps(dict(results=dict(tests=rows))))
            subprocess.run(
                [sys.executable, "-B", src / "grader.py", "grade"],
                cwd=tmp,
                env=dict(os.environ, TESTS_DIR=td, VERIFIER_DIR=td),
                capture_output=True,
                check=True,
                timeout=30,
            )
            trials[mode] = read(tmp / "reward.json")["reward"]
            require(trials[mode] == int(mode == "all"))
    save(
        D / "calibration/quill.json",
        dict(
            source={
                k: api.sha((src / k).read_bytes())
                for k in ("config.json", "test.sh", "test.patch", "grader.py")
            },
            no_official_test_or_runner_edits=True,
            expected_sha256=api.sha(cases.encoded(expected)),
            runs=results,
            synthetic_grader=trials,
        ),
    )


PARTIAL_PROGRAM = """import json,base64,sys
from pathlib import Path
from automationbench.rubric import partial_credit,task_completed_correctly
from automationbench.schema.world import WorldState
for line in sys.stdin:
 p,cid=json.loads(line)
 p=Path(p)
 t=json.loads((p/'references'/(cid+'.json')).read_bytes())
 a=json.loads((p/'answers'/(cid+'.json')).read_bytes())['archive']
 state=dict(info=dict(assertions=t['checks']),initial_state=t['initial']['initial_state'],world=WorldState.model_validate_json(base64.b64decode(a['artifact'],validate=True)))
 f=partial_credit(state)
 print(json.dumps([f,int(task_completed_correctly(state))]),flush=True)
"""


def audit(out, replacement=None):
    import subprocess

    chosen = set(read(replacement / "schedule.json")["ids"]) if replacement else set()
    private = api.PRIVATE / out.name
    program = PARTIAL_PROGRAM
    proc = subprocess.Popen(
        [private / "automation-env/bin/python", "-B", "-c", program],
        env=dict(
            os.environ,
            PYTHONPATH=str(private / "sources/automation"),
            AUTOMATIONBENCH_STRICT_ASSERTIONS="1",
        ),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    counts = collections.defaultdict(collections.Counter)
    examples = {}
    same = collections.Counter()
    transitions = collections.defaultdict(collections.Counter)
    timing = collections.defaultdict(list)
    resources = collections.defaultdict(list)
    try:
        for b in ORDER:
            for cid in verify.LOCK if b == "deepswe" else cases.lock(b)["order"]:
                terms = []
                identities = []
                scores = []
                active = replacement if cid in chosen else out
                for side, root, p in [
                    ("fc", OLD, P),
                    ("dind", active, api.PRIVATE / active.name),
                ]:
                    s, a = checked(root, p, cid)
                    r = a["receipt"]
                    if side == "dind":
                        require(
                            r["archive_verified"]
                            and r["kill_ok"]
                            and r["image"] == cases.image(b, cid)
                        )
                        resources[b].append(r["guest_disk_total_bytes"])
                    flags = [
                        k
                        for k in (
                            "budget_exhausted",
                            "step_limit_reached",
                            "oom_observed",
                            "active_timeout",
                        )
                        if r.get(k)
                    ]
                    termination = "+".join(flags) or s.get("stop", "unknown")
                    reason = s["reason"]
                    if b == "automation":
                        terms.append(
                            "time"
                            if r.get("budget_exhausted")
                            else "step"
                            if r.get("step_limit_reached")
                            else "normal"
                        )
                        for key in ("steps", "run_ms", "model_ms", "output_tokens"):
                            timing[side + "/" + key].append(s.get(key))
                        proc.stdin.write(json.dumps([str(p), cid]) + "\n")
                        proc.stdin.flush()
                        partial, strict = json.loads(proc.stdout.readline())
                        require(strict == s["score"])
                        reason = (
                            "pass" if strict else "partial" if partial > 0 else "none"
                        )
                    identity = api.sha(
                        (a["answer"] if b == "office" else a["artifact"]).encode()
                    )
                    identities.append(identity)
                    scores.append(s["score"])
                    for col in ["exact", "score"] if b == "office" else ["score"]:
                        key = "/".join([b, col, side])
                        category = "/".join([termination, str(s[col]), reason])
                        counts[key][category] += 1
                        examples.setdefault(
                            key + "/" + category,
                            dict(
                                **{
                                    k: s[k]
                                    for k in (
                                        "id",
                                        "sample",
                                        "run_id",
                                        "session_id",
                                        "task_id",
                                        "score",
                                    )
                                },
                                exact=s.get("exact"),
                                stop=s.get("stop"),
                                steps=r.get("steps"),
                                platform_state=s.get("platform_state"),
                                archive_sha256=s["sha256"],
                                verification_run=s.get("verification_run"),
                            ),
                        )
                if b == "automation":
                    for group in (
                        "domain/" + cid.split("-")[0],
                        "termination/" + "/".join(terms),
                    ):
                        transitions[group]["".join(map(str, scores))] += 1
                same[
                    b
                    + "/same_output/"
                    + str(identities[0] == identities[1])
                    + "/same_score/"
                    + str(scores[0] == scores[1])
                ] += 1
    finally:
        proc.stdin.close()
        proc.wait()
    require(proc.returncode == 0)
    save(
        (replacement or out) / "audit-summary.json",
        dict(
            counts=counts,
            paired=same,
            automation_transitions=transitions,
            automation_timing={k: distribution(v) for k, v in timing.items()},
            guest_disk_bytes={b: distribution(v) for b, v in resources.items()},
            examples=examples,
        ),
    )


def window(out):
    import subprocess

    def allocation(rid, backend):
        raw = json.loads(
            subprocess.check_output(
                ["abra", "profile", "--run", rid, "--json"],
                stderr=subprocess.DEVNULL,
                timeout=90,
            )
        )
        expected = (
            dict(cpuMillis=4000, memoryMiB=12288)
            if backend == "dind"
            else dict(cpuMillis=2000, memoryMiB=4096)
        )
        require(raw["resources"] == expected)
        return expected

    private = api.PRIVATE / out.name
    routing = read(out / "backends.json")
    config = read(out / "config.json")
    schedule = read(out / "schedule.json")
    retirement = read(out / "retirement.json")
    require(
        retirement["readback"]
        and len(schedule["ids"]) == 3
        and schedule.get("generation_slots", config["slots"])
        == (3 if out.name in ("task10-default", "task10-explicit-fc") else 1)
    )
    stamp = lambda s: datetime.datetime.fromisoformat(s).timestamp()
    events = [
        json.loads(line) for line in (out / "events.jsonl").read_bytes().splitlines()
    ]
    start = min(
        [stamp(e["time"]) for e in events]
        + [stamp(read(p)["started"]) for p in out.rglob("templates.json")]
    )
    end = stamp(retirement["at"])
    rows = {}
    for cid in schedule["ids"]:
        s, a = checked(out, private, cid)
        b = s["benchmark"]
        rec = read(out / "runs" / s["run_id"] / "receipt.json")
        profile = read(out / "runs" / s["run_id"] / "profile.json")
        require(
            profile["model"] == config["model"]
            and profile["context"] == 1048576
            and profile["max_tokens"] == 262144
            and profile["image"] == config["image"]
            and rec["commit"] == config["commit"]
        )
        recompute(out, private, cid, s, a)
        r = a["receipt"]
        require(
            r["execution_env"] == routing[b]
            and (
                r["kill_ok"]
                or (
                    routing[b] == "fc"
                    and s["sandbox_id"] == r["sandbox_id"]
                    and s["termination_http"] == 404
                    and api.gone(r["sandbox_id"]) == 404
                )
            )
            and (
                r["archive_verified"]
                or (
                    routing[b] == "fc"
                    and b == "office"
                    and r["artifact_mode"] == "final_message"
                    and not r.get("required_artifact")
                    and isinstance(a["answer"], str)
                )
            )
            and a["requests"] > 0
        )
        row = {
            k: s[k]
            for k in (
                "id",
                "sample",
                "run_id",
                "session_id",
                "task_id",
                "score",
                "exact",
                "reason",
                "queued_ms",
                "run_ms",
                "model_ms",
                "input_tokens",
                "output_tokens",
                "requests",
                "replay_checks",
                "verification_run",
            )
            if k in s
        }
        row.update(
            backend=routing[b],
            allocation=allocation(s["run_id"], routing[b]),
            reserve_to_grade_s=stamp(s["graded"]) - stamp(rec["prepared"]),
            **metrics(r),
        )
        if routing[b] == "fc":
            folder = out / "deep" / cid if b == "deepswe" else out / b
            ledger = read(folder / "templates.json")
            (item,) = ledger["items"].values()
            require(
                ledger["state"] == "retired"
                and s["termination_http"] == 404
                and item["template_id"] == s["template_id"]
            )
            attempts = r["creation_attempts"]
            row.update(
                template_s=stamp(item["ready"]) - stamp(ledger["started"]),
                creation_s=(attempts[-1]["ended_ms"] - attempts[0]["began_ms"]) / 1000,
                init_s=(
                    r["initialization"]["finished_ms"]
                    - r["initialization"]["started_ms"]
                )
                / 1000,
                kill_acknowledged=r["kill_ok"],
                fc_occupied_s=(r["kill_finished_ms"] - attempts[0]["began_ms"]) / 1000
                if r["kill_ok"]
                else None,
                creation_attempts=len(attempts),
                termination_http=404,
            )
            if b == "deepswe":
                result = read(folder / "formal/result.json")
                closed = read(folder / "formal/sandbox.json")
                require(
                    closed["termination_http"] == 404
                    and result["sandbox_id"] != s["sandbox_id"]
                )
                row.update(
                    verification_s=stamp(closed["ended"])
                    - stamp(read(folder / "formal/testing.json")["start"]),
                    fc_verify_occupied_s=stamp(closed["ended"])
                    - stamp(closed["attempts"][0]["start"]),
                    verification_http=404,
                )
        else:
            require(r["image"] == cases.image(b, cid))
            row["init_s"] = (r["started_ms"] - r["pull_started_ms"]) / 1000
            row["creation_s"] = (r["started_ms"] - r["pull_started_ms"]) / 1000
            if b == "deepswe":
                folder = out / "runs" / s["verification_run"]
                verification = read(folder / "settled.json")
                require(verification["model_requests"] == 0)
                row["verification_run_ms"] = verification["run_ms"]
                row["verification_allocation"] = allocation(
                    s["verification_run"], "dind"
                )
                row["verification_s"] = stamp(
                    read(folder / "settled.json")["at"]
                ) - stamp(read(folder / "receipt.json")["prepared"])
        rows[b] = row
    require(set(rows) == set(ORDER))
    save(
        out / "window.json",
        dict(
            start_epoch=start,
            end_epoch=end,
            elapsed_s=end - start,
            cases_per_hour=10800 / (end - start),
            explicit=config.get("backends"),
            routing=routing,
            retirement=retirement,
            rows=rows,
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        (
            quill
            if sys.argv[2:] == ["quill"]
            else audit
            if sys.argv[2:] == ["audit"]
            else pilot
            if sys.argv[2:] == ["pilot"]
            else window
            if sys.argv[2:] == ["window"]
            else compare
        )(D / sys.argv[1])
    except Exception as e:
        sys.exit(
            str(
                (
                    type(e).__name__,
                    [
                        (Path(f.filename).name, f.lineno)
                        for f in traceback.extract_tb(e.__traceback__)[-5:]
                    ],
                )
            )
        )
