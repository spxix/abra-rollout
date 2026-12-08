"""Estimate original-model retry costs under explicit usage and cache scenarios."""
import json
from collections import defaultdict
from pathlib import Path

ROOT=Path(__file__).resolve().parent
P=ROOT/'task9-infron'
source=json.loads((P/'rate-candidates.json').read_bytes())
groups=defaultdict(list)
for row in source['cases'].values():
    if row['classification'].startswith('candidate_'):
        groups[row['benchmark']].append(row)
result={}
for b,rows in groups.items():
    scenarios={}
    for name,folder in [('interrupted',None),('task8',ROOT.parent/'task-8-general-eval-framework'),('eas',ROOT/'task9-eas')]:
        samples=[]
        for r in rows:
            if folder is None:
                samples.append(r)
            else:
                path=folder/'scores'/(r['id']+'.json')
                if path.exists():
                    score=json.loads(path.read_bytes())
                    if score['benchmark']!=b or score['sample']!=1:raise ValueError('identity')
                    samples.append(score)
        i=sum(s['input_tokens'] for s in samples)
        o=sum(s['output_tokens'] for s in samples)
        scenarios[name]=dict(covered=len(samples),input=i,output=o,
            usd_no_cache=round((2*i+10*o)/1e6,2) if samples else None,
            usd_all_input_cache_read=round((0.2*i+10*o)/1e6,2) if samples else None)
    result[b]=dict(candidates=len(rows),scenarios=scenarios)
report=dict(candidate_snapshot=source['at'],authorization='authorized-retry.json only',
    pricing='https://infron.ai/models/moonshotai/kimi-k3.1-pro',
    checked_local_date='2026-12-05',provider='Moonshot AI Standard',
    usd_per_million=dict(input=2,cache_write=2,cache_read=0.2,output=10),
    scope='Observed tokens on covered cases only. Hypothetical cache extremes, excluding judges and cloud. Interrupted usage may be incomplete.',
    benchmarks=result)
tmp=P/'candidate-budget.tmp'
tmp.write_text(json.dumps(report,indent=2)+'\n')
tmp.replace(P/'candidate-budget.json')
print(result)
