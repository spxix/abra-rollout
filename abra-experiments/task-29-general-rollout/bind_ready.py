"""Bind each published image as soon as it is usable, without another layer transfer."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os, sys, time, traceback

from batch import root_for, campaign, assets, read, freeze, require, sha, encoded, ledger
from image_queue import CACHE, queue
from backends import mirror as m, abra
from core import build


def run(n):
    root=root_for(n)
    runtime=read(root/"runtime.json")
    abra.preflight(runtime)
    require(build.verified(root,runtime["commit"])==runtime["image"])
    m.D=campaign.private(root)/"images"
    m.DEST=m.D/"bindings"
    jobs=campaign.job_list(root)
    require(sha((m.D/"before.json").read_bytes())==read(root/"preflight.json")["before"])
    require(read(m.D/"before.json")["jobs_sha256"]==sha(encoded(jobs)))
    out=CACHE/root.name/("preload" if n==1 else "sync")
    if n==1:
        pending=read(out/"pending.json")
        jobs=[j for j in jobs if assets.identity(j)["source_sha256"] in pending]

    def bind(j):
        target=m.DEST/j["group"]/j["case_sha256"]
        identity=assets.identity(j)
        source=out/"requests"/identity["source_sha256"]
        with m.locked(target):
            if (target/"bound.json").exists():
                assets.binding_for(j,m.DEST)
                return
            while not (source/"ready.json").exists():
                time.sleep(5)
            saved=read(source/"source.json")
            require(all(saved[k]==v for k,v in identity.items() if k!="case_sha256"))
            pin="sha256:"+saved["dev"]["manifest"]["sha256"]
            ready=read(source/"ready.json")
            require(ready["digest"]==pin and ready["repo"]=="spx-sandbox/"+j["repo"])
            proof=m.D/"mirror"/j["repo"]/ready["tag"]
            proof=proof/("reused.json" if m.inventory_tag(j["repo"],ready["tag"]) else "published.json")
            require(ready["proof"]==sha(proof.read_bytes()) and read(proof)["digest"]==pin)
            freeze(target/"source.json",dict(identity,dev=saved["dev"]))
        # The mirror API rechecks the tag and the matching original publication receipt.
        require(m.sync(j))
        assets.binding_for(j,m.DEST)

    with ThreadPoolExecutor(len(jobs) or 1) as pool:
        list(pool.map(bind,jobs))
    print(m.now(),"bound",len(jobs),flush=True)


if __name__=="__main__":
    os.umask(0o077)
    try:
        with ledger.locked(CACHE/"binder"):
            run(int(sys.argv[1]))
    except Exception as exc:
        print(type(exc).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)],flush=True)
        sys.exit(1)
