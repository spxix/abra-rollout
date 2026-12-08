"""Return a terminal, single-case template failure with no session to the shared queue."""
from highspeed_ops import *
import time
from highspeed import TERMINAL

def run():
    hold=HS/'hold.json'
    rid=read(hold)['run']
    folder=HS/'runs'/rid
    rec=read(folder/'receipt.json')
    (i,)=rec['ids']
    x=G['cli']('status',rid,'--json')
    (v,)=x['result']
    require(x['status']=='FAILED' and x['cleanup']['state']=='completed' and x['runId']==rid)
    require(x['failure']['code']=='template_failed' and 'timeout' in x['failure']['message'].lower())
    require(v['id']==i and v['sample']==1 and v['state']=='failed' and v['failure']==dict(source='sandbox',code='template_failed'))
    require(not any(v.get(k) for k in ('sessionId','taskId','stats','executionId')))
    require(not (HS/'scores'/(i+'.json')).exists() and not (PRIVATE/HS.name/'answers'/(i+'.json')).exists())
    require(validate_plan()[i]==rid and i not in exclusions())
    dest=HS/'rejected'
    backup=dest/'history'/rid
    backup.mkdir(parents=True,exist_ok=True)
    for name in ('manifest.json','ready.json'):
        freeze(backup/name,(dest/name).read_bytes())
    freeze(backup/'hold.json',hold.read_bytes())
    evidence=dict(at=G['now'](),id=i,run=rid,task=None,session=None,sample=1,receipt=digest(folder/'receipt.json'),
        pure=True,kind='template_failed',flags=dict(terminal=True,cleanup_completed=True,no_session=True,no_task=True,no_stats=True,timeout=True))
    freeze(backup/'failure.json',encoded(evidence))
    # No accepted session or model result remains to collect for this terminal Run.
    G['save'](folder/'settled.json',dict(at=G['now'](),reason='template_failed_before_session',evidence=digest(backup/'failure.json')))
    manifest=read(dest/'manifest.json')
    manifest['cases'][i]=evidence
    manifest['prior']=digest(backup/'manifest.json')
    G['save'](dest/'next-manifest.json',manifest)
    G['save'](dest/'next-ready.json',dict(manifest=digest(dest/'next-manifest.json')))
    # Admission is zero. Wait for the next completed tick and its normal sleep
    # before publishing the two matching files. All old receipts stay intact.
    audit=HS/'audit'/(i+'.json')
    initial=read(HS/'status.json')['at']
    while True:
        s=read(HS/'status.json')
        if s['at']!=initial and s['admission_limit']==0 and time.time()-(HS/'status.json').stat().st_mtime<1:break
        time.sleep(.05)
    require(read(hold)['run']==rid and read(audit)['run']==rid and read(audit)['session'] is None)
    require(digest(dest/'manifest.json')==digest(backup/'manifest.json'))
    audit.rename(dest/'audit'/audit.name)
    (dest/'next-manifest.json').replace(dest/'manifest.json')
    (dest/'next-ready.json').replace(dest/'ready.json')
    require(i not in validate_plan())
    print('no-session failure recorded',rid,flush=True)
    while read(HS/'status.json')['at']==s['at']:time.sleep(.25)
    require(not audit.exists() and read(hold)['run']==rid and not read(HS/'status.json')['paused'])
    hold.rename(backup/'resolved-hold.json')
    print('admission restored',capacity(0))
if __name__=='__main__':
    os.umask(0o077)
    run()
