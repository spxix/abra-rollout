"""Independent, one-attempt supplement for the 278 empty answers and one suspected interruption."""
import collections
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import traceback

from attempts import ROOT,OUT,read,require,digest,ledger
from recover import CODE,PRIVATE,encoded,freeze,sha
from dispatch import TERMINAL,external_runs
from math_cases import prepare
from benchmarks import knowledge

HS=ROOT/"supplement-k31-highspeed"
MODEL="moonshotai/kimi-k3.1-pro-highspeed"
SERVICE="task9-k31-highspeed"
ORDER={"arxivmath":64,"apex":9,"hle_diamond":206}
TIMING="0f81fb1c5089fb67c4f9ebaa2c758e174dd9753ffb0cecc41dd8b68257548c1b"
ENTRY=CODE/"evaluate"
G=runpy.run_path(str(ENTRY))["grade"].__globals__
service=G["service"]


def selected():
    path=OUT/"empty-timing.json"
    require(digest(path)==TIMING)
    timing={v["id"]:v for v in read(path).values()}
    require(len(timing)==278)
    require(digest(HS/"partial.json")=="cc07b8afd880d2f8746a30a1cd5ef6a4f8e75b2945756d4a2b6a45dfcb97d132")
    partial=read(HS/"partial.json")
    records,_,current=ledger()
    empty={f.stem for f in OUT.glob("scores/*.json") if (s:=read(f))["benchmark"] in ORDER and s["reason"]=="empty"}
    require(empty==timing.keys())
    timing[partial["id"]]=partial
    require(collections.Counter(v["benchmark"] for v in timing.values())==ORDER)
    for i,v in timing.items():
        s=read(OUT/"scores"/(i+".json"))
        require(v["raw"]=="stop" and v["thinking_only"]==(i in empty) and s["reason"]==("empty" if i in empty else "no") and v["last_http"]==200)
        require(s["score"]==0 and s["sample"]==1 and current[i]==v["run_id"])
        require(all(s[k]==v[k] for k in ("id","sample","run_id","task_id","benchmark","sha256")))
        require(digest(PRIVATE/OUT.name/"answers"/(i+".json"))==v["sha256"])
    return timing,{i:records[current[i]]["inputs"][i] for i in timing}


def setup():
    timing,expected=selected()
    ids=sorted(timing,key=lambda i:(list(ORDER).index(timing[i]["benchmark"]),i))
    c=read(OUT/"config.json")
    schedule=read(OUT/"schedule.json")
    models=read(OUT/"models.json")
    (m,)=[v for v in models["providers"][c["service"]]["models"] if v["id"]==c["model"]]
    m["id"]=MODEL
    m["maxTokens"]=131072
    models["providers"][SERVICE]=models["providers"].pop(c["service"])
    require(m["extra_body"]["provider"]==dict(service_tier="standard",only=["moonshotai"],allow_fallbacks=False))
    require(m["maxTokens"]==131072 and m["thinkingLevelMap"]["max"]=="xhigh")
    private=PRIVATE/HS.name
    private.mkdir(mode=0o700,exist_ok=True)
    service.private_dir(private)
    src=PRIVATE/OUT.name/"sources"
    link=private/"sources"
    if not link.exists():link.symlink_to(src,target_is_directory=True)
    require(link.resolve()==src.resolve())
    inputs=prepare(private,Path.home()/".cache/abra-leaderboard-official/sources")
    inputs.update(knowledge.prepare(private,"hle_diamond"))
    require(all(expected[i]==inputs[i] for i in ids))
    # Isolate the model allowlist. Keep the original token and account pause marker.
    keydir=PRIVATE/"llm"
    service.private_dir(keydir)
    settings=service.fields(keydir/(c["service"]+".env"))
    freeze(keydir/(SERVICE+".env"),("url="+settings["url"]+"\ntoken="+settings["token"]+"\nmodels="+MODEL+"\n").encode())
    freeze(HS/"models.json",encoded(models))
    freeze(HS/"config.json",encoded(dict(c,service=SERVICE,model=MODEL,slots=32)))
    freeze(HS/"schedule.json",encoded(dict(order=list(ORDER),ids=ids,judge=schedule["judge"],
        validated={b:"Task-9 original protocol and direct HighSpeed trial, user authorized continuous admission" for b in ORDER})))
    result=subprocess.run([sys.executable,"-B",ENTRY,"check",HS],capture_output=True,check=True)
    check=json.loads(result.stdout)
    require(check["selected"]==279)
    freeze(HS/"selection.json",encoded(dict(**check,source_sha256=TIMING,partial_sha256=digest(HS/"partial.json"),empty=278,partial=1,ids_sha256=sha(encoded(ids)),counts=ORDER,
         early=sum(v["last_ms"]<1800000 for v in timing.values()),attempts_per_case=1)))
    print(check,sha(encoded(ids)))


def preflight():
    timing,expected=selected()
    stage=read(OUT/"dispatch-stage.json")
    status=read(OUT/"status.json")
    require(not stage["automation_enabled"] and not (OUT/"resume-automation.json").exists())
    require(not status["queued"] and not status["running"] and status["benchmarks"]["automation"]["pending"]==600)
    require(all(status["benchmarks"][b]["pending"]==0 for b in ("deepswe","office")))
    runs=G["cli"]("list","--all")
    states={r["runId"]:r for r in runs}
    records,first,current=ledger()
    require(len(first)==len(current)==1709 and first.keys()==current.keys())
    require(all(states[r]["status"] in TERMINAL and states[r]["commit"]==v["commit"] for r,v in records.items()))
    c=read(HS/"config.json")
    original=read(OUT/"config.json")
    require(c==dict(original,service=SERVICE,model=MODEL,slots=32))
    def provider(p,v):
        return service.model_config(v["service"],v["model"],specs=p/"models.json")["providers"][v["service"]]
    a=provider(HS,c)
    b=provider(OUT,original)
    b["models"][0]["id"]=MODEL
    b["models"][0]["maxTokens"]=131072
    require(a==b and not G["Quota"](PRIVATE/"evaluation-quota",c["quota"],a).paused())
    j=read(HS/"schedule.json")["judge"]
    require(j==read(OUT/"schedule.json")["judge"])
    require(not G["Quota"](PRIVATE/"evaluation-quota",j["quota"],provider(HS,j)).paused())
    own={f.parent.name:read(f) for f in HS.glob("runs/*/receipt.json")}
    peers,unknown=external_runs(HS,c,own,runs)
    require(not unknown)
    require(all(v["experiment"]=="task9-eas" for v in peers.values()))
    ids=[i for v in own.values() for i in v["ids"]]
    require(len(ids)==len(set(ids)) and set(ids)<=expected.keys())
    require(all(v["inputs"][i]==expected[i] for v in own.values() for i in v["ids"]))
    check=json.loads(subprocess.check_output([sys.executable,"-B",ENTRY,"check",HS],stderr=subprocess.DEVNULL))
    require(check["identity"]==read(HS/"selection.json")["identity"])
    G["save"](HS/"preflight.json",dict(at=G["now"](),prior_runs=len(records),peer_runs=len(peers),own_runs=len(own),
        quota_paused=False,balance=None,identity=check["identity"]))


if __name__=="__main__":
    os.umask(0o077)
    try:
        if sys.argv[1:]==["setup"]:setup()
        elif sys.argv[1:]==["run"]:
            preflight()
            os.execv(sys.executable,[sys.executable,"-B",str(ENTRY),"run",str(HS)])
        else:raise SystemExit("expected setup or run")
    except Exception as e:
        print(type(e).__name__,[(Path(t.filename).name,t.lineno) for t in traceback.extract_tb(e.__traceback__)])
        sys.exit(1)
