"""Preserve first attempts and run the authorized replacement set once."""
import collections
import fcntl
import os
import runpy
import subprocess
import sys
import time
from pathlib import Path

from attempts import OUT,ROOT,PIN,AUTH,authorization,digest,ledger,read,reader,require,validate
from recover import CODE,PRIVATE,freeze,encoded
from dispatch import TERMINAL
from attempts import second,SECOND
import summary

FIRST=OUT/"first-pass"
SECRET=PRIVATE/OUT.name
ENTRY=CODE/"evaluate"
CLOUD=Path.home()/".cache/abra-coding-eval/venv/bin/python"


def files(cid):
    for path in [OUT/"scores"/(cid+".json"),OUT/"audit"/(cid+".json"),OUT/"recovery"/cid,
                 OUT/"exports"/(cid+".json"),OUT/"deep"/cid/"formal",
                 SECRET/"deep"/cid/"formal",*(SECRET/"answers"/(cid+x) for x in (".json",".sha256",".lease"))]:
        base=OUT if path.is_relative_to(OUT) else SECRET
        yield path,base/"first-pass"/path.relative_to(base)


def evidence(cid,a,rec):
    rid=a["run"]
    require(rec["benchmark"]==a["benchmark"] and rec["experiment"]==OUT.name)
    obs=read(OUT/"runs"/rid/"observed.json")
    (row,)=[x for x in obs["cases"] if x["id"]==cid]
    require(row["state"]=="failed" and row["sessionId"]==a["session"] and row["taskId"]==a["task"] and row["sample"]==1)
    def original(path):
        base=OUT if path.is_relative_to(OUT) else SECRET
        prior=base/"first-pass"/path.relative_to(base)
        return prior if prior.exists() else path
    if a["reason"]=="candidate_429_empty_patch":
        f=original(OUT/"scores"/(cid+".json"))
        r=read(f)
        require(digest(f)==a["original_score_sha256"] and r["score"]==0 and r["reason"]=="empty_patch")
        require(r["run_id"]==rid and r["session_id"]==a["session"] and r["task_id"]==a["task"])
        require(r["termination_http"]==404 and r["template_id"]==rec["inputs"][cid]["template_id"])
        require(digest(original(SECRET/"answers"/(cid+".json")))==r["sha256"])
        e=a["evidence"]
        require(e["trailing_429"]>=1 and e["stop"]=="error" and not e["length"] and not e["budget"])
        if e["export_ok"]:require(e["patch_bytes"]==0)
        else:require(read(original(OUT/"recovery"/cid/"lease.json"))["bytes"]==0)
    else:
        f=OUT/"infrastructure"/cid/(rid+".json")
        e=read(f)
        require(e["run"]==rid and e["session"]==a["session"] and e["task"]==a["task"] and not e["live_matches"])
        if a["reason"]=="creation_400":
            require(digest(f)==a["proof"] and e["stage"]=="create" and not e["platform_model_calls"] and not e["sandbox"])
        else:
            require(a["reason"]=="candidate_429_no_answer" and e["reason"]=="office_upstream_429_no_answer")
            require(e["termination_http"]==404 and e["final_rate"] and e["only_tools_or_rate"] and not e["ready_answers"])
        incident=read(original(OUT/"audit"/(cid+".json")))
        require(incident["run"]==rid and incident["disposition"]=="audit")


def prepare():
    auth=authorization()
    manifest=FIRST/"manifest.json"
    require(not (FIRST/"ready.json").exists())
    s=read(OUT/"status.json")
    require(s["admission_limit"]==0 and s["reserved"]<=32)
    g=runpy.run_path(str(ENTRY))["grade"].__globals__
    g.update(out=OUT,c=read(OUT/"config.json"))
    g["identity"]()
    states={v["runId"]:v for v in g["cli"]("list","--all")}
    paths={f.parent.name:f for f in OUT.glob("runs/*/receipt.json")}
    records={k:read(f) for k,f in paths.items()}
    first,_=validate(records,records,auth)
    require(len(first)==s["submitted"])
    for rid,r in records.items():
        require(states[rid]["commit"]==r["commit"])
    require(len(list(OUT.rglob("templates.json")))==115)
    live=g["cloud"]("live")
    for cid,a in auth.items():
        rec=records[a["run"]]
        evidence(cid,a,rec)
        if a["benchmark"]=="deepswe":
            require(rec["inputs"][cid]["template_id"] not in live.values())
            box=OUT/"deep"/cid/"formal/sandbox.json"
            if box.exists():require(read(box).get("termination_http")==404)
    freeze(FIRST/"summary.json",(OUT/"summary.json").read_bytes())
    freeze(manifest,encoded(dict(authorization=AUTH,receipts={k:digest(paths[k]) for k in sorted(paths)})))
    for cid in auth:
        for src,dst in files(cid):
            if not src.exists():continue
            require(not dst.exists() and not src.is_symlink())
            dst.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            src.rename(dst)
    for cid,a in auth.items():evidence(cid,a,records[a["run"]])
    freeze(FIRST/"ready.json",encoded(dict(manifest=digest(manifest),at=g["now"]())))
    g["event"]("authorized_retry_ready",count=len(auth),authorization=AUTH)


def verify_second(i,a,moved):
    rid=a["run"]
    folder=OUT/"runs"/rid
    require(digest(folder/"receipt.json")==a["receipt_sha256"])
    (row,)=[v for v in read(folder/"observed.json")["cases"] if v["id"]==i]
    require(row["state"]=="failed" and row["sessionId"]==a["session"] and row["taskId"]==a["task"])
    prefix="second-pass" if moved else "."
    score=OUT/prefix/"scores"/(i+".json")
    r=read(score)
    require(digest(score)==a["score_sha256"] and r["run_id"]==rid and r["termination_http"]==404)
    require(r["session_id"]==a["session"] and r["task_id"]==a["task"])
    path=SECRET/prefix/"answers"/score.name
    require(digest(path)==r["sha256"]==path.with_suffix(".sha256").read_text())
    archive=read(path)["archive"]
    e=a["evidence"]
    require(e["trailing_429"]==4 and e["stop"]=="error" and not e["length"] and e["export_ok"])
    require(archive["stop"]=="error" and archive["receipt"]["patch_sha256"]==e["patch_sha256"])
    require(read(OUT/prefix/"deep"/i/"formal/sandbox.json")["termination_http"]==404)


def prepare_second():
    dest=OUT/"second-pass"
    require(not (dest/"ready.json").exists() and (OUT/"pause-controller").exists())
    records,first,current=ledger()
    for i,a in second().items():
        require(current[i]==a["run"] and not (OUT/"audit"/(i+".json")).exists())
        verify_second(i,a,False)
    pairs=[]
    for i in second():
        for src,_ in files(i):
            if not src.exists():continue
            base=OUT if src.is_relative_to(OUT) else SECRET
            dst=base/"second-pass"/src.relative_to(base)
            require(not dst.exists() and not src.is_symlink())
            pairs.append((src,dst))
    freeze(dest/"summary.json",(OUT/"summary.json").read_bytes())
    for src,dst in pairs:
        dst.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        src.rename(dst)
    for i,a in second().items():verify_second(i,a,True)
    freeze(dest/"ready.json",encoded(dict(authorization=SECOND)))
    require(len(ledger()[2])==len(current)-11)


def verify(complete=False):
    require(read(FIRST/"ready.json")["manifest"]==digest(FIRST/"manifest.json"))
    require(read(FIRST/"manifest.json")["authorization"]==AUTH)
    require(read(OUT/"second-pass"/"ready.json")["authorization"]==SECOND)
    for i,a in second().items():verify_second(i,a,True)
    records,first,current=ledger(complete=complete)
    for cid,a in authorization().items():evidence(cid,a,records[first[cid]])
    return records,first,current


def program():
    manifest=OUT/"versions"/(PIN+".json")
    require(digest(manifest)==PIN and digest(ENTRY)==read(manifest)["files"]["evaluate"])
    src=ENTRY.read_text()
    # Preparation already finished. Run retirement separately after both attempt sets reconcile.
    begin=src.index('                if args.action == "run" and any(')
    end=src.index('                while True:',begin)
    src=src[:begin]+"                preparing = None\n"+src[end:]
    begin=src.index('                    if done and args.action == "run"')
    end=src.index('                    if (\n                        done',begin)
    src=src[:begin]+src[end:]
    for old,new in [
        ('            jobs = {}','''            require_retry(version == pinned)
            read = projected_read
            jobs = {}'''),
        ('free = max(0, c["slots"] - len(busy))','admission_limit, free = capacity(len(busy))'),
        ('        reserved=len(busy),','        admission_limit=admission_limit,\n        reserved=len(busy),'),
        ('def submit(ids, clear):','def submit(ids, clear):\n    verify_submission(ids, rows)'),
        ('            check(\n                len({r["id"] for r in result})',
         '            result = current_results(rid, result)\n            check(\n                len({r["id"] for r in result})'),
        ('        attempted = used.intersection(order)', '        order.sort(key=lambda i: i not in authorized)\n        attempted = used.intersection(order)'),
    ]:
        require(src.count(old)==1)
        src=src.replace(old,new)
    return compile(src,str(ENTRY),"exec")


def verify_submission(ids,rows):
    records,first,current=ledger()
    require(ids and len(ids)==len(set(ids)) and not set(ids).intersection(current))
    for cid in ids:
        if cid in first:require(cid in authorization() and rows[cid]==records[first[cid]]["inputs"][cid])
        else:require(cid in rows and cid not in authorization())


def current_results(rid,result):
    selected=authorization()
    extra=second()
    kept=[]
    for row in result:
        a=selected.get(row["id"])
        if extra.get(row["id"],{}).get("run")==rid:a=extra[row["id"]]
        if not a or a["run"]!=rid:
            kept.append(row)
        else:
            require(row["state"]=="failed" and row["sessionId"]==a["session"] and row["taskId"]==a["task"])
    return kept


def run():
    from limited import capacity
    verify()
    require(not (OUT/"pause-controller").exists() and not (OUT/"retirement.json").exists())
    require(all(read(f)["state"]=="ready" for f in OUT.rglob("templates.json")))
    projection=reader()
    summary.read=projection
    sys.argv=[str(ENTRY),"run",str(OUT)]
    exec(program(),dict(__name__="__main__",__file__=str(ENTRY),capacity=capacity,
        pinned=PIN,require_retry=require,projected_read=projection,verify_submission=verify_submission,authorized=authorization(),current_results=current_results))


if __name__=="__main__":
    os.umask(0o077)
    if sys.argv[1:]==["prepare"]:
        with (OUT/"lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            prepare_second()
    elif sys.argv[1:]==["run"]:run()
    else:raise SystemExit("expected prepare or run")
