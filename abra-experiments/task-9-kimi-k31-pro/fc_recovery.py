"""Archive original tool sessions with interrupted requests. Score only verified artifacts."""
import base64
import fcntl
import json
import os
import runpy
import shlex
import sys
import traceback
from pathlib import Path
from recover import ROOT, CODE, PRIVATE, check, read, encoded, freeze, sha, ssh

VALIDATE = '''
    require(fc and allowed)
    messages = [x["message"] for x in rows if (x.get("message") or {}).get("role") == "assistant"]
    responses = [x["data"] for x in rows if x.get("customType") == "abra.response"]
    require(len(messages) == len(responses) == len(requests))
    failed = {}
    for i,(m,resp) in enumerate(zip(messages,responses)):
        if m.get("stopReason") != "error":continue
        error = m.get("errorMessage","").lower()
        if "429" in error and "rate" in error and "limit" in error:
            kind = "upstream_429"
        elif error == "terminated":
            kind = "terminated"
        else:
            raise ValueError("unclassified request failure")
        require(all(p["type"] == "thinking" for p in m["content"]))
        require(set(resp) <= {"reasoning"})
        failed[i] = kind
    require(failed or c.get("rescued"))
    response_index = -1
'''


def reader():
    src = (CODE/"archive.py").read_text()
    for old,new in [
        ("    routes = []",VALIDATE+"\n    routes = []"),
        ('            response = row["data"]','''            response = row["data"]
            response_index += 1
            if response_index in failed:
                continue'''),
        ('    extra = {}','    extra = {"interrupted_requests": failed}'),
        ('receipt["quiesced"] and receipt["required_artifact"] == filename',
         '(receipt.get("quiesced") or c.get("rescued")) and receipt["required_artifact"] == filename'),
    ]:
        check(src.count(old)==1)
        src=src.replace(old,new)
    compile(src,"fc_reader","exec")
    return src


def recover(out,audit,archive_only=False):
    a=read(audit)
    check(a["attempts"]==3 and a["disposition"]=="audit" and a["stage"]=="archive")
    cid,rid=a["id"],a["run"]
    folder=out/"runs"/rid
    rec=read(folder/"receipt.json")
    c=read(out/"config.json")
    meta=rec["inputs"][cid]
    b=meta["benchmark"]
    check(b in ("deepswe","office","automation"))
    v=out/"versions"/(rec["identity"]+".json")
    check(sha(v.read_bytes())==rec["identity"])
    for name in ("archive.py","evaluate","answer.py","verify.py","scoring.py"):
        file=CODE/name if (CODE/name).exists() else CODE/"cloud"/name
        check(sha(file.read_bytes())==read(v)["files"][name])
    g=runpy.run_path(str(CODE/"evaluate"))["grade"].__globals__
    g.update(out=out)
    status=g["cli"]("status",rid,"--json")
    check(status["runId"]==rid and rec["commit"]==c["commit"])
    (r,)=[x for x in status.get("result") or status["progress"]["cases"] if x["id"]==cid]
    check(r["state"]==a["state"] and r["state"] in ("completed","failed","canceled"))
    check(r["sessionId"]==a["session"] and r["taskId"]==a["task"] and r["sample"]==1 and r["image"]==c["image"])
    if r["state"]=="failed":
        check(r["failure"]=={"source":"sandbox","code":"harness_error"} and b in ("deepswe","automation"))
    private=PRIVATE/out.name
    spec=private/"inputs"/cid/"task_spec.json"
    check(sha(spec.read_bytes())==meta["files"]["task_spec.json"])
    proof=out/"recovery"/cid
    proof.mkdir(parents=True,exist_ok=True)
    saved=private/"rescued"/a["session"]
    request=dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",
                 model=c["model"],id=cid,entry=read(folder/"profile.json")["entry"],
                 files=meta["files"],spec=read(spec),rescued=(proof/"lease.json").exists(),
                 **{k:r.get(k) for k in ("sessionId","taskId","executionId")})
    source=reader()
    if request["rescued"] and out.name in ("task9-eas","supplement-eas-timeout","supplement-eas-automation"):
        # No routed-provider exception is needed. Preserve all original wire checks.
        source=(CODE/"archive.py").read_text()
        original='receipt["quiesced"] and receipt["required_artifact"] == filename'
        check(source.count(original)==1)
        source=source.replace(original,'c["rescued"] and receipt["required_artifact"] == filename')
        source=source.replace('    extra = {}','    extra = {"interrupted_requests": {}}')
        saved_receipt=read(saved/"receipt.json")
        check(saved_receipt["budget_exhausted"] is True and r["stats"]["runMs"]>=request["spec"]["timeout_sec"]*1000)
    if r["state"]=="canceled":
        check(b in ("deepswe","automation") and r["failure"]==dict(source="sandbox",code="run_canceled"))
        check(request["rescued"] and r["stats"]["runMs"]>=request["spec"]["timeout_sec"]*1000)
        source=source.replace('receipt["quiesced"] or c.get("rescued")','receipt.get("quiesced") or c.get("rescued")')
    archive=json.loads(ssh("python3 -c "+shlex.quote(source),encoded(request),timeout=120))
    receipt=archive["receipt"]
    check(receipt["template_id"]==meta["template_id"] and receipt["sandbox_id"])
    if r["state"]=="canceled":
        check(receipt.get("budget_exhausted") is True and archive.get("needs_recovery"))
    if archive.pop("needs_recovery",False):
        evidence=read(proof/"lease.json")
        check(evidence==read(saved/"proof.json") and receipt==read(saved/"receipt.json"))
        check(evidence["tagged_processes_before_after"]==[0,0] and evidence["session"]==a["session"])
        archive.update(read(saved/"artifact.json"))
        data=base64.b64decode(archive["artifact"],validate=True)
        check(sha(data)==evidence["sha256"] and len(data)==evidence["bytes"])
        archive["recovered"]={k:evidence[k] for k in ("at","sha256","bytes")}
    if b in ("automation","deepswe"):
        check("artifact" in archive and (receipt.get("export_ok") or archive.get("recovered")))
    elif archive["stop"]=="error":
        raise ValueError("unresolved Office answer")
    identity=dict(id=cid,sample=1,run_id=rid,session_id=a["session"],task_id=a["task"],benchmark=b)
    target=private/"answers"/(cid+".json")
    record=encoded(dict(identity=identity,archive=archive))
    check(read(audit)==a)
    freeze(proof/"incident.json",audit.read_bytes())
    freeze(proof/"verification.json",encoded(dict(**identity,reader=sha(source.encode()),archive=sha(record),
           interrupted=archive["interrupted_requests"],stop=archive["stop"],routes=archive["routes"],
           replay_checks=archive["replay_checks"],requests=archive["requests"])))
    freeze(target,record)
    freeze(target.with_suffix(".sha256"),sha(record).encode())
    if archive_only:return
    score=out/"scores"/(cid+".json")
    if not score.exists():
        details=g["cloud"]("score",cid,b,timeout=2500)
        check(details["termination_http"]==404 and details["template_id"]==meta["template_id"])
        model=r["stats"]["model"]
        g["save"](score,dict(**identity,**details,sha256=sha(record),stop=archive["stop"],
            platform_state=r["state"],output_tokens=model["outputTokens"],input_tokens=model["inputTokens"],
            requests=archive["requests"],replay_checks=archive["replay_checks"],images=archive["images"],
            interrupted_requests=archive["interrupted_requests"],graded=g["now"]()))
        g["event"]("graded",id=cid,run=rid)
    result=read(score)
    check(result["sha256"]==sha(record) and all(result[k]==v for k,v in identity.items()))
    check(read(audit)==a)
    audit.rename(proof/"resolved.json")
    g["event"]("resolved",run=rid,id=cid,evidence=str(proof.relative_to(out)))
    return result["reason"]


if __name__=="__main__":
    os.umask(0o077)
    out=ROOT/sys.argv[1]
    check(out.name in ("task9-eas","task9-infron","supplement-eas-timeout","supplement-eas-automation") and out.parent==ROOT)
    for f in out.glob("audit/*.json"):
        try:a=read(f)
        except FileNotFoundError:continue
        if a["session"] not in sys.argv[2:]:continue
        proof=out/"recovery"/a["id"]
        proof.mkdir(parents=True,exist_ok=True)
        with (proof/"lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:print(a["session"],recover(out,f,"--archive-only" in sys.argv),flush=True)
            except Exception as exc:
                print(a["session"],type(exc).__name__,[(Path(t.filename).name,t.lineno) for t in traceback.extract_tb(exc.__traceback__)[-4:]],flush=True)
