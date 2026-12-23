"""Coalesce identical, ledger-pinned dependency packages on completed Task-29 shards."""
from pathlib import Path
import os,sys,subprocess,stat,hashlib,tempfile,time
from collections import defaultdict
from core import archive,allocation,scheduler
from batch import WORK,HERE,PRIVATE,require,campaign,ledger,read,sha,encoded,freeze
from subscription import failure
from backends.abra import now


def verify(p,digest):
    require(p.resolve()==p and p.is_relative_to(archive.PRIVATE))
    t=p.stat()
    require(stat.S_ISREG(t.st_mode) and t.st_uid==os.getuid() and stat.S_IMODE(t.st_mode)==0o600)
    for parent in p.parents:
        if parent==WORK:break
        require(stat.S_IMODE(parent.stat().st_mode)==0o700)
    with p.open('rb') as handle:
        require(hashlib.file_digest(handle,'sha256').hexdigest()==digest)
    return t


def share(b):
    path=b/'checks/packages.json'
    with ledger.locked(b):
        require(scheduler.finished(scheduler.snapshot(b)) and (b/'report.json').is_file() and (b/'evaluation.json').is_file())
        require(allocation.charge(read(b.parent/'allocation.json')[b.name])==allocation.ZERO)
        rows=ledger.manifest(b,campaign.BASE,archived=True)
        collected=defaultdict(list)
        for s,m in rows.items():
            for stage in ('answer','verify'):
                if stage=='answer':
                    if s.dataset not in ('scienceworld','appworld'):continue
                    hashes=m['files']
                else:
                    if s.dataset not in ('bigcode','office_rl','mathconstruct'):continue
                    marker=b/s.path/'verify-ready.json'
                    if not marker.is_file() or not (b/s.path/'verification.json').is_file():continue
                    hashes=read(marker)
                    rid=read(b/s.path/'verification.json')['identity']['run']
                    rec=read(b/'runs'/rid/'receipt.json')
                    (match,)=[v for v in rec['inputs'].values() if v['sample']==vars(s)]
                    require(match['files']==hashes and rec['kind']=='verify' and (b/'runs'/rid/'settled.json').exists())
                for name,h in hashes.items():
                    if not name.endswith(('.zip','.whl')):continue
                    require(Path(name).name==name)
                    f=archive.inputs(b,s,stage,m['backend'])/name
                    if f.stat().st_size<1024**2:continue
                    paths=[f]
                    if stage=='answer':
                        key=sha(encoded([s.dataset,s.case,m["files"],m["reference"]]))
                        shared=archive.PRIVATE/"materials"/key/"inputs"/name
                        require(shared.samefile(f))
                        paths.append(shared)
                    if f.stat().st_nlink!=len(paths):continue
                    collected[(stage,s.dataset,h,name)].append(paths)
        groups=[]
        for (_,_,h,_),entries in collected.items():
            if len(entries)<2:continue
            source=entries[0][0]
            t=verify(source,h)
            for paths in entries:
                for dest in paths:
                    require(verify(dest,h).st_size==t.st_size)
            for paths in entries[1:]:
                for dest in paths:
                    with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
                        link=Path(scratch)/"package"
                        os.link(source,link)
                        require(link.samefile(source) and verify(dest,h).st_size==t.st_size)
                        os.replace(link,dest)
                    require(dest.samefile(source) and verify(dest,h).st_size==t.st_size)
            verify(source,h)
            groups.append(dict(sha256=h,bytes=t.st_size,files=len(entries),shared_bytes=(len(entries)-1)*t.st_size))
        info=dict(groups=groups,manifest=read(b/'manifest.sha256'),saved=sum(x['shared_bytes'] for x in groups))
        freeze(path,info)
        print(now(),b.name,info["saved"],flush=True)


if __name__=="__main__":
    os.umask(0o077)
    for p in [WORK/".data",WORK/".private",archive.PRIVATE,PRIVATE]:
        require(p.stat().st_mode&0o777==0o700 and subprocess.run(["git","check-ignore","-q",str(p/"probe")],cwd=WORK).returncode==0)
    with ledger.locked(PRIVATE/"package-worker"):
        while True:
            for path in sorted(HERE.glob('t29-b*/t29-*/report.json')):
                b=path.parent
                if b.name.split('-')[-1] not in ('office','science','code','construct') or (b/'checks/packages.json').exists():continue
                try:share(b)
                except BlockingIOError:pass
                except Exception as e:
                    print(b.name,flush=True)
                    failure(e)
                    sys.exit(1)
            if '--watch' not in sys.argv or (HERE/'checks/2026-12-22-v1-published.json').is_file():break
            time.sleep(90)
