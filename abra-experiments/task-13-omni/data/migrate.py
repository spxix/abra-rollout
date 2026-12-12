"""One-time migration. Every pool is replayed byte-for-byte before retiring copies."""
import collections
import hashlib
import json
import os
import re
import subprocess
import sys
import traceback
from pathlib import Path

D = Path(__file__).resolve().parents[1]
BASE = D.parents[1]
sys.path.insert(0,str(BASE/"general-rollout"))
from core.pool import ENTRY, DATA, records
from core.files import freeze, sha, read, write, encoded

OLD = BASE / ".private/task-13-omni"
OUT = D / "checks/round6"
HOME = DATA/"processed/omni"


def require(test):
    if not test:
        raise ValueError("migration invariant")


def audit(root):
    for base, dirs, files in os.walk(root):
        for p in [Path(base), *(Path(base,k) for k in files)]:
            require(not p.is_symlink() and p.stat().st_mode & 0o777 == (0o700 if p.is_dir() else 0o600))
        require(not any((Path(base,d)).is_symlink() for d in dirs))


def groups():
    parts = collections.defaultdict(list)
    for p in sorted((OLD/"pools").rglob("*.jsonl")):
        name = re.split(r"[-.]|_candidates",p.name,1)[0]
        parts[name].append(p)
    return sorted(parts.items(),key=lambda pair:-sum(p.stat().st_size for p in pair[1]))


def index():
    audit(OLD/"pools")
    audit(DATA/"pools")
    active=read(D/"data/active.json")["pools"]
    for name,paths in groups():
        done=OUT/"pools"/(name+".json")
        if done.exists():
            continue
        positions={}
        store=DATA/"processed/records"/(name+".bin")
        store.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        tmp=store.with_suffix(".partial")
        stats={}
        with tmp.open("wb") as f:
            for p in paths:
                idx=bytearray()
                h=hashlib.sha256()
                with p.open("rb") as src:
                    for line in src:
                        h.update(line)
                        key=hashlib.sha256(line).digest()
                        if key not in positions:
                            row=json.loads(line)
                            identity=hashlib.sha256(str(row["id"]).encode()).digest()
                            positions[key]=(f.tell(),identity)
                            f.write(line)
                        pos,identity=positions[key]
                        idx.extend(ENTRY.pack(pos,len(line),key,identity))
                digest=h.hexdigest()
                if "-accepted-" in p.name or "-pilot-" in p.name:
                    require(digest in p.name)
                write(DATA/"pools"/name/(digest+".idx"),idx)
                stats[str(p.relative_to(OLD/"pools"))]=dict(sha256=digest,index_sha256=sha(idx),count=len(idx)//ENTRY.size,bytes=p.stat().st_size)
            f.flush()
            os.fsync(f.fileno())
        if store.exists():
            with store.open("rb") as a,tmp.open("rb") as b:
                require(hashlib.file_digest(a,"sha256").digest()==hashlib.file_digest(b,"sha256").digest())
            tmp.unlink()
        else:
            tmp.rename(store)
        for binding in {v["sha256"]:v for v in stats.values()}.values():
            require(sum(1 for _ in records(name,binding))==binding["count"])
        if name in active:
            require(any(v["sha256"]==active[name]["sha256"] and v["count"]==active[name]["accepted"] for v in stats.values()))
        freeze(done,dict(unique=len(positions),stored=store.stat().st_size,views=stats))
        print(name,len(stats),len(positions),flush=True)
    current={}
    for name,x in active.items():
        info=read(OUT/"pools"/(name+".json"))
        current[name]=next(v for v in info["views"].values() if v["sha256"]==x["sha256"])
    freeze(D/"data/indices.json",current)


if __name__=="__main__":
    os.umask(0o077)
    try:
        for root in (DATA,BASE/".private"):
            require(root.stat().st_mode & 0o777==0o700)
            subprocess.run(["git","check-ignore","-q",str(root/"probe")],cwd=BASE,check=True)
        index()
    except Exception as e:
        print(type(e).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(e.__traceback__)])
        sys.exit(1)
