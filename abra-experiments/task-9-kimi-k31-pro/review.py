"""Check paired differences and traceable examples without exporting any answer text."""
from collections import Counter
import hashlib,itertools,os
from compare import BASE,ROOT,load,read,check
from usage import save

PRIVATE=ROOT.parents[1]/'.private'


def evidence(p,i,r):
    f=PRIVATE/p.name/'answers'/(i+'.json')
    check(hashlib.sha256(f.read_bytes()).hexdigest()==r['sha256'])
    rec=read(f)
    check(all(r.get(k)==v for k,v in rec['identity'].items()))
    a=rec['archive']
    b=r['benchmark']
    artifact=a.get('artifact') if b in ('automation','deepswe') else a['answer'].strip()
    check(artifact is not None)
    proof=dict(case=i,sample=1,run=r['run_id'],session=r['session_id'],task=r['task_id'],
        archive=r['sha256'],value_hash=hashlib.sha256(artifact.encode()).hexdigest(),
        nonempty=bool(artifact),reason=r['reason'],score=r['score'],stop=a['stop'])
    if b=='office':proof['exact']=r['exact']
    if b=='deepswe':
        result=p/'deep'/i/'formal/result.json'
        if result.exists():
            x=read(result)
            proof['test_exit']=x['exit']
            proof['test_result']=hashlib.sha256(result.read_bytes()).hexdigest()
    return proof


def review():
    paths=dict(deepseek=BASE,eas=ROOT/'task9-eas',infron=ROOT/'task9-infron')
    scores={k:load(p)[1] for k,p in paths.items()}
    out={}
    for col in read(ROOT/'comparison.json'):
        b=col.removesuffix('_exact')
        field='exact' if b!=col else 'score'
        ids=sorted(i for i,r in scores['deepseek'].items() if r['benchmark']==b)
        pairs={}
        examples={}
        common=0
        for i in ids:
            v={k:evidence(p,i,scores[k][i]) for k,p in paths.items() if i in scores[k]}
            common+=len(v)==len(paths)
            for left,right in itertools.combinations(v,2):
                a,z=v[left],v[right]
                same=a['value_hash']==z['value_hash']
                different=a[field]!=z[field]
                key=left+'->'+right
                g=pairs.setdefault(key,Counter())
                g['paired']+=1
                if different:
                    higher=left if a[field]>z[field] else right
                    g[higher+'_higher']+=1
                    examples.setdefault(key+'_'+higher+'_higher',v)
                g['same_nonempty']+=same and a['nonempty']
                g['same_nonempty_diff_score']+=same and a['nonempty'] and different
                g['different_diff_score']+=not same and different
                if same and a['nonempty'] and different:examples.setdefault(key+'_same_value',v)
            if len(v)!=len(paths):continue
            a,z=v['eas'],v['infron']
            if a[field]!=z[field]:
                tag='eas_higher' if a[field]>z[field] else 'infron_higher'
                if b=='office' and col=='office_exact' and a['score']==z['score']==1:tag='tolerance'
                if not z['nonempty']:tag+='_empty'
                examples.setdefault(tag,v)
            examples.setdefault('first',v)
        out[col]=dict(paired_all=common,pairs=pairs,examples=examples)
        print(col,common,pairs.get('eas->infron'))
    save(ROOT/'review.json',out)


if __name__=='__main__':
    os.umask(0o077)
    review()
