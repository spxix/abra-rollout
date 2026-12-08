"""Separate, source-pinned Task-10/11 budget comparison. Never replace a formal answer."""

import collections
import functools
import json
import operator
import os
import shutil
import sys
import tarfile
import zipfile
from pathlib import Path

import compare as c
from backends.abra import require
from core import ledger
from core.archive import material
from core.files import encoded, freeze, read, sha, write
from core.grade import original
from core.prepare import PRIVATE

D = c.D
A = D.parent / "task-10-dind"
P = c.P
B = ("deepswe", "office", "automation")
E = D / "timeouts"


def link(path, target):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.symlink_to(target, target_is_directory=True)
    require(path.resolve() == target.resolve())


def select():
    pairs = []
    for b in B:
        for cid, (folder, r) in c.baseline("official", b).items():
            s = ledger.Sample(b, cid, 1)
            proof = read(c.root / s.path / "answer.json")["artifacts"]
            new, _ = original(c.root, s, proof, "answer")
            old = c.pinned(P / folder.name / "answers" / (cid + ".json"), r["sha256"])[
                "archive"
            ]
            rec = read(folder / "runs" / r["run_id"] / "receipt.json")
            pair = {
                "dataset": b,
                "case": cid,
                "old_source": folder.name,
                "version": rec["identity"],
                "old_run": r["run_id"],
                "new_run": proof["identity"]["run"],
                "old_score": r["score"],
                "new_score": read(c.root / s.path / "score.json")["result"]["score"],
                "old_timeout": old["receipt"]["budget_exhausted"],
                "new_timeout": new["receipt"]["budget_exhausted"],
            }
            require(
                type(pair["old_timeout"]) is bool and type(pair["new_timeout"]) is bool
            )
            pairs.append(pair)
    require(
        len(pairs) == 846 and len({(r["dataset"], r["case"]) for r in pairs}) == 846
    )
    freeze(E / "pairs.json", pairs)
    print(
        collections.Counter(
            (r["dataset"], r["old_timeout"], r["new_timeout"]) for r in pairs
        )
    )


def runtime(version):
    home = P.parent / (".task11-runtime-" + version[:8])
    if version == "new":
        info = read(c.root / "runtime.json")
        z = D / info["snapshot"]
        require(sha(z.read_bytes()) == info["sha256"])
        base = home
        with zipfile.ZipFile(z) as archive:
            for name, digest in read(c.root / "manifest.json")["versions"].items():
                data = archive.read(name)
                require(sha(data) == digest)
                write(base / name, data)
        return base
    v = A / "task10-regression/versions"
    manifest = v / (version + ".json")
    require(sha(manifest.read_bytes()) == version)
    hashes = read(manifest)["files"]
    require(
        sha(Path(shutil.which("abra")).resolve().read_bytes()) == hashes["client.js"]
    )
    with tarfile.open(v / (version + ".tar.gz")) as src:
        for m in src:
            if not m.name.startswith(("general-eval/", "examples/deepseek/")):
                continue
            require(m.isfile() and ".." not in Path(m.name).parts)
            data = src.extractfile(m).read()
            require(sha(data) == hashes[Path(m.name).name])
            if m.name.startswith("examples/"):
                require((P.parent / m.name).read_bytes() == data)
            else:
                write(home / Path(m.name).relative_to("general-eval"), data)
    return home


def prepare(version, rows, attempt=1):
    base = runtime(version)
    out = D / ("timeout-" + version[:8] + "-" + str(attempt))
    source = c.root if version == "new" else A / "task10-regression"
    cfg = read(source / "config.json")
    ids = {b: [r["case"] for r in rows if r["dataset"] == b] for b in B}
    ids = {b: v for b, v in ids.items() if v}
    require(ids)
    freeze(
        out / "source.json",
        {
            "version": version,
            "source": source.name,
            "attempt": attempt,
            "selection": sha(encoded(ids)),
        },
    )
    if version == "new":
        cfg.update(slots=min(36, len(rows)), verification_slots=12)
        freeze(out / "config.json", cfg)
        schedule = out / "schedule.json"
        selection = {"order": list(ids), "ids": ids}
        if schedule.exists():
            current = read(schedule)
            current.pop("generation_slots", None)
            require(current == selection)
        else:
            freeze(schedule, selection)
        freeze(
            PRIVATE / "experiments" / out.name / "owner.json",
            {"experiment": str(out.resolve())},
        )
        cases = {b: {} for b in ids}
        originals = {
            ledger.Sample(**r["sample"]): r["inputs"]
            for r in read(source / "manifest.json")["rows"]
        }
        for r in rows:
            s = ledger.Sample(r["dataset"], r["case"], 1)
            m = originals[s]
            require(
                m["backend"] == "dind" and (source / s.path / "score.json").exists()
            )
            for name, h in {
                "reference.json": m["reference"],
                **{"inputs/" + k: v for k, v in m["files"].items()},
            }.items():
                data = (material(source, s) / name).read_bytes()
                require(sha(data) == h)
                write(material(out, s) / name, data)
            cases[s.dataset][s.case] = m
        # Resolve the original dependency list inside the frozen runtime, even after framework changes.
        import subprocess

        code = "from core.prepare import dependencies; import sys; print(*(str(p) for p in dependencies(sys.argv[1:])),sep=chr(10))"
        files = [
            Path(p)
            for p in subprocess.check_output(
                [sys.executable, "-B", "-c", code, *ids], cwd=base, text=True
            ).splitlines()
        ]
        require(all(p.is_relative_to(base) for p in files))
        ledger.check(out, base, files, cases)
        ledger.manifest(out, base)
    else:
        require(
            all(
                r["old_source"] == source.name and r["version"] == version for r in rows
            )
        )
        cfg.update(slots=len(rows), backends=dict.fromkeys(ids, "dind"))
        freeze(out / "config.json", cfg)
        freeze(
            out / "schedule.json",
            {
                "order": list(ids),
                "ids": functools.reduce(operator.iadd, ids.values(), []),
                "validated": dict.fromkeys(ids, str(source / "summary.json")),
            },
        )
        write(out / "models.json", (source / "models.json").read_bytes())
        for name in ("sources", "automation-env"):
            link(P / out.name / name, P / source.name / name)
        for r in rows:
            cid = r["case"]
            old = P / source.name
            for f in [
                old / "references" / (cid + ".json"),
                *(old / "inputs" / cid).iterdir(),
            ]:
                if f.is_file():
                    write(P / out.name / f.relative_to(old), f.read_bytes())
    print(out.name, len(rows), flush=True)


def setup():
    pairs = read(E / "pairs.json")
    prepare("new", [r for r in pairs if r["new_timeout"]])
    for version in sorted({r["version"] for r in pairs if r["old_timeout"]}):
        prepare(
            version, [r for r in pairs if r["old_timeout"] and r["version"] == version]
        )


def platform():
    from concurrent.futures import ThreadPoolExecutor

    from backends.abra import cli

    ids = {p["old_run"] for p in read(E / "pairs.json")}

    def collect(rid):
        dest = E / "platform" / (rid + ".json")
        if dest.exists():
            return
        r = cli("status", rid, "--json")
        require(r["runId"] == rid)
        items = r.get("result") or r["progress"]["cases"]
        freeze(
            dest,
            {
                x["sessionId"]: {
                    k: x["stats"].get(k)
                    for k in ("queuedMs", "runMs", "model", "tools")
                }
                for x in items
            },
        )

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(collect, sorted(ids)))
    print(len(ids))


TRACE = r"""
import sys,json,datetime,collections
from pathlib import Path
def scan(q):
 p=Path(q['path'])
 if (p/'.attempts').exists(): (p,)=(p/'.attempts').glob('exe_*')
 r=json.loads((p/'work/outputs/sandbox_receipt.json').read_bytes())
 assert r['session_id']==q['internal'] and r['started_ms']==q['start']
 journals=[]
 for f in (p/'state').glob('*.jsonl'):
  if f.name in ('events.jsonl','runner.jsonl'):continue
  with f.open() as h:head=json.loads(next(h,'{}'))
  if head.get('type')=='session' and not head.get('parentSession'):journals.append(f)
 (journal,)=journals
 begin,end=r['started_ms'],r['answer_finished_ms']
 requests=[];active=None;tools=0;last=None;stats=collections.Counter()
 def close(t):
  if active is not None and 'end' not in active:active['end']=min(end,t)
 with journal.open() as h:
  for line in h:
   if not line.strip():continue
   e=json.loads(line);t=round(datetime.datetime.fromisoformat(e['timestamp'].replace('Z','+00:00')).timestamp()*1000)
   tag=e.get('customType');m=e.get('message') or {};role=m.get('role');data=e.get('data') or {}
   if tag=='abra.request':
    close(t);active=dict(start=t);requests.append(active);last=None
   elif tag=='abra.http' and active is not None:
    active.setdefault('header',t);active['status']=data.get('status');stats['http']+=1
   elif tag=='abra.response' and active is not None:
    active['response']=t;active['output']=data.get('completion_tokens');active['input']=data.get('prompt_tokens')
   elif role=='assistant':
    close(t);last=t;stats['turns']+=1
    if m.get('stopReason') in ('error','aborted'):stats[m['stopReason']]+=1
    else:stats['effective']+=1
    u=m.get('usage') or {}
    if type(u.get('reasoning')) in (int,float):stats['reasoning_tokens']+=u['reasoning'];stats['reported']+=1
    for part in m.get('content') or []:
     if part.get('type')=='thinking':stats['thinking_chars']+=len(part.get('thinking') or '')
   elif role=='toolResult':
    if last is not None:tools+=max(0,min(t,end)-max(last,begin))
    last=t;stats['tools']+=1;stats['tool_errors']+=int(bool(m.get('isError')))
 close(end)
 return dict(begin=begin,end=end,budget=r['timeout_sec'],exhausted=r['budget_exhausted'],steps=r.get('steps'),step_limit=r.get('step_limit_reached'),tools_ms=tools,stats=stats,requests=requests,pull_ms=r['pull_finished_ms']-r['pull_started_ms'],export_ms=r['export_finished_ms']-end)
for q in json.load(sys.stdin):
 try: print(json.dumps(scan(q)))
 except Exception as e:print(json.dumps(dict(error=type(e).__name__,line=sys.exc_info()[2].tb_next.tb_lineno)))
"""


def traces():
    import shlex
    from concurrent.futures import ThreadPoolExecutor

    from backends.analysis_host import ssh

    cfg = read(c.root / "config.json")
    base = f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions"
    jobs = []
    for b in B:
        for cid, (f, r) in c.baseline("official", b).items():
            s = ledger.Sample(b, cid, 1)
            proof = read(c.root / s.path / "answer.json")["artifacts"]
            for sid, side in [
                (r["session_id"], "old"),
                (proof["identity"]["session"], "new"),
            ]:
                target = E / "traces" / (sid + ".json")
                if target.exists():
                    continue
                a = (
                    c.pinned(P / f.name / "answers" / (cid + ".json"), r["sha256"])[
                        "archive"
                    ]
                    if side == "old"
                    else original(c.root, s, proof, "answer")[0]
                )
                rec = a["receipt"]
                jobs.append(
                    (
                        target,
                        {
                            "path": base + "/" + sid,
                            "internal": rec["session_id"],
                            "start": rec["started_ms"],
                        },
                    )
                )
    errors = collections.Counter()

    def batch(group):
        lines = ssh(
            "python3 -c " + shlex.quote(TRACE),
            encoded([q for _, q in group]),
            timeout=900,
        ).splitlines()
        require(len(lines) == len(group))
        for (target, _), line in zip(group, lines):
            row = json.loads(line)
            if "error" in row:
                errors[row["error"], row["line"]] += 1
            else:
                freeze(target, row)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(batch, [jobs[i : i + 16] for i in range(0, len(jobs), 16)]))
    print(len(jobs), errors)


def slots(source):
    from core.timing import seconds

    data = []
    for line in (source / "events.jsonl").read_text().splitlines():
        e = json.loads(line)
        if e.get("kind") != "snapshot":
            continue
        s = e.get("snapshot", e)
        n = s["reserved"]
        data.append(
            (
                int(seconds(s["at"]) * 1000),
                n.get("answer", 0) if isinstance(n, dict) else n,
            )
        )
    return sorted(data)


def measures(t, stats, series):
    import bisect
    import datetime as dt

    def level(ms):
        i = bisect.bisect_right(series, (ms, 100000)) - 1
        return series[i][1] if i >= 0 and ms - series[i][0] <= 120000 else None

    rows = []
    wall = t["end"] - t["begin"]
    for j, q in enumerate(t["requests"]):
        a = max(q["start"], t["begin"])
        z = max(a, min(q["end"], t["end"]))
        h = min(z, max(a, q.get("header", z)))
        n = level(a)
        hour = (
            dt.datetime.fromtimestamp(a / 1000, dt.UTC)
            .astimezone(dt.timezone(dt.timedelta(hours=8)))
            .strftime("%m%d-%H")
        )
        rows.append(
            {
                "hour": hour,
                "slots": n,
                "turn": j + 1,
                "wait_ms": h - a,
                "after_ms": z - h,
                "header_ms": h - a if "header" in q else None,
                "missing_header": int("header" not in q),
                "http_error": int(q.get("status", 200) != 200),
                "output": q.get("output"),
                "input": q.get("input"),
            }
        )
    st = t["stats"]
    model = stats["model"] or {}
    tools = stats["tools"] or {}
    wait = sum(r["wait_ms"] for r in rows)
    after = sum(r["after_ms"] for r in rows)
    completed = [
        r for r in rows if r["output"] and r["after_ms"] > 0 and not r["missing_header"]
    ]
    tokens = sum(r["output"] for r in completed)
    generation = sum(r["after_ms"] for r in completed)
    m = {
        "wall_ms": wall,
        "budget_s": t["budget"],
        "over_ms": wall - t["budget"] * 1000,
        "exhausted": int(t["exhausted"]),
        "wait_ms": wait,
        "after_ms": after,
        "tools_ms": t["tools_ms"],
        "residual_ms": wall - wait - after - t["tools_ms"],
        "calls": len(rows),
        "effective": st.get("effective", 0),
        "turns": st.get("turns", 0),
        "errors": st.get("error", 0),
        "tool_errors": st.get("tool_errors", 0),
        "tool_calls": st.get("tools", 0),
        "thinking_chars": st.get("thinking_chars", 0),
        "reasoning_tokens": st.get("reasoning_tokens"),
        "reported": st.get("reported", 0),
        "tokens": tokens,
        "decode_tps": 1000 * tokens / generation if generation else None,
        "generation_ms": generation,
        "no_header": sum(r["missing_header"] for r in rows),
        "http_errors": sum(r["http_error"] for r in rows),
        "queued_ms": stats["queuedMs"],
        "platform_run_ms": stats["runMs"],
        "platform_first_ms": model.get("firstByteMs"),
        "platform_model_ms": model.get("durationMs"),
        "platform_calls": model.get("calls"),
        "platform_errors": model.get("errors"),
        "platform_output": model.get("outputTokens"),
        "platform_tool_ms": tools.get("durationMs"),
        "pull_ms": t["pull_ms"],
        "export_ms": t["export_ms"],
    }
    return m, rows


def analysis():
    series = {
        x.name: slots(x)
        for x in (A / "task10-regression", A / "task10-feedback", c.root)
    }
    samples = collections.defaultdict(list)
    calls = collections.defaultdict(list)
    paired = []
    for b in B:
        for row in read(D / "comparison" / (b + "-pairs.json")):
            values = {}
            requests = {}
            prior = row["previous"]["official"]
            for side, sid in [("old", prior["session"]), ("new", row["session"])]:
                if side == "old":
                    stats = read(E / "platform" / (prior["run"] + ".json"))[sid]
                    source = (
                        "task10-feedback"
                        if (A / "task10-feedback/runs" / prior["run"]).exists()
                        else "task10-regression"
                    )
                else:
                    s = ledger.Sample(**row["sample"])
                    proof = read(c.root / s.path / "answer.json")["artifacts"]
                    stats = dict(
                        **proof["timing"],
                        model=proof["usage"],
                        tools=proof["tool_stats"],
                    )
                    source = c.root.name
                trace = read(E / "traces" / (sid + ".json"))
                values[side], requests[side] = measures(trace, stats, series[source])
                values[side]["score"] = (
                    prior["score"] if side == "old" else row["result"]["score"]
                )
            x, y = values["old"], values["new"]
            require(x["budget_s"] == y["budget_s"])
            cohort = (
                "old_timeout"
                if x["exhausted"]
                else "new_timeout"
                if y["exhausted"]
                else "neither"
            )
            paired.append(dict(sample=row["sample"], cohort=cohort, **values))
            for side in ("old", "new"):
                for group in ("all", cohort):
                    samples[b + "/" + group + "/" + side].append(values[side])
                for r in requests[side]:
                    level = (
                        "unknown"
                        if r["slots"] is None
                        else "120-128"
                        if r["slots"] >= 120
                        else "64-119"
                        if r["slots"] >= 64
                        else "0-63"
                    )
                    for key in ("all", "load/" + level, "hour/" + r["hour"], cohort):
                        calls[b + "/" + side + "/" + key].append(r)
            for a, z in zip(requests["old"], requests["new"]):
                if not all(
                    r["slots"] is not None
                    and 120 <= r["slots"] <= 128
                    and r["header_ms"] is not None
                    and r["input"]
                    and r["output"]
                    for r in (a, z)
                ):
                    continue
                for side, r in [("old", a), ("new", z)]:
                    calls[b + "/" + side + "/paired_full"].append(r)
                    if (
                        0.8 <= a["input"] / z["input"] <= 1.25
                        and 0.8 <= a["output"] / z["output"] <= 1.25
                    ):
                        calls[b + "/" + side + "/paired_full_similar_tokens"].append(r)

    def summarize(rows):
        out = {}
        for k in rows[0]:
            if k == "hour":
                continue
            v = [r[k] for r in rows if r[k] is not None]
            out[k] = dict(c.distribution(v), total=sum(v))
        return out

    require(len(paired) == 846)
    freeze(E / "timing-pairs.json", paired)
    freeze(
        E / "timing.json",
        {
            "samples": {k: summarize(v) for k, v in samples.items()},
            "requests": {k: summarize(v) for k, v in calls.items()},
        },
    )


def contrast():
    from statistics import median

    bins = collections.defaultdict(list)
    groups = collections.defaultdict(list)
    for b in B:
        for row in read(D / "comparison" / (b + "-pairs.json")):
            for side, sid in [
                ("old", row["previous"]["official"]["session"]),
                ("new", row["session"]),
            ]:
                trace = read(E / "traces" / (sid + ".json"))
                ex = trace["exhausted"]
                for j, r in enumerate(trace["requests"]):
                    t = r["start"]
                    h = r.get("header")
                    end = min(trace["end"], r["end"])
                    delay = max(0, min(h or end, end) - t) / 1000
                    bins[side, b, t // 60000].append(
                        (sid, j, delay, h is None, r.get("input"), ex)
                    )
    for (side, b, minute), rows in bins.items():
        normal = [x for x in rows if not x[-1] and not x[3]]
        for sid, j, delay, censored, tokens, ex in rows:
            if not ex:
                continue
            groups[side, b, "all"].append((delay, censored, None, sid))
            if not j:
                groups[side, b, "first"].append((delay, censored, None, sid))
            if normal:
                groups[side, b, "same_minute"].append(
                    (delay, censored, median(x[2] for x in normal), sid)
                )
            matched = [
                x[2] for x in normal if tokens and x[4] and 0.8 <= tokens / x[4] <= 1.25
            ]
            if matched and not censored:
                groups[side, b, "similar_input"].append(
                    (delay, censored, median(matched), sid)
                )
    results = {}
    for key, v in groups.items():
        results["/".join(key)] = {
            "sessions": len({x[3] for x in v}),
            "wait_s": c.distribution(x[0] for x in v),
            "censored": sum(x[1] for x in v),
            "peer_s": c.distribution(x[2] for x in v),
            "slow_with_fast_peers": sum(
                x[0] >= 60 and x[2] is not None and x[2] < 5 for x in v
            ),
        }
    freeze(E / "same-minute.json", results)


NEW_RUN = "import runpy,sys,os\nfrom pathlib import Path\nfrom core import controller,ledger\nfrom core.files import read\nfrom core.prepare import BASE\nfrom backends.abra import require\nout=Path(sys.argv[1]).resolve()\nformal=out.parent/'task11-formal'\noriginal={ledger.Sample(**r['sample']):r['inputs'] for r in read(formal/'manifest.json')['rows']}\nfor s,m in ledger.manifest(out,BASE).items():\n require(original[s]==m and (formal/s.path/'score.json').exists())\nfor k in ('commit','image','model','service','revision','owner','tenant'):\n require(read(out/'config.json')[k]==read(formal/'config.json')[k])\ndispatch=controller.dispatch\ndef reuse(groups,*args):\n return dispatch([(b,ready,True,False,count) for b,ready,ok,checking,count in groups],*args)\ncontroller.dispatch=reuse\nsys.argv=['rollout','run',str(out)]\nrunpy.run_path('rollout',run_name='__main__')"


def operate(name, action):
    import subprocess

    out = D / name
    version = read(out / "source.json")["version"]
    base = runtime(version)
    require(action in ("check", "run", "report", "retire", "summary"))
    if version == "new":
        args = (
            ["-c", NEW_RUN, str(out)]
            if action == "run"
            else ["rollout", action, str(out)]
        )
    else:
        args = ["evaluate", action, str(out)]
    subprocess.run(
        [sys.executable, "-B", *args], cwd=base, check=True, stdout=subprocess.DEVNULL
    )


def results(out):
    source = read(out / "source.json")
    new = source["version"] == "new"
    cfg = read(out / "config.json")
    formal = read((c.root if new else A / source["source"]) / "config.json")
    require(
        all(
            cfg[k] == formal[k]
            for k in (
                "commit",
                "image",
                "revision",
                "owner",
                "tenant",
                "model",
                "service",
                "quota",
            )
        )
    )
    for p in out.glob("*/*/*/score.json" if new else "scores/*.json"):
        r = read(p)
        if new:
            s = ledger.Sample(**r["sample"])
            answer = read(p.parent / "answer.json")
            proof = answer["artifacts"]
            require(r["answer_sha256"] == sha((p.parent / "answer.json").read_bytes()))
            a, _ = original(out, s, proof, "answer")
            rid, sid, tid = [proof["identity"][k] for k in ("run", "session", "task")]
            score = r["result"]["score"]
            label = r["result"]["label"]
            exact = r["result"].get("exact")
            digest = proof["archive_sha256"]
        else:
            s = ledger.Sample(r["benchmark"], r["id"], 1)
            digest = r["sha256"]
            a = c.pinned(P / out.name / "answers" / (s.case + ".json"), digest)[
                "archive"
            ]
            rid, sid, tid = [r[k] for k in ("run_id", "session_id", "task_id")]
            score = r["score"]
            label = r["reason"]
            exact = r.get("exact")
        rec = read(out / "runs" / rid / "receipt.json")
        require(
            rec["commit"] == cfg["commit"]
            and rec["image"] == cfg["image"]
            and score in (0, 1)
        )
        receipt = a["receipt"]
        require(type(receipt["budget_exhausted"]) is bool)
        yield {
            "dataset": s.dataset,
            "case": s.case,
            "side": "new" if new else "old",
            "batch": out.name,
            "attempt": source["attempt"],
            "version": source["version"],
            "run": rid,
            "session": sid,
            "task": tid,
            "archive": digest,
            "budget": receipt["timeout_sec"],
            "timeout": receipt["budget_exhausted"],
            "step_limit": receipt.get("step_limit_reached"),
            "score": score,
            "label": label,
            "exact": exact,
            "internal": receipt["session_id"],
            "start": receipt["started_ms"],
        }


def attempts():
    rows = read(E / "pairs.json")
    by = {(p["dataset"], p["case"]): p for p in rows}
    history = collections.defaultdict(list)
    for out in sorted(
        D.glob("timeout-*-*"), key=lambda o: read(o / "source.json")["attempt"]
    ):
        for r in results(out):
            k = (r["dataset"], r["case"])
            side = r["side"]
            p = by[k]
            require(
                p[side + "_timeout"] and (side == "new" or p["version"] == r["version"])
            )
            prior = history[k, side]
            require(len(prior) + 1 == r["attempt"] and all(x["timeout"] for x in prior))
            prior.append(r)
    return rows, history


def pair_report():
    rows, history = attempts()
    pairs = []
    pending = collections.Counter()
    totals = collections.defaultdict(collections.Counter)
    original_pairs = {
        b: {
            x["sample"]["case"]: x for x in read(D / "comparison" / (b + "-pairs.json"))
        }
        for b in B
    }
    for p in rows:
        b = p["dataset"]
        cid = p["case"]
        src = original_pairs[b][cid]
        row = {"dataset": b, "case": cid}
        for side, initial in [("old", src["previous"]["official"]), ("new", src)]:
            seq = history[(b, cid), side]
            if p[side + "_timeout"] and (not seq or seq[-1]["timeout"]):
                pending[side, b] += 1
                continue
            picked = seq[-1] if seq else initial
            require(picked["run"] == p[side + "_run"] or seq)
            score = (
                picked["score"] if seq or side == "old" else picked["result"]["score"]
            )
            row[side] = {
                "score": score,
                "run": picked["run"],
                "session": picked["session"],
                "task": picked["task"],
                "additional_attempts": len(seq),
            }
            if b == "office":
                row[side]["exact"] = (
                    picked.get("exact")
                    if seq or side == "old"
                    else picked["result"]["exact"]
                )
                require(row[side]["exact"] in (0, 1))
        if "old" not in row or "new" not in row:
            continue
        pairs.append(row)
        for metric in ["score", "exact"] if b == "office" else ["score"]:
            x, y = row["old"][metric], row["new"][metric]
            for group in (b, "all") if metric == "score" else ("office_exact",):
                totals[group].update(
                    {"n": 1, "old": x, "new": y, "delta": y - x, f"{x}->{y}": 1}
                )
    print(
        "paired",
        len(pairs),
        "pending",
        pending,
        "attempts",
        sum(map(len, history.values())),
    )
    if pending:
        return
    require(len(pairs) == 846)
    freeze(
        E / "attempts.json",
        [
            {k: v for k, v in r.items() if k != "internal"}
            for seq in history.values()
            for r in seq
        ],
    )
    freeze(E / "matched.json", pairs)
    freeze(E / "summary.json", totals)
    print(dict(totals))


def retry(name):
    out = D / name
    require(read(out / "retirement.json")["readback"])
    source = read(out / "source.json")
    rows, history = attempts()
    eligible = [
        r
        for r in rows
        if any(
            seq and seq[-1]["batch"] == name and seq[-1]["timeout"]
            for seq in (
                history[(r["dataset"], r["case"]), side] for side in ("old", "new")
            )
        )
    ]
    require(eligible and (out / "retry-evidence.json").exists())
    prepare(source["version"], eligible, source["attempt"] + 1)


def supplemental_traces():
    import shlex

    from backends.analysis_host import ssh

    cfg = read(c.root / "config.json")
    base = f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions"
    _, hist = attempts()
    jobs = [
        r
        for seq in hist.values()
        for r in seq
        if not (E / "traces" / (r["session"] + ".json")).exists()
    ]
    for i in range(0, len(jobs), 16):
        batch = jobs[i : i + 16]
        data = [
            {
                "path": base + "/" + r["session"],
                "internal": r["internal"],
                "start": r["start"],
            }
            for r in batch
        ]
        lines = ssh(
            "python3 -c " + shlex.quote(TRACE), encoded(data), timeout=900
        ).splitlines()
        require(len(lines) == len(batch))
        for r, line in zip(batch, lines):
            v = json.loads(line)
            require(
                "error" not in v
                and v["exhausted"] == r["timeout"]
                and v["budget"] == r["budget"]
            )
            freeze(E / "traces" / (r["session"] + ".json"), v)


def first_wait(t):
    q = t["requests"][0]
    return (q.get("header", q["end"]) - q["start"]) / 1000


def findings():
    from statistics import median

    rows = read(E / "timing-pairs.json")
    summary = {}
    for side in ("old", "new"):
        runs = collections.defaultdict(list)
        cross = collections.Counter()
        first = []
        for b in B:
            for pair in read(D / "comparison" / (b + "-pairs.json")):
                r = pair if side == "new" else pair["previous"]["official"]
                t = read(E / "traces" / (r["session"] + ".json"))
                w = first_wait(t)
                runs[r["run"]].append(t["exhausted"])
                cross[str((t["exhausted"], w >= 60))] += 1
                if t["exhausted"]:
                    first.append(w)
        affected = [x[side] for x in rows if x[side]["exhausted"]]
        summary[side] = {
            "first_s": c.distribution(first),
            "timeout_and_first_at_least_60s": cross,
            "affected_runs": sum(any(v) for v in runs.values()),
            "mixed_runs": sum(any(v) and not all(v) for v in runs.values()),
            "over_90pct_wait": sum(v["wait_ms"] > 0.9 * v["wall_ms"] for v in affected),
            "with_platform_errors": sum(bool(v["platform_errors"]) for v in affected),
            "extra_platform_calls": sum(
                v["platform_calls"] - v["calls"] for v in affected
            ),
            "totals": {k: sum(v[k] or 0 for v in affected) for k in affected[0]},
            "median_wait_fraction": median(
                v["wait_ms"] / v["wall_ms"] for v in affected
            ),
            "over_ms": c.distribution(v["over_ms"] for v in affected),
        }
    freeze(E / "diagnosis.json", summary)


def supplemental_timing():
    supplemental_traces()
    _, hist = attempts()
    sources = {
        b: {
            r["sample"]["case"]: r for r in read(D / "comparison" / (b + "-pairs.json"))
        }
        for b in B
    }
    groups = collections.defaultdict(list)
    for ((b, cid), side), seq in hist.items():
        if not seq:
            continue
        pair = sources[b][cid]
        prior = pair if side == "new" else pair["previous"]["official"]
        before = read(E / "traces" / (prior["session"] + ".json"))
        require(before["exhausted"])
        for r in seq:
            after = read(E / "traces" / (r["session"] + ".json"))
            require(before["budget"] == after["budget"])

            def metrics(t):
                wait = sum(
                    max(0, min(q.get("header", q["end"]), t["end"]) - q["start"])
                    for q in t["requests"]
                )
                return {
                    "first_s": first_wait(t),
                    "wait_s": wait / 1000,
                    "wall_s": (t["end"] - t["begin"]) / 1000,
                    "turns": t["stats"].get("effective", 0),
                    "tokens": sum(q.get("output") or 0 for q in t["requests"]),
                }

            groups[side + "/" + b + "/" + str(r["attempt"])].append(
                {
                    "before": metrics(before),
                    "after": metrics(after),
                    "timeout": r["timeout"],
                }
            )
    result = {
        k: dict(
            n=len(v),
            timeout=sum(x["timeout"] for x in v),
            **{
                phase: {m: c.distribution(x[phase][m] for x in v) for m in v[0][phase]}
                for phase in ("before", "after")
            },
        )
        for k, v in groups.items()
    }
    print(
        {
            k: (v["n"], v["timeout"], v["after"]["first_s"]["median"])
            for k, v in result.items()
        }
    )
    if (E / "summary.json").exists():
        freeze(E / "recovery-timing.json", result)


def competition():
    """Align judge clients and sampled outstanding answer requests, without assuming backend occupancy."""
    import bisect
    import datetime as dt

    from core.timing import seconds

    events = collections.Counter()
    seen = collections.Counter()
    for b in ("hle_diamond", "aa"):
        for key in (PRIVATE / "experiments" / c.root.name / b).glob(
            "*/*/judge/*.request"
        ):
            result = key.with_suffix(".json")
            r = read(result)
            start = key.stat().st_mtime
            end = (
                seconds(read(c.root / "incidents" / r["incident"])["at"])
                if r.get("incident")
                else result.stat().st_mtime
            )
            require(end >= start)
            events[start] += 1
            events[end] -= 1
            seen[b] += 1
    times = sorted(events)
    levels = []
    areas = []
    level = area = 0
    last = times[0]
    for t in times:
        area += (t - last) * level
        level += events[t]
        last = t
        levels.append(level)
        areas.append(area)

    def at(t):
        i = bisect.bisect_right(times, t) - 1
        return (levels[i], areas[i] + (t - times[i]) * levels[i]) if i >= 0 else (0, 0)

    observed = []
    for line in (c.root / "events.jsonl").read_text().splitlines():
        e = json.loads(line)
        if e["kind"] != "snapshot":
            continue
        s = e["snapshot"]
        tr = s.get("trace")
        if tr:
            observed.append((seconds(tr["at"]), tr["pending"]))
    observed = sorted(set(observed))
    groups = collections.defaultdict(list)
    samples = collections.defaultdict(list)
    for b in B:
        for pair in read(D / "comparison" / (b + "-pairs.json")):
            tr = read(E / "traces" / (pair["session"] + ".json"))
            ex = tr["exhausted"]
            a, z = tr["begin"] / 1000, tr["end"] / 1000
            avg = (at(z)[1] - at(a)[1]) / (z - a)
            samples[b + "/" + str(ex)].append(avg)
            for j, q in enumerate(tr["requests"]):
                t = q["start"] / 1000
                n = at(t)[0]
                i = bisect.bisect_right(observed, (t, 100000)) - 1
                pending = (
                    observed[i][1] if i >= 0 and t - observed[i][0] <= 120 else None
                )
                hour = (
                    dt.datetime.fromtimestamp(t, dt.UTC)
                    .astimezone(dt.timezone(dt.timedelta(hours=8)))
                    .strftime("%m%d-%H")
                )
                wait = (q.get("header", q["end"]) - q["start"]) / 1000
                band = "0" if not n else "1-4" if n <= 4 else "5-8" if n <= 8 else "9+"
                row = {
                    "judges": n,
                    "pending": pending,
                    "combined": pending + n if pending is not None else None,
                    "wait_s": wait,
                    "slow": int(wait >= 60),
                    "censored": int("header" not in q),
                    "timeout": int(ex),
                }
                keys = ["hour/" + hour, "load/" + band, b + "/load/" + band]
                if j == 0:
                    keys += [
                        "first/" + band,
                        "first/" + str(ex),
                        b + "/first/" + str(ex),
                    ]
                for key in keys:
                    groups[key].append(row)

    def summarize(rows):
        return {
            k: dict(
                c.distribution(r[k] for r in rows), total=sum(r[k] or 0 for r in rows)
            )
            for k in rows[0]
        }

    freeze(
        E / "competition.json",
        {
            "requests_including_revisions": seen,
            "peak_judge_clients": max(levels),
            "mean_judges_during_sample": {
                k: c.distribution(v) for k, v in samples.items()
            },
            "groups": {k: summarize(v) for k, v in groups.items()},
        },
    )


def publish():
    """Publish the conditional comparison separately from both frozen official releases."""
    from core import diagnostics as diag

    pairs = read(E / "matched.json")
    require(len(pairs) == 846)
    attempts_by_side = collections.Counter()
    batches = {}
    for out in sorted(D.glob("timeout-*-*")):
        retirement = read(out / "retirement.json")
        require(retirement["readback"])
        batches[out.name] = sha((out / "retirement.json").read_bytes())
    cmp = D / "comparison"
    metrics = {b: getattr(c.adapter(b)[0], "metrics", {"score": (0, 1)}) for b in B}
    original = {
        side: diag.index(read(cmp / (name + "-samples.json")))
        for side, name in [("old", "baseline"), ("new", "report")]
    }
    updated = {side: rows.copy() for side, rows in original.items()}
    raw = {
        b: {r["sample"]["case"]: r for r in read(cmp / (b + "-pairs.json"))} for b in B
    }
    by_batch = collections.defaultdict(dict)

    def waits(sid, receipt):
        t = read(E / "traces" / (sid + ".json"))
        require(
            t["begin"] == receipt["started_ms"]
            and t["end"] == receipt["answer_finished_ms"]
        )
        return [
            [
                q["start"],
                max(0, min(t["end"], q.get("header", q["end"])) - q["start"]),
                "header" not in q,
            ]
            for q in t["requests"]
        ]

    for r in read(E / "attempts.json"):
        side = r["side"]
        attempts_by_side[side] += 1
        if r["timeout"]:
            continue
        b = r["dataset"]
        s = ledger.Sample(b, r["case"], 1)
        require(original[side][s]["flags"]["budget_exhausted"] is True)
        if side == "new":
            by_batch[r["batch"]][s] = {"backend": "dind"}
        else:
            t = read(E / "traces" / (r["session"] + ".json"))
            receipt = {
                "started_ms": t["begin"],
                "answer_finished_ms": t["end"],
                "budget_exhausted": t["exhausted"],
                "step_limit_reached": r["step_limit"],
            }
            updated[side][s] = diag.observation(
                s, r, metrics[b], receipt, {}, None, waits(r["session"], receipt)
            )
    for batch, selected in by_batch.items():
        updated["new"].update(
            diag.index(diag.collect(D / batch, selected, metrics, waits))
        )
    transitions = collections.defaultdict(
        lambda: collections.defaultdict(collections.Counter)
    )
    for p in pairs:
        b = p["dataset"]
        s = ledger.Sample(b, p["case"], 1)
        prior = raw[b][s.case]["previous"]
        for side in ("old", "new"):
            chosen = updated[side][s]
            require(chosen["flags"]["budget_exhausted"] is False)
            require(all(chosen["scores"][k] == p[side][k] for k in metrics[b]))
            trace = read(E / "traces" / (p[side]["session"] + ".json"))
            require(trace["exhausted"] is False)
        group = next(
            (
                side + "_expired"
                for side in ("old", "new")
                if p[side]["additional_attempts"]
            ),
            "neither",
        )
        for k in metrics[b]:
            a, z = [original[side][s]["scores"][k] for side in ("old", "new")]
            x, y = p["old"][k], p["new"][k]
            for column in [b, "all"] if k == "score" else ["office_exact"]:
                for key, left, right in [
                    ("formal", a, z),
                    ("conditional", x, y),
                    ("task10_change", a, x),
                    ("task11_change", z, y),
                    ("task8_to_task10", prior["task8"][k], x),
                    (group + "_formal", a, z),
                    (group + "_conditional", x, y),
                ]:
                    transitions[column][key].update(
                        {
                            "n": 1,
                            "left": left,
                            "right": right,
                            "delta": right - left,
                            f"{left}->{right}": 1,
                        }
                    )
    for side in ("old", "new"):
        require(len(updated[side]) == 2309)
        freeze(E / (side + "-samples.json"), list(updated[side].values()))
    stats = diag.summarize(updated["new"].values(), updated["old"].values())
    for b in B:
        require(
            stats[b]["anomalies"]["budget_exhausted"]["comparison"]["observed_both"]
            == stats[b]["planned"]
        )
        require(
            stats[b]["anomalies"]["budget_exhausted"]["comparison"]["previous"]
            == stats[b]["anomalies"]["budget_exhausted"]["count"]
            == 0
        )
    freeze(E / "diagnostics.json", stats)
    files = [
        "matched",
        "attempts",
        "summary",
        "pairs",
        "recovery-timing",
        "diagnostics",
        "old-samples",
        "new-samples",
    ]
    release = {
        "condition": "first non-budget-exhausted answer on each side, including losses",
        "pairs": 846,
        "attempts": attempts_by_side,
        "retirement_sha256": batches,
        "sha256": {f: sha((E / (f + ".json")).read_bytes()) for f in files},
        "transitions": transitions,
        "closed_book_unchanged": {
            b: g["paired_scores"] for b, g in stats.items() if b not in B
        },
    }
    freeze(E / "comparison.json", release)
    freeze(
        A / "feedback/timeout-comparison.json",
        {
            "condition": release["condition"],
            "source": str((E / "comparison.json").relative_to(D.parents[1])),
            "sha256": sha((E / "comparison.json").read_bytes()),
            "additional_attempts": attempts_by_side["old"],
            "metrics": {
                k: {
                    n: v[n] for n in ("task10_change", "task8_to_task10", "conditional")
                }
                for k, v in transitions.items()
            },
        },
    )
    print(dict(attempts_by_side), transitions["all"]["conditional"])


if __name__ == "__main__":
    os.umask(0o077)
    commands = {
        fn.__name__: fn
        for fn in (
            select,
            setup,
            platform,
            traces,
            analysis,
            contrast,
            findings,
            competition,
            operate,
            retry,
            pair_report,
            supplemental_timing,
            publish,
            runtime,
        )
    }
    try:
        commands[sys.argv[1]](*sys.argv[2:])
    except Exception as exc:  # noqa: BLE001 - keep private input out of diagnostics
        import traceback

        sys.exit(
            (
                type(exc).__name__,
                [
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)
                ],
            )
        )
