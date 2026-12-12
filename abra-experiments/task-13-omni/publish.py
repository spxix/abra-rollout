"""Publish only checked images, preserving the preexisting tag map and private immutable policy."""
from check import D,ROOT,abra,read,sha,encoded,freeze,ledger
from images import docker
from backends.fc import api
import sys,os,traceback,time
from pathlib import Path
need=abra.require
def publish(name):
    repo={'deepcoder':'deepcoder-rllm','workplace':'nemo-gym-workplace','browsecomp':'browsecomp-plus','dr_tulu2':'dr-tulu2-search'}[name]
    from images import image_root
    root=image_root(name)
    with ledger.locked(root):
        rec=read(root/'receipt.json')
        image=read(root/'built.json')['id']
        need(read(root/'checked.json')['image']==image)
        need(docker('image','inspect','--format','{{.Id}}',rec['local'])==image)
        acr=api.ACR()
        args=dict(repo_namespace_name='spx-sandbox',repo_name=repo)
        full='spx-sandbox/'+repo
        tag='original-'+image[7:23]
        r=acr.call('get_repository',**args)
        need(r.code in ('success','REPO_NOT_EXIST'))
        p=root/'publication/receipt.json'
        if not p.exists():
            tags=api.tags(acr,r.repo_id) if r.code=='success' else {}
            need(tag not in tags)
            freeze(p,dict(batch=rec['uuid'],created=abra.now(),repo=full,tag=tag,image=image,existing=r.code,before=tags))
        before=read(p)
        need((before['batch'],before['repo'],before['tag'],before['image'])==(rec['uuid'],full,tag,image))
        if r.code=='REPO_NOT_EXIST':
            need(before['existing']==r.code and not (root/'publication/create.json').exists())
            freeze(root/'publication/create.json',dict(at=abra.now()))
            need(acr.call('create_repository',**args,repo_type='PRIVATE',summary='Task-13 verified shared guest',tag_immutability=True).code=='success')
        rid=acr.repository(full)
        freeze(root/'publication/owner.json',dict(repo_id=rid,batch=rec['uuid']))
        actual=acr.tag(rid,tag)['digest']
        if not actual:
            sys.path.insert(0,str(D.parent/'task-5-frontier-bench'))
            import shared_image
            path=root/'publication/push.json'
            need(not path.exists())
            freeze(path,dict(at=abra.now(),id=image))
            result=shared_image.stream(rec['local'],image,api.REGISTRY+'/'+full+':'+tag,acr.token())
            need(result['removed'])
            freeze(root/'publication/transfer.json',result)
            for _ in range(20):
                actual=acr.tag(rid,tag)['digest']
                if actual:break
                time.sleep(3)
            need(actual==result['digest'])
        tags=api.tags(acr,rid)
        need(actual and tags.get(tag)==actual and all(tags.get(k)==v for k,v in before['before'].items()))
        from backends.analysis_host import ssh
        import inspect
        # Verify the config digest, including recovery after an interrupted push.
        code=inspect.getsource(api.registry_worker).replace('layers = json.loads(crane("manifest", req["ref"]))["layers"]','print(json.dumps(json.loads(crane("manifest", req["ref"]))["config"]["digest"])); return')
        import shlex,json
        user,token=acr.token()
        result=json.loads(ssh('python3 -c '+shlex.quote(code+'\nregistry_worker()'),encoded(dict(registry=api.REGISTRY,ref=api.REGISTRY+'/'+full+'@'+actual,user=user,token=token))))
        need(result==image)
        freeze(root/'image.json',dict(repo=full,digest=actual,tag=tag))
        print(full,actual)
if __name__=='__main__':
    os.umask(0o077)
    try:publish(sys.argv[1])
    except Exception as e:
        print(type(e).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(e.__traceback__)[-7:]])
        sys.exit(1)
