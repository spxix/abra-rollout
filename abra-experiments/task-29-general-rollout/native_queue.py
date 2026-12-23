"""Issue at most one native task per owned ACR rule, in frozen priority order."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os,sys,subprocess,time,threading
from subscription import (BASE,DATASETS,NS,api,rules,setup,library_for,m,read,freeze,sha,encoded,
                          CACHE,queue,assets,root_for,campaign,ledger,require,failure)

def pending(n):
    root=root_for(n)
    jobs,cut=queue(n)
    seen=set()
    for i,j in enumerate(jobs):
        group=j['group']
        slot=DATASETS[group]
        out=CACHE/root.name/('ahead' if i>=cut else 'preload' if n==1 else 'sync')
        loc=out/'requests'/assets.identity(j)['source_sha256']
        if n==1 and i<cut:continue # first batch is covered by the in-flight transfers
        if (loc/'ready.json').exists() or not (loc/'source.json').exists():continue
        pin=read(loc/'source.json')['dev']['manifest']['sha256']
        if pin in seen:continue
        seen.add(pin)
        tag='sha-'+pin[:24]
        folder=out if i>=cut else campaign.private(root)/'images'
        if (folder/'mirror'/j['repo']/tag/'receipt.json').exists():continue
        baseline=read(folder/'before.json')['repos'][j['repo']]['tags']
        if tag in baseline:
            require(baseline[tag]=='sha256:'+pin)
            continue
        if n==1 and (library_for(slot)/'mirror'/slot/tag/'published.json').exists():continue
        if any(BASE.glob('slot-*/'+pin+'/receipt.json')):continue
        yield pin

def available(slot):
    with m.locked(slot):
        for p in slot.glob('*/receipt.json'):
            task=p.parent
            if (task/'verified.json').exists() or (task/'failed.json').exists():continue
            if (task/'outcome.json').exists():
                r=read(task/'outcome.json')
                if r['status']=='COMPLETED' and r['result']!='SUCCESS' and not r['matched']:
                    freeze(task/'failed.json',dict(at=m.now(),id=r['id'],result=r['result']))
                    continue
            print(m.now(),'reconcile',slot.name,task.name[:10],flush=True)
            return False
    return True

def run(n):
    root=root_for(n)
    reports=len(campaign.experiment(root)['shards'])
    def stop():
        if n>1 and (CACHE/root.name/'ahead/yield').exists():return True
        return len(list(root.glob('*/report.json')))==reports
    with ledger.locked(BASE/'auto'):
        todo=iter(list(pending(n)))
        guard=threading.Lock()
        def worker(k):
            stats=Counter()
            slot=BASE/('slot-'+str(k))
            while not stop() and available(slot):
                with guard:
                    h=next(todo,None)
                if h is None or stop():break
                code=subprocess.call([sys.executable,'-Bu',Path(__file__).with_name('subscription.py'),str(n),str(k),h])
                stats['error' if code else 'verified']+=1
                if code:
                    print(m.now(),k,'audit',h[:12],flush=True)
                    if not (slot/h/'outcome.json').exists():break
            return stats
        with ThreadPoolExecutor(4) as pool:
            print(m.now(),'native complete',sum(pool.map(worker,range(1,5)),Counter()),flush=True)


if __name__=='__main__':
    os.umask(0o077)
    try:run(int(sys.argv[1]))
    except Exception as e:
        failure(e)
        sys.exit(1)
