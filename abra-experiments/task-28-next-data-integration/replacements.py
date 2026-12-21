"""Full replacement releases. No sample caps or dependence on source trajectories."""
from sources import secure,omni,HUB,PIN,get,hub,check,HERE,RAW,DATA
from core.files import freeze,read,sha,encoded
from pathlib import Path
import concurrent.futures as cf,os,re,sys,zipfile
HUB.update(lego="TMaxxx/agent-task-terminal-lego-15k-v1.1",nemotron="nvidia/Nemotron-Terminal-Synthetic-Tasks",prime="PrimeIntellect/Terminal-Lego-15k",lego_original="Lego-X/Terminal-Lego-15k")
HUB["nemo_control"]="nvidia/Nemotron-Terminal-Corpus"
SHEET="09d38708a17e6a8a2aac25084849b929de3f04f2"
ZIP=RAW/'sheetcopilot'/f'{SHEET}.zip'
SEL=dict(lego=r"(.*/)?(task-data.tar.gz|task-manifest.json)",nemotron=r"skill_based/.*\.tar\.gz",prime=r"(.*/)?prime-data-excluded-tasks.jsonl")
SEL["nemo_control"]=r"synthetic_tasks/skill_based/mixed/(?:debugging|data_science)/data_filtered.parquet"
def source(name):
    folder=HERE/"sources"/name
    if name=="sheetcopilot":
        r=get("https://codeload.github.com/BraveGroup/SheetCopilot/zip/"+SHEET,ZIP)
        check(r["sha256"]=="63c2702ecdf9dee7b6ab6824551263ee72273ad87285b243b06077d9ec9143be")
        with zipfile.ZipFile(ZIP) as z:check(z.comment.decode()==SHEET)
        freeze(folder/"data.json",dict(revision=SHEET,files={ZIP.name:r}))
        print(name,r["bytes"],flush=True)
        return
    meta=hub(name)
    freeze(folder/"hub.json",meta)
    if name not in SEL:return
    jobs=[(meta['repo'],meta['revision'],row) for row in omni.metadata(meta["repo"])['siblings'] if re.fullmatch(SEL[name],row['rfilename'])]
    print(name,len(jobs),sum(j[2]['size'] for j in jobs),flush=True)
    check(jobs)
    with cf.ThreadPoolExecutor() as pool:
        result=list(pool.map(omni.fetch,jobs))
    check(not any('failure' in x for x in result))
    freeze(folder/'data.json',dict(revision=meta['revision'],files={j[2]['rfilename']:{k:v for k,v in r.items() if k!='retries'} for j,r in zip(jobs,result)}))
    print(name,'verified',len(jobs),flush=True)
def acquire(name):
    try:source(name)
    except Exception as e:
        print(name,type(e).__name__,getattr(getattr(e,'response',None),'status_code',None),flush=True)
        return False
    return True
if __name__=="__main__":
    secure()
    with cf.ThreadPoolExecutor() as pool:check(all(list(pool.map(acquire,sys.argv[1:] or ['lego','lego_original','nemotron','prime','nemo_control','sheetcopilot']))))
