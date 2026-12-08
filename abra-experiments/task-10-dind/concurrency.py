"""Measure overlapping execution intervals without sampling another answer."""

import concurrent.futures, subprocess, collections, datetime as dt, hashlib, json, re, shlex, sys
from batch import D, read, require, save
from analysis_host import ssh

REMOTE = r"""
import datetime,json,sys
from pathlib import Path
def interval(s):
 p=Path(s)
 dirs=list((p/'.attempts').glob('exe_*')) or [p]
 if len(dirs)!=1:return
 files=[f for f in (dirs[0]/'state').glob('*.jsonl') if f.name not in ('events.jsonl','runner.jsonl')]
 if len(files)!=1:return
 ts=[]
 for line in files[0].open():
  if not line.strip():continue
  x=json.loads(line)
  if x.get('customType') in ('abra.request','abra.response') or (x.get('message') or {}).get('role') in ('assistant','toolResult'):
   ts.append(datetime.datetime.fromisoformat(x['timestamp'].replace('Z','+00:00')).timestamp())
 if len(ts)>1:return [min(ts),max(ts)]
for p in json.load(sys.stdin):
 try: print(json.dumps(interval(p)))
 except Exception: print('null')
"""


def historical():
    cfg = read(D / "task10-regression/config.json")
    paths = {}
    for name in ["task9-eas", "task9-infron"]:
        o = D.parent / "task-9-kimi-k31-pro" / name
        for f in o.glob("runs/*/receipt.json"):
            rec = read(f)
            if rec["prepared"] >= "2026-12-04T17:26":
                continue
            require(all(rec[k] == cfg[k] for k in ("tenant", "owner")))
            for x in read(f.with_name("observed.json"))["cases"]:
                sid = x.get("sessionId")
                if not sid:
                    continue
                require(re.fullmatch(r"ses_[\w-]+", sid) and sid not in paths)
                paths[sid] = (name, rec["run_id"])
    base = f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions/"
    lines = ssh(
        "python3 -c " + shlex.quote(REMOTE),
        json.dumps([base + s for s in paths]).encode(),
    ).splitlines()
    intervals = [
        dict(
            batch=b,
            run=r,
            session_sha256=hashlib.sha256(s.encode()).hexdigest(),
            seconds=json.loads(v),
        )
        for (s, (b, r)), v in zip(paths.items(), lines, strict=True)
    ]
    good = [x for x in intervals if x["seconds"]]

    def overlap(t):
        return [x for x in good if x["seconds"][0] <= t < x["seconds"][1]]

    t = max((x["seconds"][0] for x in good), key=lambda t: len(overlap(t)))
    summary = dict(
        peak=len(overlap(t)),
        by_batch=dict(collections.Counter(x["batch"] for x in overlap(t))),
        at=dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(),
        checked=len(good),
        missing=len(intervals) - len(good),
        method="Distinct same-owner eval-pre single-execution journals spanning the instant, first to last request, response or tool/assistant event. Historical VM mix. Administrative cap unavailable.",
    )
    save(D / "concurrency/history.json", dict(summary=summary, intervals=intervals))
    print(summary)


def corroborate():
    data = read(D / "concurrency/history.json")
    t = dt.datetime.fromisoformat(data["summary"]["at"]).timestamp()
    selected = {
        x["session_sha256"]: x
        for x in data["intervals"]
        if x["seconds"] and x["seconds"][0] <= t < x["seconds"][1]
    }

    def fetch(rid):
        a = json.loads(
            subprocess.check_output(
                ["abra", "status", rid, "--json"], stderr=subprocess.DEVNULL, timeout=90
            )
        )
        require(a["runId"] == rid)
        return rid, a["result"]

    tasks = set()
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for rid, results in pool.map(
            fetch, sorted({x["run"] for x in selected.values()})
        ):
            for x in results:
                sid = hashlib.sha256(str(x.get("sessionId")).encode()).hexdigest()
                if sid not in selected:
                    continue
                require(
                    selected[sid]["run"] == rid
                    and x["taskId"]
                    and x["taskId"] not in tasks
                    and x["sandbox"] == "v2"
                )
                tasks.add(x["taskId"])
                selected[sid]["task_sha256"] = hashlib.sha256(
                    x["taskId"].encode()
                ).hexdigest()
    require(len(tasks) == len(selected))
    data["summary"]["verified_v2_tasks"] = len(tasks)
    save(D / "concurrency/history.json", data)
    print(data["summary"])


def guests(name):
    from batch import api

    o = D / name
    private = api.PRIVATE / name
    rows = []
    for f in o.glob("scores/*.json"):
        score = read(f)
        receipt = read(private / "answers" / f.name)["archive"]["receipt"]
        rows.append(("answer", score["run_id"], score["task_id"], receipt))
    for f in private.glob("verify-results/*/archive.json"):
        rid = f.parent.name
        settled = read(o / "runs" / rid / "settled.json")
        require(settled["model_requests"] == 0)
        rows.append(("verify", rid, settled["task_id"], read(f)["receipt"]))
    require(len(set(x[2] for x in rows)) == len(rows))
    events = []
    for kind, rid, tid, r in rows:
        require(r["execution_env"] == "dind" and r["started_ms"] < r["kill_started_ms"])
        events.extend(
            [
                (r["started_ms"], 1, kind, rid, tid),
                (r["kill_started_ms"], -1, kind, rid, tid),
            ]
        )
    active = {"answer": {}, "verify": {}}
    peak = both = prev = 0
    witness = None
    for t, delta, k, rid, tid in sorted(events):
        a, v = active.values()
        if a and v:
            both += t - prev
            if not witness or t - prev > witness["ms"]:
                witness = dict(
                    start_ms=prev,
                    ms=t - prev,
                    answer=next(iter(a.values())),
                    verify=next(iter(v.values())),
                )
        if delta > 0:
            active[k][tid] = rid
        else:
            del active[k][tid]
        if len(a) + len(v) > peak:
            peak = len(a) + len(v)
            mix = dict(answer=len(a), verify=len(v), at_ms=t)
        prev = t
    snapshots = [
        x
        for l in (o / "events.jsonl").open()
        if (x := json.loads(l))["kind"] == "snapshot"
    ]
    result = dict(
        archived=len(rows),
        interval="started_ms to kill_started_ms, accepted guest receipts only",
        peak=peak,
        mix=mix,
        overlap_ms=both,
        witness=witness,
        peak_reserved=max(x["reserved"] for x in snapshots),
        model_requests_verify=0,
    )
    if name == "task10-default":
        result["joint_reservation_snapshots"] = sum(
            x["generation_reserved"] >= 1 and x["verification_reserved"] >= 1
            for x in snapshots
        )
        require(len(rows) == 4 and any(x["verification_reserved"] for x in snapshots))
    save(D / "concurrency" / (name + ".json"), result)
    print(result)


def parallel():
    import tarfile

    intervals = []
    paths = []
    for name in ("task10-default", "task10-explicit-fc"):
        o = D / name
        cfg = read(o / "config.json")
        schedule = read(o / "schedule.json")
        (prior,) = schedule["prior"]
        with tarfile.open(o / "versions" / (prior + ".tar.gz")) as archive:

            def frozen(key):
                (member,) = [
                    m
                    for m in archive.getmembers()
                    if m.name.endswith("/" + name + "/" + key + ".json")
                ]
                return json.load(archive.extractfile(member))

            require(
                frozen("config") == cfg and frozen("models") == read(o / "models.json")
            )
            require(
                dict(frozen("schedule"), prior=[prior], generation_slots=3) == schedule
            )
        runs = {
            p.parent.name: read(p)
            for p in o.glob("runs/*/receipt.json")
            if read(p)["kind"] == "answer"
        }
        require(
            set(runs) == {r["run"] for r in read(o / "parallel.json")["answers"]}
            and len(runs) == 3
        )
        require(
            sorted(i for r in runs.values() for i in r["ids"])
            == sorted(schedule["ids"])
        )
        for rid, r in runs.items():
            score = read(o / "scores" / (r["ids"][0] + ".json"))
            require(score["run_id"] == rid and score["sample"] == 1)
            sid = score["session_id"]
            require(re.fullmatch(r"ses_[\w-]+", sid))
            paths.append(
                f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions/{sid}"
            )
            intervals.append(
                dict(
                    batch=name,
                    run=rid,
                    benchmark=r["benchmark"],
                    prior=r["identity"] == prior,
                )
            )
    raw = ssh("python3 -c " + shlex.quote(REMOTE), json.dumps(paths).encode())
    for row, line in zip(intervals, raw.splitlines(), strict=True):
        row["seconds"] = json.loads(line)
        require(row["seconds"])
    duration = min(r["seconds"][1] for r in intervals) - max(
        r["seconds"][0] for r in intervals
    )
    require(sum(r["prior"] for r in intervals) == 2 and duration > 0)
    save(
        D / "concurrency/parallel.json",
        dict(six_active_seconds=duration, intervals=intervals),
    )
    print("Six overlapping answer journals, seconds", duration)


def replay():
    from dispatch import capacities, dispatch
    from batch import G

    cfg = read(G / "setup/config.json")
    limits = capacities(cfg)
    require(limits == (128, 16, 144))
    evidence = []
    for line in (D / "task10-regression/events.jsonl").open():
        x = json.loads(line)
        if (
            x["kind"] != "snapshot"
            or x["capacity"] != 128
            or x["reserved"] != 128
            or not x["verification_ready"]
            or x["paused"]
            or x["pilot"]
        ):
            continue
        held = x["verification_reserved"]
        busy = x["reserved"] - held
        groups = [
            (k, list(range(v["pending"])), True, False, 0)
            for k, v in x["benchmarks"].items()
            if v["scored"]
        ]
        waves, graders = dispatch(
            groups, list(range(x["verification_ready"])), limits, busy, held
        )
        added = sum(len(ids) for _, ids in waves)
        require(added + busy <= 128 and len(graders) + held <= 16 and not x["eligible"])
        evidence.append(
            dict(
                at=x["at"],
                busy=busy,
                held=held,
                waiting=x["verification_ready"],
                add_answers=added,
                add_checks=len(graders),
            )
        )
    require(evidence and all(x["add_checks"] for x in evidence))
    summary = dict(
        snapshots=len(evidence),
        all_generation_busy=sum(x["busy"] == 128 for x in evidence),
        max_new_checks=max(x["add_checks"] for x in evidence),
        max_total=max(128 + x["add_answers"] + x["add_checks"] for x in evidence),
        method="Independent scheduling decisions on frozen counts, already validated benchmarks only. No submission, no simulated completion. Repeated observations may refer to the same tasks.",
    )
    save(D / "concurrency/replay.json", dict(summary=summary, observations=evidence))
    print(summary)


if __name__ == "__main__":
    if sys.argv[1:] == ["replay"]:
        replay()
    elif sys.argv[1:] == ["parallel"]:
        parallel()
    elif sys.argv[1:] == ["history"]:
        historical()
        corroborate()
    else:
        guests(sys.argv[1])
