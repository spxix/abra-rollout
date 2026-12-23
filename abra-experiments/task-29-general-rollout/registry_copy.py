"""Mount same-instance ACR blobs. Do not pull layers over SSH or from the public registry."""
import base64,inspect,json,shlex
from backends import mirror as m, analysis_host
from backends.fc import api
from core.files import encoded,sha
from backends.abra import require


def registry():
    import base64, hashlib, json, sys, traceback, time, urllib.request as http, urllib.parse as parse
    from urllib.error import HTTPError
    from concurrent.futures import ThreadPoolExecutor

    args=json.load(sys.stdin)
    source,target,tag=args['src'],args['dst'],args['tag']
    base='https://'+args['registry']+'/v2/'
    started=time.monotonic()
    phase='auth'
    class Strict(http.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):
            return None
    opener=http.build_opener(http.ProxyHandler({}),Strict())
    def send(url,method='GET',body=None,extra=None):
        r=http.Request(url,method=method,data=body,headers=extra or {})
        return opener.open(r,timeout=40)
    def check(v):
        if not v:raise ValueError()
    try:
        try:
            with send(base) as res:raise ValueError()
        except HTTPError as e:
            check(e.code==401)
            auth=e.headers.get('Www-Authenticate','')
            check(auth.lower().startswith("bearer "))
            attrs=http.parse_keqv_list(http.parse_http_list(auth[7:]))
        realm=parse.urlparse(attrs['realm'])
        check(realm.scheme=='https' and realm.netloc=='dockerauth-vpc.cn-shanghai.aliyuncs.com' and not realm.query)
        query=parse.urlencode(dict(service=attrs['service'],scope=['repository:'+source+':pull','repository:'+target+':pull,push']),doseq=True)
        with send(attrs['realm']+'?'+query,extra={'Authorization':'Basic '+args['auth']}) as r:
            v=json.load(r)
            headers={'Authorization':'Bearer '+v['token']}
        raw=base64.b64decode(args['manifest'])
        pin=args['digest']
        check(pin=='sha256:'+hashlib.sha256(raw).hexdigest())
        d=json.loads(raw)
        media=d.get('mediaType') or 'application/vnd.docker.distribution.manifest.v2+json'
        def manifest(repo,what):
            with send(base+repo+'/manifests/'+what,extra=dict(headers,Accept=media)) as r:
                return r.headers.get('Docker-Content-Digest')==pin and r.read(4194304)==raw
        phase='source'
        check(manifest(source,pin))
        phase='mount'
        def attach(digest):
            link=base+target+'/blobs/'+digest
            try:
                with send(link,'HEAD',extra=headers) as r:
                    check(r.code==200)
                    return 'existing'
            except HTTPError as e:
                if e.code!=404:raise
            qs=parse.urlencode({'from':source,'mount':digest})
            with send(base+target+'/blobs/uploads/?'+qs,'POST',b'',headers) as r:
                check(r.code==201 and r.headers['Docker-Content-Digest']==digest)
            return 'mounted'
        layers={x['digest']:x['size'] for x in [d['config'],*d['layers']]}
        with ThreadPoolExecutor(4) as pool:
            statuses=list(pool.map(attach,layers))
        phase='publish'
        with send(base+target+'/manifests/'+tag,'PUT',raw,dict(headers,**{'Content-Type':media})) as r:
            check(r.code==201 and r.headers.get('Docker-Content-Digest')==pin)
        phase='tag'
        check(manifest(target,tag))
        print(json.dumps(dict(digest=pin,removed=True,mounted=statuses.count('mounted'),
              existing=statuses.count('existing'),bytes=sum(layers.values()),layer_transfer_bytes=0,
              seconds=round(time.monotonic()-started,3))))
    except Exception as e:
        print(json.dumps(dict(phase=phase,error=type(e).__name__,code=getattr(e,'code',None),
              lines=[f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename=="<string>"])))


PROGRAM='python3 -B -c '+shlex.quote(inspect.getsource(registry)+'\nregistry()')


def mount(src,dst,tag,pin,token):
    require(src.startswith('spx-sandbox/') and dst.startswith('spx-sandbox/'))
    raw=(m.CACHE/'manifests'/pin[7:]).read_bytes()
    require(pin=='sha256:'+sha(raw) and tag=='sha-'+pin[7:31])
    args=dict(src=src,dst=dst,tag=tag,digest=pin,registry=api.REGISTRY,
              manifest=base64.b64encode(raw).decode(),
              auth=base64.b64encode((':'.join(token)).encode()).decode())
    res=json.loads(analysis_host.ssh(PROGRAM,encoded(args),timeout=240))
    print(m.now(),pin[:12],res,flush=True)
    return res
