"""Isolated FC controls and official grading. No answer session mounts verifier inputs."""
import contextlib
import fcntl
import json
import os
import re
import shlex
import uuid
import time

from deep import G2, approved, checked, config, store_private
from probe import HERE, PRIVATE, now, read, save, sha
from templates import fc_options, gone, fc
from e2b import Sandbox
from sync_and_build import DOMAIN


# One independent experiment per CLI process. Frozen source inputs remain read-only.
private_outputs={}


def restricted(folder):
    for root,dest in private_outputs.items():
        if folder.is_relative_to(root):
            return dest/folder.relative_to(root)
    return PRIVATE / 'verification' / folder.relative_to(HERE)


@contextlib.contextmanager
def instance(folder, tid):
    path = folder / 'sandbox.json'
    if path.exists():
        raise RuntimeError('Reconcile recorded sandbox before another attempt')
    request = dict(id=str(uuid.uuid4()), template_id=tid, prepared_at=now())
    save(path, request, True)
    for key in ('NO_PROXY','no_proxy'):
        os.environ[key] = os.environ.get(key,'') + ',' + DOMAIN + ',.' + DOMAIN
    with open(PRIVATE/'creation-probes.lock','a') as window:
        fcntl.flock(window,fcntl.LOCK_SH)
        box = Sandbox.create(tid, timeout=2400, allow_internet_access=False,
                             metadata={'verification':request['id']}, **fc_options())
    try:
        request.update(sandbox_id=box.sandbox_id)
        save(path, request)
        yield box
    finally:
        stop_owned(path,request)


def stop_owned(path,request):
    import time
    sid=request['sandbox_id']
    for delay in (0,2,5,10,20,40):
        time.sleep(delay)
        try:
            detail=fc('GET','/sandboxes/'+sid)
        except RuntimeError as exc:
            if str(exc) in {f'FC GET HTTP {n}' for n in (408,429,500,502,503,504)}:
                continue
            if str(exc)=='FC GET HTTP 404':
                request.update(termination_http=404,ended_at=now())
                save(path,request)
                return
            raise
        if detail['sandboxID']!=sid or detail.get('metadata',{}).get('verification')!=request['id']:
            raise ValueError('Verification instance identity changed')
        request['delete_requested_at']=now()
        save(path,request)
        try:
            code=fc('DELETE','/sandboxes/'+sid)
        except RuntimeError as exc:
            if not re.fullmatch(r'FC DELETE HTTP [1-5][0-9]{2}',str(exc)):raise
            code=int(str(exc).split()[-1])
        request.setdefault('delete_http',[]).append(code)
        save(path,request)
        if code in (401,403):raise RuntimeError('Verifier shutdown authorization failed')
    request.update(termination_http=gone(sid),ended_at=now())
    save(path,request)


def pull(box, path):
    return bytes(box.files.read(path, user='root', format='bytes', request_timeout=120))


def put(box, path, data):
    box.files.write(path, data, user='root', request_timeout=120)


def environment(box):
    return dict(v.split('=',1) for v in pull(box,'/var/lib/harbor/image-env').decode().split('\0') if v)


def run(box, cmd, env, timeout=90, user='root'):
    if 'PATH' in env:
        cmd='export PATH='+shlex.quote(env['PATH'])+'; '+cmd
    return box.commands.run(cmd, cwd='/app', user=user, envs=env, timeout=timeout,
                            request_timeout=timeout+30).stdout.strip()


def check_baseline(cid,full,diff):
    catalog=G2/'image-baselines.json'
    expected=read(catalog).get(cid) if catalog.exists() else None
    if expected:
        from deep import retained
        if expected['image']!=retained()[cid] or expected['base']!=full or expected['diff']!=diff:
            raise ValueError('Pinned original worktree changed')
    elif diff!=sha(b''):
        raise ValueError('Unrecognized original worktree')


def base(box,cid,env):
    full = run(box,'git rev-parse HEAD',env)
    expected = config(cid)['metadata']['base_commit_hash']
    if not re.fullmatch('[a-f0-9]{40}',full) or not full.startswith(expected):
        raise ValueError('Base mismatch')
    if run(box,'git rev-parse --verify '+expected+'^{commit}',env)!=full:
        raise ValueError('Ambiguous upstream base')
    run(box,'test ! -e /tests && test ! -e /solution && git diff --cached --quiet HEAD',env)
    diff=run(box,'set -o pipefail; git diff --binary HEAD | sha256sum | cut -d" " -f1',env)
    check_baseline(cid,full,diff)
    return full


def controls(box,cid):
    env = environment(box)
    full = base(box,cid,env)
    free = [int(run(box,'df -Pk '+p+' | tail -1 | awk \'{print $4}\'',env)) for p in ['/app','/tmp']]
    if min(free)<=0:
        raise ValueError('Disk full')
    run(box,"""python3 - <<'END'
import socket
with socket.socket(socket.AF_INET6) as s:
 s.bind(('::1',0))
 s.listen()
 with socket.create_connection(s.getsockname()[:2],timeout=5) as client:
  conn,_=s.accept()
  conn.close()
END""",env)
    codes = run(box,"""command -v curl >/dev/null || exit 1
for url in https://example.com https://github.com https://1.1.1.1; do
 curl --noproxy '*' -ksS -o /dev/null --max-time 5 -w '%{http_code} ' "$url" || :
done""",env).split()
    if codes != ['000']*3:
        raise ValueError('External connectivity')
    return dict(base_sha=full,free_kib=free,ipv6_loopback=True,external_http=codes,clean=True)


def grade(cid, reward):
    cfg = json.loads(checked(cid,'tests/config.json'))
    summary = {k:reward[k] for k in ('reward','partial','f2p_total','f2p_passed','p2p_total','p2p_passed')}
    ok = True
    for key in ('f2p','p2p'):
        n,p = summary[key+'_total'],summary[key+'_passed']
        if n!=len(cfg[key+'_node_ids']) or not 0<=p<=n:
            raise ValueError('Invalid verifier totals')
        ok &= n==p
    failed = bool(reward.get('apply_failed'))
    if summary['reward']!=int(ok and not failed) or not 0<=summary['partial']<=1:
        raise ValueError('Invalid verifier result')
    return dict(**summary,apply_failed=failed)


def corrected(folder):
    marker=G2/'scale/diagnostics/path-affected.json'
    return (folder.parent==G2/'scale/replays' and marker.exists() and folder.name in read(marker)['ids'])


def restore_path(box,env):
    # The Python command transport may reset PATH before invoking the login
    # shell. Set the pinned OCI value in both the shell and nested login shells.
    hook='export PATH='+shlex.quote(env['PATH'])+'\n'
    # Bash reads the first existing user profile after /etc/profile. Preserve
    # that selection and append the image value only inside this clean verifier.
    run(box, 'for p in ~/.bash_profile ~/.bash_login ~/.profile; do '
        'if test -f "$p"; then break; fi; done; '
        'printf "\\n%s\\n" '+shlex.quote(hook)+' >> "$p"',env)
    if run(box,'printf %s "$PATH"',env)!=env['PATH'] or run(box,"bash -lc 'printf %s \"$PATH\"'",env)!=env['PATH']:
        raise RuntimeError('Original image PATH not restored')
    return sha(env['PATH'].encode())


def replay(folder,tid,cid,patch,expected_base):
    if cid not in approved():
        raise ValueError('Outside evaluation scope')
    root=folder
    index=0
    if corrected(root):
        prior=read(root/'input.json')
        if (read(root/'sandbox.json').get('termination_http')!=404 or prior['patch_sha256']!=sha(patch)
            or prior['base_sha']!=expected_base or prior['template_id']!=tid):
            raise ValueError('Original replay not reconciled')
        index=1
        folder=root/'retry-1'
    while (folder/'infrastructure.json').exists():
        ledger=read(folder/'sandbox.json')
        if ledger.get('termination_http')!=404 or (folder/'grade.json').exists():
            raise ValueError('Unsettled or already scored attempt')
        if not read(folder/'infrastructure.json').get('reason'):
            raise ValueError('Missing infrastructure evidence')
        index+=1
        if index>2 and not root.is_relative_to(G2/'formal/pilot/controls'):
            raise RuntimeError('Formal replay limit reached')
        folder=root/('retry-'+str(index))
    dest = folder/'grade.json'
    pending=folder/'validated.json'
    if pending.exists() and not dest.exists():
        ledger=read(folder/'sandbox.json')
        if ledger.get('termination_http')!=404:stop_owned(folder/'sandbox.json',ledger)
        save(dest,read(pending),True)
    if dest.exists():
        result = read(dest)
        ledger = read(folder/'sandbox.json')
        if (ledger.get('termination_http')!=404 or ledger['template_id']!=tid or
            (result['id'],result['patch_sha256'],result['base_sha'])!=(cid,sha(patch),expected_base)):
            raise ValueError('Replay identity mismatch')
        for name,digest in result['files'].items():
            if sha((restricted(folder)/name).read_bytes())!=digest:
                raise ValueError('Corrupt replay archive')
        return result
    save(folder/'input.json',dict(id=cid,base_sha=expected_base,patch_sha256=sha(patch),template_id=tid),True)
    from operations import event
    ledger_path=folder/'sandbox.json'
    def collect(box,env,path_digest,code):
        hashes={}
        for name in ('reward.json','reward.txt','ctrf.json','run.log','test-stdout.txt'):
            path='/logs/verifier/'+name
            if run(box,'if test -f '+path+'; then echo yes; fi',env)=='yes':
                data=pull(box,path)
                store_private(restricted(folder)/name,data)
                hashes[name]=sha(data)
        if code!='0' or 'reward.json' not in hashes:
            raise RuntimeError('Verifier needs infrastructure review')
        result=grade(cid,read(restricted(folder)/'reward.json'))
        if not result['apply_failed'] and not {'ctrf.json','run.log','test-stdout.txt'}<=hashes.keys():
            raise ValueError('Missing verifier evidence')
        result.update(image_path_sha256=path_digest,sandbox_id=box.sandbox_id,attempt=index,id=cid,
                      base_sha=expected_base,patch_sha256=sha(patch),files=hashes)
        save(pending,result,True)
    if ledger_path.exists():
        # The caller holds replay-fill. No live local writer may own this attempt.
        ledger=read(ledger_path)
        if ledger['template_id']!=tid:raise ValueError('Verifier identity mismatch')
        if not ledger.get('sandbox_id'):
            from fc_inventory import SandboxQuery,SandboxState
            pager=Sandbox.list(query=SandboxQuery(state=[SandboxState.RUNNING,SandboxState.PAUSED]),limit=100,**fc_options())
            matches=[]
            while pager.has_next:
                matches.extend(x.sandbox_id for x in pager.next_items() if (x.metadata or {}).get('verification')==ledger['id'])
            if len(matches)!=1:raise RuntimeError('Ambiguous verifier creation')
            ledger['sandbox_id']=matches[0]
            save(ledger_path,ledger)
        sid=ledger['sandbox_id']
        if ledger.get('termination_http')!=404:
            try:detail=fc('GET','/sandboxes/'+sid)
            except RuntimeError as exc:
                if str(exc)!='FC GET HTTP 404':raise
                detail=None
            if detail is not None:
                assert detail['sandboxID']==sid and detail['metadata']['verification']==ledger['id']
                if (folder/'testing.json').exists():
                    for key in ('NO_PROXY','no_proxy'):
                        os.environ[key]=os.environ.get(key,'')+','+DOMAIN+',.'+DOMAIN
                    box=Sandbox.connect(sid,timeout=2100,**fc_options())
                    env=environment(box)
                    assert sha(pull(box,'/logs/artifacts/model.patch'))==sha(patch)
                    deadline=time.monotonic()+1860
                    while True:
                        code=run(box,'cat /logs/verifier/exit-code 2>/dev/null || true',env)
                        if code:break
                        if time.monotonic()>=deadline:raise RuntimeError('Interrupted verifier has no terminal marker')
                        time.sleep(10)
                    collect(box,env,read(folder/'testing.json')['image_path_sha256'],code)
            stop_owned(ledger_path,ledger)
        if pending.exists():return replay(root,tid,cid,patch,expected_base)
        fault=read(folder/'fault.json') if (folder/'fault.json').exists() else dict(reason='interrupted driver',recoverable=True)
        if not fault['recoverable']:raise RuntimeError('Review verifier failure evidence')
        if (restricted(folder)/'reward.json').exists():raise RuntimeError('Recover existing reward before replay')
        save(folder/'infrastructure.json',fault,True)
        event('grade_replay',id=cid,attempt=index+1,reason=fault['reason'],patch_sha256=sha(patch))
        return replay(root,tid,cid,patch,expected_base)
    event('grade_start',id=cid,attempt=index,patch_sha256=sha(patch))
    started=time.monotonic()
    try:
        with instance(folder,tid) as box:
            env=environment(box)
            path_digest=restore_path(box,env)
            if base(box,cid,env)!=expected_base:raise ValueError('Replay base differs from answer')
            run(box,'mkdir -p /tests /logs/artifacts /logs/verifier',env)
            for name in ('test.sh','test.patch','grader.py','config.json'):
                put(box,'/tests/'+name,checked(cid,'tests/'+name))
            put(box,'/logs/artifacts/model.patch',patch)
            save(folder/'testing.json',dict(started_at=now(),image_path_sha256=path_digest),True)
            code=run(box,'setsid --wait timeout --kill-after=5 1800 bash /tests/test.sh </dev/null >/logs/verifier/test-stdout.txt 2>&1; rc=$?; echo "$rc" >/logs/verifier/.exit-code && mv /logs/verifier/.exit-code /logs/verifier/exit-code && echo "$rc"',env,1840)
            collect(box,env,path_digest,code)
    except Exception as exc:
        transient=type(exc).__name__ in ('ReadTimeout','ConnectTimeout','ConnectError','RemoteProtocolError','ReadError','WriteError','TimeoutException')
        if pending.exists():
            return replay(root,tid,cid,patch,expected_base)
        save(folder/'fault.json',dict(reason=type(exc).__name__,recoverable=transient),True)
        event('grade_failure',id=cid,attempt=index,error=type(exc).__name__,recoverable=transient)
        if transient:return replay(root,tid,cid,patch,expected_base)
        raise
    result=read(pending)
    save(dest,result,True)
    event('grade_end',id=cid,attempt=index,elapsed_ms=round(1000*(time.monotonic()-started)),termination_http=404)
    return result


def calibrate(folder=G2/'formal/pilot'):
    m = read(folder/'templates.json')
    row = m['items'][0]
    cid,tid = row['instance_id'],row['template_id']
    if cid!=approved()[0] or m['status']!='ready':
        raise ValueError('Pilot template unavailable')
    root = folder/'controls'
    path = root/'oracle.json'
    if not path.exists():
        with instance(root,tid) as box:
            proof = controls(box,cid)
            env = environment(box)
            solution = checked(cid,'solution/solution.patch')
            put(box,'/tmp/oracle.patch',solution)
            run(box,'git apply --binary /tmp/oracle.patch && git add -A',env)
            for phase in ('before','after'):
                if phase=='after':
                    run(box,'git -c user.name=control -c user.email=control@invalid commit -qm calibration',env)
                run(box,'git diff --binary '+proof['base_sha']+' HEAD >/tmp/formal.patch',env)
                data = pull(box,'/tmp/formal.patch')
                if bool(data)!=(phase=='after'):
                    raise ValueError('Commit boundary failed')
                store_private(restricted(root)/(phase+'.patch'),data)
                proof[phase]=sha(data)
            proof['solution_sha256']=sha(solution)
        save(path,proof,True)
    proof = read(path)
    scores = {}
    for name,expected in [('before',0),('after',1),('nop',0)]:
        patch = b'' if name=='nop' else (restricted(root)/(name+'.patch')).read_bytes()
        if name!='nop' and sha(patch)!=proof[name]:
            raise ValueError('Control changed')
        result = replay(root/name,tid,cid,patch,proof['base_sha'])
        scores[name]=result['reward']
        if scores[name]!=expected or result['apply_failed']:
            raise ValueError('Calibration failed')
    save(folder/'calibration.json',dict(passed=True,template_id=tid,scores=scores,**proof),True)

