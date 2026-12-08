"""Attest closed-book archives on the analysis host, then grade each frozen answer."""
import argparse
import concurrent.futures
import contextlib
import fcntl
import inspect
import io
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path
from functools import lru_cache
from g1 import BATCHES, G1, FROZEN, MATH, MATH_CONFIG, arrow
from g1_judge import judge, AA_WEIGHTS
from g1_sources import store_private
from probe import (HERE, PRIVATE, ROOT, MODEL, SERVICE, abra_json, encoded, image_identity, now,
                   model_config, read, save, sha, archive_sample, extra_sample, image_hashes)
from evidence import closed_archive_outcome
from runtime import ssh


def archived_cases():
    import contextlib,io,json,sys
    from pathlib import Path
    items=json.load(sys.stdin)
    def invoke(fn,data):
        original=sys.stdin
        sys.stdin=io.StringIO(json.dumps(data))
        try:
            pipe=io.StringIO()
            with contextlib.redirect_stdout(pipe):fn()
            return json.loads(pipe.getvalue())
        finally:sys.stdin=original
    out=[]
    for row in items:
        data=invoke(archive_sample,row)
        trace=data['trace']; path=Path(trace['path'])
        session=path.parents[1] if path.parent.name=='.attempts' else path
        extra=invoke(extra_sample,dict(attempt=str(path),session=str(session),taskId=row['taskId']))
        hashes=invoke(image_hashes,dict(attempt=str(path),task=row['taskId']))
        out.append(dict(case_id=row['id'],trace=trace,receipt=data['receipt'],extra=extra,image_hashes=hashes))
    print(json.dumps(out))


def archive_group(rows):
    code='\n'.join(inspect.getsource(fn) for fn in [archive_sample,extra_sample,image_hashes,archived_cases])+'\narchived_cases()'
    payload=[{k:r[k] for k in ('id','sessionId','taskId','executionId') if r.get(k)} for r in rows]
    # The platform can finish before the analysis host sees the last journal. Reopen the same archive.
    for delay in (0, 10, 30, 60):
        if delay: time.sleep(delay)
        try:
            return json.loads(ssh('python3 -c '+shlex.quote(code),encoded(payload),timeout=480))
        except RuntimeError:
            if delay==60: raise



def profile_check(record):
    p=abra_json('profile','--run',record['run_id'],'--json'); a=p['agentConfig']
    base=read(FROZEN/'receipt.json')
    if p['image']!=record['image']:raise ValueError('Unexpected OCI image')
    model=next(x for x in a['harnessSettings']['models'] if x['id']==MODEL)
    provider=model_config(SERVICE,MODEL)['providers'][SERVICE]
    assert a['model']['id']==MODEL and a['model']['baseUrl']==provider['baseUrl']
    assert (model['contextWindow'],model['maxTokens'],model['reasoning'])==(1048576,262144,True)
    assert model['thinkingLevelMap']==base['model']['thinkingLevelMap'] and model['compat']['requiresReasoningContentOnAssistantMessages']
    for k in ['env','secretEnv']:
        assert all((a.get(k) or {}).get(n) is None for n in base['submission']['config']['agentConfig'][k])
    assert any((e or {}).get('ABRA_GENERAL_IMAGE_MODEL')==MODEL for e in [a.get('env'),p.get('startupEnv')])
    assert all('E2B_SANDBOX_API_KEY' not in (e or {}) for e in [a.get('env'),a.get('secretEnv'),p.get('startupEnv')])
    return p['image']


def archive_one(record,row,meta,ar,output=PRIVATE):
    t=ar['trace'];r=ar['receipt'] or {};x=ar['extra'];stats=row.get('stats') or {}
    decision,why,answer=closed_archive_outcome(t['stop_reasons'],r.get('stop_reason'),x['puck_stop'],x['pi_visible'],x['answer'],x['ready'],x['infra_cause'])
    case_id=meta['id'];case_dir=PRIVATE/meta['benchmark']/'cases'/case_id
    spec=read(case_dir/'task_spec.json')
    if (stats.get('tools') or {}).get('calls')!=0 or t['tools'] or x['puck_tools'] or t.get('tool_results') or r.get('active_tools'):
        raise ValueError('Closed-book tool invariant failed for '+case_id)
    if decision not in ('grade','model_zero'):raise ValueError('Archive needs infrastructure review for '+case_id+' ('+why+')')
    assert row['sample']==1 and row['image']==record['image']
    if decision=='grade' and row['state']!='completed':raise ValueError('Terminal case state mismatch')
    assert r['uid']==1001 and r['status']=='finished' and r['active_tools']==[] and r['execution_env']=='local'
    assert r['artifact_mode']=='final_message' and not r.get('sandbox_id') and r['prompt_sha256']==spec['prompt_sha256']
    assert r.get('system_prompt_sha256')==spec.get('system_prompt_sha256')
    assert t['user_hashes']==[spec['prompt_sha256']] and t['root_journals']==1 and not t['has_final_answer_forks']
    assert r['image_sha256s']==ar['image_hashes']==[i['sha256'] for i in spec.get('images',[])]
    assert t['model_ids']==[record['model']['id']] and x['thinking_levels']==['max']
    # Provider transport attempts can fail before Pi receives any assistant message.
    calls=stats['model']['calls']; errors=stats['model']['errors']
    assert calls-errors==r['steps']==1 and len(t['stop_reasons'])==1
    answer=answer or ''
    dest=output/meta['benchmark']/'answers'/(case_id+'.json')
    data=dict(id=case_id,run_id=record['run_id'],session_id=row['sessionId'],task_id=row['taskId'],sample=1,
              answer=answer,sha256=sha(answer.encode()),disposition=decision,reason=why,model_calls=calls,tool_calls=0,
              output_tokens=stats['model']['outputTokens'],input_tokens=stats['model']['inputTokens'],run_ms=stats.get('runMs'),
              stop_reason=t['stop_reasons'][0],image_hashes=ar['image_hashes'])
    if errors:data['provider_errors']=errors
    store_private(dest,encoded(data))


@lru_cache
def math_grader():
    arrow()
    sys.path.insert(0,str(HERE.parent/'task-2-math-knowledge'))
    from protocol import math_grader as create
    from loguru import logger
    logger.remove()  # Upstream parser warnings can contain answer fragments.
    return create()


@lru_cache
def references(b):
    return read(PRIVATE/b/'references.json')


def grade(meta,archive,output=PRIVATE):
    import yaml
    b=meta['benchmark'];cid=meta['id']
    info={k:v for k,v in archive.items() if k!='answer'}
    assert sha(archive['answer'].encode())==archive['sha256']
    reason=archive['reason'];score=0
    if archive['disposition']=='grade':
        ref=references(b)[cid]
        if b in MATH:
            cfg=yaml.safe_load((PRIVATE/'math_templates'/MATH_CONFIG[b]).read_text())
            grader=math_grader()
            with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
                result,correct,warning=grader([{'role':'assistant','content':archive['answer']}],archive['output_tokens'],ref['answer'],cfg)
            score=int(correct);reason='correct' if score else ('no_extraction' if result is None or not str(result).strip() else 'incorrect')
        else:
            dst=output/b/'judge'/(cid+'.json')
            if dst.exists():
                raw=read(dst);assert raw['response_sha256']==archive['sha256']
            else:
                judge('hle' if b=='hle_diamond' else 'aa',ref['question'],ref['answer'],archive['answer'],dst)
                raw=read(dst)
            value=raw['grader_output']
            if b=='aa':
                score=AA_WEIGHTS[value];reason={'A':'correct','B':'incorrect','C':'partial','D':'not_attempted'}[value]
            else:
                score=int(value['correct']=='yes');reason='correct' if score else 'incorrect'
                info['judge_confidence']=value['confidence']
                if meta['answer_type']=='multipleChoice':
                    found=re.findall(r'(?im)^\s*(?:\*\*)?Answer\s*:\s*(?:\*\*)?\s*\(?([A-Z])\b',archive['answer'])
                    info['rule_extracted']=bool(found)
                    info['rule_judge_agree']=(bool(found and found[-1]==ref['answer'].strip())==bool(score))
    return dict(**{k:v for k,v in info.items() if k!='reason'},benchmark=b,score=score,reason=reason)


def collect(batch):
    folder=G1/batch;r=read(folder/'receipt.json');s=abra_json('status',r['run_id'],'--json')
    if s['status'] not in ('COMPLETED','FAILED','TIMED_OUT'):raise ValueError('Run still active')
    if not s.get('result'):raise ValueError('No platform results')
    image=profile_check(r)
    ix={v['id']:v for v in read(G1/'manifest.json')['rows']}
    rows=s['result']
    assert len(rows)==len(r['case_ids']) and {v['id'] for v in rows}==set(r['case_ids'])
    missing=[]
    for row in rows:
        meta=ix[row['id']]
        if not (PRIVATE/meta['benchmark']/'answers'/(row['id']+'.json')).exists():
            if not row.get('sessionId') or not row.get('taskId'):raise ValueError('Pre-session infrastructure failure: '+row['id'])
            missing.append(row)
    def gather(grp):
        for row,data in zip(grp,archive_group(grp),strict=True):
            assert row['id']==data['case_id']
            archive_one(r,row,ix[row['id']],data)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(gather,[missing[i:i+12] for i in range(0,len(missing),12)]))
    def score(row):
        m=ix[row['id']];a=read(PRIVATE/m['benchmark']/'answers'/(row['id']+'.json'))
        assert a['run_id']==r['run_id'] and a['session_id']==row['sessionId'] and a['task_id']==row['taskId']
        return grade(m,a)
    # MathArena parsers can install signal handlers; keep deterministic maths on the main thread.
    math_rows=[x for x in rows if ix[x['id']]['benchmark'] in MATH]
    results=[score(x) for x in math_rows]
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
        results.extend(pool.map(score,[x for x in rows if ix[x['id']]['benchmark'] not in MATH]))
    order={v:i for i,v in enumerate(r['case_ids'])}; results.sort(key=lambda v:order[v['id']])
    save(folder/'results.json',results,True)
    v=dict(passed=True,observed_at=now(),run_id=r['run_id'],image=image,case_ids=r['case_ids'],count=len(results),
           results_sha256=sha((folder/'results.json').read_bytes()),model_calls=sum(v['model_calls'] for v in results),tool_calls=sum(v['tool_calls'] for v in results))
    if not (folder/'verified.json').exists():save(folder/'verified.json',v,True)
    print(batch,'verified',len(results),'model calls',v['model_calls'],'tool calls',v['tool_calls'])


def summarize():
    import collections
    import statistics
    from datetime import datetime
    manifest=read(G1/'manifest.json'); ix={x['id']:x for x in manifest['rows']}
    rows=[];batches=[]
    for name in BATCHES:
        folder=G1/name
        proof=read(folder/'verified.json');r=read(folder/'receipt.json')
        assert proof['passed'] and proof['run_id']==r['run_id'] and proof['case_ids']==r['case_ids']
        vals=read(folder/'results.json');assert sha((folder/'results.json').read_bytes())==proof['results_sha256']
        rows.extend(vals)
        start=read(folder/'accepted.json')['accepted_at']
        duration=(datetime.fromisoformat(proof['observed_at'])-datetime.fromisoformat(start)).total_seconds()
        batches.append(dict(batch=name,run_id=r['run_id'],accepted_at=start,verified_at=proof['observed_at'],elapsed_seconds=duration,cases=len(vals)))
    assert len(rows)==len(set(x['id'] for x in rows))==1463 and {x['id'] for x in rows}==set(ix)
    assert all(x['sample']==1 and x['tool_calls']==0 and x['model_calls']-x.get('provider_errors',0)==1 for x in rows)
    def aggregate(group):
        reasons=collections.Counter(x['reason'] for x in group)
        return dict(count=len(group),score_sum=sum(x['score'] for x in group),
                    percent=100*sum(x['score'] for x in group)/len(group),dispositions=dict(reasons))
    benches={'ArXivMath':[r for r in rows if r['benchmark'] in ('arxiv','arxiv_june')],
             'Apex':[r for r in rows if r['benchmark']=='apex'],
             'HLE-Diamond':[r for r in rows if r['benchmark']=='hle_diamond'],
             'AA-Omniscience-Public v1.1':[r for r in rows if r['benchmark']=='aa']}
    assert [len(v) for v in benches.values()]==[151,12,1000,300]
    hle=benches['HLE-Diamond']; hle_groups={}
    for name,predicate in [('image',lambda m:bool(m['image_dimensions'])),('text',lambda m:not m['image_dimensions']),
                           ('reasoning',lambda m:m['partition']=='reasoning'),('knowledge',lambda m:m['partition']=='knowledge')]:
        hle_groups[name]=aggregate([r for r in hle if predicate(ix[r['id']])])
    mc=[r for r in hle if ix[r['id']]['answer_type']=='multipleChoice']
    audit={}
    for name,items in benches.items():
        picked={}
        for v in items:picked.setdefault(v['reason'],{k:v[k] for k in ['id','sample','run_id','session_id','task_id','score','reason']})
        audit[name]=list(picked.values())
    summary=dict(count=len(rows),model_calls=sum(r['model_calls'] for r in rows),tool_calls=0,scores={k:aggregate(v) for k,v in benches.items()},
                 hle_splits=hle_groups,hle_mc=dict(total=len(mc),extracted=sum(bool(r.get('rule_extracted')) for r in mc),
                    agree_when_extracted=sum(bool(r.get('rule_extracted') and r.get('rule_judge_agree')) for r in mc)),
                 batches=batches,audit=audit)
    save(G1/'summary.json',summary,True)
    save(G1/'results.jsonl',b''.join((json.dumps(row,ensure_ascii=False)+'\n').encode() for row in rows),True)
    public=sorted(p for p in G1.rglob('*') if p.is_file() and p.name!='checksums.sha256')
    save(G1/'checksums.sha256',''.join(f'{sha(p.read_bytes())}  {p.relative_to(G1)}\n' for p in public).encode(),True)
    return summary


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('batch',choices=[*BATCHES,'summarize'])
    with open(PRIVATE/'run.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        name=parser.parse_args().batch
        if name=='summarize':summarize()
        else:collect(name)
