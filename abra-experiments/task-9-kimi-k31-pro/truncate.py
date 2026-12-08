"""Simulate strict loss beyond 131072 tokens on the final individual answer request."""
from collections import Counter
from datetime import datetime,timezone
import json,os,shlex,sys
from compare import ROOT,BASE,load,read,check
from attempts import digest
from recover import ssh,PRIVATE,encoded
from usage import save

LIMIT=131072
N=dict(arxivmath=151,apex=12,hle_diamond=1000)
REMOTE=r"""
from pathlib import Path
import json,sys,re
q=json.load(sys.stdin)
out={}
for sid in q['sessions']:
    assert re.fullmatch('ses_[A-Za-z0-9_-]+',sid)
    root=Path(q['root'])/sid
    req=0
    outputs=[]
    stops=[]
    for f in [*root.glob('state/*.jsonl'),*root.glob('.attempts/exe_*/state/*.jsonl')]:
        if f.name in ('runner.jsonl','events.jsonl'):continue
        assert f.resolve().is_relative_to(root.resolve())
        for line in f.open('rb'):
            if not any(k in line for k in (b'abra.request',b'abra.response',b'stopReason')):continue
            x=json.loads(line)
            if x.get('customType')=='abra.request':req+=1
            if x.get('customType')=='abra.response':outputs.append(x['data'].get('completion_tokens'))
            m=x.get('message') or {}
            if m.get('role')=='assistant':stops.append(m.get('stopReason'))
    out[sid]=dict(requests=req,outputs=outputs,stops=stops)
print(json.dumps(out))
"""


def calculate(p):
    _,rows=load(p)
    c=read(p/'config.json')
    cache=ROOT/'length-evidence.json'
    proof=read(cache) if cache.exists() else {}
    cases={i:r for i,r in rows.items() if r['benchmark'] in N}
    pending=[r['session_id'] for r in cases.values() if (r.get('requests')!=1 or r.get('missing_usage')
             or not r.get('output_tokens')) and r['session_id'] not in proof]
    for start in range(0,len(pending),32):
        batch=pending[start:start+32]
        payload=dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",sessions=batch)
        got=json.loads(ssh("python3 -c "+shlex.quote(REMOTE),encoded(payload),timeout=180))
        check(set(got)==set(batch))
        proof.update(got)
        save(cache,proof)
    groups={b:Counter(n=n) for b,n in N.items()}
    evidence={}
    for i,r in cases.items():
        path=PRIVATE/p.name/"answers"/(i+".json")
        check(digest(path)==r["sha256"])
        record=read(path)
        check(all(r.get(k)==v for k,v in record["identity"].items()))
        a=record["archive"]
        n=a.get("requests")
        tokens=(a.get("usage") or {}).get("output")
        sid=r["session_id"]
        g=groups[r["benchmark"]]
        if sid in proof:
            v=proof[sid]
            check(v["requests"]==len(v["outputs"])==len(v["stops"]) and v["requests"]>=1)
            check(n in (None,v["requests"]) and v["stops"][-1]==a["stop"])
            check(all(k=="error" for k in v["stops"][:-1]))
            if v["requests"]>1:
                check(a["transport_retry"]["interrupted"]==v["requests"]-1)
                g["multiple"]+=1
            n=v["requests"]
            last=v["outputs"][-1]
            check(last is None or tokens==last)
            tokens=last
            g["trace_checked"]+=1
        else:
            check(n==r["requests"]==1 and tokens==r["output_tokens"] and not r.get("missing_usage"))
        if tokens is None:
            check(r["score"]==0 and not a["answer"].strip())
            g["missing_length_zero_either_way"]+=1
        else:
            check(type(tokens) is int and tokens>=0)
        over=None if tokens is None else tokens>LIMIT
        simulated=0 if over else r["score"]
        g.update(dict(scored=1,original=r["score"],simulated=simulated,over=int(bool(over)),lost=r["score"]-simulated))
        evidence[i]=dict(benchmark=r["benchmark"],sample=1,session=sid,task=r["task_id"],run=r["run_id"],
                         archive=r["sha256"],requests=n,final_output=tokens,over=over,original=r["score"],simulated=simulated)
    for g in groups.values():g["pending"]=g["n"]-g["scored"]
    return dict(groups=groups,cases=evidence)


def verify_defaults():
    """Compare the reusable settings with real installed entries and wire hashes."""
    import runpy
    code=ROOT.parents[1]/"general-eval"
    sys.path.insert(0,str(code))
    import archive
    ns=runpy.run_path(str(code/"evaluate"))["submit"].__globals__
    schedule=read(code/"setup/schedule.json")
    spec=read(code/"models.json")
    check(schedule["max_tokens_by_benchmark"]==dict.fromkeys(N,LIMIT))
    counts=Counter()
    for name in ("supplement-infron-paired","supplement-infron-hle","supplement-eas-hle","task9-infron","task9-eas"):
        p=ROOT/name
        c=read(p/"config.json")
        model,=[m for provider in spec["providers"].values() for m in provider["models"] if m["id"]==c["model"]]
        entry=ns["service"].transport_model(model)
        ns.update(entry=entry,limits=ns["output_limits"](schedule,entry["maxTokens"]))
        for f in p.glob("scores/*.json"):
            r=read(f)
            b=r["benchmark"]
            if name.startswith("task9") and b in N:continue
            profile=read(p/"runs"/r["run_id"]/"profile.json")
            effective=ns["effective_entry"](ns["answer_entry"](b),profile["entry"])
            check(profile["max_tokens"]==effective["maxTokens"]==(LIMIT if b in N else 262144))
            path=PRIVATE/name/"answers"/f.name
            check(digest(path)==r["sha256"])
            archive.check_params(read(path)["archive"]["request"],effective)
            counts[name+"/"+b]+=1
    check(sum(v for k,v in counts.items() if k.startswith("supplement"))==294 and sum(counts.values())==2000)
    files=["evaluate","setup/schedule.json","models.json","cloud/api.py","cloud/test_resources.py","test_controller.py"]
    save(ROOT/"reuse-verification.json",dict(at=datetime.now(timezone.utc).isoformat(),
        scope="Offline replay of installed entries and archived request fingerprints. No new submissions.",
        limits=schedule["max_tokens_by_benchmark"],verified=counts,files={k:digest(code/k) for k in files}))


if __name__=="__main__":
    os.umask(0o077)
    if sys.argv[1:]==["--verify-defaults"]:
        verify_defaults()
        sys.exit()
    check(len(sys.argv)==1)
    result={}
    for k,p in [('deepseek',BASE),('infron',ROOT/'task9-infron'),('eas',ROOT/'task9-eas')]:
        result[k]=calculate(p)
        print(k,result[k]['groups'],flush=True)
    save(ROOT/'truncation.json',dict(at=datetime.now(timezone.utc).isoformat(),limit=LIMIT,models=result))
