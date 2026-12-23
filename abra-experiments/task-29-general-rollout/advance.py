"""Launch only the reserved complement or the next guaranteed prefix."""
from wave import *
from lane import verify_live, images
from batch import fixtures
from account import current
from forecast import freeze_next, checkpoint
from backends import mirror as m
from concurrent.futures import ThreadPoolExecutor
import time


def prepared(n, part):
    configure()
    base = root_for(1)
    c = read(base/"runtime.json")
    require(campaign.source_version()==c["source_commit"])
    old=campaign.experiment(base)["config"]
    roles=[old["teachers"]["gemini"]["provider"],old["judge"]]
    require(not any(grade.quota(role).paused() for role in roles))
    if part=="fill":
        require(checkpoint(n-1).is_file())
        if not (root_for(n)/"checks/forecast.json").exists():
            freeze_next(n-1)
    else:
        require((phase(n-1,"fill")/"runtime.json").exists())
        counts=Counter()
        for p in PHASES:
            previous=phase(n-1,p)
            campaign.experiment(previous)
            counts.update(read(previous/"checks/draw.json")["counts"])
        require(counts==Counter(quotas(n-1)) and sum(counts.values())==1000)
    pair=draw(n,part)
    if pair is None:
        return
    r,index=pair
    with ledger.locked(r):
        cfg=production(r)
        cfg["judge"]=dict(cfg["judge"],shared_workers=32)
        require(cfg["judge"]==dict(old["judge"],shared_workers=32))
        require(cfg["commit"]==c["commit"] and cfg["solve_timeout_sec"]==10800)
        freeze(r/"checks/config.json",cfg)
        freeze(r/"checks/old-readback.sha256",gate())
        write(r/"build.json",(T28/"gateway/history/build.json").read_bytes())
        require(build.version(HARNESS,"github-tree:"+str(PIN),cfg["commit"])==cfg["commit"])
        require(build.verified(r,c["commit"])==c["image"])
        if not (r/"runtime.json").exists():
            ref=subprocess.check_output(["git","ls-remote","--exit-code","origin","refs/heads/main"],cwd=WORK,stderr=subprocess.DEVNULL).decode().split()
            require(ref==[c["source_commit"],"refs/heads/main"])
            clear=abra.preflight(c)
            require(set(clear)=={"env","secretEnv"} and all(v is None for d in clear.values() for v in d.values()))
            analysis_host.configure(c)
            require(analysis_host.ssh(f"test -r {analysis_host.sessions(c)} && echo ready").strip()==b"ready")
            live=current(c)
            stamp=dict(at=abra.now(),source=c["source_commit"],active=sorted(x["runId"] for x in live),
                       image=c["image"],mount=True,cleared={k:len(v) for k,v in clear.items()})
            freeze(r/"checks"/("account-"+sha(encoded(stamp))[:12]+".json"),stamp)
            require(not any(grade.quota(role).paused() for role in roles))
            campaign.initialize(r,index,r/"checks/config.json")
            campaign.control(r,HARNESS,"github-tree:"+str(PIN))
        require(campaign.experiment(r)["config"]==cfg)
        write(r/"post-rollout/whole-v1.1/review-workers.json",(base/"post-rollout/whole-v1.1/review-workers.json").read_bytes())
        verify_live(r/next(iter(cfg["grants"])))
    print(abra.now(),r.name,"ready",len(cfg["grants"]),flush=True)
    return r


def bind(r):
    configure()
    m.D=campaign.private(r)/"images"
    m.DEST=m.D/"bindings"
    cfg=campaign.experiment(r)
    jobs=campaign.job_list(r)
    before=read(m.D/"before.json")
    require(sha((m.D/"before.json").read_bytes())==read(r/"preflight.json")["before"])
    require(before["jobs_sha256"]==sha(encoded(jobs)))
    def one(j):
        key=assets.identity(j)
        f=m.DEST/j["group"]/j["case_sha256"]/"source.json"
        while not f.exists():
            time.sleep(2)
        v=read(f)
        require(all(v[k]==w for k,w in key.items()))
        h=v["dev"]["manifest"]["sha256"]
        require(m.inventory_tag(j["repo"],"sha-"+h[:24])=="sha256:"+h)
        require(m.sync(j))
        assets.binding_for(j,m.DEST)
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(one,jobs))
    print(abra.now(),r.name,"bound",len(jobs),flush=True)


def launch(r):
    folder=PRIVATE/r.name
    cfg=campaign.experiment(r)
    def spawn(tag,*args):
        with (folder/(tag+".log")).open("ab") as log:
            return subprocess.Popen([sys.executable,"-Bu",*args],stdout=log,stderr=subprocess.STDOUT)
    procs={}
    if "contests" in cfg["config"]["order"]:
        procs["fixtures"]=spawn("fixtures",Path(__file__),"fixtures",r.name)
    for b in cfg["shards"]:
        require(not (r/b/"checks/dispatch.json").exists())
        procs[b]=spawn(b,HERE/"lane.py",r.name,b)
    procs["bindings"]=spawn("bindings",Path(__file__),"bind",r.name)
    print(abra.now(),r.name,"processes",{k:p.pid for k,p in procs.items()},flush=True)
    while procs:
        for k,p in list(procs.items()):
            if p.poll() is not None:
                print(abra.now(),k,"exited",p.returncode,flush=True)
                del procs[k]
        time.sleep(4)


if __name__=="__main__":
    os.umask(0o077)
    try:
        action=sys.argv[1]
        if action=="fixtures":
            fixtures(PRIVATE/sys.argv[2]/"index.json")
        elif action=="bind":
            bind(HERE/sys.argv[2])
        else:
            n=int(sys.argv[2])
            with ledger.locked(PRIVATE/phase(n,action).name/"advance"):
                r=prepared(n,action)
                if r:launch(r)
    except Exception as e:
        failure(e)
        sys.exit(1)
