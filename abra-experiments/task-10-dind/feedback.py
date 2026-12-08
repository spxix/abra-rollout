"""Find masked tool results by trajectory, irrespective of model score."""

import collections, concurrent.futures, json, os, shlex, sys, traceback
from batch import D, OLD, P, ORDER, api, read, require, save
from compare import checked
from analysis_host import ssh

remote = r"""
import json,sys,collections,hashlib,datetime
from pathlib import Path
def scan(q):
 p=Path(q['path'])
 if (p/'.attempts').exists():(p,)=(p/'.attempts').glob('exe_*')
 r=json.loads((p/'work/outputs/sandbox_receipt.json').read_bytes())
 assert r['session_id']==q['internal']
 journals=[]
 for f in (p/'state').glob('*.jsonl'):
  if f.name in ('runner.jsonl','events.jsonl'):continue
  rows=[json.loads(l) for l in f.open() if l.strip()]
  if rows and rows[0].get('type')=='session' and not rows[0].get('parentSession'):journals.append((f,rows))
 (f,rows),=journals
 requests=[i for i,x in enumerate(rows) if x.get('customType')=='abra.request']
 assert requests
 counts=collections.Counter();events=[];calls={};last=None
 for i,x in enumerate(rows):
  m=x.get('message',{})
  if m.get('role') not in ('assistant','toolResult'):continue
  ts=datetime.datetime.fromisoformat(x['timestamp'].replace('Z','+00:00')).timestamp()
  gap=ts-last if last else None
  last=ts
  if m.get('role')=='assistant':
   for t in m.get('content',[]):
    if t.get('type')=='toolCall':calls[t['id']]=t.get('arguments') or {}
   continue
  text=''.join(b.get('text','') for b in m.get('content',[]) if isinstance(b,dict))
  tool=m.get('toolName','unknown')
  assert tool.replace('_','').isalnum() and len(tool)<64
  counts['results']+=1
  if m.get('isError'):counts['errors']+=1
  reason=next((k for k,v in [('find','Inner find failed'),('masked','Docker operation failed'),('interrupted','Inner command interrupted'),('unavailable','Container unavailable'),('transport','Docker unavailable'),('new_transport','Docker transport'),('new_guest','Guest command exited')] if v in text),None)
  if not text.strip() and m.get('isError'):reason='empty'
  if reason:
   counts[reason]+=1
   args=calls.get(m.get("toolCallId"),{})
   timeout=args.get("timeout",300) if tool=="bash" and isinstance(args,dict) else None
   events.append(dict(index=i,gap_s=gap,timeout_s=timeout if isinstance(timeout,(float,int)) else None,tool=tool,reason=reason,error=bool(m.get('isError')),exact=text.strip()=='Docker operation failed',later_request=i<requests[-1],sha256=hashlib.sha256(text.encode()).hexdigest()))
 return dict(timing=True,counts=counts,events=events,requests=len(requests),journal=hashlib.sha256(f.read_bytes()).hexdigest())
for q in json.load(sys.stdin):print(json.dumps(scan(q)))
"""


def scan(o):
    cfg = read(o / "config.json")
    private = P if o == OLD else api.PRIVATE / o.name
    target = D / "feedback" / o.name
    path = target / "traces.json"
    records = read(path) if path.exists() else {}
    jobs = []
    for f in sorted((o / "scores").glob("*.json")):
        s = read(f)
        if s["benchmark"] not in ORDER:
            continue
        cid = s["id"]
        if cid in records and records[cid].get("timing"):
            require(records[cid]["archive"] == s["sha256"])
            continue
        s, a = checked(o, private, cid)
        sid = s["session_id"]
        jobs.append(
            (
                dict(
                    id=cid,
                    benchmark=s["benchmark"],
                    sample=s["sample"],
                    run=s["run_id"],
                    session=sid,
                    task=s["task_id"],
                    archive=s["sha256"],
                    budget=a["receipt"].get("budget_exhausted"),
                    stop=s["stop"],
                ),
                dict(
                    path=f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions/{sid}",
                    internal=a["receipt"]["session_id"],
                ),
            )
        )

    def batch(group):
        raw = ssh(
            "python3 -c " + shlex.quote(remote),
            json.dumps([x[1] for x in group]).encode(),
            timeout=480,
        )
        return list(zip(group, map(json.loads, raw.splitlines()), strict=True))

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        for group in pool.map(
            batch, [jobs[i : i + 10] for i in range(0, len(jobs), 10)]
        ):
            for (ident, _), r in group:
                records[ident["id"]] = dict(**ident, **r)
            save(path, records)
    summary = {}
    for b in ORDER:
        rows = [r for r in records.values() if r["benchmark"] == b]
        summary[b] = dict(
            n=len(rows),
            counts=sum(
                (collections.Counter(r["counts"]) for r in rows), collections.Counter()
            ),
            cases=collections.Counter(k for r in rows for k in r["counts"]),
            tools=collections.Counter(
                e["reason"] + "/" + e["tool"] + "/" + str(e["later_request"])
                for r in rows
                for e in r["events"]
            ),
        )
    save(target / "summary.json", summary)


def select():
    from batch import cases

    o = D / "task10-regression"
    source = D / "feedback" / o.name / "traces.json"
    rows = read(source)
    require(len(rows) == 846 and all(r.get("timing") for r in rows.values()))
    selected = {}
    excluded = {}
    for cid, r in rows.items():
        for e in r["events"]:
            if e["reason"] == "interrupted":
                require(e["tool"] == "bash" and e["timeout_s"] is not None)
                continue
            require(
                e["reason"] == "masked"
                and e["exact"]
                and e["error"]
                and r["benchmark"] == "automation"
            )
            if e["later_request"]:
                selected[cid] = r["archive"]
            else:
                require(r["budget"])
                excluded[cid] = r["archive"]
    require(
        not selected.keys() & excluded.keys()
        and len(selected) == 52
        and len(excluded) == 1
    )
    cases.freeze(
        D / "feedback/selection.json",
        cases.encoded(
            dict(
                source_sha256=api.sha(source.read_bytes()),
                rule="Replace all formal responses with masked feedback before a subsequent request. No score filter. Preserve terminal-only budget interruption.",
                replace=selected,
                terminal_only=excluded,
            )
        ),
    )
    print(len(selected), len(excluded))


def bridge(o, work):
    import subprocess, tempfile
    from pathlib import Path

    cfg = read(o / "config.json")
    fixed = o.name != "task10-regression"
    selected = read(D / "feedback/selection.json")["replace"]
    ids = [p.stem for p in (o / "scores").glob("*.json") if p.stem in selected]
    script = (
        remote[: remote.index(" requests=")]
        + """
 calls={};found=[]
 for i,x in enumerate(rows):
  m=x.get('message',{})
  if m.get('role')=='assistant':
   for t in m.get('content',[]):
    if t.get('type')=='toolCall':calls[t['id']]=t.get('arguments')
  if m.get('role')!='toolResult' or m.get('toolName') not in ('api_search','api_fetch','base64_encode'):continue
  text=''.join(t.get('text','') for t in m.get('content',[]) if isinstance(t,dict))
  if q['fixed']:
   if m.get('isError') or m['toolName']=='base64_encode':continue
   try:json.loads(text);continue
   except ValueError:pass
  elif text!='Docker operation failed':continue
  found.append([m['toolName'],calls[m['toolCallId']],hashlib.sha256(text.encode()).hexdigest(),any(y.get('customType')=='abra.request' for y in rows[i+1:])])
 return found
for q in json.load(sys.stdin):print(json.dumps(scan(q)))
"""
    )
    prog = r"""
import contextlib,hashlib,io,json,runpy,sys,os,base64
from pathlib import Path
from automationbench.schema.world import WorldState
from automationbench.tools.api import API_TOOLS
tools={f.__name__:f for f in API_TOOLS}
bridge=Path('automation.py')
state=Path('world_state.json')
def check(p,c,steps):
 t=json.loads((p/'references'/(c+'.json')).read_bytes())['initial']
 w=WorldState.model_validate(t['initial_state']);w.meta.allowed_services=t['allowed_services']
 final=base64.b64decode(json.loads((p/'answers'/(c+'.json')).read_bytes())['archive']['artifact'])
 rows=[]
 for name,args,h,later in steps:
  assert name in tools
  args={k:v for k,v in args.items() if v!={}}
  if name=='api_search':args.setdefault('top_k',5)
  if name=='api_fetch':args.setdefault('body',None);args.setdefault('params',None)
  matched=False;reproduced=False
  for raw in (w.model_dump_json().encode(),final):
   state.write_bytes(raw)
   world=WorldState.model_validate_json(raw)
   kw=json.loads(json.dumps(args))
   if name=='api_fetch':kw['world']=world
   try:tools[name](**kw)
   except Exception as e:expected=str(e)
   else:continue
   reproduced=True
   sys.argv=['automation.py',name];sys.stdin=io.StringIO(json.dumps(args))
   stdout,stderr=io.StringIO(),io.StringIO()
   with contextlib.redirect_stdout(stdout),contextlib.redirect_stderr(stderr):runpy.run_path(str(bridge),run_name='__main__')
   assert stdout.getvalue()==expected and 'ABRA_AUTOMATION_TOOL_EXCEPTION' in stderr.getvalue()
   if name=='api_fetch':assert json.loads(state.read_bytes())==json.loads(world.model_dump_json())
   matched|=hashlib.sha256(expected.encode()).hexdigest()==h
  rows.append(dict(reproduced=reproduced,matches_recorded_text=matched,later_request=later))
 return rows
source=sys.stdin
for line in source:
 p,c,steps=json.loads(line)
 print(json.dumps(check(Path(p),c,steps)),flush=True)
"""
    src = Path(work) / "packages/pi/abra-core/general/automation.py"
    records = {}
    with tempfile.TemporaryDirectory(dir=api.PRIVATE / D.name) as td:
        (Path(td) / "automation.py").write_bytes(src.read_bytes())
        proc = subprocess.Popen(
            [P / "automation-env/bin/python", "-B", "-c", prog],
            cwd=td,
            env=dict(os.environ, PYTHONPATH=str(P / "sources/automation")),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        try:
            for i in range(0, len(ids), 10):
                qs = []
                for cid in ids[i : i + 10]:
                    s, a = checked(o, api.PRIVATE / o.name, cid)
                    sid = s["session_id"]
                    qs.append(
                        dict(
                            fixed=fixed,
                            internal=a["receipt"]["session_id"],
                            path=f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions/{sid}",
                        )
                    )
                    records[cid] = dict(
                        bridge_count=a["receipt"].get("automation_tool_exceptions", 0),
                        transport=a["receipt"].get("docker_transport_errors", 0),
                        guest=a["receipt"].get("guest_command_errors", 0),
                    )
                raw = ssh(
                    "python3 -c " + shlex.quote(script),
                    json.dumps(qs).encode(),
                    timeout=360,
                )
                for cid, line in zip(ids[i : i + 10], raw.splitlines(), strict=True):
                    proc.stdin.write(
                        json.dumps([str(api.PRIVATE / o.name), cid, json.loads(line)])
                        + "\n"
                    )
                    proc.stdin.flush()
                    records[cid]["events"] = json.loads(proc.stdout.readline())
        finally:
            proc.stdin.close()
            proc.wait()
    require(proc.returncode == 0)
    vf = next(
        (P / "automation-env/lib").glob(
            "*/site-packages/verifiers/envs/stateful_tool_env.py"
        )
    )
    summary = dict(
        n=len(ids),
        events=sum(len(r["events"]) for r in records.values()),
        reproduced=sum(e["reproduced"] for r in records.values() for e in r["events"]),
        matched=sum(
            e["matches_recorded_text"] for r in records.values() for e in r["events"]
        ),
        forwarded=sum(
            e["later_request"] and e["matches_recorded_text"]
            for r in records.values()
            for e in r["events"]
        ),
        **{
            k: sum(r[k] for r in records.values())
            for k in ("bridge_count", "transport", "guest")
        },
    )
    save(
        D / "feedback" / o.name / "bridge.json",
        dict(
            summary=summary,
            bridge_sha256=api.sha(src.read_bytes()),
            verifiers_0_2_1=api.sha(vf.read_bytes()),
            records=records,
        ),
    )
    print(summary)


def publish():
    from compare import recompute, audit

    original = D / "task10-regression"
    fixed = D / "task10-feedback"
    dest = D / "feedback"
    selection = read(dest / "selection.json")
    chosen = selection["replace"]
    require(
        api.sha((dest / original.name / "traces.json").read_bytes())
        == selection["source_sha256"]
    )
    require(
        set(read(fixed / "schedule.json")["ids"])
        == set(chosen)
        == {p.stem for p in (fixed / "scores").glob("*.json")}
    )
    require(
        read(fixed / "retirement.json")["readback"]
        and not read(fixed / "status.json")["audit"]
    )
    old = read(original / "pairs.json")
    require(len(old) == len({r["id"] for r in old}) == 846)
    cfg = read(fixed / "config.json")
    require(
        all(
            cfg[k] == read(original / "config.json")[k]
            for k in ("service", "model", "quota", "owner", "tenant", "revision")
        )
    )
    require(
        (fixed / "models.json").read_bytes() == (original / "models.json").read_bytes()
    )
    rows = []
    transitions = collections.defaultdict(collections.Counter)
    examples = collections.defaultdict(dict)
    changes = collections.Counter()

    def one(row):
        cid = row["id"]
        b = row["benchmark"]
        first, _ = checked(original, api.PRIVATE / original.name, cid)
        historical, _ = checked(OLD, P, cid)
        require(
            first["run_id"] == row["current"]["run_id"]
            and historical["run_id"] == row["fc"]["run_id"]
        )
        root = fixed if cid in chosen else original
        if cid in chosen:
            require(b == "automation" and chosen[cid] == first["sha256"])
            s, a = checked(fixed, api.PRIVATE / fixed.name, cid)
            require(
                s["run_id"] != first["run_id"]
                and s["session_id"] != first["session_id"]
            )
            rec = read(fixed / "runs" / s["run_id"] / "receipt.json")
            require(
                rec["commit"] == cfg["commit"]
                and rec["image"] == cfg["image"]
                and a["receipt"]["archive_verified"]
                and a["receipt"]["kill_ok"]
            )
            for name in (
                "task_spec.json",
                "instruction.md",
                "initial_state.json",
                "system_prompt.md",
            ):
                src = lambda o: api.PRIVATE / o.name / "inputs" / cid / name
                require(src(original).read_bytes() == src(fixed).read_bytes())
            recompute(fixed, api.PRIVATE / fixed.name, cid, s, a)
        else:
            s = first

        def identity(v):
            return {
                k: v[k]
                for k in (
                    "id",
                    "sample",
                    "run_id",
                    "session_id",
                    "task_id",
                    "sha256",
                    "score",
                    "exact",
                    "reason",
                    "stop",
                    "verification_run",
                )
                if k in v
            }

        return dict(
            id=cid,
            benchmark=b,
            source=root.name,
            historical=identity(historical),
            first=identity(first),
            official=identity(s),
        )

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        for r in pool.map(one, old):
            rows.append(r)
            if r["id"] in chosen:
                changes[str(r["first"]["score"]) + str(r["official"]["score"])] += 1
            for col in ["score", "exact"] if r["benchmark"] == "office" else ["score"]:
                key = r["benchmark"] + "_" + col
                pair = str(r["historical"][col]) + str(r["official"][col])
                transitions[key][pair] += 1
                examples[key].setdefault(pair, r)
    require(
        sum(changes.values()) == 52
        and sum(v for k, v in changes.items() if k[0] == "1") == 27
    )
    audit(original, fixed)
    save(dest / "official-pairs.json", rows)
    save(
        dest / "official.json",
        dict(
            at=api.now(),
            n=len(rows),
            retained=794,
            replaced=52,
            original_to_fixed=changes,
            historical_to_official=transitions,
            examples=examples,
            selection=api.sha((dest / "selection.json").read_bytes()),
            pairs=api.sha((dest / "official-pairs.json").read_bytes()),
        ),
    )


def interruptions():
    o = D / "task10-regression"
    cfg = read(o / "config.json")
    traces = read(D / "feedback" / o.name / "traces.json")
    qs = []
    for cid, v in traces.items():
        if not v["counts"].get("interrupted"):
            continue
        s, a = checked(o, api.PRIVATE / o.name, cid)
        qs.append(
            dict(
                id=cid,
                internal=a["receipt"]["session_id"],
                path=f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions/{s['session_id']}",
                events=[e for e in v["events"] if e["reason"] == "interrupted"],
            )
        )
    code = (
        remote[: remote.index(" requests=")]
        + """
 stamp=lambda x:datetime.datetime.fromisoformat(x['timestamp'].replace('Z','+00:00')).timestamp()
 proof=[]
 for e in q['events']:
  i=e['index'];m=rows[i]['message']
  (origin,)=[x for x in rows[:i] if x.get('message',{}).get('role')=='assistant' and any(t.get('id')==m['toolCallId'] for t in x['message'].get('content',[]))]
  proof.append(dict(index=i,timeout_s=e['timeout_s'],elapsed_from_assistant_s=stamp(rows[i])-stamp(origin),receipt_interrupted=r.get('command_interrupted')))
 return proof
for q in json.load(sys.stdin):print(json.dumps(scan(q)))
"""
    )
    raw = ssh("python3 -c " + shlex.quote(code), json.dumps(qs).encode(), timeout=240)
    proof = {
        q["id"]: json.loads(line) for q, line in zip(qs, raw.splitlines(), strict=True)
    }
    rows = sum(proof.values(), [])
    print(
        len(rows),
        min(e["elapsed_from_assistant_s"] - e["timeout_s"] for e in rows),
        sum(bool(e["receipt_interrupted"]) for e in rows),
    )
    save(D / "feedback/interruptions.json", proof)


def pilot():
    from compare import recompute

    o = D / "task10-feedback"
    (path,) = list((o / "scores").glob("*.json"))
    cid = path.stem
    s, a = checked(o, api.PRIVATE / o.name, cid)
    r = a["receipt"]
    require(
        cid in read(D / "feedback/selection.json")["replace"]
        and r["archive_verified"]
        and r["kill_ok"]
        and a["requests"] > 0
        and a["replay_checks"] == a["requests"] - 1
    )
    require(
        read(o / "runs" / s["run_id"] / "receipt.json")["commit"]
        == read(o / "config.json")["commit"]
    )
    recompute(o, api.PRIVATE / o.name, cid, s, a)
    proof = read(D / "feedback" / o.name / "traces.json")[cid]
    require(
        not proof["counts"].get("masked")
        and not r.get("docker_transport_errors")
        and not r.get("guest_command_errors")
    )
    save(
        o / "validated.json",
        dict(
            **s,
            requests_verified=a["requests"],
            thinking_replays=a["replay_checks"],
            official_recomputed=True,
            clean=True,
            tool_exceptions=r.get("automation_tool_exceptions", 0),
        ),
    )


def details():
    import subprocess
    from compare import PARTIAL_PROGRAM

    o = D / "task10-feedback"
    p = api.PRIVATE / o.name
    selected = read(D / "feedback/selection.json")["replace"]
    pairs = read(D / "task10-regression/automation-pairs.json")
    payload = "".join(json.dumps([str(p), cid]) + "\n" for cid in selected)
    raw = subprocess.check_output(
        [p / "automation-env/bin/python", "-B", "-c", PARTIAL_PROGRAM],
        input=payload.encode(),
        env=dict(
            os.environ,
            PYTHONPATH=str(p / "sources/automation"),
            AUTOMATIONBENCH_STRICT_ASSERTIONS="1",
        ),
        stderr=subprocess.DEVNULL,
    )
    rows = {}
    for cid, line in zip(selected, raw.splitlines(), strict=True):
        partial, strict = json.loads(line)
        require(strict == read(o / "scores" / (cid + ".json"))["score"])
        rows[cid] = dict(
            first=pairs[cid]["dind"]["grade"],
            fixed="pass" if strict else "partial" if partial > 0 else "zero",
            partial=partial,
        )
    transitions = collections.Counter(
        r["first"] + "_" + r["fixed"] for r in rows.values()
    )
    save(D / "feedback/partial.json", dict(transitions=transitions, rows=rows))
    print(transitions)


def errors():
    o = D / "task10-feedback"
    cfg = read(o / "config.json")
    script = (
        remote[: remote.index(" requests=")]
        + """
 counts=collections.Counter()
 for i,x in enumerate(rows):
  m=x.get('message') or {}
  if m.get('role')!='toolResult' or not m.get('isError'):continue
  text=''.join(t.get('text','') for t in m.get('content',[]) if isinstance(t,dict)).lower()
  tag=next((t for t in ('validation failed','invalid arguments','not found','unknown tool','invalid json','required','not available','cancel','timeout','aborted','invalid') if t in text),'other')
  if tag=="aborted":tag+="_later" if any(y.get("customType")=="abra.request" for y in rows[i+1:]) else "_terminal"
  counts[tag]+=1
 return counts
for q in json.load(sys.stdin):print(json.dumps(scan(q)))
"""
    )
    qs = []
    for f in (o / "scores").glob("*.json"):
        s, a = checked(o, api.PRIVATE / o.name, f.stem)
        qs.append(
            dict(
                internal=a["receipt"]["session_id"],
                path=f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions/{s['session_id']}",
            )
        )
    counts = collections.Counter()
    for line in ssh(
        "python3 -c " + shlex.quote(script), json.dumps(qs).encode()
    ).splitlines():
        counts.update(json.loads(line))
    print(counts)
    save(
        D / "feedback/task10-feedback/error-types.json",
        dict(n=len(qs), first_matching_text=counts),
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1] == "pilot":
            pilot()
            sys.exit(0)
        if sys.argv[1] == "interruptions":
            interruptions()
            sys.exit(0)
        if sys.argv[1] == "details":
            details()
            errors()
            sys.exit(0)
        if sys.argv[1] == "publish":
            publish()
            sys.exit(0)
        if sys.argv[1] == "bridge":
            bridge(D / sys.argv[2], sys.argv[3])
            sys.exit(0)
        if sys.argv[1] == "select":
            select()
            sys.exit(0)
        scan(OLD if sys.argv[1] == "historical" else D / sys.argv[1])
    except Exception as e:
        sys.exit(
            str(
                (
                    type(e).__name__,
                    [
                        (os.path.basename(f.filename), f.lineno)
                        for f in traceback.extract_tb(e.__traceback__)[-5:]
                    ],
                )
            )
        )
