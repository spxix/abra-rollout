"""Shanghai FC template ownership, immutable originals and batch retirement."""
import base64
import inspect
import json
import re
import shlex
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from e2b import Template
from e2b.template.types import BuildInfo

import probe
from cloud import capture_layer, image_metadata, live_tag, require_preserved as verify_ledger
from deep import G2, REPO, approved, retained, tags
from probe import HERE, active_runs, encoded, now, read, save, sha
from runtime import PROTECTED, ssh
from sync_and_build import (ACR, REGISTRY, REMOTE_PUSH, fc, fc_build_tag, fc_options)
from fc_inventory import inventory,live_sandboxes,private_owned_template


def gone(sid):
    if not re.fullmatch('[a-zA-Z0-9-]+', sid):
        raise ValueError('Invalid sandbox identity')
    for delay in (0, 1, 2, 4, 8, 16, 20, 30, 45):
        time.sleep(delay)
        try:
            fc('GET', '/sandboxes/' + sid)
        except RuntimeError as error:
            if str(error) == 'FC GET HTTP 404':
                return 404
            if str(error) in ('FC GET HTTP 429','FC GET HTTP 503'):
                continue
            raise
    raise RuntimeError('Sandbox still present: ' + sid)


def scope(folder):
    if folder.parent in (G2,G2/'formal') and folder.name in ('pilot','scale'):
        if folder.parent==G2/'formal':
            from recovery import schedule_policy
            schedule_policy()
            assert read(G2/'scale/templates.json')['status']=='transferred'
            verify_transfer()
        keep = retained()
        if folder.name=='pilot':
            cid=approved()[0]
            if read(G2/'import/progress.json')['verified'].get(cid)!=keep[cid]:
                raise ValueError('Pilot original unverified')
        elif read(G2/'import/verified.json')['verified']!=keep:
            raise ValueError('Incomplete import')
        if folder.name == 'scale':
            if read(folder.parent / 'pilot/templates.json')['status'] != 'retired' or not read(folder.parent / 'pilot/verified.json')['passed']:
                raise ValueError('Pilot not settled')
            return REPO, keep, list(approved()[1:])
        return REPO, keep, [approved()[0]]
    for name, repo in [('office', 'officeqa-pro-v1'), ('automation', 'automation-bench-v1.0.6')]:
        if folder == HERE / 'g3' / name:
            if not read(G2 / 'gate.json')['passed']:
                raise ValueError('G2 incomplete')
            image = read(folder / 'image.json')
            return 'spx-sandbox/' + repo, {image['tag']: image['digest']}, [image['tag']]
    raise ValueError('Unrecognized batch')


def remote_metadata(repo, digest, auth):
    code = inspect.getsource(image_metadata) + '\nimage_metadata()'
    data = dict(registry=REGISTRY, ref=f'{REGISTRY}/{repo}@{digest}', user=auth[0], token=auth[1])
    return json.loads(ssh('python3 -c ' + shlex.quote(code), encoded(data), timeout=150))


def push_capture(repo, digest, tag, layer, auth):
    data = dict(src=f'{REGISTRY}/{repo}@{digest}', dst=f'{REGISTRY}/{repo}:{tag}',
                registry=REGISTRY, user=auth[0], token=auth[1], layer=base64.b64encode(layer).decode())
    result = json.loads(ssh('python3 -c ' + shlex.quote(REMOTE_PUSH), encoded(data), timeout=900))
    if result['crane_exit']:
        raise RuntimeError('Capture layer publication failed')


def await_digest(acr, rid, tag):
    for delay in (0, 1, 2, 4, 8, 16, 30, 30):
        time.sleep(delay)
        value = live_tag(acr, rid, tag)
        if value['code'] == 'success':
            return value['digest']
    raise RuntimeError('Missing ACR tag ' + tag)


def protected(folder):
    ids=set(PROTECTED)
    if folder==G2/'formal/pilot':
        ids.update(r['template_id'] for r in read(G2/'formal/scale/templates.json')['items'])
    if folder.parent==HERE/'g3':
        for name in ('office','automation'):
            peer=folder.parent/name
            path=peer/'templates.json'
            if peer!=folder and path.exists():
                m=read(path)
                if m['status']=='retired':continue
                if m['status']!='ready':raise ValueError('Peer template unsettled')
                ids.update(r['template_id'] for r in m['items'])
    return ids


def identity(m):
    keys=('instance_id','template_id','build_id','template_alias','source_digest','tag',
          'derived_digest','fc_build_tag','fc_build_digest','repo_id','batch_id')
    return sha(encoded([dict((k,row[k]) for k in keys) for row in m['items']]))


def verify_transfer():
    old=read(G2/'scale/templates.json')
    new=read(G2/'formal/scale/templates.json')
    proof=read(G2/'scale/transfer.json')
    assert old['status']=='transferred' and old['successor']=='formal/scale'
    assert old['batch_id']==new['batch_id']==proof['batch_id']
    assert identity(old)==identity(new)==proof['identity_sha256']
    assert old['original_digests']==new['original_digests']==retained()
    assert proof['engineering_sha256']==sha((G2/'scale/engineering.json').read_bytes())


def transferred_tags(folder,live,current):
    if folder!=G2/'formal/pilot':return {}
    verify_transfer()
    m=read(G2/'formal/scale/templates.json')
    assert m['status']=='ready'
    expected={}
    for row in m['items']:
        obj=live[row['template_id']]
        assert not obj['public'] and obj['build_id']==row['build_id'] and row['template_alias'] in obj['aliases']
        for key,digest in [('tag','derived_digest'),('fc_build_tag','fc_build_digest')]:
            tag=row[key]
            assert tag not in expected and tag not in m['original_digests'] and current[tag]==row[digest]
            expected[tag]=row[digest]
    return expected


def transfer():
    from recovery import schedule_policy
    from abra_creation import validate_controls
    schedule_policy()
    validate_controls()
    folder=G2/'scale'
    old=folder/'templates.json'
    new=G2/'formal/scale/templates.json'
    m=read(old)
    if new.exists():
        verify_transfer()
        return
    proof=read(folder/'engineering.json')
    assert proof['sealed'] and proof['results_sha256']==sha((folder/'results.json').read_bytes())
    assert all(read(p).get('termination_http')==404 for p in folder.rglob('sandbox.json'))
    assert m['status'] in ('ready','transferred') and m['requested_instances']==list(approved()[1:])
    acr=ACR()
    assert acr.repository(repo=REPO)==m['repo_id']
    current=tags(acr,m['repo_id'])
    live=inventory()
    originals=retained()
    assert m['original_digests']==originals and len(originals)==len(approved())
    assert set(live)==set(PROTECTED)|{r['template_id'] for r in m['items']}
    assert set(current)==set(originals)|{r[k] for r in m['items'] for k in ('tag','fc_build_tag')}
    require_preserved(m,m['batch_id'],live,originals,
                      lambda tag:dict(code='success',digest=current[tag]),active_runs(),live_sandboxes(),[])
    receipt=folder/'transfer.json'
    if not receipt.exists():
        save(receipt,dict(batch_id=m['batch_id'],identity_sha256=identity(m),verified_at=now(),
             engineering_sha256=sha((folder/'engineering.json').read_bytes()),owner='formal/scale'),True)
    assert read(receipt)['identity_sha256']==identity(m)
    # Disable the old owner first. After interruption only this entry can resume.
    m.update(status='transferred',successor='formal/scale')
    save(old,m)
    m.pop('successor')
    m.update(status='ready',transferred_at=read(receipt)['verified_at'])
    save(new,m,True)
    verify_transfer()


def original_snapshot(folder,live,keep,minimum):
    subset={k:v for k,v in live.items() if k in keep}
    if folder==G2/'pilot':
        required=set(minimum)|set(read(G2/'import/progress.json')['verified'])
        # A transfer may finish between the list and the progress checkpoint.
        missing=required-set(subset)
        if missing:
            acr=ACR()
            rid=acr.repository(repo=REPO)
            for k in missing:subset[k]=live_tag(acr,rid,k).get('digest')
        if any(keep.get(k)!=v for k,v in subset.items()) or not required<=set(subset):
            raise ValueError('Missing or changed retained original')
    elif subset!=keep:
        raise ValueError('Original inventory changed')
    return subset


def image_batch(m,cid):
    ids=m['requested_instances']
    if len(ids)==1:return m['batch_id']
    return m['batch_id']+'-'+str(ids.index(cid)+1)


def require_preserved(m,expected,live,original,get_tag,runs,sandboxes,pending):
    rows=m['items']
    ids=m['requested_instances']
    if (not rows or m['batch_id']!=expected or len(rows)!=len(ids)
        or {r['instance_id'] for r in rows}!=set(ids)
        or len({r['template_id'] for r in rows})!=len(rows)):
        raise ValueError('Incomplete or duplicate batch')
    names=[r[k] for r in rows for k in ('tag','fc_build_tag')]
    if len(set(names))!=len(names) or set(names)&set(m['original_digests']):
        raise ValueError('Tag ownership collision')
    # Validate all retained tags once, then apply the original Task-4 contract
    # to each distinct image publication. No deletion occurs inside these checks.
    for name,digest in original.items():
        if get_tag(name)!=dict(code='success',digest=digest):
            raise ValueError('Original changed')
    for row in rows:
        cid=row['instance_id']
        key=image_batch(m,cid)
        part=dict(m,batch_id=key,items=[row],requested_instances=[cid])
        verify_ledger(part,key,live,{cid:original[cid]},get_tag,runs,sandboxes,pending)


def outstanding(folder,peers):
    runs,boxes=active_runs(),live_sandboxes()
    return peers.references(folder,runs,boxes) if peers else (runs,boxes)


def build(folder,peers=None):
    repo, originals, selected = peers.scope(folder) if peers else scope(folder)
    acr = ACR()
    rid = acr.repository(repo=repo)
    path = folder / 'templates.json'
    if not path.exists():
        before = inventory()
        actual=tags(acr,rid)
        snapshot=original_snapshot(folder,actual,originals,selected)
        reserved=transferred_tags(folder,before,actual)
        if any(outstanding(folder,peers)) or set(before)!=(peers.protected(folder) if peers else protected(folder)) or set(actual)!=set(snapshot)|set(reserved):
            raise ValueError('Unexpected starting inventory')
        manifest = dict(batch_id='f5-' + uuid.uuid4().hex[:12], repo_id=rid, repo=repo,
                        requested_instances=selected, pre_existing_tids=sorted(before),
                        pre_existing_tags=sorted(snapshot), protected_tags=reserved, original_digests=originals,
                        started_at=now(), status='preparing', items=[])
        save(path, manifest, True)
    m = read(path)
    if (m['repo_id'], m['original_digests'], m['requested_instances']) != (rid, originals, selected):
        raise ValueError('Frozen batch identity changed')
    if m['status'] != 'preparing':
        raise ValueError('Existing batch status: ' + m['status'])
    batch = m['batch_id']
    guard = threading.Lock()
    rows = {r['instance_id']:r for r in m['items']}

    def update(row, **fields):
        with guard:
            row.update(fields)
            rows[row['instance_id']] = row
            m['items'] = [rows[k] for k in selected if k in rows]
            save(path, m)

    def prepare(cid):
        if rows.get(cid,{}).get('fc_build_digest'):
            # The complete live inventory and every digest are checked below.
            return
        client = ACR()
        digest = originals[cid]
        publication=image_batch(m,cid)
        tag = 'v2r1-' + digest[7:19] + '-' + publication
        auth = client.token()
        src = remote_metadata(repo, digest, auth)
        cwd, layer = capture_layer(src['config'])
        if len(layer) != 10240:
            raise ValueError('Unexpected capture layer size')
        row = rows.get(cid)
        if row is None:
            prior = live_tag(client, rid, tag)
            if prior['code'] != 'IMAGE_NOT_EXIST':
                raise ValueError('Existing derived tag')
            row = dict(batch_id=publication, repo_id=rid, instance_id=cid, source_digest=digest, tag=tag,
                       cwd=cwd, tag_before=prior, layer_sha256=sha(layer), template_alias='abra-' + uuid.uuid4().hex[:24])
            update(row, push_requested_at=now())
        if (row['tag'], row['layer_sha256'], row['source_digest']) != (tag, sha(layer), digest):
            raise ValueError('Changed batch image')
        if live_tag(client, rid, tag)['code'] == 'IMAGE_NOT_EXIST':
            if row.get('derived_digest'):
                raise ValueError('Derived tag disappeared')
            push_capture(repo, digest, tag, layer, auth)
        derived = await_digest(client, rid, tag)
        details = remote_metadata(repo, derived, auth)
        if (details['layers'][:-1] != src['layers'] or details['last_diff_id'] != 'sha256:' + sha(layer)
                or derived != row.get('derived_digest', derived)):
            raise ValueError('Unexpected derived image')
        update(row, derived_digest=derived)
        opts = fc_options()
        alias = row['template_alias']
        if not row.get('template_requested_at'):
            template = Template().from_image(f'{REGISTRY}/{repo}@{derived}', username=auth[0], password=auth[1])
            update(row, template_requested_at=now())
            info = Template.build_in_background(template, name=alias, cpu_count=2, memory_mb=8192, **opts)
            update(row, template_id=info.template_id, build_id=info.build_id, fc_build_tag=fc_build_tag(info.build_id))
        else:
            if not row.get('template_id'):
                match, = [(tid, v['build_id']) for tid,v in inventory().items() if alias in v['aliases']]
                update(row, template_id=match[0], build_id=match[1], fc_build_tag=fc_build_tag(match[1]))
            info = BuildInfo(row['template_id'], row['build_id'], alias, alias)
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            status = Template.get_build_status(info, **opts).status.value
            if status == 'ready':
                break
            if status == 'error':
                raise RuntimeError('Template build failed for ' + cid)
            time.sleep(5)
        else:
            raise RuntimeError('Template build deadline for ' + cid)
        auto = row['fc_build_tag']
        if not auto or auto in originals:
            raise ValueError('Unexpected FC writeback tag')
        update(row, private_confirmed_at=private_owned_template(row, dict(m,batch_id=publication)), fc_build_digest=await_digest(client, rid, auto))
        print('template ready', cid, flush=True)

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(prepare, selected))
    snapshot=original_snapshot(folder,tags(acr,rid),originals,m["pre_existing_tags"])
    require_preserved(m, batch, inventory(), snapshot, lambda name: live_tag(acr, rid, name),
                      *outstanding(folder,peers), [])
    m.update(status='ready', ready_at=now())
    save(path, m)


def retire(folder,peers=None):
    from operations import event
    began=time.monotonic()
    if folder==G2/'scale':
        raise ValueError('Engineering ledger cannot delete transferred resources')
    repo, keep, selected = peers.scope(folder) if peers else scope(folder)
    path = folder / 'templates.json'
    m = read(path)
    proof = read(folder / 'verified.json')
    if (not proof['passed'] or proof['batch_id'] != m['batch_id'] or proof['pending_retries']
            or proof['results_sha256'] != sha((folder / 'results.json').read_bytes())
            or m['requested_instances'] != selected or m['original_digests'] != keep
            or m['status'] not in ('ready', 'retiring')):
        raise ValueError('Unsettled batch')
    for receipt in folder.rglob('sandbox.json'):
        if read(receipt).get('termination_http') != 404:
            raise ValueError('Unconfirmed sandbox shutdown')
    results=read(folder/'results.json')
    expected=peers.ids[folder.name] if peers else selected if folder.parent in (G2,G2/"formal") else read(folder/'sources.json')['order']
    if len(results)!=len(expected) or {r['id'] for r in results}!=set(expected):
        raise ValueError('Incomplete final coverage')
    if any(r.get('score') not in (0,1) for r in results):
        raise ValueError('Unscored result')
    if any(r.get('termination_http') != 404 for r in results):
        raise ValueError('Unconfirmed answer sandbox')
    acr = ACR()
    rid = acr.repository(repo=repo)
    if rid != m['repo_id']:
        raise ValueError('Repository identity changed')
    live = inventory()
    current = tags(acr, rid)
    # After an interrupted retirement, only a previously journaled deletion
    # may account for a missing object. Validate the entire original ledger again.
    snapshot=original_snapshot(folder,current,keep,m['pre_existing_tags'])
    current.update(snapshot)
    expected_tags=dict(snapshot)
    reserved=transferred_tags(folder,live,current)
    if reserved!=m.get('protected_tags',{}):raise ValueError('Protected tag snapshot changed')
    expected_tags.update(reserved)
    expected_ids=(peers.protected(folder) if peers else protected(folder))
    for row in m['items']:
        tid = row['template_id']
        expected_ids.add(tid)
        if tid not in live and row.get('delete_requested_at') and m['status'] == 'retiring':
            live[tid] = dict(public=False, aliases=[row['template_alias']], build_id=row['build_id'])
            row['template_deleted'] = True
        elif row.get('template_deleted'):
            raise ValueError('Deleted template reappeared')
        for key, digest in [('tag','derived_digest'), ('fc_build_tag','fc_build_digest')]:
            name = row[key]
            if name in keep or name in reserved:raise ValueError('Retained namespace protected')
            expected_tags[name] = row[digest]
            if name not in current and name in row.get('delete_requested_tags', []) and m['status'] == 'retiring':
                current[name] = row[digest]
                if name not in row.setdefault('deleted_tags', []):
                    row['deleted_tags'].append(name)
            elif name in row.get('deleted_tags', []):
                raise ValueError('Deleted tag reappeared')
    if set(live) != expected_ids or current != expected_tags:
        raise ValueError('Inventory differs from complete batch ledger')
    if any(r['template_id'] in (peers.protected(folder) if peers else protected(folder))|set(m['pre_existing_tids']) for r in m['items']):
        raise ValueError('Protected template')
    ownership=dict(m,pre_existing_tids=sorted((peers.protected(folder) if peers else protected(folder))))
    require_preserved(ownership, proof['batch_id'], live, snapshot,
                      lambda tag: dict(code='success', digest=current[tag]), *outstanding(folder,peers), [])
    m['status'] = 'retiring'
    save(path, m)
    for row in m['items']:
        if not row.get('template_deleted'):
            row['delete_requested_at'] = now()
            save(path, m)
            if fc('DELETE', '/templates/' + row['template_id']) not in (200,204):
                raise RuntimeError('Template deletion not acknowledged')
            row['template_deleted'] = True
            save(path, m)
        for tag in (row['tag'], row['fc_build_tag']):
            if tag in row.get('deleted_tags', []):
                continue
            if live_tag(acr, rid, tag).get('digest') != expected_tags[tag]:
                raise ValueError('Tag changed during cleanup')
            row.setdefault('delete_requested_tags', []).append(tag)
            save(path, m)
            if acr.call('delete_repo_tag', repo_id=rid, tag=tag).code != 'success':
                raise RuntimeError('Tag deletion not acknowledged')
            row.setdefault('deleted_tags', []).append(tag)
            save(path, m)
    after=tags(acr,rid)
    original_snapshot(folder,after,keep,snapshot)
    remaining=inventory()
    if (set(remaining)!=(peers.protected(folder) if peers else protected(folder)) or transferred_tags(folder,remaining,after)!=reserved
        or set(after)-set(keep)!=set(reserved) or any(outstanding(folder,peers))):
        raise ValueError('Post-cleanup inventory mismatch')
    m.update(status='retired', retired_at=now())
    save(path, m)
    event('cleanup',batch=m['batch_id'],templates=len(m['items']),tags=2*len(m['items']),
          elapsed_ms=round(1000*(time.monotonic()-began)),verified=True)
