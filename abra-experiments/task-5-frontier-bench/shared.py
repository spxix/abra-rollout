"""G3 source verification, answer-only inputs and deterministic offline scores."""
import csv
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from probe import HERE,PRIVATE,ROOT,encoded,now,read,save,sha
from deep import G2,locked
from g1_sources import get,private_text,store_private
from fc_replay import restricted

G3=HERE/'g3'
HF='763a8366abf2a3605c381d53586d844dc60fa756'
REWARD='7b9a3c154ef9fb40215bb67934afc43e6799de16'
AUTO='4a8e1061254004d9dac807054eed33fad7d1ff14'
SRC=PRIVATE/'automationbench-src'
BATCHES={'office':('pilot','scale'),'automation':('pilot','scale')}


def blob(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()


def office_sources(folder):
    root=restricted(folder)
    base='https://huggingface.co'
    h={'Authorization':'Bearer '+private_text(ROOT/'.private/hf_token.key').strip()}
    meta=get(base+'/api/datasets/databricks/officeqa/revision/'+HF+'?blobs=true',h).json()
    assert meta['sha']==HF
    files=[x for x in meta['siblings'] if x['rfilename']=='officeqa_pro.csv' or
           (x['rfilename'].startswith('treasury_bulletins_parsed/transformed/') and x['rfilename'].endswith('.txt'))]
    assert len(files)==698
    def fetch(item):
        name=item['rfilename']
        path=root/('table.csv' if name.endswith('.csv') else 'corpus/'+Path(name).name)
        data=path.read_bytes() if path.exists() else get(base+'/datasets/databricks/officeqa/resolve/'+HF+'/'+quote(name)+'?download=true',h).content
        expected=(item.get('lfs') or {}).get('sha256')
        if len(data)!=item['size'] or (sha(data)!=expected if expected else blob(data)!=item['blobId']):
            raise ValueError('Office source changed')
        store_private(path,data)
        return name,sha(data)
    with ThreadPoolExecutor(6) as pool:
        hashes=dict(pool.map(fetch,files))
    tree=get('https://api.github.com/repos/databricks/officeqa/git/trees/'+REWARD).json()
    code=get('https://raw.githubusercontent.com/databricks/officeqa/'+REWARD+'/reward.py').content
    assert tree['sha']==REWARD and blob(code)==next(x['sha'] for x in tree['tree'] if x['path']=='reward.py')
    store_private(root/'reward.py',code)
    ids={}
    rows=csv.DictReader(io.StringIO((root/'table.csv').read_text(encoding='utf-8-sig')))
    for i,row in enumerate(rows,1):
        assert row['question'] and row['answer']
        cid='office-'+str(i)
        prompt=(row['question']+'\n\nSearch the read-only Treasury bulletins in /app/corpus/*.txt. '
                'Return the answer value alone on one line inside <FINAL_ANSWER>...</FINAL_ANSWER>.')
        data=encoded(dict(id=cid,uid=row['uid'],prompt=prompt,truth=row['answer']))
        store_private(root/'tasks'/(cid+'.json'),data)
        ids[cid]=sha(data)
    assert len(ids)==133
    return dict(tasks=ids,revision=HF,files=hashes,grader_revision=REWARD,grader_sha256=sha(code))


def office_grader(folder):
    path=restricted(folder)/'reward.py'
    assert sha(path.read_bytes())==read(folder/'sources.json')['grader_sha256']
    spec=importlib.util.spec_from_file_location('office_reward',path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    def grade(truth,answer):
        return tuple(int(module.score_answer(truth,answer,tolerance=t)) for t in (0.01,0.00))
    def failure(truth,answer):
        value,_=module.extract_final_answer_from_xml(answer)
        if not value.strip():return 'no_answer'
        valid,_=module._is_direct_answer_only(truth,value)
        return 'incorrect' if valid else 'direct_answer_rejected'
    grade.failure=failure
    return grade


def auto_command(script,args=(),data=b''):
    env=dict(os.environ,PYTHONPATH=str(SRC),PYTHONDONTWRITEBYTECODE='1',HF_DATASETS_OFFLINE='1',
             HF_HOME=str(PRIVATE/'hf-cache'),HF_HUB_OFFLINE='1',AUTOMATIONBENCH_STRICT_ASSERTIONS='1')
    result=subprocess.run([PRIVATE/'contract-venv/bin/python',HERE/script,*args],input=data,env=env,
                          cwd=PRIVATE,capture_output=True,timeout=1800)
    if result.returncode:
        raise RuntimeError('Offline publisher check failed')
    return result.stdout


def automation_sources(folder):
    tree=get('https://api.github.com/repos/zapier/AutomationBench/git/trees/'+AUTO+'?recursive=1').json()
    assert tree['sha']==AUTO and not tree['truncated']
    expected={v['path']:v['sha'] for v in tree['tree'] if v['type']=='blob' and
              (v['path'].startswith('automationbench/') or v['path'] in ('pyproject.toml','README.md'))}
    for name,oid in expected.items():
        path=SRC/name
        assert not path.is_symlink() and blob(path.read_bytes())==oid
    assert all(str(p.relative_to(SRC)) in expected for p in (SRC/'automationbench').rglob('*.py'))
    ids={}
    for line in auto_command('automation_offline.py',['freeze']).splitlines():
        row=json.loads(line)
        cid=row['id']
        assert cid not in ids and cid.replace('-','').isalnum()
        store_private(restricted(folder)/'tasks'/(cid+'.json'),line)
        ids[cid]=sha(line)
    assert len(ids)==600 and next(iter(ids)).startswith('sales-')
    return dict(tasks=ids,revision=AUTO,git_blobs=expected)


def prepare_sources(folder):
    path=folder/'sources.json'
    if not path.exists():
        data=office_sources(folder) if folder.name=='office' else automation_sources(folder)
        data['order']=list(data['tasks'])
        save(path,data,True)


def freeze(folder):
    prepare_sources(folder)
    if folder.name=='office':
        grade=office_grader(folder)
        values=[grade('100',x) for x in ('<FINAL_ANSWER>100.5</FINAL_ANSWER>',
                '<FINAL_ANSWER>100\n100</FINAL_ANSWER>','<FINAL_ANSWER>100</FINAL_ANSWER>')]
        assert values==[(1,0),(0,0),(1,1)]
        proof=dict(tolerances=[0.01,0],scores=values)
    else:
        auto_command('check_automation.py')
        proof=dict(hr_5059_allow_deny=True,toolset='api',tools=['api_search','api_fetch','base64_encode'])
        save(folder/'rubric-controls.json',json.loads(auto_command('automation_offline.py',['calibrate'])),True)
    save(folder/'calibration.json',dict(passed=True,**proof),True)


def task(folder,cid):
    path=restricted(folder)/'tasks'/(cid+'.json')
    assert sha(path.read_bytes())==read(folder/'sources.json')['tasks'][cid]
    return read(path)


def selection(folder,name):
    ids=read(folder/'sources.json')['order']
    if name=='pilot':return ids[:1]
    if name!='scale':raise ValueError('Unknown batch')
    return ids[1:]


def cases(folder,batch,tid,selected=None):
    assert read(folder/'guest.json')['template_id']==tid and read(folder/'calibration.json')['passed']
    for prev in BATCHES[folder.name][:BATCHES[folder.name].index(batch.name)]:
        assert read(folder/prev/'verified.json')['passed']
    return case_rows(folder,tid,selection(folder,batch.name),selected),1 if batch.name=='pilot' else 128,4800


def case_rows(folder,tid,ids,selected=None):
    rows=[]
    for cid in ids:
        if selected is not None and cid not in selected:continue
        row=task(folder,cid)
        data={'instruction.md':row['prompt'].encode()}
        opts=dict(artifact_mode='final_message',timeout_sec=3600,tools=['read','bash','edit','write'])
        if folder.name=='automation':
            opts.update(max_steps=50,tools=[],tool_profile='automationbench_api')
            def reject_assertions(obj):
                if isinstance(obj,dict):
                    if 'assertions' in obj:raise ValueError('Verifier data in answer input')
                    for value in obj.values():reject_assertions(value)
                elif isinstance(obj,list):
                    for value in obj:reject_assertions(value)
            reject_assertions(row['initial'])
            assert set(row['initial'])=={'initial_state','allowed_services'}
            data.update({'system_prompt.md':row['system'].encode(),'initial_state.json':encoded(row['initial'])})
        rows.append((cid,tid,(opts,data)))
    return rows


def grade_batch(folder,batch,answers):
    import time
    from operations import event
    started=time.monotonic()
    rows=[]
    if folder.name=='office':
        grade=office_grader(folder)
        for item in answers:
            data=(restricted(batch)/item['id']/'answer.txt').read_bytes()
            assert sha(data)==item['files']['answer.txt']
            truth=task(folder,item['id'])['truth']
            main,exact=(0,0) if item['length'] or not data.strip() else grade(truth,data.decode())
            reason='length' if item['length'] else 'correct' if main else grade.failure(truth,data.decode())
            rows.append(dict(**item,score=main,exact=exact,reason=reason))
    else:
        requests=[]
        for item in answers:
            cid=item['id']
            task(folder,cid)
            path=restricted(batch)/cid/'world_state.json'
            assert sha(path.read_bytes())==item['files']['world_state.json']
            requests.append(json.dumps([str(restricted(folder)/'tasks'/(cid+'.json')),str(path)]))
        scores=auto_command('automation_offline.py',['score'],('\n'.join(requests)+'\n').encode())
        for item,line in zip(answers,scores.splitlines(),strict=True):
            result=json.loads(line)
            score=0 if item['length'] else result['score']
            rows.append(dict(**item,score=score,partial=result['partial'],reason='length' if item['length'] else 'correct' if score else 'assertions_failed'))
    event('offline_grade',benchmark=folder.name,phase=batch.name,count=len(rows),
          elapsed_ms=round(1000*(time.monotonic()-started)))
    return rows


def execute():
    from frontier import prepare,run_batch,verify
    from templates import retire
    from shared_image import publish,guest_check,release_base
    folders=[G3/name for name in BATCHES]
    for folder in folders:
        with locked('prepare-'+folder.name,wait=True):
            freeze(folder)
            with locked('docker-'+folder.name,wait=True):
                publish(folder)
            with locked("base",wait=True):release_base()
        if prepare(folder)=='ready':
            guest_check(folder)
            batch=folder/'pilot'
            if not (batch/'verified.json').exists():
                verify(batch,grade_batch(folder,batch,run_batch(folder,batch)),selection(folder,'pilot'))
    from recovery import reconcile_many
    pairs=[(f,f/'scale') for f in folders if not (f/'scale/verified.json').exists()]
    answers=reconcile_many(pairs) if pairs else {}
    for folder in folders:
        if read(folder/'templates.json')['status']=='retired':continue
        results=read(folder/'pilot/results.json')
        for name in BATCHES[folder.name][1:]:
            batch=folder/name
            if not (batch/'verified.json').exists():
                verify(batch,grade_batch(folder,batch,answers[batch]),selection(folder,name))
            results.extend(read(batch/'results.json'))
        verify(folder,results,read(folder/'sources.json')['order'])
        retire(folder)
    save(G3/'gate.json',dict(passed=True,verified={f.name:read(f/'verified.json') for f in folders}),True)

