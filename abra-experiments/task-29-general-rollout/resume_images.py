"""Re-use the five interrupted local OCI layouts without a fresh upstream pull."""
import json, os, time, shutil, traceback
from pathlib import Path
from batch import assets, campaign, root_for, require, ledger, read, sha, encoded, freeze
from image_queue import CACHE
from backends import mirror as m, abra
from core import build

staged = CACHE / "t29-b01/staged"


def stage(tmp,ref,pin,available=()):
    src=staged/pin[7:]
    require(src.is_dir() and not src.is_symlink() and src.resolve()==src)
    desc=read(src/"index.json")["manifests"]
    require(len(desc)==1 and desc[0]["digest"]==pin)
    files=src/"blobs/sha256"
    doc=files/pin[7:]
    require(m.digest(doc)==pin)
    manifest=read(doc)
    cfg=read(files/manifest["config"]["digest"][7:])
    require((cfg["os"],cfg["architecture"])==("linux","amd64"))
    blobs=tmp/"blobs/sha256"
    blobs.mkdir(parents=True)
    for name in ["index.json","oci-layout"]:
        os.link(src/name,tmp/name)
    os.link(doc,blobs/doc.name)
    reuse={}
    for i in [manifest["config"],*manifest["layers"]]:
        h=i["digest"]
        if h in available:
            reuse[h]=i["size"]
            continue
        original=files/h[7:]
        dest=blobs/h[7:]
        if not dest.exists():
            require(not original.is_symlink() and original.stat().st_size==i["size"] and m.digest(original)==h)
            os.link(original,dest)
    return reuse


def run():
    root=root_for(1)
    config=read(root/"runtime.json")
    require(build.verified(root,config["commit"])==config["image"])
    abra.preflight(config)
    m.D=campaign.private(root)/"images"
    m.DEST=m.D/"bindings"
    jobs=campaign.job_list(root)
    require(sha((m.D/"before.json").read_bytes())==read(root/"preflight.json")["before"])
    require(sha(encoded(jobs))==read(m.D/"before.json")["jobs_sha256"])
    allowed=set(read(m.D/"checks/staged-recovery.json")["absent"])
    require(len(allowed)==5)
    pending=[]
    for j in jobs:
        path=m.DEST/j["group"]/j["case_sha256"]/"source.json"
        if j["group"]!="swe_gym" or not path.exists():continue
        digest=read(path)["dev"]["manifest"]["sha256"]
        f=staged/(digest+".json")
        if not f.exists():continue
        t=read(f)
        receipt=read(m.D/"mirror"/j["repo"]/("sha-"+digest[:24])/"receipt.json")
        require(t["transfer"]==receipt["uuid"] in allowed)
        require(receipt["manifest"]=="sha256:"+digest and t["absent"])
        pending.append((t["bytes"],digest,j))
    require(len(pending)==5)
    m.stage=stage
    with ledger.locked(staged):
        for size,digest,j in sorted(pending):
            if (staged/"yield").exists():break
            if not m.sync(j):
                raise RuntimeError("staged transfer")
            binding=assets.binding_for(j,m.DEST)
            require(binding["image"]["digest"]=="sha256:"+digest)
            dest=staged/"verified"/(digest+".json")
            if not dest.is_file():
                freeze(dest,dict(at=m.now(),bytes=size,tag=binding["image"]["tag"],digest=digest))
            if (staged/digest).exists():
                require((staged/digest).resolve()==staged/digest)
                shutil.rmtree(staged/digest)
            print(m.now(),"staged verified",size,flush=True)


if __name__=="__main__":
    os.umask(0o077)
    try:run()
    except Exception as e:
        print(type(e).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(e.__traceback__)])
        raise SystemExit(1)
