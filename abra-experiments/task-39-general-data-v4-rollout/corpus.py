"""Stream verified public corpus and JVM files to the analysis host in resumable blocks."""
from sources import ROOT,OUT,RAW,read,secure,sha
from backends.analysis_host import ssh
from backends.abra import require
from concurrent.futures import ThreadPoolExecutor
import json,sys,time,hashlib,shlex,subprocess,os,re,fcntl

DIR='~/.data/processed/task-39-general-data-v4-rollout/openresearcher'
CMD='umask 077; cd '+DIR+' && '
BASE=RAW/'corpus'
ASSETS=ROOT/'.local/omni'
BLACK=ROOT/'.data/processed/task-28-next-data-integration/isolation'


def remote(command,data=b'',timeout=600):
    return ssh(CMD+command,data,timeout=timeout)


def transfer(path,filename,expected):
    require(re.fullmatch(r'[a-zA-Z0-9_.-]+',filename) and sha(path)==expected)
    length=path.stat().st_size
    suffix=filename+'.part'
    with path.open('rb') as f:
        for n in range(7):
            try:
                size=remote(f'if [ -f {filename} ]; then echo done; elif [ -f {suffix} ]; then stat -c%s {suffix}; else echo 0; fi').strip()
                if size==b'done':
                    require(remote(f'sha256sum {filename}').decode().split()[0]==expected)
                    return
                f.seek(int(size))
                while data:=f.read(16*1024**2):
                    require(int(remote(f'cat >> {suffix} && stat -c%s {suffix}',data))==f.tell())
                require(f.tell()==length)
                require(remote(f'sha256sum {suffix}').decode().split()[0]==expected)
                remote(f'mv {suffix} {filename}')
                print(filename,'verified',flush=True)
                return
            except Exception as exc:
                print(filename,type(exc).__name__,n,flush=True)
                time.sleep(10+n*5)
    raise RuntimeError('transfer exhausted')


def dependencies():
    runtime=ASSETS/'search-env/lib/python3.12/site-packages/jdk4py'
    jre=OUT/'java-runtime.tar.gz'
    if not jre.exists():
        with jre.with_suffix('.tmp').open('wb') as f:
            subprocess.run(['tar','-czf','-','-C',runtime,'java-runtime'],check=True,stdout=f)
        jre.with_suffix('.tmp').rename(jre)
    checks=read(ROOT/'abra-experiments/task-28-next-data-integration/checks/matching.json')
    paths=[jre,ASSETS/'dr-assets/anserini.jar',next((ASSETS/'tokenizer-wheels').glob('regex-*-cp311-*.whl'))]
    for p in paths:transfer(p,p.name,sha(p))
    for k in ('prompts','documents'):
        transfer(BLACK/(k+'.sorted'),k+'.sorted',checks[k]['sha256'])
    remote('tar xzf java-runtime.tar.gz && mkdir -p deps && python3 -m zipfile -e regex-*.whl deps && java-runtime/bin/java -version')


def upload():
    t=read(BASE/'tree.json')
    require(t['revision']=='8367703babe6e080899a48782f365c284c32b668')
    remaining={BASE/x['rfilename']:x['lfs']['sha256'] for x in t['files'] if x['rfilename'].endswith('.parquet')}
    require(len(remaining)==98)
    with ThreadPoolExecutor(2) as workers:
        while remaining:
            ready=[f for f in remaining if f.is_file()]
            for f in ready:secure(f)
            list(workers.map(lambda p:transfer(p,p.name,remaining[p]),ready))
            for f in ready:del remaining[f]
            if remaining:time.sleep(25)


if __name__=='__main__':
    with (OUT/('corpus-'+sys.argv[1]+'.lock')).open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        dict(deps=dependencies,upload=upload)[sys.argv[1]]()
