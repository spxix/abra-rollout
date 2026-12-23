"""One authorized attempt in each original Run's ledger, with immutable delivery evidence."""
from wave import *
from core import archive, grade, controller, decisions
from core.dispatch import TERMINAL
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import json, time, os, sys
import rolling, account, resource_check

SCOPE=HERE/"checks/service-retry"
CLAIMS=PRIVATE/"service-retry"
SOURCES=Counter(collie=2,sand_math=1,mathconstruct=1,kodcode=1,bigcode=1)
ERRORS={
 "0c0a4c32b297ab6687df66db0a9602b5d668c62a4ccb795aba83543251682205":"server_error",
 "ce680939c58212ce2c15bf5f1c4e5aec40143e5f7a854f3d831119391de95ca9":"incomplete_upstream"}
def samples():
    for n in range(1,11):
        for r in rolling.roots(n):
            for name,shard in campaign.experiment(r)["shards"].items():
                if not SOURCES.keys() & shard["units"].keys():continue
                b=r/name
                f=b/"decisions.json"
                if not f.is_file():continue
                found=[row for row in read(f) if row["item"] in SOURCES and row["score"] is None and row["review"]=={"issue":"no_delivery"}]
                if not found:continue
                rows=ledger.manifest(b,campaign.BASE,archived=True)
                sealed=decisions.effective(b,rows)
                for s,x in sealed.items():
                    if x in found:yield b,s,x,rows[s]


def directory(b, x):
    return b/"runs"/x["identity"]["run"]/"attempts"/x["sample_sha256"]/"2"/b.name


def evidence(case):
    b,s,x,meta=case
    c=read(b/"config.json")
    schedule=read(b/"schedule.json")
    campaign.verify_batch(b,c,schedule)
    require(c["source_commit"]==campaign.source_version() and c["image"]==build.verified(b.parent,c["commit"]))
    require(x["archive_verified"] and x["score"] is None and not x["complete"] and not x["result"] and not x["selected"])
    require(x["sample_sha256"]==sha(encoded(vars(s))) and x["termination"]=="error" and x["delivery"]==["run.started","run.failed"])
    require(x["review"]=={"issue":"no_delivery"} and meta["backend"]=="local" and s.index==1)
    rid=x["identity"]["run"]
    old=b/"runs"/rid
    rec=read(old/"receipt.json")
    attempts=[v for v in controller.receipts(b).values() if any(y["sample"]==vars(s) for y in v["inputs"].values())]
    require(attempts==[rec] and rec["kind"]=="answer" and rec["run_id"]==rid and (old/"settled.json").exists())
    cid,=[k for k,v in rec["inputs"].items() if v["sample"]==vars(s)]
    require(rec["inputs"][cid]["files"]==meta["files"] and not (old/(cid+".released.json")).exists())
    require(not any((b/s.path/f).exists() for f in ("score.json","verification.json","adjudication.json","verify-ready.json")))
    a=read(b/s.path/"answer.json")["artifacts"]
    raw,files=grade.original(b,s,a,"answer")
    require(a==read(old/(cid+".archive.json"))==read(old/(cid+".validated.json")) and a["identity"]==x["identity"])
    require(raw["answer_sha256"]==sha(b"") and not files and not raw["tools"] and not raw["calls"] and not raw["stops"])
    require(not any(raw.get(k) for k in ("ready_matches","ready_conflict","quota_exhausted","payment_required")))
    require(not grade.incomplete_reason(raw) and raw["receipt"]["stop_reason"]=="error")
    http,=raw["http_attempts"]
    require(http["call"]==http["attempt"]==1 and http["status"]==200)
    msg,=raw["assistants"]
    require(msg["stopReason"]=="error" and all(msg["usage"][k]==0 for k in ("input","output","cacheRead","cacheWrite","totalTokens")))
    response,=[d for k,d in raw["wire"] if k=="abra.response"]
    require(not response.get("reasoning") and not response.get("finish_reason") and not response.get("usage"))
    q=abra.cli("status",rid,"--json")
    require(q["runId"]==rid and q["cleanup"]["state"]=="completed" and q["status"] in TERMINAL)
    t,=[v for v in q["result"] if v["id"]==cid]
    require(t["state"]=="failed" and t["sessionId"]==x["identity"]["session"] and t["taskId"]==x["identity"]["task"])
    stats=t["stats"]["model"]
    require(stats["calls"]==1 and not t["stats"]["tools"]["calls"] and not stats.get("outputTokens") and not stats.get("inputTokens"))
    digest=sha(t["error"].encode())
    error=ERRORS[digest]
    end=datetime.fromtimestamp((http["started_ms"]+stats["durationMs"])/1000,tz=timezone.utc).isoformat()
    require(("server" in t["error"].lower()) and (("incomplete" in t["error"].lower()) if error=="incomplete_upstream" else end[:19] in ("2026-12-22T16:40:52","2026-12-22T16:40:53")))
    return dict(shard=b.name,dataset=s.dataset,case_sha256=x["case_sha256"],sample_sha256=x["sample_sha256"],
        first=x["identity"],attempt=1,request_count=1,http=200,ended=end,error=error,error_sha256=digest,
        archive=a["archive_sha256"],answer_bytes=0,tool_calls=0,finish_reason=None,wire_usage=None,
        manifest=read(b/"manifest.sha256"),decisions=sha((b/"decisions.json").read_bytes()),config=sha((b/"config.json").read_bytes()),
        schedule=sha((b/"schedule.json").read_bytes()),input_sha256=sha(encoded(meta)),receipt=sha(encoded(rec)),
        disposition="no_delivery",authorized_additional_attempts=1)


def audit(cases):
    require(Counter(s.dataset for _,s,_,_ in cases)==SOURCES)
    with ThreadPoolExecutor(4) as pool:
        proof=list(pool.map(evidence,cases))
    require(Counter(x["error"] for x in proof)==Counter(server_error=5,incomplete_upstream=1))
    require(len(set(x["sample_sha256"] for x in proof))==6)
    freeze(SCOPE/"scope.json",dict(sources=SOURCES,items=proof,denominator=10000,original=sha((HERE/"checks/collection.json").read_bytes())))
    print(abra.now(),"verified",SOURCES,flush=True)


def attempt(case,kind):
    b,s,x,meta=case
    dest=directory(b,x)
    proof,=[v for v in read(SCOPE/"scope.json")["items"] if v["sample_sha256"]==x["sample_sha256"]]
    require(proof["first"]==x["identity"] and proof["input_sha256"]==sha(encoded(meta)))
    c=read(b/"config.json")
    schedule=read(b/"schedule.json")
    analysis_host.configure(c)
    with ledger.locked(dest):
        for name,key in [("config.json","config"),("schedule.json","schedule"),("manifest.sha256",None),("answer-endpoint.sha256",None)]:
            raw=(b/name).read_bytes()
            if key:require(sha(raw)==proof[key])
            write(dest/name,raw)
        require(read(dest/"manifest.sha256")==proof["manifest"] and sha((b/"decisions.json").read_bytes())==proof["decisions"])
        freeze(dest/"parent.json",dict(proof,attempt_number=2,scope=sha((SCOPE/"scope.json").read_bytes())))
        require(archive.material(dest,s)==archive.material(b,s))
        campaign.verify_batch(b,c,schedule)
        clear=abra.preflight(c)
        require(set(clear)=={"env","secretEnv"} and all(v is None for d in clear.values() for v in d.values()))
        metadata,payload=controller.request(dest,{s:meta},[s],kind,c,schedule,clear)
        if kind=="answer":
            original=read(b/"runs"/x["identity"]["run"]/"receipt.json")
            require(sha(encoded(original))==proof["receipt"] and all(original["inputs"][k]==v for k,v in metadata.items()))
        prior=[rec for rec in controller.receipts(dest).values() if rec["kind"]==kind]
        if prior:
            rec,=prior
            require(rec["inputs"]==metadata and rec["payload_sha256"]==sha(payload))
        else:
            require(not grade.quota(c).paused())
            rec=abra.reserve(dest,c,kind,metadata,payload)
            require(abra.send(dest,rec,payload,grade.quota(c)))
        rid=rec["run_id"]
        print(abra.now(),s.dataset,kind,rid,flush=True)
        folder=dest/"runs"/rid
        while True:
            q=abra.cli("status",rid,"--json")
            require(q["runId"]==rid)
            if q["status"] in TERMINAL:break
            time.sleep(12)
        t,=q["result"]
        require([t["id"]]==rec["ids"])
        record=archive.capture(dest,rec,t,grade.quota(c))
        archive.validate(dest,rec,t,record)
        while q["cleanup"]["state"]!="completed":
            time.sleep(6)
            q=abra.cli("status",rid,"--json")
        if not (folder/"settled.json").exists():
            freeze(folder/"settled.json",resource_check.check(folder/"receipt.json",False))
        print(abra.now(),s.dataset,kind,"archived",rid,flush=True)
    if not (dest/s.path/"score.json").exists():
        grade.grade(dest,s,meta)
    print(abra.now(),s.dataset,"scored" if (dest/s.path/"score.json").exists() else "verify_wait",flush=True)
