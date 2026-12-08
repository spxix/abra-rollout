"""Paired AutomationBench diagnostics. Only counts and hashes leave the trajectory host."""

import collections, concurrent.futures, json, os, shlex, sys, traceback
from batch import D, OLD, P, api, cases, read, require, save
from compare import checked, distribution
from analysis_host import ssh

out = D / "task10-regression"
corrected = "--official" in sys.argv
dest = D / "feedback" if corrected else out
sources = (
    {r["id"]: r["source"] for r in read(dest / "official-pairs.json")}
    if corrected
    else {}
)


def source(cid):
    return D / sources[cid] if corrected else out


remote = r"""
import json,sys,re,datetime,collections
from pathlib import Path
def one(q):
 p=Path(q['path'])
 if (p/'.attempts').exists():
  (p,)=(p/'.attempts').glob('exe_*')
 receipt=json.loads((p/'work/outputs/sandbox_receipt.json').read_bytes())
 assert receipt['session_id']==q['internal'] and receipt['world_state_sha256']==q['world']
 journals=[]
 for f in (p/'state').glob('*.jsonl'):
  if f.name in ('runner.jsonl','events.jsonl'):continue
  rows=[json.loads(l) for l in f.open() if l.strip()]
  if rows and rows[0].get('type')=='session' and not rows[0].get('parentSession'):journals.append(rows)
 (rows,)=journals
 msgs=[(x['message'],int(datetime.datetime.fromisoformat(x['timestamp'].replace('Z','+00:00')).timestamp()*1000)) for x in rows if x.get('message',{}).get('role') in ('assistant','toolResult')]
 turns=0
 terminal=set()
 last_request=max(i for i,x in enumerate(rows) if x.get('customType')=='abra.request')
 later={x['message'].get('toolCallId') for x in rows[:last_request] if (x.get('message') or {}).get('role')=='toolResult'}
 calls={}
 counts=collections.Counter()
 durations=collections.Counter()
 last=None
 durations['tool_turn_ms']=0
 durations['assistant_turn_ms']=0
 first_write=None
 for m,now in msgs:
  if last is not None:
   durations['tool_turn_ms' if m['role']=='toolResult' else 'assistant_turn_ms']+=max(0,now-last)
  last=now
  if m['role']=='assistant':
   turns+=1
   if turns==50:
    for part in m.get('content',[]):
     if part.get('type')=='toolCall':
      terminal.add(part['id'])
      counts['last_turn_calls']+=1
      if str((part.get('arguments') or {}).get('method','')).upper() in ('POST','PATCH','PUT','DELETE'):counts['last_turn_writes']+=1
   for part in m.get('content',[]):
    if part.get('type')=='toolCall':calls[part['id']]=(part,m.get('timestamp'))
   continue
  call,start=calls.pop(m.get('toolCallId'),({},None))
  args=call.get('arguments') or {}
  method=str(args.get('method','')).upper() if isinstance(args,dict) else ''
  tool=m.get('toolName')
  kind='search' if tool=='api_search' else 'write' if method in ('POST','PATCH','PUT','DELETE') else 'read' if method=='GET' else 'other'
  counts[kind]+=1
  if kind=='write' and first_write is None:first_write=now-msgs[0][1]
  text=''.join(x.get('text','') for x in m.get('content',[]) if isinstance(x,dict))
  try:v=json.loads(text)
  except ValueError:v=None
  if m.get('toolCallId') in terminal and not m.get('isError') and v is not None:counts['last_turn_json_reply']+=1
  if m.get('isError'):
   cat=next((k for k,pat in [('validation','validat|argument|schema|required|invalid input'),('cancel','abort|cancel|budget|step limit'),('timeout','timed? ?out|deadline'),('transport','econn|connection|socket|unavailable|transport'),('command','exit code|exited|traceback|command failed')] if re.search(pat,text,re.I)),'other')
   if not text:cat='empty'
   counts['tool_'+cat]+=1
   if m.get('toolCallId') in later:counts['continued_'+cat]+=1
   if cat=='validation':
    allowed={'api_fetch':{'method','url','params','body'},'api_search':{'query','top_k'},'base64_encode':{'text'}}.get(tool,set())
    a=args if isinstance(args,dict) else {}
    bad=[]
    if set(a)-allowed:bad.append('extra')
    if any(k not in a for k in allowed-{'params','body','top_k'}):bad.append('missing')
    for k in sorted(allowed & a.keys()):
     z=a[k]
     if k in ('params','body'):
      if z is not None and not isinstance(z,str) and z!={}:bad.append(k+'_'+type(z).__name__)
     elif k=='top_k':
      if type(z)!=int:bad.append('top_k')
     elif not isinstance(z,str):bad.append(k)
    if any(isinstance(a.get(k),dict) and a[k] for k in ('body','params')):
     counts['object_rejected']+=1
     if kind=='write':counts['object_write']+=1
     if m.get('toolCallId') in later:counts['object_continued']+=1
    counts['invalid_'+('_'.join(bad) or 'unexplained')]+=1
  elif isinstance(v,dict) and v.get('error'):
   error=v['error']
   code=str(error.get('code','')) if isinstance(error,dict) else ''
   counts['api_'+(code if re.fullmatch('[1-5][0-9][0-9]',code) else 'other')]+=1
   counts[kind+'_api_error']+=1
   if kind=='write':counts['write_reject_'+(code if re.fullmatch('[1-5][0-9][0-9]',code) else 'other')]+=1
  elif v is None:
   counts[kind+'_nonjson']+=1
  else:counts[kind+'_returned']+=1
 counts['unmatched']=len(calls)
 return dict(counts=counts,first_write_ms=first_write,**durations)
for q in json.load(sys.stdin):
 try:print(json.dumps(one(q)))
 except Exception as e:print(json.dumps(dict(error=type(e).__name__)))
"""


def collect():
    cfg = read(out / "config.json")
    jobs = []
    for cid in cases.lock("automation")["order"]:
        for side, o, p in [
            ("fc", OLD, P),
            ("dind", source(cid), api.PRIVATE / source(cid).name),
        ]:
            s, a = checked(o, p, cid)
            sid = s["session_id"]
            jobs.append(
                (
                    cid,
                    side,
                    dict(
                        sid=sid,
                        internal=a["receipt"]["session_id"],
                        path=f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions/{sid}",
                        world=a["receipt"]["world_state_sha256"],
                    ),
                )
            )
    path = dest / "automation-traces.json"
    records = read(path) if path.exists() else {}
    jobs = [
        x for x in jobs if "tool_turn_ms" not in records.get(x[0], {}).get(x[1], {})
    ]

    def batch(group):
        raw = ssh(
            "python3 -c " + shlex.quote(remote),
            json.dumps([x[2] for x in group]).encode(),
            timeout=360,
        )
        return list(zip(group, map(json.loads, raw.splitlines()), strict=True))

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        for group in pool.map(
            batch, [jobs[i : i + 12] for i in range(0, len(jobs), 12)]
        ):
            for (cid, side, q), r in group:
                records.setdefault(cid, {})[side] = dict(session=q["sid"], **r)
            save(path, records)
    print(
        collections.Counter(
            r.get("error", "ok") for v in records.values() for r in v.values()
        )
    )


def analyze():
    import subprocess, base64

    prog = """import sys,json,base64
from pathlib import Path
from automationbench.rubric import partial_credit,task_completed_correctly
from automationbench.schema.world import WorldState
for line in sys.stdin:
 p,c=json.loads(line);p=Path(p)
 t=json.loads((p/'references'/(c+'.json')).read_bytes())
 initial=t['initial']
 a=json.loads((p/'answers'/(c+'.json')).read_bytes())['archive']
 w=WorldState.model_validate_json(base64.b64decode(a['artifact']))
 i=WorldState.model_validate(initial['initial_state'])
 assert w.meta.allowed_services==initial['allowed_services']
 unchanged=all(getattr(w,k)==getattr(i,k) for k in initial['allowed_services'])
 st=dict(info=dict(assertions=t['checks']),initial_state=initial['initial_state'],world=w)
 f=partial_credit(st)
 assert 0<=f<=1
 print(json.dumps([f,int(task_completed_correctly(st)),unchanged]),flush=True)
"""
    proc = subprocess.Popen(
        [P / "automation-env/bin/python", "-B", "-c", prog],
        env=dict(
            os.environ,
            PYTHONPATH=str(P / "sources/automation"),
            AUTOMATIONBENCH_STRICT_ASSERTIONS="1",
        ),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    traces = read(dest / "automation-traces.json")
    pairs = {}
    for cid in cases.lock("automation")["order"]:
        pair = {}
        for side, o, p in [
            ("fc", OLD, P),
            ("dind", source(cid), api.PRIVATE / source(cid).name),
        ]:
            s, a = checked(o, p, cid)
            r = a["receipt"]
            init = r["initialization"]
            require(
                api.sha(base64.b64decode(a["artifact"])) == r["world_state_sha256"]
                and api.sha((p / "references" / (cid + ".json")).read_bytes())
                == cases.lock("automation")["tasks"][cid]
            )
            proc.stdin.write(json.dumps([str(p), cid]) + "\n")
            proc.stdin.flush()
            f, strict, unchanged = json.loads(proc.stdout.readline())
            require(strict == s["score"])
            tr = traces[cid][side]
            require(tr["session"] == s["session_id"])
            counts = tr.get("counts", {})
            term = (
                "time"
                if r.get("budget_exhausted")
                else "step"
                if r.get("step_limit_reached")
                else "normal"
            )
            flags = dict(
                unchanged=unchanged,
                no_write=not counts.get("write"),
                no_json_write_reply=not counts.get("write_returned"),
                init_error=bool(
                    init.get("failed_stage")
                    or init.get("sdk_exception")
                    or init.get("transport_code")
                ),
                export_error=not r["archive_verified"] or not r["export_ok"],
                export_retry=any(x["outcome"] != "ok" for x in r["export_attempts"]),
                recovered=bool(a.get("recovered")),
                model_http_error=any(x != 200 for x in a["http"]),
                missing_trace="counts" not in tr,
                api_5xx=any(k.startswith("api_5") for k in counts),
                api_4xx=any(k.startswith("api_4") for k in counts),
                write_api_error=bool(counts.get("write_api_error")),
                unmatched=bool(counts.get("unmatched")),
            )
            flags.update({k: True for k in counts if k.startswith("tool_")})
            pair[side] = dict(
                **{
                    k: s[k]
                    for k in (
                        "id",
                        "sample",
                        "session_id",
                        "task_id",
                        "run_id",
                        "sha256",
                        "steps",
                    )
                },
                grade="pass" if strict else "partial" if f else "zero",
                termination=term,
                flags=sorted(k for k, v in flags.items() if v),
                http=collections.Counter(a["http"]),
                world=r["world_state_sha256"],
            )
        pairs[cid] = pair
    proc.stdin.close()
    require(proc.wait() == 0)
    transitions = collections.Counter()
    groups = collections.defaultdict(list)
    for cid, pair in pairs.items():
        f, d = [pair[k]["grade"] for k in ("fc", "dind")]
        transitions[f + "/" + d] += 1
        for k, yes in dict(
            all=True,
            added_zero=d == "zero" and f != "zero",
            left_zero=f == "zero" and d != "zero",
            lost=f == "pass" and d != "pass",
            gained=f != "pass" and d == "pass",
            both_zero=f == d == "zero",
            lost_to_zero=f == "pass" and d == "zero",
        ).items():
            if yes:
                groups[k].append(cid)
    summary = {}
    for k, ids in groups.items():
        summary[k] = {}
        for side in ("fc", "dind"):
            rows = [pairs[c][side] for c in ids]
            summary[k][side] = dict(
                n=len(ids),
                termination=collections.Counter(r["termination"] for r in rows),
                flags=collections.Counter(f for r in rows for f in r["flags"]),
                http=sum(
                    (collections.Counter(r["http"]) for r in rows),
                    collections.Counter(),
                ),
                tools=sum(
                    (
                        collections.Counter(traces[c][side].get("counts", {}))
                        for c in ids
                    ),
                    collections.Counter(),
                ),
                timing_ms={
                    k: distribution([traces[c][side].get(k) for c in ids])
                    for k in ("tool_turn_ms", "assistant_turn_ms", "first_write_ms")
                },
                mean_tool_gap_ms=distribution(
                    [
                        traces[c][side]["tool_turn_ms"]
                        / max(
                            1,
                            sum(
                                traces[c][side]["counts"].get(k, 0)
                                for k in ("read", "write", "search", "other")
                            ),
                        )
                        for c in ids
                    ]
                ),
                by_budget={
                    key: collections.Counter(
                        r["termination"] for r in rows if key in r["flags"]
                    )
                    for key in (
                        "no_write",
                        "no_json_write_reply",
                        "write_api_error",
                        "tool_validation",
                        "tool_cancel",
                    )
                },
                unchanged_by_budget=collections.Counter(
                    r["termination"] for r in rows if "unchanged" in r["flags"]
                ),
                example=rows[0],
            )
    save(dest / "automation-pairs.json", pairs)
    save(
        dest / "automation-analysis.json", dict(transitions=transitions, groups=summary)
    )


# Transmit only the affected tool arguments over SSH to the offline simulator.
# No messages, responses or arguments are written to the evidence directory.
extract = (
    remote[: remote.index(" msgs=")]
    + r"""
 import hashlib
 calls={}
 result=[]
 for x in rows:
  m=x.get('message',{})
  if m.get('role')=='assistant':
   for part in m.get('content',[]):
    if part.get('type')=='toolCall':calls[part['id']]=part
  if m.get('role')!='toolResult':continue
  call=calls.pop(m.get('toolCallId'),{})
  text=''.join(x.get('text','') for x in m.get('content',[]) if isinstance(x,dict))
  error=m.get('isError',False)
  generic=error and text in ('Docker operation failed','')
  if error and not generic:continue
  if m.get('toolName')!='api_fetch' and not generic:continue
  result.append([m.get('toolName'),call.get('arguments'),generic,hashlib.sha256(text.encode()).hexdigest()])
 return result
for q in json.load(sys.stdin):print(json.dumps(one(q)))
"""
)
simulate = r"""
import json,sys,base64,hashlib,contextlib,io,collections
from pathlib import Path
from automationbench.schema.world import WorldState
from automationbench.tools.api import API_TOOLS
from automationbench.rubric import partial_credit,task_completed_correctly
tools={f.__name__:f for f in API_TOOLS}
def one(p,c,steps):
 t=json.loads((p/'references'/(c+'.json')).read_bytes())['initial']
 a=json.loads((p/'answers'/(c+'.json')).read_bytes())['archive']
 final=WorldState.model_validate_json(base64.b64decode(a['artifact']))
 w=WorldState.model_validate(t['initial_state']);w.meta.allowed_services=t['allowed_services']
 start=w.model_dump_json()
 counts=collections.Counter()
 errors=[]
 def norm(world):return {k:getattr(world,k).model_dump(mode='json') for k in t['allowed_services']}
 for tool,args,generic,h in steps:
  assert tool in tools
  args={k:v for k,v in (args or {}).items() if v!={}}
  if tool=='api_search':args.setdefault('top_k',5)
  if tool=='api_fetch':
   w=WorldState.model_validate_json(w.model_dump_json())
   args.setdefault('body',None);args.setdefault('params',None);args['world']=w
  try:
   v=tools[tool](**args)
   if generic:errors.append(dict(tool=tool,result='not_reproduced'))
   else:counts['reply_equal' if hashlib.sha256(str(v).encode()).hexdigest()==h else 'reply_different']+=1
  except Exception as e:
   if generic:errors.append(dict(tool=tool,result=type(e).__name__,origin=Path(__import__('traceback').extract_tb(e.__traceback__)[-1].filename).name))
   else:counts['unexpected_exception']+=1
 w=WorldState.model_validate_json(w.model_dump_json())
 ref=json.loads((p/'references'/(c+'.json')).read_bytes())
 st=dict(info=dict(assertions=ref['checks']),initial_state=t['initial_state'],world=w)
 matched=norm(w)==norm(final)
 unchanged=norm(WorldState.model_validate_json(start))==norm(final)
 partial=partial_credit(st)
 return dict(counts=counts,errors=errors,matched=matched,unchanged=unchanged,grade='pass' if task_completed_correctly(st) else 'partial' if partial else 'zero')
for line in sys.stdin:
 p,c,steps=json.loads(line)
 with contextlib.redirect_stdout(io.StringIO()):r=one(Path(p),c,steps)
 print(json.dumps(r),flush=True)
"""


# Test rejected calls on a copy of replay state. Never apply counterfactual
# writes to the recorded sequence. Keep tool arguments in memory only.
validation_extract = (
    remote[: remote.index(" msgs=")]
    + r"""
 calls={}
 result=[]
 last=max(i for i,x in enumerate(rows) if x.get('customType')=='abra.request')
 for i,x in enumerate(rows):
  m=x.get('message',{})
  if m.get('role')=='assistant':
   for t in m.get('content',[]):
    if t.get('type')=='toolCall':calls[t['id']]=t
  if m.get('role')!='toolResult' or m.get('toolName')!='api_fetch':continue
  args=calls[m['toolCallId']].get('arguments') or {}
  text=''.join(t.get('text','') for t in m.get('content',[]) if isinstance(t,dict))
  if m.get('isError'):
   if 'validation failed' not in text.lower():continue
   result.append([args,'rejected',i<last])
  else:
   try:v=json.loads(text)
   except ValueError:v=None
   result.append([args,'ok' if v is not None and not (isinstance(v,dict) and v.get('error')) else 'other',i<last])
 return result
for q in json.load(sys.stdin):print(json.dumps(one(q)))
"""
)
validation_sim = (
    simulate[: simulate.index("def one(")]
    + r"""
def normalized(a):
 a=dict(a)
 for k in ('params','body'):
  v=a.get(k)
  if isinstance(v,str):
   try:v=json.loads(v)
   except ValueError:pass
  a[k]=v or None
 return a
def one(p,c,steps):
 t=json.loads((p/'references'/(c+'.json')).read_bytes())['initial']
 w=WorldState.model_validate(t['initial_state']);w.meta.allowed_services=t['allowed_services']
 events=[]
 for i,(args,status,later) in enumerate(steps):
  a={k:v for k,v in args.items() if v!={}}
  reject=status=='rejected'
  before=w.model_dump_json()
  world=WorldState.model_validate_json(before)
  try:
   v=json.loads(tools['api_fetch'](world=world,**a))
   outcome='api_error' if isinstance(v,dict) and v.get('error') else 'returned'
  except Exception as exc:outcome='exception'
  if not reject:
   w=world
   continue
  eq=[s for b,s,_ in steps[i+1:] if s!='rejected' and normalized(a)==normalized(b)]
  events.append(dict(later=later,write=str(a.get('method','')).upper() in ('POST','PATCH','PUT','DELETE'),object_arg=any(isinstance(a.get(k),dict) for k in ('params','body')),outcome=outcome,changed=json.loads(world.model_dump_json())!=json.loads(before),retry='ok' if 'ok' in eq else 'other' if eq else 'none'))
 return events
for line in sys.stdin:
 p,c,steps=json.loads(line)
 with contextlib.redirect_stdout(io.StringIO()):r=one(Path(p),c,steps)
 print(json.dumps(r),flush=True)
"""
)


def replay(validation=False):
    import subprocess

    cfg = read(out / "config.json")
    pairs = read(dest / "automation-pairs.json")
    path = dest / (
        "automation-validation.json" if validation else "automation-replay.json"
    )
    records = read(path) if path.exists() else {}
    if corrected and not validation and not path.exists():
        prior = read(out / "automation-replay.json")
        records = {
            cid: {
                side: r
                for side, r in both.items()
                if side == "fc" or source(cid) == out
            }
            for cid, both in prior.items()
        }
    jobs = []
    for cid, pair in pairs.items():
        for side, o, p in [
            ("dind", source(cid), api.PRIVATE / source(cid).name),
            ("fc", OLD, P),
        ]:
            r = pair[side]
            if side in records.get(cid, {}):
                continue
            if validation:
                if "tool_validation" not in r["flags"]:
                    continue
            elif pair["fc"]["grade"] == pair["dind"]["grade"] and not {
                "tool_other",
                "tool_empty",
            } & set(r["flags"]):
                continue
            s, a = checked(o, p, cid)
            sid = s["session_id"]
            jobs.append(
                (
                    cid,
                    side,
                    p,
                    dict(
                        internal=a["receipt"]["session_id"],
                        path=f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions/{sid}",
                        world=r["world"],
                    ),
                )
            )

    def worker(chunk):
        proc = subprocess.Popen(
            [
                P / "automation-env/bin/python",
                "-B",
                "-c",
                validation_sim if validation else simulate,
            ],
            env=dict(
                os.environ,
                PYTHONPATH=str(P / "sources/automation"),
                AUTOMATIONBENCH_STRICT_ASSERTIONS="1",
            ),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        try:
            raw = ssh(
                "python3 -c "
                + shlex.quote(validation_extract if validation else extract),
                json.dumps([x[3] for x in chunk]).encode(),
                timeout=360,
            )
            results = []
            for (cid, side, p, _), line in zip(chunk, raw.splitlines(), strict=True):
                proc.stdin.write(json.dumps([str(p), cid, json.loads(line)]) + "\n")
                proc.stdin.flush()
                results.append((cid, side, json.loads(proc.stdout.readline())))
            return results
        finally:
            proc.stdin.close()
            proc.wait()

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        for rows in pool.map(worker, [jobs[i : i + 8] for i in range(0, len(jobs), 8)]):
            for cid, side, r in rows:
                records.setdefault(cid, {})[side] = r
            save(path, records)


def diagnose():
    import subprocess

    cfg = read(out / "config.json")
    pairs = read(dest / "automation-pairs.json")
    script = (
        simulate[: simulate.index("def one(")]
        + r"""
import time,traceback
def diff(a,b,c):
 if a==b:return int(a!=c),0
 if isinstance(a,dict) and isinstance(b,dict) and isinstance(c,dict) and a.keys()==b.keys()==c.keys():parts=[diff(a[k],b[k],c[k]) for k in a]
 elif isinstance(a,list) and isinstance(b,list) and isinstance(c,list) and len(a)==len(b)==len(c):parts=[diff(x,y,z) for x,y,z in zip(a,b,c)]
 else:return 0,1
 return sum(x for x,y in parts),sum(y for x,y in parts)
def one(p,c,steps,check):
 t=json.loads((p/'references'/(c+'.json')).read_bytes())['initial']
 a=json.loads((p/'answers'/(c+'.json')).read_bytes())['archive']
 final=WorldState.model_validate_json(base64.b64decode(a['artifact']))
 def init():
  w=WorldState.model_validate(t['initial_state']);w.meta.allowed_services=t['allowed_services']
  return WorldState.model_validate_json(w.model_dump_json())
 initial=init()
 result={}
 if check:
  def business(w):return w.model_dump(mode='json',include=set(t['allowed_services']))
  time.sleep(1.05)
  result['different_stable_fields'],result['dynamic_fields']=diff(business(initial),business(init()),business(final))
 errors=[]
 for tool,args,generic,h in steps:
  if not generic:continue
  assert tool in tools
  trial=dict(tool=tool)
  for k,w in [('initial',initial),('final',final)]:
   kw={k:v for k,v in json.loads(json.dumps(args or {})).items() if v!={}}
   if tool=='api_search':kw.setdefault('top_k',5)
   if tool=='api_fetch':
    kw.setdefault('body',None);kw.setdefault('params',None);kw['world']=w.model_copy(deep=True)
   try:tools[tool](**kw);trial[k]='no_exception'
   except Exception as e:
    frame=traceback.extract_tb(e.__traceback__)[-1]
    trial[k]=type(e).__name__+'@'+Path(frame.filename).name+':'+str(frame.lineno)
  errors.append(trial)
 result['errors']=errors
 return result
for line in sys.stdin:
 p,c,steps,check=json.loads(line)
 with contextlib.redirect_stdout(io.StringIO()):r=one(Path(p),c,steps,check)
 print(json.dumps(r),flush=True)
"""
    )
    jobs = []
    for cid, pair in pairs.items():
        for side, o, p in [
            ("dind", source(cid), api.PRIVATE / source(cid).name),
            ("fc", OLD, P),
        ]:
            flags = set(pair[side]["flags"])
            if not flags & {"tool_other", "tool_empty", "no_json_write_reply"}:
                continue
            s, a = checked(o, p, cid)
            sid = s["session_id"]
            jobs.append(
                (
                    cid,
                    side,
                    p,
                    "no_json_write_reply" in flags,
                    dict(
                        internal=a["receipt"]["session_id"],
                        path=f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions/{sid}",
                        world=a["receipt"]["world_state_sha256"],
                    ),
                )
            )
    proc = subprocess.Popen(
        [P / "automation-env/bin/python", "-B", "-c", script],
        env=dict(os.environ, PYTHONPATH=str(P / "sources/automation")),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    records = {}
    try:
        for i in range(0, len(jobs), 12):
            batch = jobs[i : i + 12]
            raw = ssh(
                "python3 -c "
                + shlex.quote(
                    extract.replace(
                        "return result", "return [x for x in result if x[2]]"
                    )
                ),
                json.dumps([x[-1] for x in batch]).encode(),
                timeout=360,
            )
            for (cid, side, p, check, _), line in zip(
                batch, raw.splitlines(), strict=True
            ):
                proc.stdin.write(
                    json.dumps([str(p), cid, json.loads(line), check]) + "\n"
                )
                proc.stdin.flush()
                records.setdefault(cid, {})[side] = json.loads(proc.stdout.readline())
    finally:
        proc.stdin.close()
        proc.wait()
    require(proc.returncode == 0)
    save(dest / "automation-diagnostics.json", records)


def stable():
    """Compare business fields against two fresh initializations, ignoring varying leaves."""
    import subprocess

    pairs = read(dest / "automation-pairs.json")
    jobs = [
        (cid, side, str(p))
        for cid, pair in pairs.items()
        if pair["fc"]["grade"] != pair["dind"]["grade"]
        for side, p in [("fc", P), ("dind", api.PRIVATE / source(cid).name)]
    ]
    script = r"""
import sys,json,base64,time
from pathlib import Path
from automationbench.schema.world import WorldState
def diff(a,b,c):
 if a==b:return int(a!=c),0
 if isinstance(a,dict) and isinstance(b,dict) and isinstance(c,dict) and a.keys()==b.keys()==c.keys():parts=[diff(a[k],b[k],c[k]) for k in a]
 elif isinstance(a,list) and isinstance(b,list) and isinstance(c,list) and len(a)==len(b)==len(c):parts=[diff(x,y,z) for x,y,z in zip(a,b,c)]
 else:return 0,1
 return sum(x for x,y in parts),sum(y for x,y in parts)
def load(p,c):
 t=json.loads((Path(p)/'references'/(c+'.json')).read_bytes())['initial']
 w=WorldState.model_validate(t['initial_state'])
 return w.model_dump(mode='json',include=set(t['allowed_services']))
for line in sys.stdin:
 jobs=json.loads(line)
 first=[load(p,c) for c,side,p in jobs]
 time.sleep(1.05)
 for (c,side,p),i in zip(jobs,first):
  a=json.loads((Path(p)/'answers'/(c+'.json')).read_bytes())['archive']
  w=WorldState.model_validate_json(base64.b64decode(a['artifact']))
  h,d=diff(i,load(p,c),w.model_dump(mode='json',include=set(i)))
  print(json.dumps(dict(changed=bool(h),dynamic=d)),flush=True)
"""
    prog = subprocess.Popen(
        [P / "automation-env/bin/python", "-B", "-c", script],
        env=dict(os.environ, PYTHONPATH=str(P / "sources/automation")),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    result = {}
    try:
        for i in range(0, len(jobs), 8):
            batch = jobs[i : i + 8]
            prog.stdin.write(json.dumps(batch) + "\n")
            prog.stdin.flush()
            for cid, side, p in batch:
                result.setdefault(cid, {})[side] = json.loads(prog.stdout.readline())
    finally:
        prog.stdin.close()
        prog.wait()
    require(prog.returncode == 0)
    save(dest / "automation-stable.json", result)


def validate_pi(work):
    """Feed archived rejected arguments through the installed Pi validator in memory."""
    import subprocess
    from pathlib import Path

    cfg = read(out / "config.json")
    traces = read(dest / "automation-traces.json")
    pairs = read(dest / "automation-pairs.json")
    extract_bad = validation_extract.replace(
        " return result\nfor q",
        ' return [a for a,s,_ in result if s=="rejected"]\nfor q',
    )
    js = r"""
import {registerAutomationTools} from './packages/pi/abra-core/general/automation.ts';
import {validateToolArguments} from './node_modules/@earendil-works/pi-coding-agent/node_modules/@earendil-works/pi-ai/dist/utils/validation.js';
import {createInterface} from 'node:readline';
import assert from 'node:assert/strict';
let tool;
registerAutomationTools({registerTool(t){if(t.name==='api_fetch')tool=t}},()=>{throw Error()});
for await(const line of createInterface({input:process.stdin})){
 const calls=JSON.parse(line);
 for(const raw of calls){
  const old={body:null,params:null,...Object.fromEntries(Object.entries(raw).filter(([,v])=>JSON.stringify(v)!=='{}'))};
  const validate=args=>validateToolArguments(tool,{name:'api_fetch',arguments:args});
  assert.throws(()=>validate(old),/Validation failed/);
  const args=validate(tool.prepareArguments(raw));
  for(const k of ['params','body']){
   if(old[k] && typeof old[k]==='object')assert.deepEqual(JSON.parse(args[k]),old[k]);
   else assert.equal(args[k],old[k]);
  }
  assert.equal(args.method,raw.method);assert.equal(args.url,raw.url);
 }
 console.log(calls.length);
}
"""
    jobs = []
    for cid, both in pairs.items():
        for side, r in both.items():
            n = traces[cid][side]["counts"].get("object_rejected", 0)
            if not n:
                continue
            p = P if side == "fc" else api.PRIVATE / source(cid).name
            a = read(p / "answers" / (cid + ".json"))["archive"]
            jobs.append(
                (
                    cid,
                    side,
                    n,
                    dict(
                        internal=a["receipt"]["session_id"],
                        world=r["world"],
                        path=f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions/{r['session_id']}",
                    ),
                )
            )

    def chunk(group):
        raw = ssh(
            "python3 -c " + shlex.quote(extract_bad),
            json.dumps([x[3] for x in group]).encode(),
            timeout=360,
        )
        lines = subprocess.check_output(
            ["node", "--experimental-strip-types", "--input-type=module", "-e", js],
            cwd=work,
            input=raw,
            stderr=subprocess.DEVNULL,
        ).splitlines()
        require([int(x) for x in lines] == [x[2] for x in group])
        return len(group)

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        require(
            sum(pool.map(chunk, [jobs[i : i + 16] for i in range(0, len(jobs), 16)]))
            == len(jobs)
        )
    save(
        dest / "automation-pi.json",
        dict(
            at=api.now(),
            adapter_sha256=api.sha(
                (
                    Path(work) / "packages/pi/abra-core/general/automation.ts"
                ).read_bytes()
            ),
            cases=collections.Counter(x[1] for x in jobs),
            old_rejected_new_accepted={
                side: sum(x[2] for x in jobs if x[1] == side) for side in ("fc", "dind")
            },
            decoded_equal=True,
        ),
    )


def impact():
    require(corrected)

    def load(key):
        return read(dest / ("automation-" + key + ".json"))

    pairs, traces, calls, stable_rows, replay_rows, pi = map(
        load, ("pairs", "traces", "validation", "stable", "replay", "pi")
    )
    strata = collections.defaultdict(collections.Counter)
    groups = collections.defaultdict(collections.Counter)
    affected = {}
    for cid, pair in pairs.items():
        flags = []
        for side, r in pair.items():
            events = calls.get(cid, {}).get(side, [])
            counts = traces[cid][side]["counts"]
            require(
                len(events)
                == counts.get("tool_validation", 0)
                == counts.get("object_rejected", 0)
            )
            require(all(x["object_arg"] and x["later"] for x in events))
            flags.append(str(int(bool(events))))
            if side == "dind" and events:
                affected[cid] = dict(
                    source=source(cid).name,
                    archive=r["sha256"],
                    grade=r["grade"],
                    calls=len(events),
                )
        f, d = [pair[k]["grade"] for k in ("fc", "dind")]
        pair_score = str(int(f == "pass")) + str(int(d == "pass"))
        budget = any(r["termination"] != "normal" for r in pair.values())
        strata["".join(flags)][pair_score] += 1
        strata["budget_" + str(budget)][pair_score] += 1
        for name, side, include in [
            ("fc", "fc", True),
            ("dind", "dind", True),
            ("lost", "dind", pair_score == "10"),
            ("gained", "fc", pair_score == "01"),
            ("added_zero", "dind", d == "zero" and f != "zero"),
            ("left_zero", "fc", f == "zero" and d != "zero"),
        ]:
            if not include:
                continue
            g = groups[name]
            g["n"] += 1
            r = pair[side]
            g[r["termination"]] += 1
            if name not in ("fc", "dind"):
                g["stable_change"] += int(stable_rows[cid][side]["changed"])
                g["replay_same_grade"] += int(
                    replay_rows[cid][side]["grade"] == r["grade"]
                )
            events = calls.get(cid, {}).get(side, [])
            if not events:
                continue
            g["affected"] += 1
            g["affected_pass"] += int(r["grade"] == "pass")
            g["any_no_retry"] += int(any(x["retry"] == "none" for x in events))
            g["any_changed"] += int(any(x["changed"] for x in events))
            g["all_retried_ok"] += int(all(x["retry"] == "ok" for x in events))
            g["any_returned_without_retry"] += int(
                any(x["outcome"] == "returned" and x["retry"] == "none" for x in events)
            )
            for x in events:
                g["calls"] += 1
                g["reply_" + x["outcome"]] += 1
                g["retry_" + x["retry"]] += 1
                g["writes"] += int(x["write"])
                g["changed"] += int(x["changed"])
    for side in ("fc", "dind"):
        require(
            groups[side]["calls"] == pi["old_rejected_new_accepted"][side]
            and groups[side]["affected"] == pi["cases"][side]
        )
    require(len(pairs) == 600 and len(affected) == 378)
    save(
        dest / "automation-impact.json",
        dict(
            at=api.now(),
            scores_unchanged=True,
            model_resampled=False,
            source_sha256=api.sha((dest / "official-pairs.json").read_bytes()),
            strata_fc_then_dind=strata,
            groups=groups,
            affected_dind=affected,
        ),
    )
    print(strata, groups)


def fixtures(work):
    """Compare the Pi adapter and bridge with the official in-memory simulator."""
    import subprocess
    import tempfile
    from pathlib import Path

    js = """
import {registerAutomationTools} from './packages/pi/abra-core/general/automation.ts';
import {validateToolArguments} from './node_modules/@earendil-works/pi-coding-agent/node_modules/@earendil-works/pi-ai/dist/utils/validation.js';
import {readFileSync} from 'node:fs';
registerAutomationTools({registerTool(t){
 if(t.name==='api_fetch')console.log(JSON.stringify(validateToolArguments(t,{name:t.name,arguments:t.prepareArguments(JSON.parse(readFileSync(0,'utf8')))})));
}},()=>{throw Error()});
"""
    script = r"""
import json,subprocess,sys
from pathlib import Path
from automationbench.schema.world import WorldState
from automationbench.tools.api import API_TOOLS
f=next(x for x in API_TOOLS if x.__name__=='api_fetch')
w=WorldState()
w.meta.allowed_services=['gmail']
base='https://gmail.googleapis.com/gmail/v1/users/me/labels'
key=json.loads(f(world=w,method='POST',url=base,body={'name':'Fixture'}))['id']
tests=[('GET',base,{'pageToken':'test'},None),('PATCH',base+'/'+key,{}, {'name':'更新'}),('PATCH',base+'/'+key,None,'{"name":"Existing string"}'),('GET',base+'/missing',{'fields':'id'},None)]
for i,(method,url,params,body) in enumerate(tests):
 a=dict(method=method,url=url,params=params,body=body)
 old=w.model_dump_json()
 Path('world_state.json').write_text(old)
 expected=f(world=w,**{k:v for k,v in a.items() if v!={}})
 assert ('error' in json.loads(expected))==(i==3)
 prepared=subprocess.check_output(['node','--experimental-strip-types','--input-type=module','-e',sys.argv[2]],cwd=sys.argv[1],input=json.dumps(a).encode())
 got=subprocess.check_output([sys.executable,'-B','automation.py','api_fetch'],input=prepared).decode()
 assert got==expected
 assert json.loads(Path('world_state.json').read_bytes())==json.loads(w.model_dump_json())
 if method=='PATCH':assert json.loads(old)!=json.loads(w.model_dump_json())
"""
    with tempfile.TemporaryDirectory(dir=api.PRIVATE / D.name) as tmp:
        (Path(tmp) / "automation.py").write_bytes(
            (Path(work) / "packages/pi/abra-core/general/automation.py").read_bytes()
        )
        p = subprocess.run(
            [
                P / "automation-env/bin/python",
                "-B",
                "-c",
                script,
                str(Path(work).resolve()),
                js,
            ],
            cwd=tmp,
            env=dict(os.environ, PYTHONPATH=str(P / "sources/automation")),
            capture_output=True,
        )
        if p.returncode:
            raise RuntimeError("official fixture subprocess failed")
    save(
        dest / "automation-fixtures.json",
        dict(
            at=api.now(),
            cases=[
                "read_object",
                "write_object_empty_params",
                "write_string",
                "missing_resource",
            ],
            same_response=True,
            same_world=True,
            model_requests=0,
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        dict(
            collect=collect,
            analyze=analyze,
            replay=replay,
            fixtures=lambda: fixtures(sys.argv[2]),
            impact=impact,
            pi=lambda: validate_pi(sys.argv[2]),
            validation=lambda: replay(True),
            diagnose=diagnose,
            stable=stable,
        )[sys.argv[1]]()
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
