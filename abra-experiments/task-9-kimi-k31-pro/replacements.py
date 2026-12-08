"""Keep authorized second attempts, valid artifacts and repeat service failures distinct."""
from collections import Counter,defaultdict
from datetime import datetime,timezone
import os
from attempts import OUT,read,ledger,authorization,require,digest,second
from usage import save

def reconcile():
    records,first,current=ledger()
    transport=read(OUT/'rate-candidates.json')['cases']
    extra=second()
    rows={}
    groups=defaultdict(Counter)
    for i,a in authorization().items():
        b=a['benchmark']
        g=groups[b]
        g['authorized']+=1
        row=rows[i]=dict(benchmark=b,first=first[i],first_reason=a['reason'],first_session=a['session'])
        if i in extra:
            mid=extra[i]
            prev=read(OUT/'second-pass/scores'/(i+'.json'))
            require(prev['run_id']==mid['run'] and prev['session_id']==mid['session'])
            row['interrupted_second']=dict(run=mid['run'],session=mid['session'],task=mid['task'],score=prev['score'],
                reason=prev['reason'],patch_bytes=mid['evidence']['patch_bytes'],score_sha256=mid['score_sha256'])
            g['second_interrupted']+=1
            g['superseded_points']+=prev['score']
            g['third_submitted']+=i in current
        if i not in current:continue
        rid=current[i]
        require(first[i]!=rid and records[rid]['benchmark']==b)
        g['submitted']+=1
        row['replacement']=rid
        path=OUT/'runs'/rid/'observed.json'
        if not path.exists():continue
        matches=[v for v in read(path)['cases'] if v['id']==i]
        if not matches:continue
        (v,)=matches
        sid=v['sessionId']
        row.update(session=sid,task=v['taskId'],state=v['state'])
        g[v['state']]+=1
        t=transport.get(sid)
        if t:
            require(t['replacement_attempt'] and t['run']==rid and t['id']==i)
            g['saw_429']+=1
            e=t.get('evidence',{})
            row.update(rate_errors=t['rate_errors'],trailing=e.get('trailing_429'),patch_bytes=t.get('patch_bytes'),
                       received_usage_after_last_429=t['usage_after_last_429'])
            if v['state']=='failed' and e.get('trailing_429') and e.get('stop')=='error':
                kind='interrupted_review'
                if b=='deepswe' and t.get('patch_bytes') is not None:
                    kind='interrupted_with_patch' if t['patch_bytes'] else 'interrupted_empty_patch'
                row['incident']=kind
                g[kind]+=1
        score=OUT/'scores'/(i+'.json')
        if not score.exists():continue
        r=read(score)
        require(r['run_id']==rid and r['session_id']==sid and r['termination_http']==404)
        row.update(score=r['score'],reason=r['reason'],score_sha256=digest(score))
        g['scored']+=1
        g['points']+=r['score']
        if i in extra:g['third_scored']+=1;g['third_points']+=r['score']
        g['reason_'+r['reason']]+=1
        if b=='office':g['exact']+=r['exact']
        if row.get('incident'):g['interrupted_points']+=r['score']
    save(OUT/'replacement-summary.json',dict(at=datetime.now(timezone.utc).isoformat(),groups=groups,cases=rows))
    print(dict(groups))

if __name__=='__main__':
    os.umask(0o077)
    reconcile()
