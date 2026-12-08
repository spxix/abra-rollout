"""Recover closed-book, in-session transport retries and exhausted budgets from the original session only."""
import fcntl
import json
import os
from pathlib import Path
import runpy
import shlex
import sys
import traceback

ROOT = Path(__file__).resolve().parent
CODE = ROOT.parents[1] / "general-eval"
sys.path.insert(0, str(CODE))
from analysis_host import PRIVATE, ssh
from math_cases import encoded, freeze, sha


def check(ok):
    if not ok:
        raise ValueError("recovery evidence mismatch")


def read(path):
    return json.loads(path.read_bytes())


# Keep the frozen reader's file, prompt, image, tool, model, wire and final answer checks.
# Only an interrupted, text-free request with no replay may precede the scored response.
VALIDATE = '''
    require(not fc and not allowed and spec.get("max_steps", 1) == 1)
    sequence = []
    for row in rows:
        kind = row.get("customType")
        m = row.get("message") or {}
        if kind in ("abra.request","abra.http","abra.response"):
            sequence.append(kind)
        if m.get("role") == "assistant":
            sequence.append("assistant")
    n = receipt["steps"]
    require(2 <= n <= 3 and sequence == ["abra.request","abra.http","abra.response","assistant"] * n)
    require(len(msgs) == n + 1 and msgs[0]["role"] == "user")
    require(all(m["role"] == "assistant" for m in msgs[1:]))
    require(all(q["params"] == requests[0]["params"] and q["replay"] == [] for q in requests))
    for m in msgs[1:-1]:
        require(m["stopReason"] == "error" and m.get("errorMessage") == "terminated")
        require(all(p["type"] == "thinking" for p in m["content"]))
    require(msgs[-1]["stopReason"] in ("stop","length"))
    require(http == [200] * n)
    require(len(routes) == 1 or not route.get("only"))
    extra_retry = dict(interrupted=n-1, failed_route="unreported",
                       journal_sha256=hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest())
'''


def reader():
    src = (CODE / "archive.py").read_text()
    for old, new in [
        ('1 <= receipt["steps"] <= spec.get("max_steps", 1)', '2 <= receipt["steps"] <= 3'),
        ('    for row in rows:\n        if row.get("customType") == "abra.response":',
         '    remaining = len(requests)\n    for row in rows:\n        if row.get("customType") == "abra.response":'),
        ('            response = row["data"]', '''            response = row["data"]
            remaining -= 1
            if remaining:
                require(set(response) <= {"reasoning"})
                continue'''),
        ('    else:\n        require(len(msgs) == 2)', VALIDATE),
        ('    extra = {}', '    extra = {"transport_retry": extra_retry}'),
    ]:
        check(src.count(old) == 1)
        src = src.replace(old, new)
    compile(src, "retry_reader", "exec")
    return src


def budget_reader():
    src = (CODE / "archive.py").read_text()
    old = '        require(stop == "stop" and receipt["stop_reason"] in ("stop", "end_turn"))'
    guard = """
        require(not fc and not allowed and len(requests)==1 and http==[200])
        require(receipt["budget_exhausted"] is True and receipt["timeout_sec"]==10800)
        require(stop==receipt["stop_reason"]=="aborted" and not answer.strip())
        require(all(p["type"]=="thinking" for p in assistant["content"]))
        require(not any(e["event"]["data"].get("status")=="ready" or e["event"]["data"].get("text")
                        for e in events if e["event"]["type"]=="answer"))
        extra["budget_timeout"]=dict(timeout_sec=10800, events=len(events),
            receipt_sha256=hashlib.sha256(read(attempt / "work/outputs/sandbox_receipt.json")).hexdigest(),
            journal_sha256=hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest())
        require(events)
"""
    check(src.count(old)==1)
    return src.replace(old,guard)


def tool_budget(out,audit,a,rec,meta,c,g):
    """Score a verified original export or an absent Office answer at the configured deadline."""
    cid,rid,b=a["id"],a["run"],meta["benchmark"]
    check(b in ("office","deepswe") and a["state"]=="canceled")
    check(a["attempts"]==3 and a["disposition"]=="audit" and a["stage"]=="grade")
    private=PRIVATE/out.name
    path=private/"answers"/(cid+".json")
    digest=sha(path.read_bytes())
    check(path.with_suffix(".sha256").read_text()==digest)
    record=read(path)
    identity=dict(id=cid,sample=1,run_id=rid,session_id=a["session"],task_id=a["task"],benchmark=b)
    check(record["identity"]==identity)
    arc=record["archive"]
    receipt=arc["receipt"]
    limit=3600 if b=="office" else 10800
    check(receipt["budget_exhausted"] is True and receipt["timeout_sec"]==limit)
    check(receipt["template_id"]==meta["template_id"] and receipt["sandbox_id"])
    status=g["cli"]("status",rid,"--json")
    check(status["runId"]==rid and rec["commit"]==c["commit"])
    (r,)=[x for x in status.get("result") or status["progress"]["cases"] if x["id"]==cid]
    check(r["state"]=="canceled" and r["failure"]==dict(source="sandbox",code="run_canceled"))
    check(r["sessionId"]==a["session"] and r["taskId"]==a["task"] and r["image"]==c["image"] and r["sample"]==1)
    check(r["stats"]["runMs"]>=limit*1000)
    if b=="office":
        check(not arc["answer"].strip() and not arc["length"] and arc["stop"]==receipt["stop_reason"]=="aborted")
        root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions/{a['session']}"
        src="""import pathlib,sys,json
events=[x for f in (pathlib.Path(sys.argv[1])/'.puck/journal').glob('*.jsonl') for l in f.open() if (x:=json.loads(l)['event']).get('runId')==sys.argv[2]]
print(json.dumps(bool(events) and not any(e['type']=='answer' and (e['data'].get('status')=='ready' or e['data'].get('text')) for e in events)))"""
        check(json.loads(ssh("python3 -c "+shlex.quote(src)+" "+shlex.quote(root)+" "+shlex.quote(a["task"]))))
    else:
        check("artifact" in arc and (receipt.get("export_ok") or arc.get("recovered")))
    g.update(out=out,private=private,c=c,rows={cid:meta})
    proof=out/"recovery"/cid
    proof.mkdir(parents=True,exist_ok=True)
    freeze(proof/"incident.json",audit.read_bytes())
    score=out/"scores"/(cid+".json")
    if not score.exists():
        details=g["cloud"]("score",cid,b,timeout=2500)
        check(details["termination_http"]==404 and details["sandbox_id"]==receipt["sandbox_id"])
        if b=="office":
            check(details["score"]==details["exact"]==0)
            details["reason"]="budget_timeout"
        m=r["stats"]["model"]
        g["save"](score,dict(**identity,**details,sha256=digest,stop=arc["stop"],platform_state=r["state"],
            budget_exhausted=True,timeout_sec=limit,output_tokens=m["outputTokens"],input_tokens=m["inputTokens"],
            requests=arc["requests"],replay_checks=arc["replay_checks"],images=arc["images"],graded=g["now"]()))
        g["event"]("graded",id=cid,run=rid)
    result=read(score)
    check(result["sha256"]==digest and all(result[k]==v for k,v in identity.items()))
    check(read(audit)==a)
    audit.rename(proof/"resolved.json")
    g["event"]("resolved",run=rid,id=cid,evidence=str(proof.relative_to(out)))
    print("verified",b,result["reason"])


def released_office(out,audit,a,rec,meta,c,g):
    """The immutable answer was ready but FC had not yet released its instance."""
    cid,rid=a["id"],a["run"]
    check(a["stage"]=="grade" and a["state"]=="completed" and meta["benchmark"]=="office")
    check(a["disposition"]=="audit" and a["attempts"]==3)
    private=PRIVATE/out.name
    target=private/"answers"/(cid+".json")
    digest=sha(target.read_bytes())
    check(target.with_suffix(".sha256").read_text()==digest)
    record=read(target)
    identity=dict(id=cid,sample=1,run_id=rid,session_id=a["session"],task_id=a["task"],benchmark="office")
    check(record["identity"]==identity)
    archive=record["archive"]
    receipt=archive["receipt"]
    check(receipt["template_id"]==meta["template_id"] and receipt["sandbox_id"])
    check(archive["stop"]=="stop" and archive["answer"].strip() and not archive["length"])
    status=g["cli"]("status",rid,"--json")
    check(status["runId"]==rid and rec["commit"]==c["commit"])
    (r,)=[x for x in status.get("result") or status["progress"]["cases"] if x["id"]==cid]
    check(r["state"]=="completed" and r["sessionId"]==a["session"] and r["taskId"]==a["task"])
    g.update(out=out,private=private,c=c,rows={cid:meta})
    check(receipt["sandbox_id"] not in g["cloud"]("live"))
    proof=out/"recovery"/cid
    proof.mkdir(parents=True,exist_ok=True)
    freeze(proof/"incident.json",audit.read_bytes())
    score=out/"scores"/(cid+".json")
    if not score.exists():
        check(not (proof/"released-replay.json").exists())
        freeze(proof/"released-replay.json",encoded(dict(at=g["now"](),sha256=digest,sandbox=receipt["sandbox_id"])))
        g["grade"](rid,r)
    result=read(score)
    check(result["termination_http"]==404 and result["sha256"]==digest and all(result[k]==v for k,v in identity.items()))
    check(read(audit)==a)
    audit.rename(proof/"resolved.json")
    g["event"]("resolved",run=rid,id=cid,evidence=str(proof.relative_to(out)))
    print("verified office",result["reason"])


def recover(out, audit):
    a = read(audit)
    check(a["stage"] in ("archive","grade") and a["attempts"] == 3 and a["disposition"] == "audit")
    cid, rid = a["id"], a["run"]
    run = out / "runs" / rid
    rec = read(run / "receipt.json")
    c = read(out / "config.json")
    version = out / "versions" / (rec["identity"] + ".json")
    check(sha(version.read_bytes()) == rec["identity"])
    for name in ("archive.py", "evaluate", "scoring.py"):
        check(sha((CODE / name).read_bytes()) == read(version)["files"][name])
    meta = rec["inputs"][cid]
    b = meta["benchmark"]
    if a["stage"]=="grade":
        g=runpy.run_path(str(CODE/"evaluate"))["grade"].__globals__
        if a["state"]=="canceled":return tool_budget(out,audit,a,rec,meta,c,g)
        return released_office(out,audit,a,rec,meta,c,g)
    check(b in ("arxivmath", "apex", "hle_diamond", "aa"))
    private = PRIVATE / out.name
    proof = out / "recovery" / cid
    proof.mkdir(parents=True, exist_ok=True)
    freeze(proof / "incident.json", audit.read_bytes())
    g = runpy.run_path(str(CODE / "evaluate"))["grade"].__globals__
    status = g["cli"]("status", rid, "--json")
    check(status["runId"] == rid and rec["commit"] == c["commit"])
    rows = status.get("result") or status["progress"]["cases"]
    (r,) = [x for x in rows if x["id"] == cid]
    check(r["sessionId"] == a["session"] and r["taskId"] == a["task"])
    budget = r["state"]=="canceled"
    if budget:
        check(b=="hle_diamond" and r["failure"]=={"source":"sandbox","code":"run_canceled"})
        check(r["image"]==c["image"] and a["state"]=="canceled")
        check(sha((private/"inputs"/cid/"task_spec.json").read_bytes())==meta["files"]["task_spec.json"])
    check((budget or r["state"] == "completed") and r["sample"] == 1 and not r["stats"]["tools"]["calls"])
    entry = read(run / "profile.json")["entry"]
    request = dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",
                   model=c["model"], id=cid, entry=entry, files=meta["files"],
                   spec=read(private / "inputs" / cid / "task_spec.json"),
                   **{k:r.get(k) for k in ("sessionId","taskId","executionId")})
    source = budget_reader() if budget else reader()
    archive = json.loads(ssh("python3 -c " + shlex.quote(source), encoded(request), timeout=90))
    retry = archive["budget_timeout" if budget else "transport_retry"]
    check(r["stats"]["model"]["calls"] == archive["requests"])
    if not budget:check(r["stats"]["model"]["errors"] == retry["interrupted"])
    identity = dict(id=cid, sample=1, run_id=rid, session_id=a["session"], task_id=a["task"], benchmark=b)
    record = encoded(dict(identity=identity, archive=archive))
    freeze(proof / "verification.json", encoded(dict(**identity, **retry, reader=sha(source.encode()),
           archive=sha(record), visible=bool(archive["answer"].strip()), stop=archive["stop"],
           routes=archive["routes"], requests=archive["requests"])))
    schedule = read(out / "schedule.json")
    g.update(out=out, private=private, c=c, entry=entry, rows={cid:meta}, schedule=schedule,
             cache=Path.home()/".cache/abra-leaderboard-official/sources")
    if not budget and b in ("hle_diamond","aa"):
        j = schedule["judge"]
        provider = g["service"].model_config(j["service"],j["model"],specs=out/j.get("spec","models.json"))["providers"][j["service"]]
        quota = g["Quota"](PRIVATE/"evaluation-quota",j["quota"],provider)
        check(not quota.paused())
        g.update(judge_provider=provider,judge_quota=quota)
    target = private / "answers" / (cid + ".json")
    score = out / "scores" / (cid + ".json")
    check(read(audit) == a)
    freeze(target, record)
    if not score.exists():
        if budget:
            check(not archive["answer"].strip() and not archive["length"] and archive["stop"]=="aborted")
            check(sha((private/"references"/(cid+".json")).read_bytes())==meta["reference"])
            freeze(target.with_suffix(".sha256"),sha(record).encode())
            m=r["stats"]["model"]
            g["save"](score,dict(**identity,sha256=sha(record),score=0,reason="budget_timeout",
                stop=archive["stop"],platform_state=r["state"],output_tokens=m.get("outputTokens",0),missing_usage=[k for k in ("inputTokens","outputTokens") if k not in m],
                input_tokens=m.get("inputTokens",0),requests=archive["requests"],replay_checks=archive["replay_checks"],
                images=archive["images"],graded=g["now"]()))
            g["event"]("graded",id=cid,run=rid)
        else:
            g["grade"](rid, r)
    result = read(score)
    check(result["sha256"] == sha(record) and all(result[k] == v for k,v in identity.items()))
    check(read(audit) == a and (proof/"incident.json").read_bytes() == audit.read_bytes())
    audit.rename(proof/"resolved.json")
    g["event"]("resolved", run=rid, id=cid, evidence=str(proof.relative_to(out)))
    print("verified", b, result["reason"])


if __name__ == "__main__":
    os.umask(0o077)
    out = ROOT / sys.argv[1]
    check(out.name in ("task9-eas","task9-infron","supplement-k31-highspeed","supplement-eas-timeout","supplement-eas-hle","supplement-infron-hle") and out.parent == ROOT)
    for cid in sys.argv[2:]:
        check(Path(cid).name==cid)
        proof=out/"recovery"/cid
        proof.mkdir(parents=True,exist_ok=True)
        with (proof/"lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                recover(out, out/"audit"/(cid+".json"))
            except Exception as exc:
                print(type(exc).__name__,[(Path(x.filename).name,x.lineno) for x in traceback.extract_tb(exc.__traceback__)[-4:]])
                sys.exit(1)
