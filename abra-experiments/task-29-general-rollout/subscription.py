"""Task-owned ACR subscription slots. No updates to pre-existing rules or tags."""
from pathlib import Path
from collections import Counter
import sys, os, uuid, time, traceback, re, json
from image_queue import CACHE, queue
from batch import root_for, campaign, assets, read, require, freeze, sha, encoded, ledger
from backends import mirror as m, abra, analysis_host
from backends.fc import api
from core import build

BASE=CACHE/'subscriptions'
NS='spx-sandbox'
LIMIT=5

def checked(response):
    require(response.code=='success' and response.is_success)
    return response

def rules(a):
    result=checked(a.call('list_artifact_subscription_rule',page_no=1,page_size=100))
    rows=result.rules or []
    require(len(rows)==int(result.total_count)<=LIMIT)
    return {v.rule_id:v for v in rows}

def target(n,h):
    r=root_for(n)
    js,cut=queue(n)
    for i,j in enumerate(js):
        mode='ahead' if i>=cut else 'preload' if n==1 else 'sync'
        out=CACHE/r.name/mode
        source=out/"requests"/assets.identity(j)["source_sha256"]
        f=source/"source.json"
        if not f.exists(): continue
        v=read(f)
        pin=v["dev"]["manifest"]["sha256"]
        if not pin.startswith(h):continue
        require(len(h)>=10 and all(v[k]==w for k,w in assets.identity(j).items()))
        require(v['dev']['platform']=='linux/amd64' and not j.get('recipe'))
        require(m.digest(m.CACHE/'manifests'/pin)=='sha256:'+pin)
        return j,v,pin,source,out
    raise ValueError("source")

def spec(j,repo,override):
    namespace,rest=j['image'].removeprefix('docker.io/').split('/')
    name,tag=rest.partition('@')[0].split(':')
    require(tag=='latest')
    return dict(source_provider='DOCKER_HUB',source_namespace_name=namespace,
        source_repo_name=name,namespace_name=NS,repo_name=repo,
        tag_regexp='^'+re.escape(tag)+'$',tag_count=1,platform=['linux/amd64'],
        accelerate=True,override=override)

def setup(n):
    root=root_for(n)
    cfg=read(root/'runtime.json')
    analysis_host.configure(cfg)
    require(build.verified(root,cfg['commit'])==cfg['image'])
    abra.preflight(cfg)
    before=campaign.private(root)/'images/before.json'
    require(sha(before.read_bytes())==read(root/'preflight.json')['before'])
    require(read(before)['jobs_sha256']==sha(encoded(campaign.job_list(root))))
    return root

def verify_rule(a,rid,params):
    v=checked(a.call('get_artifact_subscription_rule',rule_id=rid))
    require(v.rule_id==rid and all(getattr(v,k)==w for k,w in params.items()))
    return v

def initial(a,root,slot,j,pin):
    with m.locked(BASE/'allocation'):
        existing=rules(a)
        require(len(existing)<LIMIT and a.call('get_instance').instance_specification=='Enterprise_Basic')
        if (slot/'before.json').exists():
            before=read(slot/'before.json')
        else:
            ref=str(uuid.uuid4())
            repo=DATASETS[j['group']]+'-subscription-'+slot.name.split('-')[-1]
            require(a.call('get_repository',repo_namespace_name=NS,repo_name=repo).code=='REPO_NOT_EXIST')
            require(not any(v.namespace_name==NS and v.repo_name==repo for v in existing.values()))
            snap=m.snapshot([j['repo']])
            before=dict(uuid=ref,batch=root.name,repo=repo,namespace=NS,created=m.now(),
                snapshot=snap,signature=sha(encoded(snap)),rules={k:sha(encoded(v.to_map())) for k,v in existing.items()},
                initial=pin)
            freeze(slot/'before.json',before)
        repo=before['repo']
        require(before['initial']==pin and before['signature']==sha(encoded(before['snapshot'])))
        cfg=spec(j,repo,False)
        r=a.call('get_repository',repo_namespace_name=NS,repo_name=repo)
        if r.code=='REPO_NOT_EXIST':
            require(not (slot/'creating.json').exists())
            freeze(slot/'creating.json',dict(uuid=before['uuid'],at=m.now()))
            resp=checked(a.call("create_repository",repo_namespace_name=NS,repo_name=repo,
                        repo_type="PRIVATE",summary="Isolated image subscription "+before['uuid'],tag_immutability=False))
            freeze(slot/'created.json',dict(uuid=before['uuid'],repo_id=resp.repo_id,at=m.now()))
            r=a.call('get_repository',repo_namespace_name=NS,repo_name=repo)
        require(r.code=='success' and r.repo_type=='PRIVATE' and r.repo_id==read(slot/'created.json')['repo_id'])
        require(not api.tags(a,r.repo_id))
        body=slot/'rule-receipt.json'
        if not body.exists():
            freeze(body,dict(uuid=str(uuid.uuid4()),at=m.now(),config=sha(encoded(cfg)),pin=pin))
            v=checked(a.call('create_artifact_subscription_rule',**cfg))
            freeze(slot/'rule.json',dict(at=m.now(),id=v.rule_id,uuid=read(body)['uuid']))
        rid=read(slot/'rule.json')['id']
        require(rid not in before['rules'])
        verify_rule(a,rid,cfg)
        return repo,rid

def submit(a,slot,job,repo,rid,pin):
    rec=job/'receipt.json'
    require(not rec.exists())
    freeze(rec,dict(at=m.now(),start=time.time(),pin=pin,rule_id=rid,repo=repo,uuid=str(uuid.uuid4())))
    v=checked(a.call('create_artifact_subscription_task',rule_id=rid))
    freeze(job/'task.json',dict(at=m.now(),id=v.task_id,uuid=read(rec)['uuid']))
    print(m.now(),'subscription started',v.task_id,'digest',pin[:12],flush=True)

def pilot():
    root=setup(1)
    j,v,pin,src,out=target(1,'cc9cc0e9b5')
    slot=BASE/'slot-1'
    with ledger.locked(slot), m.locked(CACHE/'manifests'/j['repo']/pin):
        folder=campaign.private(root)/'images/mirror'/j['repo']/('sha-'+pin[:24])
        require(not (folder/'receipt.json').exists() and not (src/'ready.json').exists())
        a=api.ACR()
        require(a.tag(a.repository(NS+'/'+j['repo']),'sha-'+pin[:24])['code']=='IMAGE_NOT_EXIST')
        print(m.now(),'feature',v['dev']['compressed_bytes'],pin,flush=True)
        repo,rid=initial(a,root,slot,j,pin)
        submit(a,slot,slot/pin,repo,rid,pin)

def failure(exc):
    print(m.now(),type(exc).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)],flush=True)

def outcome(a,slot,pin):
    job=slot/pin
    t=read(job/'task.json')
    rec=read(job/'receipt.json')
    info=checked(a.call("get_artifact_subscription_task",task_id=t['id']))
    repo=rec['repo']
    require(t['uuid']==rec['uuid'] and info.repo_name==repo and info.namespace_name==NS and info.task_id==t['id'])
    if info.task_status!='COMPLETED' or not info.task_result or info.end_time is None or info.start_time is None:
        return
    details=checked(a.call("get_artifact_subscription_task_result",task_id=t['id'],page_no=1,page_size=100))
    created=slot/'created.json' if repo==read(slot/'before.json')['repo'] else slot/'repos'/repo/'created.json'
    tags=api.tags(a,read(created)['repo_id'])
    result=dict(at=m.now(),id=t['id'],status=info.task_status,result=info.task_result,
            start_ms=info.start_time,end_ms=info.end_time,seconds=(info.end_time-info.start_time)/1000,
            latest=tags.get('latest'),expected='sha256:'+pin,matched=tags.get('latest')=='sha256:'+pin,
            rows=[dict(status=x.status,result=x.result,latest=x.tag=='latest') for x in details.task_results or []])
    if not (job/'outcome.json').exists(): freeze(job/'outcome.json',result)
    print(m.now(),result,flush=True)
    require(result['matched'] and info.task_result=='SUCCESS' and len(result['rows'])==1 and result['rows'][0]['latest'])
    return read(job/'outcome.json')

def poll(a,slot,pin):
    job=slot/pin
    if (job/'outcome.json').exists():
        data=read(job/'outcome.json')
        require(data['matched'] and data['result']=='SUCCESS')
        return data
    while True:
        try:
            res=outcome(a,slot,pin)
            if res:return res
        except RuntimeError as exc:
            failure(exc)
        time.sleep(10)

DATASETS={'feature':'featurebench','swe_gym':'swe-gym','smith':'swe-smith-python'}
LIBRARY=BASE/'datasets'
def prepare_repos(a,root,folder=LIBRARY,names=None):
    names=names or DATASETS.values()
    with ledger.locked(folder):
        path=folder/'baseline.json'
        if not path.exists():
            existing=[]
            for name in names:
                r=a.call('get_repository',repo_namespace_name=NS,repo_name=name)
                require(r.code in ('success','REPO_NOT_EXIST'))
                if r.code=='success':
                    require(a.repository(NS+'/'+name)==r.repo_id)
                    existing.append(name)
            snap=m.snapshot(existing)
            freeze(path,dict(batch=root.name,at=m.now(),snapshot=snap,signature=sha(encoded(snap)),
                absent=sorted(set(names)-set(existing))))
        base=read(path)
        require(base['signature']==sha(encoded(base['snapshot'])))
        for name in base['absent']:
            f=folder/name
            if not (f/'receipt.json').exists():
                require(a.call('get_repository',repo_namespace_name=NS,repo_name=name).code=='REPO_NOT_EXIST')
                freeze(f/'receipt.json',dict(uuid=str(uuid.uuid4()),repo=name,at=m.now(),baseline=sha(encoded(base))))
                res=checked(a.call("create_repository",repo_namespace_name=NS,repo_name=name,
                     repo_type="PRIVATE",summary="Pinned "+name+" benchmark images",tag_immutability=True))
                freeze(f/'created.json',dict(at=m.now(),repo_id=res.repo_id,uuid=read(f/'receipt.json')['uuid']))
            require(read(f/'created.json')['repo_id']==a.repository(NS+'/'+name))
        if not (folder/'before.json').exists():
            snapshot=m.snapshot(names)
            for k,v in base['snapshot']['repos'].items():require(v==snapshot['repos'][k])
            require(all(not snapshot['repos'][k]['tags'] for k in base['absent']))
            freeze(folder/'before.json',snapshot)
        print(m.now(),'repos',[(k,len(v['tags'])) for k,v in read(folder/'before.json')['repos'].items()],flush=True)


def copy_tag(a,folder,item,ref,src,repo):
    import registry_copy
    pin='sha256:'+item['dev']['manifest']['sha256']
    tag='sha-'+pin[7:31]
    dest=NS+'/'+repo
    before=read(folder/'before.json')['repos'][repo]
    require(a.repository(dest)==before['rid'] and src!=dest)
    def stage(tmp,image,digest,available):
        require(image==ref and digest==pin)
        return {}
    def transfer(tmp,dst,token,reuse):
        require(dst==api.REGISTRY+'/'+dest+':'+tag)
        return registry_copy.mount(src,dest,tag,pin,token)
    m.D=folder
    m.DEST=folder/'bindings'
    m.stage=stage
    m.transfer=transfer
    m.mirror(item,ref,repo)
    require(a.tag(before['rid'],tag)['digest']==pin)
    return tag

def library_for(repo):
    if repo in read(LIBRARY/'before.json')['repos']:return LIBRARY
    require(repo==DATASETS['smith'])
    return BASE/repo


def to_dataset(a,j,v,pin,src):
    repo=DATASETS[j['group']]
    ref=j['image']
    with m.locked(CACHE/'manifests'/repo/pin):
        tag=copy_tag(a,library_for(repo),v,ref,src,repo)
        print(m.now(),repo,tag,'verified',flush=True)
    return NS+'/'+repo

def to_batch(a,root,j,v,pin,source,out,src,locked=False):
    import contextlib
    jar=campaign.private(root)/'images'
    require(out.name in ('preload','sync') and j in campaign.job_list(root))
    with (contextlib.nullcontext() if locked else m.locked(CACHE/'manifests'/j['repo']/pin)):
        if not (source/'ready.json').exists():
            copy_tag(a,jar,v,j['image'],src,j['repo'])
            proof=m.bind(v,j['repo'])
            require(proof['digest']=='sha256:'+pin)
            loc=jar/'mirror'/j['repo']/proof['tag']
            rec=loc/('reused.json' if m.inventory_tag(j['repo'],proof['tag']) else 'published.json')
            freeze(source/'ready.json',dict(proof,at=m.now(),proof=sha(rec.read_bytes())))
        require(read(source/'ready.json')['digest']=='sha256:'+pin)

def promote(n,h,slot):
    root=setup(n)
    j,v,pin,source,out=target(n,h)
    a=api.ACR()
    with ledger.locked(slot):
        result=poll(a,slot,pin)
        tmp=read(slot/'before.json')['repo']
        require(a.tag(read(slot/'created.json')['repo_id'],'latest')['digest']=='sha256:'+pin)
        src=to_dataset(a,j,v,pin,NS+'/'+tmp)
        if out.name!='ahead' and j['repo']!=DATASETS[j['group']]:
            to_batch(a,root,j,v,pin,source,out,src)
        freeze(slot/pin/'verified.json',dict(pin=pin,tag='sha-'+pin[:24],repo=src,
           subscription=result['id'],seconds=result['seconds'],at=m.now()))

def landing(a,slot,j,existing):
    name=DATASETS[j['group']]+'-subscription-'+slot.name.split('-')[-1]
    first=read(slot/'before.json')
    folder=slot if name==first['repo'] else slot/'repos'/name
    if not (folder/'before.json').exists():
        require(a.call("get_repository",repo_namespace_name=NS,repo_name=name).code=="REPO_NOT_EXIST")
        require(not any(x.namespace_name==NS and x.repo_name==name for x in existing.values()))
        snap=m.snapshot([DATASETS[j['group']]])
        stamp=str(uuid.uuid4())
        freeze(folder/'before.json',dict(uuid=stamp,at=m.now(),repo=name,absent=True,
            batch=first['batch'],snapshot=snap,signature=sha(encoded(snap))))
        r=checked(a.call('create_repository',repo_namespace_name=NS,repo_name=name,
            repo_type='PRIVATE',tag_immutability=False,summary='Isolated image subscription '+stamp))
        freeze(folder/'created.json',dict(at=m.now(),repo_id=r.repo_id,uuid=stamp))
    created=read(folder/'created.json')
    require(created['uuid']==read(folder/'before.json')['uuid'])
    repo=checked(a.call('get_repository',repo_namespace_name=NS,repo_name=name))
    require(repo.repo_type=='PRIVATE' and repo.repo_id==created['repo_id'] and not repo.tag_immutability)
    tags=api.tags(a,repo.repo_id)
    if tags:
        require(set(tags)=={'latest'})
        old=tags['latest'].removeprefix('sha256:')
        require(read(slot/old/'verified.json')['pin']==old and read(slot/old/'receipt.json')['repo']==name)
    return name, bool(tags)

def owned_rule(a,slot):
    original=read(slot/'before.json')
    r=read(slot/'rule.json')
    proof=read(slot/'rule-receipt.json')
    require(r['id'] not in original['rules'] and r['uuid']==proof['uuid'])
    current=rules(a)
    row=current[r['id']]
    keys=('source_provider','source_namespace_name','source_repo_name','namespace_name','repo_name',
          'tag_regexp','tag_count','platform','accelerate','override')
    fingerprint=sha(encoded({k:getattr(row,k) for k in keys}))
    # recorded configs use the same field order in spec().
    known={proof['config']}
    for f in slot.glob('*/update.json'):known.add(read(f)['config'])
    require(fingerprint in known)
    return current,r['id'],fingerprint

def reuse(a,slot,j,pin):
    with m.locked(BASE/'allocation'):
        existing,rid,old=owned_rule(a,slot)
        for task in slot.glob('*/receipt.json'):
            if task.parent.name!=pin:
                require((task.parent/'verified.json').exists() or (task.parent/'failed.json').exists())
        name,override=landing(a,slot,j,existing)
        desired=spec(j,name,override)
        require(not any(key!=rid and row.repo_name==name and row.namespace_name==NS for key,row in existing.items()))
        tasks=checked(a.call('list_artifact_subscription_task',page_no=1,page_size=100))
        require(not any(t.namespace_name==NS and t.repo_name in (existing[rid].repo_name,name)
           and t.task_status!='COMPLETED' for t in (tasks.tasks or [])))
        path=slot/pin/'update.json'
        if not path.exists():
            freeze(path,dict(at=m.now(),uuid=str(uuid.uuid4()),id=rid,previous=old,config=sha(encoded(desired))))
            params=dict(desired,override=str(override).lower(),accelerate='true')
            checked(a.call('update_artifact_subscription_rule',rule_id=rid,**params))
        verify_rule(a,rid,desired)
        return name,rid


def run_one(n,k,h):
    root=setup(n)
    a=api.ACR()
    slot=BASE/('slot-'+str(k))
    j,v,pin,source,out=target(n,h)
    job=slot/pin
    tag='sha-'+pin[:24]
    canonical=DATASETS[j['group']]
    require(1<=k<=4)
    with ledger.locked(slot), m.locked(CACHE/'manifests'/j['repo']/pin):
        if not (job/'receipt.json').exists() and (CACHE/root.name/'native-drain').exists():
            raise InterruptedError()
        if out.name == 'ahead' and n == 1 and any(BASE.glob('slot-*/'+pin+'/verified.json')):
            rec = library_for(canonical)/'mirror'/canonical/tag/'published.json'
            require(read(rec)['digest'] == 'sha256:'+pin)
            require(a.tag(a.repository(NS+'/'+canonical),tag)['digest'] == 'sha256:'+pin)
            return
        if (source/'ready.json').exists() or (job/'verified.json').exists():
            print(m.now(),'already ready',pin[:10],flush=True)
            return
        if not (job/'task.json').exists():
            require(not (job/'receipt.json').exists())
            if not (slot/'rule.json').exists():
                name,rid=initial(a,root,slot,j,pin)
            else:
                name,rid=reuse(a,slot,j,pin)
            submit(a,slot,job,name,rid,pin)
        result=poll(a,slot,pin)
        tmp=read(job/'receipt.json')['repo']
        created=slot/'created.json' if tmp==read(slot/'before.json')['repo'] else slot/'repos'/tmp/'created.json'
        require(a.tag(read(created)['repo_id'],'latest')['digest']=='sha256:'+pin)
        if j['repo']!=canonical:
            src=to_dataset(a,j,v,pin,NS+'/'+tmp)
        else:
            src=NS+'/'+tmp
        if out.name!='ahead':
            to_batch(a,root,j,v,pin,source,out,src,locked=True)
        elif j['repo']==canonical:
            copy_tag(a,out,v,j['image'],src,canonical)
        freeze(job/'verified.json',dict(pin=pin,tag=tag,repo=NS+'/'+canonical,
           subscription=result['id'],seconds=result['seconds'],at=m.now()))
        print(m.now(),'ready',canonical,tag,flush=True)


if __name__=='__main__':
    os.umask(0o077)
    try:
        if sys.argv[1:] == ['pilot']:pilot()
        else:run_one(int(sys.argv[1]),int(sys.argv[2]),sys.argv[3])
    except Exception as exc:
        failure(exc)
        sys.exit(1)
