"""Freeze closed-book inputs and submit the six-case pilot or the verified remainder."""
import argparse
import base64
import csv
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import yaml
from g1_judge import aa_template, literal
from g1_sources import HF, store_private
from probe import (HERE, INPUT, MODEL, PRIVATE, ROOT, SERVICE, abra_json, account, active_runs, encoded,
                   image_identity, model_config, now, read, save, sha)

G1 = HERE/'g1'
FROZEN = HERE/'g0/ci-retry'
MATH = ['arxiv','arxiv_june','apex']
BATCHES = ['pilot','math','aa','hle-1','hle-2','hle-3','hle-4']
MATH_CONFIG = dict(zip(MATH,['all.yaml','june.yaml','apex_2025.yaml']))


def arrow():
    # Use the installed, pinned Task-2 MathArena environment.
    lib=Path.home()/'.cache/abra-leaderboard-official/venv/lib'
    sys.path.append(str(next(lib.glob('python*/site-packages'))))
    import pyarrow.parquet as pq
    return pq


def freeze():
    marker=G1/'manifest.json'
    if marker.exists(): return read(marker)
    pq=arrow()
    limits=dict(arxiv=103,arxiv_june=48,apex=12,hle_diamond=1000,aa=300)
    src=read(G1/'sources.json')
    manifest=[]; refs={}; pilot=[]; hle_plain=None;hle_wide=None
    for b in limits:
        p=PRIVATE/b/Path(HF[b][2]).name
        assert sha(p.read_bytes())==src[b][0]['sha256']
        if b=='aa':
            with p.open(encoding='utf-8-sig',newline='') as stream: rows=list(csv.DictReader(stream))
        else:
            columns=['id','question','answer','image','partition','answer_type','category'] if b=='hle_diamond' else ['problem','answer','problem_idx']
            rows=pq.read_table(p,columns=columns).to_pylist()
        assert len(rows)==limits[b]
        for n,row in enumerate(rows,1):
            cid=f'{b.replace("_","-")}-{n:04d}'
            case_dir=PRIVATE/b/'cases'/cid
            files={}; system=None; dimensions=None; images=[]
            meta={}
            if b in MATH:
                cfg=yaml.safe_load((PRIVATE/'math_templates'/MATH_CONFIG[b]).read_text())
                question=(cfg['instruction']+'\n\n{problem}').format(problem=row['problem']); assert r'\boxed{}' in question
                if n==1:pilot.append(cid)
            elif b=='aa':
                question=row['question']; system=aa_template('OMNISCIENCE_ANSWER_PROMPT').format(domain=row['domain'],subtopic=row['subtopic'])
                meta={'domain':row['domain']}
                if n==1:pilot.append(cid)
            else:
                question=row['question'];system=literal('run_model_predictions.py','SYSTEM_PROMPT')
                meta={k:row[k] for k in ['partition','answer_type','category']}
                if row['image']:
                    m=re.fullmatch(r'data:(image/(?:png|jpeg|webp|gif));base64,(.+)',row['image'],re.S)
                    if not m:raise ValueError('Invalid source image')
                    raw=base64.b64decode(m[2],validate=True); path='figure.'+m[1].split('/')[1]
                    info=subprocess.run(['identify','-ping','-format','%w %h\n','-[0]'],input=raw,capture_output=True)
                    if info.returncode: raise ValueError('Unreadable source image')
                    dimensions=list(map(int,info.stdout.split()[:2]))
                    files[path]=raw
                    images=[dict(filename=path,mime_type=m[1],sha256=sha(raw))]
                    if max(dimensions)>2000 and hle_wide is None: hle_wide=cid
                elif hle_plain is None:hle_plain=cid
            spec=dict(instance_id=cid,mode='solve',execution_env='local',artifact_mode='final_message',cwd='/workspace/work',tools=[],enable_subagent=False,prompt_sha256=sha(question.encode()))
            files['instruction.md']=question.encode()
            if system is not None:
                files['system_prompt.md']=system.encode()
                spec['system_prompt_sha256']=sha(files['system_prompt.md'])
            if images:spec['images']=images
            files['task_spec.json']=encoded(spec)
            for name,data in files.items():store_private(case_dir/name,data)
            ref=dict(question=question,answer=str(row['answer']))
            refs[cid]=ref
            manifest.append(dict(id=cid,benchmark=b,row=n,files={k:sha(v) for k,v in files.items()},image_dimensions=dimensions,**meta))
    pilot=pilot[:3]+[hle_plain,hle_wide]+pilot[3:]
    assert len(set(pilot))==6 and all(pilot) and sum(bool(r['image_dimensions']) for r in manifest)==272
    assert sum(max(r['image_dimensions'] or [0])>2000 for r in manifest)==26
    assert len(manifest)==len(refs)==1463
    # Material containing HLE questions or answers lives only below the restricted HLE directory.
    for b in limits:
        store_private(PRIVATE/b/'references.json',encoded({r['id']:refs[r['id']] for r in manifest if r['benchmark']==b}))
    result=dict(source_manifest_sha256=sha((G1/'sources.json').read_bytes()),pilot=pilot,rows=manifest)
    save(marker,result,True)
    return result


def submit(batch):
    m=freeze();folder=G1/batch;rec=folder/'receipt.json'
    if rec.exists():
        r=read(rec);s=abra_json('status',r['run_id'],'--json');assert s['runId']==r['run_id'];return r['run_id']
    account()
    if not read(G1/'calibration.json')['passed'] or active_runs():raise ValueError('G1 submission gate')
    g0=read(FROZEN/'verified.json');old=read(FROZEN/'receipt.json')
    if batch not in BATCHES: raise ValueError('Unknown batch')
    if batch=='pilot':
        by_id={item['id']:item for item in m['rows']}
        selected=[by_id[cid] for cid in m['pilot']]
    else:
        pilot=read(G1/'pilot/verified.json')
        assert pilot['passed'] and set(pilot['case_ids'])==set(m['pilot'])
        previous=BATCHES[BATCHES.index(batch)-1]
        assert read(G1/previous/'verified.json')['passed']
        selected=[]
        for item in m['rows']:
            if item['id'] in m['pilot']: continue
            bench=item['benchmark']
            group='math' if bench in MATH else ('aa' if bench=='aa' else f"hle-{(item['row']-1)//250+1}")
            if group==batch:selected.append(item)
    assert len(selected)==dict(zip(BATCHES,[6,160,299,248,250,250,250]))[batch]
    profile=abra_json('profile','--json')
    clear={k:dict.fromkeys(profile['agentConfig'][k]) for k in ['env','secretEnv']}
    assert clear==old['submission']['config']['agentConfig'] and not profile.get('startupEnv')
    cases=[]
    for r in selected:
        folder_inputs=PRIVATE/r['benchmark']/'cases'/r['id']
        files=[]
        for name,h in r['files'].items():
            p=folder_inputs/name
            if p.is_symlink() or p.stat().st_mode & 0o077 or sha(p.read_bytes())!=h:raise ValueError('Frozen file mismatch')
            files.append({'src':str(p),'dest':name})
        cases.append(dict(id=r['id'],query='Use the attached instruction.md.',files=files))
    payload=dict(old['submission'],cases=cases,concurrency=1 if batch=='pilot' else 128)
    r=dict(run_id=str(uuid.uuid4()),prepared_at=now(),batch=batch,commit=old['commit'],image=g0['image'],case_ids=[x['id'] for x in cases],concurrency=payload['concurrency'],samples_per_case=1,
           template_revision=profile['revision'],service=SERVICE,model=old['model'],episode_timeout_s=payload['episodeTimeoutS'],fc_key_present=False,manifest_sha256=sha((G1/'manifest.json').read_bytes()))
    models=model_config(SERVICE,MODEL)
    models['providers'][SERVICE]['models']=[{k:v for k,v in old['model'].items() if k!='input'}]
    payload['env']={**payload['env'],'ABRA_MODELS_JSON':json.dumps(models,separators=(',',':'))}
    data=encoded(payload);r['payload_sha256']=sha(data)
    save(rec,r,True)
    with tempfile.TemporaryFile(dir='/dev/shm') as f:
        f.write(data);f.flush();f.seek(0)
        result=subprocess.run(['abra','submit',r['run_id'],f'/proc/self/fd/{f.fileno()}'],pass_fds=(f.fileno(),),capture_output=True,timeout=900)
    if result.returncode or result.stdout.decode().strip()!=r['run_id']:raise RuntimeError('Submission unconfirmed; check receipt UUID')
    save(folder/'accepted.json',dict(run_id=r['run_id'],accepted_at=now()),True)
    return r['run_id']


if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['freeze',*BATCHES]); args=p.parse_args()
    with open(PRIVATE/'run.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if args.action=='freeze':print('Frozen cases:',len(freeze()['rows']))
        else:print(submit(args.action))
