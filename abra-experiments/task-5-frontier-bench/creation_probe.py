"""Measure FC creation only. No model requests, files, commands or template changes."""
import collections
import concurrent.futures as futures
import datetime
import http.client
import json
import math
import re
import sys
import threading
import time
import urllib.parse
import uuid

from probe import account,active_runs,now,read,save,sha
from deep import G2,locked
from templates import fc,fc_options,gone,inventory,live_sandboxes
from fc_inventory import Sandbox,SandboxQuery,SandboxState
from recovery import records,status

ROOT=G2/'creation-probes'


def safe(value):
    text=str(value or '')
    return text if re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}',text) else None


def call(conn,opts,tid,marker):
    body=json.dumps(dict(templateID=tid,timeout=300,secure=True,allowInternetAccess=False,
                         autoPause=False,metadata={'frontier_probe':marker},envVars={}))
    start=time.time_ns()
    row=dict(start_ns=start,template_id=tid,marker=marker)
    try:
        conn.request('POST','/sandboxes',body,{'Content-Type':'application/json','X-API-Key':opts['api_key']})
        response=conn.getresponse()
        row['http']=response.status
        row['request_id']=safe(response.getheader('X-Request-Id') or response.getheader('X-Acs-Request-Id'))
        data=json.loads(response.read())
        if response.status<300:
            sid=data['sandboxID']
            if not re.fullmatch('[a-zA-Z0-9-]+',sid):raise ValueError('Invalid ID')
            row['sandbox_id']=sid
        else:
            row['service_code']=safe(data.get('code') or data.get('errorCode') or data.get('Code'))
            row['request_id']=row['request_id'] or safe(data.get('requestId') or data.get('RequestId'))
            message=str(data.get('message','')).lower()
            row['signals']=[v for v in ('rate limit','too many','throttl','quota','capacity','concurren','resource','timeout','limit exceeded','frequency','per second','qps','burst','unavailable') if v in message]
            if not row['service_code'] or row['service_code'].isdigit():
                match=re.search(r'\b(?:Throttling|QuotaExceeded|ResourceExhausted|TooManyRequests|LimitExceeded|ResourceLimitExceeded)[A-Za-z.]*\b',str(data.get('message','')))
                if match:row['detail_code']=match.group()
    except Exception as exc:
        row['exception']=type(exc).__name__
    finally:
        row['end_ns']=time.time_ns()
        row['elapsed_ms']=round((row['end_ns']-start)/1e6,2)
        conn.close()
    return row


def owned(prefix):
    pager=Sandbox.list(query=SandboxQuery(state=[SandboxState.RUNNING,SandboxState.PAUSED]),limit=100,**fc_options())
    found={}
    while pager.has_next:
        for box in pager.next_items():
            marker=(box.metadata or {}).get('frontier_probe','')
            if marker.startswith(prefix+'-'):
                if marker in found:raise ValueError('Duplicate probe marker')
                found[marker]=box.sandbox_id
    return found


def settle(folder):
    receipt=read(folder/'receipt.json')
    found=owned(receipt['id'])
    pending=[]
    for i,tid in enumerate(receipt['templates']):
        marker=receipt['id']+'-'+str(i)
        path=folder/'requests'/(str(i)+'.json')
        row=read(path) if path.exists() else dict(marker=marker,template_id=tid,exception='unconfirmed')
        assert (row['marker'],row['template_id'])==(marker,tid)
        sid=found.pop(marker,row.get('sandbox_id'))
        if sid:
            assert sid==row.get('sandbox_id',sid)
            row['sandbox_id']=sid
            save(path,row)
            if not row.get('termination_http'):
                try:detail=fc('GET','/sandboxes/'+sid)
                except RuntimeError as exc:
                    if str(exc)!='FC GET HTTP 404':raise
                    detail=None
                if detail is not None:
                    if detail['sandboxID']!=sid or detail.get('metadata',{}).get('frontier_probe')!=marker:
                        raise ValueError('Probe ownership mismatch')
                pending.append((path,row,detail is not None))
    if found:raise ValueError('Unmapped probe')
    def remove(item):
        path,row,exists=item
        if exists:
            row['delete_requested_at']=now()
            save(path,row)
            try:
                code=fc('DELETE','/sandboxes/'+row['sandbox_id'])
            except RuntimeError as exc:
                if str(exc) not in ('FC DELETE HTTP 404','FC DELETE HTTP 503','FC DELETE HTTP 429'):raise
                code=int(str(exc).split()[-1])
            row.setdefault('delete_http',[]).append(code)
            save(path,row)
        row['termination_http']=gone(row['sandbox_id'])
        save(path,row)
    with futures.ThreadPoolExecutor(12) as pool:list(pool.map(remove,pending))
    if owned(receipt['id']):raise ValueError('Outstanding probe')
    rows=[read(folder/'requests'/(str(i)+'.json')) for i in range(len(receipt['templates']))]
    if any(r.get('exception') or not r.get('http') for r in rows):raise RuntimeError('Ambiguous request outcome')
    success=[r for r in rows if r.get('sandbox_id')]
    assert all(r['termination_http']==404 for r in success)
    starts=collections.Counter(datetime.datetime.fromtimestamp(r['start_ns']/1e9,datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ') for r in rows)
    events=sorted((r[k],delta) for r in rows for k,delta in [('start_ns',1),('end_ns',-1)])
    running=peak=0
    for _,delta in events:
        running+=delta
        peak=max(peak,running)
    def latency(group):
        values=sorted(r['elapsed_ms'] for r in group)
        return {str(q):values[math.ceil(q*len(values)/100)-1] for q in (50,95,100)} if values else {}
    summary=dict(attempts=len(rows),success=len(success),confirmed_404=len(success),peak_inflight=peak,
                 background_before=len(receipt['existing']),background_after=len(live_sandboxes()),
                 per_second=dict(starts),http=dict(collections.Counter(str(r['http']) for r in rows)),
                 service_codes=dict(collections.Counter(str(r.get('detail_code') or r.get('service_code')) for r in rows if r['http']>=300)),
                 request_ids=sum(bool(r.get('request_id')) for r in rows),success_ms=latency(success),
                 failure_ms=latency([r for r in rows if r['http']>=300]),observed_at=now())
    if not (folder/'summary.json').exists():save(folder/'summary.json',summary,True)
    print(summary,flush=True)


def measure(name,width,spacing):
    folder=ROOT/name
    if (folder/'receipt.json').exists():
        settle(folder)
        return
    account()
    batch=G2/'scale'
    m=read(batch/'templates.json')
    live=inventory()
    ids=[r['template_id'] for r in m['items']]
    assert m['status']=='ready' and len(set(ids))==110 and all(not live[r['template_id']]['public'] and live[r['template_id']]['build_id']==r['build_id'] for r in m['items'])
    if name=='single':ids=ids[:1]
    history=records(batch)
    assert set(active_runs())<={r['run_id'] for r in history}
    existing=live_sandboxes()
    if len(existing)+len(ids)>300:raise ValueError('Insufficient headroom')
    if len(ids)>1:
        for record in history:
            done,rows=status(record)
            if not done and (len(rows)!=len(record['case_ids']) or any(not r.get('sessionId') for r in rows.values())):
                raise RuntimeError('Formal launches still pending')
    opts=fc_options()
    host=urllib.parse.urlsplit(opts['api_url']).hostname
    uid=str(uuid.uuid4())
    save(folder/'receipt.json',dict(id=uid,prepared_at=now(),templates=ids,existing=sorted(existing),
         width=width,spacing_s=spacing,model_calls=0,formal_retries=0,timeout_s=300),True)
    try:
        for offset in range(0,len(ids),width):
            group=ids[offset:offset+width]
            barrier=threading.Barrier(len(group),timeout=45)
            def one(i):
                conn=http.client.HTTPSConnection(host,timeout=60)
                conn.connect()
                barrier.wait()
                row=call(conn,opts,ids[i],uid+'-'+str(i))
                save(folder/'requests'/(str(i)+'.json'),row,True)
            with futures.ThreadPoolExecutor(len(group)) as pool:
                list(pool.map(one,range(offset,offset+len(group))))
            if offset+width<len(ids):time.sleep(spacing)
    finally:
        settle(folder)


def policy():
    result=dict(target=128)
    for name in ('burst','paced'):
        path=ROOT/name/'summary.json'
        summary=read(path)
        assert summary['attempts']==110 and summary['confirmed_404']==summary['success']
        result[name+'_sha256']=sha(path.read_bytes())
    if summary['success']!=110:
        raise RuntimeError('Paced control requires review')
    measured=read(ROOT/'paced/receipt.json')
    result.update(width=measured['width'],spacing_s=measured['spacing_s'])
    save(ROOT/'policy.json',result,True)
    print(result,flush=True)


if __name__=='__main__':
    try:
        name=sys.argv[1]
        with locked('creation-probes'):
            if name=='policy':policy()
            elif name=='single':measure(name,1,0)
            elif name=='burst':measure(name,110,0)
            elif name=='paced':measure(name,22,1.1)
            else:raise ValueError('Unknown experiment')
    except Exception as e:
        import traceback
        print(type(e).__name__,[(f.name,f.lineno) for f in traceback.extract_tb(e.__traceback__)][-6:])
        sys.exit(1)

