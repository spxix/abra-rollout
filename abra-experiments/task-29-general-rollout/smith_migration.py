"""Reconcile the two extra tags from the old SWE-smith repository as one unit."""
from subscription import *
from batch import HERE, WORK
from core import allocation, inventory

OLD='swe-smith'
NEW=DATASETS['smith']
FOLDER=BASE/NEW

def migration(a,r):
    prepare_repos(a,r,FOLDER,[NEW])
    before=read(LIBRARY/'before.json')['repos'][OLD]
    require(len(before['tags'])==21)
    old_id=a.repository(NS+'/'+OLD)
    new_id=a.repository(NS+'/'+NEW)
    require(old_id==before['rid'] and new_id==read(FOLDER/'before.json')['repos'][NEW]['rid'])
    records={}
    for j in queue(1)[0][:queue(1)[1]]:
        if j['group']!='smith':continue
        loc=campaign.private(r)/'images/bindings'/j['group']/j['case_sha256']
        v=read(loc/'source.json')
        pin=v['dev']['manifest']['sha256']
        tag='sha-'+pin[:24]
        require(tag not in before['tags'] and tag not in records)
        path=LIBRARY/'mirror'/OLD/tag
        rec,start,done=[read(path/(f+'.json')) for f in ('receipt','publishing','published')]
        require(rec['repo']==NS+'/'+OLD and rec['tag']==tag and rec['existing_repo']==old_id)
        require(rec['manifest']==done['digest']=='sha256:'+pin and rec['source']==v['source_sha256'])
        require(rec['batch']==v['manifest_sha256'] and rec['uuid']==start['uuid'])
        require(start['repo_id']==done['repo_id']==old_id and tag not in rec['tags_before'])
        require(sha(encoded(rec['tags_before']))==rec['tags_sha256'])
        records[tag]=dict(digest='sha256:'+pin,receipt=rec['uuid'],batch=rec['batch'],source=rec['source'])
    require(len(records)==2)
    old_tags=api.tags(a,old_id)
    require(old_tags==before['tags']|{k:v['digest'] for k,v in records.items()})
    if not (FOLDER/'migration.json').exists():
        freeze(FOLDER/'migration.json',dict(at=m.now(),batch=r.name,source=old_id,destination=new_id,items=records,baseline=sha(encoded(before))))
    for tag,t in records.items():
        j,v,pin,_,_=target(1,t['digest'][7:])
        require(a.tag(old_id,tag)['digest']==t['digest'])
        to_dataset(a,j,v,pin,NS+'/'+OLD)
    tags=api.tags(a,new_id)
    require(all(tags[k]==v['digest'] for k,v in records.items()))
    require(api.tags(a,old_id)==old_tags)
    proof=dict(at=m.now(),old=OLD,new=NEW,original_tags=21,original_unchanged=True,
        moved={k:v['digest'] for k,v in records.items()},old_receipts=sha((FOLDER/'migration.json').read_bytes()),
        immutable=True,archived_bindings=sorted({j['repo'] for j in campaign.job_list(r) if j['group']=='smith'}))
    proof_file=r/'checks/warehouse-migration.json'
    if not proof_file.exists():freeze(proof_file,proof)
    print(m.now(),proof,flush=True)


def check_refs(a,r):
    baseline=read(LIBRARY/'before.json')
    proof=read(r/'checks/warehouse-migration.json')
    rec=read(FOLDER/'migration.json')
    require(proof['old_receipts']==sha(encoded(rec)))
    items=rec['items']
    require(len(items)==2 and proof['moved']=={k:v['digest'] for k,v in items.items()})
    src=baseline['repos'][OLD]
    require(len(src['tags'])==21 and rec['baseline']==sha(encoded(src)) and not set(items)&set(src['tags']))
    require(a.repository(NS+'/'+OLD)==rec['source']==src['rid'])
    require(a.repository(NS+'/'+NEW)==rec['destination']==read(FOLDER/NEW/'created.json')['repo_id'])
    for tag,t in items.items():
        loc=LIBRARY/'mirror'/OLD/tag
        before=read(loc/'receipt.json')
        start=read(loc/'publishing.json')
        end=read(loc/'published.json')
        require(before['repo']==NS+'/'+OLD and before['tag']==tag=='sha-'+t['digest'][7:31])
        require(before['uuid']==start['uuid']==t['receipt'] and start['repo_id']==end['repo_id']==src['rid'])
        require(before['manifest']==end['digest']==t['digest'] and tag not in before['tags_before'])
        require(before['tags_sha256']==sha(encoded(before['tags_before'])))
        require((FOLDER/'mirror'/NEW/tag/'published.json').is_file() and a.tag(rec['destination'],tag)['digest']==t['digest'])
    require(not any(v.repo_name==OLD and v.namespace_name==NS for v in rules(a).values()))
    checked_bindings=0
    for path in campaign.private(r).parent.glob('*/images/bindings/*/*/bound.json'):
        image=read(path)['image']
        require(image['repo']!=NS+'/'+OLD or (image['tag'] not in items and image['digest'] not in proof['moved'].values()))
        checked_bindings+=1
    require(all(j['repo']!=OLD for j in queue(1)[0]))
    require(not inventory.scan() and allocation.totals(read(r/'allocation.json'))==allocation.ZERO)
    live=m.snapshot([OLD,NEW])
    require(not live['sandboxes'] and live['templates']==baseline['templates'])
    require(live['repos'][OLD]['rid']==src['rid'] and live['repos'][NEW]['rid']==rec['destination'])
    expected=dict(src['tags'])
    for tag,v in proof['moved'].items():
        deletion=FOLDER/'cleanup'/tag
        if (deletion/'receipt.json').exists() and tag not in live['repos'][OLD]['tags']:
            continue
        expected[tag]=v
    require(live['repos'][OLD]['tags']==expected)
    return dict(at=live['at'],checked_bindings=checked_bindings,live=0,active=0,refs=0,
                templates_unchanged=True,snapshot=live,sha256=sha(encoded(live)))

def clean():
    a=api.ACR()
    r=setup(1)
    with ledger.locked(FOLDER/'cleanup'):
        evidence=r/'checks/warehouse-cleanup.json'
        if evidence.exists():return read(evidence)
        require((r/'resources.json').exists() and read(r/'resources.json')['live']==0)
        require(all((r/k/'retirement.json').is_file() for k in campaign.experiment(r)['shards']))
        checks=check_refs(a,r)
        freeze(FOLDER/'cleanup'/(checks['sha256']+'.json'),checks)
        src=read(LIBRARY/'before.json')['repos'][OLD]
        rec=read(FOLDER/'migration.json')
        for tag,t in rec['items'].items():
            deletion=FOLDER/'cleanup'/tag
            if not (deletion/'receipt.json').exists():
                freeze(deletion/'receipt.json',dict(at=m.now(),uuid=str(uuid.uuid4()),proof=checks['sha256'],
                       tag=tag,repo=src['rid'],digest=t['digest']))
                checked(a.call('delete_repo_tag',repo_id=src['rid'],tag=tag))
            for _ in range(12):
                if a.tag(src['rid'],tag)['code']=='IMAGE_NOT_EXIST':break
                time.sleep(3)
            else:raise RuntimeError('tag readback')
        tags=api.tags(a,src['rid'])
        require(tags==src['tags'] and all(a.tag(rec['destination'],k)['digest']==v['digest'] for k,v in rec['items'].items()))
        result=dict(at=m.now(),checked_bindings=checks['checked_bindings'],references=0,before=checks['sha256'],
            removed=2,original_unchanged=len(tags),old_sha256=sha(encoded(tags)),new_verified=True)
        freeze(evidence,result)
        return result

if __name__=='__main__':
    os.umask(0o077)
    try:
        if sys.argv[1:]==['clean']:print(clean())
        elif sys.argv[1:]==['refs']:
            print({k:v for k,v in check_refs(api.ACR(),setup(1)).items() if k!='snapshot'})
        else:migration(api.ACR(),setup(1))
    except Exception as exc:
        failure(exc)
        sys.exit(1)
