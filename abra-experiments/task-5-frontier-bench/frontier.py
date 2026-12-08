"""Resume one authorized stage under the experiment lock. Print only safe diagnostics."""
import argparse
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from probe import HERE, PRIVATE, abra_json, account, now, read, save, sha
from deep import FORMAL, RELEASE, G2, approved, locked, retained
from fc_replay import calibrate, replay, restricted
from fc_run import collect, submit
from templates import build, retire, PROTECTED
from inventory import get_inventory


def run_batch(folder,batch):
    if batch.name=='pilot':
        rid=submit(folder,batch)
        print('Tracking',rid,flush=True)
    from recovery import reconcile
    return reconcile(folder,batch)


def grade_deep(folder,item):
    cid=item['id']
    patch=(restricted(folder)/cid/'model.patch').read_bytes()
    if sha(patch)!=item['files']['model.patch']:
        raise ValueError('Patch digest mismatch')
    root=folder/'replays'/cid
    result=replay(root,item['template_id'],cid,patch,item['base_sha'])
    if folder.parent==FORMAL and item['image_path_sha256']!=result['image_path_sha256']:
        raise ValueError('Answer and verifier image PATH differ')
    reason=('length' if item['length'] else
            ('empty_patch_diagnostic_unavailable' if 'worktree.patch' not in item['files'] else 'empty_patch' if item['files']['worktree.patch']==sha(b'') else 'uncommitted_worktree_only') if not patch else
            'apply_failed' if result['apply_failed'] else 'correct' if result['reward'] else 'tests_failed')
    return dict(**item,score=int(reason=='correct'),reason=reason,verifier=result['reward'],
                partial=result['partial'],replay_sandbox_id=result['sandbox_id'],replay_retries=result['attempt'])


def verify(folder,results,expected):
    if len(results)!=len(expected) or {r['id'] for r in results}!=set(expected):
        raise ValueError('Coverage mismatch')
    if any(r['termination_http']!=404 or r['score'] not in (0,1) for r in results):
        raise ValueError('Unsettled results')
    if len({r['sandbox_id'] for r in results})!=len(results):
        raise ValueError('Shared answer instance')
    if any(read(p).get('termination_http')!=404 for p in folder.rglob('sandbox.json')):
        raise ValueError('Unsettled verifier')
    owner=folder.parent if folder.parent.parent==HERE/'g3' else folder
    batch_id=read(owner/'templates.json')['batch_id']
    save(folder/'results.json',results,True)
    save(folder/'verified.json',dict(passed=True,batch_id=batch_id,
         pending_retries=[],count=len(results),correct=sum(r['score'] for r in results),
         results_sha256=sha((folder/'results.json').read_bytes())),True)
    if folder.name in ('pilot','scale'):
        from operations import event
        for row in results:
            event('case_final',batch=batch_id,id=row['id'],run_id=row.get('run_id'),score=row['score'],
                  reason=row.get('reason'),termination_http=row['termination_http'],
                  outer_retries=row.get('outer_retries',0),grade_replays=row.get('replay_retries',0))


def prepare(folder):
    path=folder/'templates.json'
    if not path.exists() or read(path)['status']=='preparing':
        build(folder)
    return read(path)['status']


def deep_stage(name):
    folder=FORMAL/name
    status=prepare(folder)
    if status=='retired':
        return
    if not (folder/'verified.json').exists():
        if name=='pilot':
            calibrate()
        answers=run_batch(folder,folder)
        with locked('replay',wait=True), locked('replay-fill',wait=True), ThreadPoolExecutor(25) as pool:
            results=list(pool.map(lambda item:grade_deep(folder,item),answers))
        verify(folder,results,approved()[:1] if name=='pilot' else approved()[1:])
    if name=='scale':
        from recovery import schedule_policy
        schedule_policy()
        for receipt in (G2/'creation-probes').glob('*/receipt.json'):
            summary=read(receipt.parent/'summary.json')
            assert summary['confirmed_404']==summary['success']==len(read(receipt)['templates'])
            for request in (receipt.parent/'requests').glob('*.json'):
                assert read(request)['termination_http']==404
    retire(folder)


def archive_engineering():
    from recovery import records,status,profile,archive
    folder=G2/'scale'
    if read(folder/'templates.json')['status']=='retired':return
    if not (folder/'verified.json').exists():
        latest={}
        counts={}
        for record in records(folder):
            done,rows=status(record)
            if not done:raise ValueError('Engineering Run still active')
            profile(record)
            for cid,row in rows.items():
                if cid in latest:
                    prior=latest[cid][0]['run_id']
                    proof=read(folder/'failures'/prior/(cid+'.json'))
                    assert proof['model_calls']==0 and not proof['answer_artifact']
                latest[cid]=(record,row)
                counts[cid]=counts.get(cid,0)+1
        assert set(latest)==set(approved()[1:])
        answers=[dict(**archive(folder,*latest[cid]),outer_retries=counts[cid]-1) for cid in approved()[1:]]
        with locked('replay-fill',wait=True),ThreadPoolExecutor(25) as pool:
            results=list(pool.map(lambda item:grade_deep(folder,item),answers))
        verify(folder,results,approved()[1:])
    save(folder/'engineering.json',dict(sealed=True,formal=False,
         results_sha256=sha((folder/'results.json').read_bytes()),
         pilot_sha256=sha((G2/'pilot/results.json').read_bytes())),True)


def seal_engineering():
    from recovery import schedule_policy
    from templates import transfer
    schedule_policy()
    archive_engineering()
    transfer()


def gate():
    if (G2/'gate.json').exists():
        return
    results=[]
    runs=[]
    for name in ('pilot','scale'):
        folder=FORMAL/name
        if read(folder/'templates.json')['status']!='retired' or not read(folder/'verified.json')['passed']:
            raise ValueError('Batch incomplete')
        results.extend(read(folder/'results.json'))
        from recovery import records
        for r in records(folder):
            assert r['commit']==read(RELEASE/'receipt.json')['commit'] and r['image']==read(RELEASE/'verified.json')['image']
            runs.append(r['run_id'])
    assert {r['run_id'] for r in results}<=set(runs)
    if len(results)!=len(approved()) or {x['id'] for x in results}!=set(approved()):
        raise ValueError('G2 coverage')
    live=get_inventory()
    before=read(G2/'resume.json')
    keep=live['acr']['deep-swe-v1.1']
    for name,repo in [('office','officeqa-pro-v1'),('automation','automation-bench-v1.0.6')]:
        path=HERE/'g3'/name/'image.json'
        if path.exists():
            image=read(path)
            actual=live['acr'][repo]
            assert actual['private'] and actual['immutable'] and actual['tags']=={image['tag']:image['digest']}
            before['acr'][repo]=actual
        elif (path.parent/'publication/receipt.json').exists():
            # Independent image publication can be underway at the G2 boundary.
            actual=live['acr'][repo]
            assert not actual['exists'] or (actual['private'] and actual['immutable'] and set(actual['tags'])<={'original'})
            before['acr'][repo]=actual
    if (live['active_runs'] or live['fc_sandboxes'] or live['fc_templates']!=before['fc_templates']
        or not set(before['docker_images'])<=set(live['docker_images']) or not keep['private'] or not keep['immutable']
        or keep['tags']!=retained() or any(v!=before['acr'][k] for k,v in live['acr'].items() if k!='deep-swe-v1.1')):
        raise ValueError('G2 inventory mismatch')
    skipped=read(G2/'scope.json')['skipped']
    save(G2/'results.json',results+skipped,True)
    save(G2/'gate.json',dict(passed=True,commit=read(RELEASE/'receipt.json')['commit'],image=read(RELEASE/'verified.json')['image'],scope='full 113',evaluated=len(results),denominator=113,
         correct=sum(x['score'] for x in results),excluded=skipped,run_ids=runs,inventory=live,
         results_sha256=sha((G2/'results.json').read_bytes())),True)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',choices=['inventory','seal-engineering','pilot','scale','g2','g3','replay-ready','prepare-office','prepare-automation','image-office','image-automation'])
    stage=p.parse_args().stage
    if stage=='replay-ready':
        from recovery import replay_ready
        with locked('replay-fill'):
            account()
            replay_ready()
        return
    if stage.startswith('image-'):
        from shared import G3,freeze
        from shared_image import publish,release_base
        name=stage.removeprefix('image-')
        with locked('prepare-'+name):
            freeze(G3/name)
            with locked('docker-'+name,wait=True):
                publish(G3/name)
            with locked("base",wait=True):release_base()
        return
    if stage.startswith('prepare-'):
        from shared import G3,prepare_sources
        with locked(stage):
            prepare_sources(G3/stage.removeprefix('prepare-'))
        return
    with locked("evaluation"):
        account()
        if stage=='inventory':
            live=get_inventory()
            print(live['observed_at'],len(live['active_runs']),len(live['fc_sandboxes']),len(live['fc_templates']),
                  {k:len(v.get('tags',{})) for k,v in live['acr'].items()})
        elif stage=='seal-engineering':seal_engineering()
        elif stage=='g3':
            if not read(G2/'gate.json')['passed']:
                raise ValueError('G2 incomplete')
            from shared import execute
            execute()
        else:
            if stage in ('pilot','g2'):
                deep_stage('pilot')
            if stage in ('scale','g2'):
                deep_stage('scale')
                gate()
    print(stage,'complete',flush=True)


if __name__=='__main__':
    try:
        main()
    except Exception as error:
        print(type(error).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(error.__traceback__)],file=sys.stderr)
        sys.exit(1)

