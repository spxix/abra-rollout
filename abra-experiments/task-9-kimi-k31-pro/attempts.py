"""Only explicitly authorized replacements per slot. Preserve every raw Run receipt."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent
OUT=ROOT/"task9-infron"
AUTH="e42bb5350f0e130252165bfd947115446154dcf949c71dd55634c534b4ff1e7c"
PIN="8e11ac64b41f9e80c27fa66b00434b4411de2d6449df5cdf67c3356b5960a62c"


def read(p):
    return json.loads(p.read_bytes())


def require(ok):
    if not ok:
        raise ValueError("attempt evidence mismatch")


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def authorization(out=OUT):
    path=out/"authorized-retry.json"
    require(digest(path)==AUTH)
    auth=read(path)
    require(auth["additional_attempts"]==1 and auth["model"]=="moonshotai/kimi-k3.1-pro")
    require(len(auth["cases"])==97)
    return auth["cases"]


SECOND="79bfcef4821e0d5b078d71c29a9e8ebcc76480b149f8dd74a3fc7fa5a00190f3"


def second(out=OUT):
    path=out/"authorized-second.json"
    require(digest(path)==SECOND)
    a=read(path)
    require(a["additional_attempts"]==1 and len(a["cases"])==11 and a["cases"].keys()<=authorization(out).keys())
    return a["cases"]


def project(rec,auth,extra=None):
    rid=rec["run_id"]
    ids=[i for i in rec["ids"] if auth.get(i,{}).get("run")!=rid and (extra or {}).get(i,{}).get("run")!=rid]
    return dict(rec,ids=ids,inputs={i:rec["inputs"][i] for i in ids})


def validate(records,original,auth,complete=False,extra=None):
    extra=extra or {}
    require(extra.keys()<=auth.keys())
    require(set(original)<=records.keys())
    first={}
    current={}
    for rid,r in records.items():
        require(rid==r["run_id"] and r["identity"]==PIN)
        require(len(r["ids"])==len(r["inputs"]) and set(r["ids"])==r["inputs"].keys())
        require(r["ids"])
        for cid in r["ids"]:
            if rid not in original and cid in auth:continue
            require(cid not in first)
            first[cid]=rid
        for cid in project(r,auth,extra)["ids"]:
            require(cid not in current)
            current[cid]=rid
    require(set(auth)<=first.keys() and set(current)<=first.keys())
    for cid,a in auth.items():
        require(first[cid]==a["run"] and a["sample"]==1)
        if cid in extra:
            mid=extra[cid]["run"]
            require(mid not in original and mid in records and cid in records[mid]["ids"])
            old,new=records[first[cid]],records[mid]
            require(old["inputs"][cid]==new["inputs"][cid])
            require(all(old[k]==new[k] for k in ("owner","tenant","commit","image","revision","benchmark","experiment","identity")))
        if cid not in current:continue
        old,new=records[first[cid]],records[current[cid]]
        require(old["inputs"][cid]==new["inputs"][cid])
        require(all(old[k]==new[k] for k in ("owner","tenant","commit","image","revision","benchmark","experiment","identity")))
    if complete:require(current.keys()==first.keys())
    return first,current


def ledger(out=OUT,complete=False):
    auth=authorization(out)
    original=read(out/"first-pass"/"manifest.json")["receipts"]
    records={}
    for f in out.glob("runs/*/receipt.json"):
        rid=f.parent.name
        if rid in original:require(digest(f)==original[rid])
        records[rid]=read(f)
    extra=second(out) if (out/"second-pass"/"ready.json").exists() else {}
    for v in extra.values():
        require(digest(out/"runs"/v["run"]/"receipt.json")==v["receipt_sha256"])
    first,current=validate(records,original,auth,complete,extra)
    require(len(first)<=2309 and (not complete or len(first)==2309))
    return records,first,current


def reader(out=OUT):
    auth=authorization(out)
    extra=second(out)
    def load(path):
        r=read(path)
        if path.name=="receipt.json" and path.parent.parent==out/"runs":
            return project(r,auth,extra)
        return r
    return load
