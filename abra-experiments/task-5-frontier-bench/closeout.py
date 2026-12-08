"""Final inventory and authorized Shanghai evaluation Team key rotation."""
import hmac
import os
from pathlib import Path
import tempfile
import urllib.error
import urllib.request

from probe import HERE,PRIVATE,ROOT,now,read,save
from deep import G2,locked,retained,store_private
from shared import G3
from inventory import get_inventory
from runtime import API,PROTECTED,aliyun_keys

PRIOR=HERE.parent/'task-4-general-eval/batches/key-rotation.json'
KEY=ROOT/'.private/direct-e2b.key'
LEDGER=G3/'rotation'


def inventory_check():
    if not all(read(path/'gate.json')['passed'] for path in (G2,G3)):
        raise ValueError('Unfinished gates')
    live=get_inventory()
    baseline=read(G2/'resume.json')
    if (live['active_runs'] or live['fc_sandboxes'] or live['fc_templates']!=baseline['fc_templates']
        or set(live['fc_templates'])!=PROTECTED or live['docker_images']!=baseline['docker_images']):
        raise ValueError('Outstanding resource or baseline drift')
    expected={'swe-bench-pro-v2':baseline['acr']['swe-bench-pro-v2']['tags'],'deep-swe-v1.1':retained()}
    for name,repo in [('office','officeqa-pro-v1'),('automation','automation-bench-v1.0.6')]:
        image=read(G3/name/'image.json')
        assert image['local_removed'] and image['remote_removed']
        expected[repo]={image['tag']:image['digest']}
    assert [len(x) for x in expected.values()]==[52,113,1,1]
    for name,items in expected.items():
        actual=live['acr'][name]
        assert actual['private'] and actual['immutable'] and actual['tags']==items
    from templates import verify_transfer
    from abra_creation import validate_controls
    verify_transfer()
    validate_controls()
    for folder in (G2/'pilot',G2/'formal/pilot',G2/'formal/scale',G3/'office',G3/'automation'):
        assert read(folder/'templates.json')['status']=='retired'
        assert all(read(p)['termination_http']==404 for p in folder.rglob('sandbox.json'))
    return live


def control(action):
    from alibabacloud_tea_openapi import client,models
    from alibabacloud_tea_util.models import RuntimeOptions
    previous=read(PRIOR)
    access,secret=aliyun_keys()
    cfg=models.Config(access_key_id=access,access_key_secret=secret,region_id='cn-shanghai',
                      endpoint='fcsandbox.cn-shanghai.aliyuncs.com')
    reset=action=='ResetApiKey'
    assert reset or action=='DescribeApiKey'
    path='/pop/2026-05-09/api-keys/'+previous['key_id']+('/reset' if reset else '')
    params=models.Params(action=action,version='2026-05-09',protocol='HTTPS',pathname=path,
        method='PUT' if reset else 'GET',auth_type='AK',body_type='json',req_body_type='json',style='ROA')
    body=client.Client(cfg).call_api(params,models.OpenApiRequest(),RuntimeOptions(autoretry=False))['body']
    item=body['apiKey']
    if item['apiKeyID']!=previous['key_id'] or item['teamID']!=previous['team_id']:
        raise ValueError('Team identity mismatch')
    return item['apiKeyValue'].strip().encode(),body['requestId']


def status(key):
    request=urllib.request.Request(API+'/templates',headers={'X-API-Key':key.decode()})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def rotate():
    if not __debug__:raise ValueError('Assertions required')
    if (LEDGER/'verified.json').exists():
        assert status(KEY.read_bytes().strip())==200
        return
    assert not KEY.is_symlink() and KEY.stat().st_mode&0o777==0o600
    previous=read(PRIOR)
    receipt=LEDGER/'receipt.json'
    backup=PRIVATE/'rotation.previous'
    if not receipt.exists():
        live=inventory_check()
        old=KEY.read_bytes().strip()
        current,identity=control('DescribeApiKey')
        assert hmac.compare_digest(old,current) and status(old)==200
        store_private(backup,old)
        save(receipt,dict(requested_at=now(),identity_request_id=identity,key_id=previous['key_id'],
                          team_id=previous['team_id'],inventory=live),True)
        fresh,request_id=control('ResetApiKey')
        save(LEDGER/'ack.json',dict(reset_request_id=request_id),True)
    else:
        # An interrupted reset must be reconciled by identity before any new mutation.
        fresh,_=control('DescribeApiKey')
    old=backup.read_bytes()
    current,observed=control('DescribeApiKey')
    assert hmac.compare_digest(fresh,current) and not hmac.compare_digest(old,fresh)
    assert KEY.read_bytes().strip() in (old,fresh)
    assert status(fresh)==200
    with tempfile.NamedTemporaryFile(dir=KEY.parent,delete=False) as out:
        out.write(fresh+b'\n')
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name,KEY)
    assert status(KEY.read_bytes().strip())==200
    # The data plane can continue accepting the previous value after reset.
    # Resume the same rotation even when the old key no longer permits inventory.
    import time
    history=LEDGER/'propagation.json'
    checks=read(history) if history.exists() else []
    for delay in (0,2,5,10,20,30,60,60,60,60,60,60):
        time.sleep(delay)
        before,after=status(old),status(fresh)
        checks.append(dict(observed_at=now(),old_status=before,new_status=after))
        save(history,checks)
        if (before,after)==(401,200):break
        if before not in (200,401,429,500,502,503,504) or after not in (200,401,429,500,502,503,504):
            raise RuntimeError('Unexpected rotation verification response')
    else:raise RuntimeError('Rotation propagation not confirmed; resume original receipt')
    save(LEDGER/'verified.json',dict(old_status=401,new_status=200,readback_request_id=observed,observed_at=now()),True)
    backup.unlink()


if __name__=='__main__':
    try:
        with locked('evaluation'),locked('import'),locked('run'),locked('docker-office'),locked('docker-automation'):
            rotate()
            save(G3/'final-inventory.json',inventory_check())
    except Exception as e:
        raise SystemExit(type(e).__name__) from None

