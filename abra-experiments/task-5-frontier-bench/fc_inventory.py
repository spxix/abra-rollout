"""Shanghai FC paginated inventory, including aliases used by live sandboxes."""
import json
import time
import urllib.parse
import urllib.request

import probe
from runtime import PROTECTED
from sync_and_build import fc,fc_options,Sandbox,SandboxQuery,SandboxState


def inventory():
    opts=fc_options()
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    seen=set()
    result={}
    token=None
    while True:
        query='?'+urllib.parse.urlencode({'nextToken':token}) if token else ''
        req=urllib.request.Request(opts['api_url']+'/templates'+query,headers={'X-API-Key':opts['api_key']})
        with opener.open(req,timeout=30) as response:
            rows=json.load(response)
            token=response.headers.get('X-Next-Token')
        for row in rows:
            tid=row['templateID']
            if tid in result:raise ValueError('Template list changed during pagination')
            result[tid]=dict(build_id=row['buildID'],public=row['public'],aliases=row.get('aliases',[]))
        if not token:return result
        if token in seen:raise ValueError('Repeated FC cursor')
        seen.add(token)


def live_sandboxes():
    pager=Sandbox.list(query=SandboxQuery(state=[SandboxState.RUNNING,SandboxState.PAUSED]),limit=100,**fc_options())
    rows={}
    while pager.has_next:
        for box in pager.next_items():rows[box.sandbox_id]=box.template_id
    if not rows:return {}
    mapping={}
    for tid,row in inventory().items():
        for ref in [tid,*row['aliases']]:
            if ref in mapping and mapping[ref]!=tid:raise ValueError('Ambiguous template alias')
            mapping[ref]=tid
    return {sid:mapping[ref.removesuffix(':latest')] for sid,ref in rows.items()}


def private_owned_template(row,batch):
    tid=row['template_id']
    if tid in PROTECTED or tid in batch['pre_existing_tids'] or row['batch_id']!=batch['batch_id']:
        raise ValueError('Template outside batch')
    for delay in (0,1,2,4,8,16):
        time.sleep(delay)
        obj=fc('GET','/templates/'+tid)
        if (obj['templateID']!=tid or obj['accountID']!='1961882798746698'
            or row['template_alias'] not in obj['aliases']
            or {v['buildID'] for v in obj['builds']}!={row['build_id']}):
            raise ValueError('Template identity mismatch')
        if obj['public'] is False:return probe.now()
        if delay==0 and obj['public'] is True:
            if fc('PATCH','/templates/'+tid,{'public':False}) not in (200,204):
                raise RuntimeError('Visibility change not acknowledged')
    raise RuntimeError('Private visibility unconfirmed')

