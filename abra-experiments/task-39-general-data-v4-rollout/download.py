"""Fetch only the pinned, checksummed upstream data files. Never log signed URLs."""
from sources import RAW, read, secure, sha
from concurrent.futures import ThreadPoolExecutor
import sys, time, urllib.request, random
from pathlib import Path

REVS = {"spark": ("OpenDataArena/Spark-234K","9cbf7513c53bdb8d0074906d7db92edeb97aa706"),
        "corpus": ("OpenResearcher/OpenResearcher-Corpus","8367703babe6e080899a48782f365c284c32b668")}


def fetch(job):
    name, meta = job
    filename = meta['rfilename']
    repo, rev = REVS[name]
    dest = RAW/name/filename
    assert dest.resolve().is_relative_to(RAW/name)
    dest.parent.mkdir(exist_ok=True,parents=True)
    secure(dest.parent)
    tmp = dest.with_suffix('.partial')
    url = f'https://huggingface.co/datasets/{repo}/resolve/{rev}/{filename}'
    if dest.exists():
        secure(dest)
        assert sha(dest)==meta['lfs']['sha256']
        return True
    for turn in range(10):
        try:
            if tmp.exists(): secure(tmp)
            offset = tmp.stat().st_size if tmp.exists() else 0
            if offset < meta['size']:
                req=urllib.request.Request(url+'?download=true&ts='+str(time.time_ns()),headers={"Range":f"bytes={offset}-"})
                with urllib.request.urlopen(req,timeout=75) as resp:
                    if resp.status == 200: offset=0
                    elif resp.status != 206 or not resp.headers['Content-Range'].startswith(f'bytes {offset}-'):
                        raise ValueError("range")
                    with tmp.open('ab' if offset else 'wb') as f:
                        while chunk:=resp.read(1<<20): f.write(chunk)
            if tmp.stat().st_size < meta['size']: continue
            if sha(tmp)!=meta['lfs']['sha256']:
                tmp.unlink()
                raise ValueError('checksum')
            tmp.rename(dest)
            print(name,filename,'verified',flush=True)
            return True
        except Exception as exc:
            print(name,filename,turn,type(exc).__name__,getattr(exc,'code',None),flush=True)
            time.sleep(min(2**turn,60)+random.random())
    return False


if __name__=='__main__':
    jobs=[]
    for name in sys.argv[1:]:
        tree=read(RAW/name/'tree.json')
        assert (tree["repo"],tree["revision"])==REVS[name]
        jobs.extend((name,m) for m in tree['files'] if m['rfilename'].endswith('.parquet'))
    with ThreadPoolExecutor(5) as pool:
        print('verified',sum(pool.map(fetch,jobs)),len(jobs))
