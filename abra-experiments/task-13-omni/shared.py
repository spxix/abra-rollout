"""Build allowlisted shared guest images from offline dependencies, without staging private data in a public directory."""
from check import D,G,ROOT,read,freeze,sha,encoded,abra,ledger
from images import docker,image_root
from pathlib import Path
import os,sys,subprocess,uuid,tarfile,io,hashlib,traceback
V=ROOT/'.private/task-13-omni'
B=G/'benchmarks'
def tree(src,dst,python=False):
    for p in sorted(src.rglob('*')):
        rel=p.relative_to(src)
        if not p.is_file() or set(rel.parts)&{'tests','test','__pycache__','.git','examples'} or p.suffix=='.pyc':continue
        if python and p.suffix!='.py':continue
        yield p,dst+'/'+rel.as_posix()
def workplace():
    gym=V/'upstream/Gym'
    rel='resources_servers/workplace_assistant'
    w=gym/rel
    yield from tree(V/'workplace-env/lib/python3.13/site-packages','lib')
    yield from tree(gym/'nemo_gym','nemo_gym',True)
    for p in ['app.py','utils.py','csv_data/raw/email_addresses.csv']:
        yield w/p,rel+'/'+p
    yield from tree(w/'workplace_assistant_tools',rel+'/workplace_assistant_tools',True)
    yield from tree(w/'csv_data/processed',rel+'/csv_data/processed')
    yield B/'workplace/bridge.py','bridge.py'
def deepcoder():
    root=V/'upstream/rllm/rllm/rewards'
    yield root/'code_reward.py','code_reward.py'
    for name in ('pyext2','utils','taco','livecodebench'):
        yield root/'code_utils'/(name+'.py'),'rllm/rewards/code_utils/'+name+'.py'
    yield from tree(V/'rllm-lib','lib')
def build(name):
    root=image_root(name)
    py='3.13' if name=='workplace' else '3.12'
    tag='python:'+py+'-slim-trixie'
    if name in ('browsecomp','deepcoder'):
        tag=read(next((D/'images/python-3.12-slim-trixie').glob('2026-12-08T20-54-49*.json')))['digest']
    base=docker('image' ,'inspect','--format','{{.Id}}',tag)
    recipe=f'FROM {tag}\nENV PYTHONPATH=/app:/app/lib PYTHONDONTWRITEBYTECODE=1 HOME=/tmp\nWORKDIR /app\nCOPY app/ /app/\nRUN mkdir -m 700 /logs && chown 1001:1001 /logs\nUSER 1001:1001\n'
    with ledger.locked(root):
        p=root/'receipt.json'
        if not p.exists():
            uid=uuid.uuid4().hex
            freeze(p,dict(uuid=uid,created=abra.now(),local='omni-'+uid+':build',base=base,before=docker('image','ls','--no-trunc','--digests').splitlines()))
        receipt=read(p)
        local=receipt['local']
        abra.require(base==receipt['base'] and not docker('image','ls','-q',local))
        log=V/(local.split(':')[0]+'-build.log')
        entries=deepcoder() if name=='deepcoder' else workplace() if name=='workplace' else __import__('dr_search' if name=='dr_tulu2' else 'search').context(name)
        hashes=hashlib.sha256()
        with log.open('wb') as out,subprocess.Popen(['docker','build','--network=none','--force-rm','--no-cache','-t',local,'-'],stdin=subprocess.PIPE,stdout=out,stderr=out,env=dict(os.environ,DOCKER_BUILDKIT='0')) as proc:
            with tarfile.open(fileobj=proc.stdin,mode='w|') as tar:
                info=tarfile.TarInfo('Dockerfile')
                info.size=len(recipe.encode())
                tar.addfile(info,io.BytesIO(recipe.encode()))
                for src,dst in entries:
                    info=tarfile.TarInfo('app/'+dst)
                    info.mode=0o555 if os.access(src,os.X_OK) else 0o444
                    info.size=src.stat().st_size
                    with src.open('rb') as f:
                        hashes.update(encoded([dst,info.mode,hashlib.file_digest(f,'sha256').hexdigest()]))
                        f.seek(0)
                        tar.addfile(info,f)
            proc.stdin.close()
            abra.require(proc.wait(timeout=1800)==0)
        result=dict(id=docker('image','inspect','--format','{{.Id}}',local),size=int(docker('image','inspect','--format','{{.Size}}',local)),context=hashes.hexdigest(),recipe=sha(recipe.encode()),time=abra.now())
        freeze(root/'built.json',result)
        print(result)
if __name__=='__main__':
    os.umask(0o077)
    try:build(sys.argv[1])
    except Exception as e:
        print(type(e).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(e.__traceback__)[-5:]])
        sys.exit(1)
