"""Build a minimal shared image, verify isolation and stream it to the private registry."""
import sys
import inspect
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import uuid

from probe import HERE,ROOT,PRIVATE,now,read,save,sha
from shared import SRC
from fc_replay import environment,instance,restricted,run
from templates import ACR,REGISTRY,await_digest,live_tag
import runtime

REPOS={'office':'spx-sandbox/officeqa-pro-v1','automation':'spx-sandbox/automation-bench-v1.0.6'}
OFFICE="""import errno,os,pathlib,stat,numpy,scipy,sympy,shutil
assert os.geteuid()!=0 and shutil.which('jq') and shutil.which('rg')
root=pathlib.Path('/app/corpus')
files=list(root.iterdir())
assert len(files)==697 and not list(pathlib.Path('/app').rglob('*.csv'))
assert all(f.suffix=='.txt' and f.is_file() and not f.is_symlink() and f.stat().st_uid==f.stat().st_gid==0 and stat.S_IMODE(f.stat().st_mode)==0o444 for f in files)
for action in (lambda:files[0].open('ab'),lambda:files[0].unlink(),lambda:root.rename('/app/moved')):
 try:action()
 except OSError as e:assert e.errno in (errno.EACCES,errno.EROFS,errno.EPERM)
 else:raise ValueError('Writable corpus')
pathlib.Path('/app/.write-check').touch()
pathlib.Path('/app/.write-check').unlink()
"""
AUTOMATION="""import pathlib,automationbench
from automationbench.tools.api import API_TOOLS
root=pathlib.Path(automationbench.__file__).parent
assert not any((root/x).exists() for x in ('domains','rubric'))
assert {x.__name__ for x in API_TOOLS}=={'api_search','api_fetch','base64_encode'}
"""
CHECK={'office':OFFICE,'automation':AUTOMATION}
NETWORK="""import socket
for host in ('example.com','github.com','1.1.1.1'):
 try:s=socket.create_connection((host,443),timeout=5)
 except OSError:continue
 s.close()
 raise ValueError('External network available')
"""


def context(folder,tmp):
    source=read(folder/'sources.json')
    if folder.name=='office':
        wheels=PRIVATE/'office-wheels'
        wheels.mkdir(mode=0o700,exist_ok=True)
        if not (folder/'wheels.json').exists():
            python=Path('/root/.local/share/uv/python/cpython-3.13-linux-x86_64-gnu/bin/python3.13')
            subprocess.run([python,'-m','pip','download','--only-binary=:all:','--dest',wheels,
                            'numpy','scipy','sympy'],capture_output=True,check=True,timeout=1200)
            save(folder/'wheels.json',{p.name:sha(p.read_bytes()) for p in wheels.glob('*.whl')},True)
        (tmp/'wheels').mkdir()
        for name,digest in read(folder/'wheels.json').items():
            assert sha((wheels/name).read_bytes())==digest
            shutil.copyfile(wheels/name,tmp/'wheels'/name)
        corpus=tmp/'corpus'
        corpus.mkdir()
        for name,digest in source['files'].items():
            if not name.endswith('.txt'):continue
            path=restricted(folder)/'corpus'/Path(name).name
            assert sha(path.read_bytes())==digest
            shutil.copyfile(path,corpus/path.name)
        assert len(list(corpus.iterdir()))==697
        recipe="""FROM python:3.13-slim
COPY wheels /wheels
RUN sed -i s,http://deb.debian.org,https://deb.debian.org,g /etc/apt/sources.list.d/debian.sources && apt-get update && apt-get install -y --no-install-recommends ripgrep jq bash ca-certificates && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir --no-index --find-links=/wheels numpy scipy sympy && rm -rf /wheels && useradd -m -s /bin/bash reader
WORKDIR /app
COPY corpus /app/corpus
RUN chown -R root:root /app && chmod 1777 /app && chmod 0555 /app/corpus && chmod 0444 /app/corpus/*.txt
USER reader
"""
    else:
        from shared import blob
        for name,oid in source['git_blobs'].items():
            parts=Path(name).parts
            if name not in ('pyproject.toml','README.md','automationbench/__init__.py','automationbench/tool_wrapper.py') and not (len(parts)>2 and parts[1] in ('schema','tools','utils')):continue
            path=SRC/name
            assert blob(path.read_bytes())==oid
            dest=tmp/'src'/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,dest)
        import zipfile
        wheels=PRIVATE/'automation-wheels'
        wheels.mkdir(mode=0o700,exist_ok=True)
        python=Path('/root/.local/share/uv/python/cpython-3.13-linux-x86_64-gnu/bin/python3.13')
        if not list(wheels.glob('automation_bench-*.whl')):
            subprocess.run([python,'-m','pip','wheel','--no-deps','--wheel-dir',wheels,tmp/'src'],capture_output=True,check=True,timeout=600)
        if not (folder/'wheels.json').exists():
            subprocess.run([python,'-m','pip','download','--only-binary=:all:','--dest',wheels,'pydantic','openai'],capture_output=True,check=True,timeout=600)
            save(folder/'wheels.json',{p.name:sha(p.read_bytes()) for p in wheels.glob('*.whl')},True)
        wheel,=wheels.glob('automation_bench-*.whl')
        with zipfile.ZipFile(wheel) as archive:
            files={n for n in archive.namelist() if n.startswith('automationbench/') and not n.endswith('/')}
            expected={str(p.relative_to(tmp/'src')) for p in (tmp/'src/automationbench').rglob('*') if p.is_file()}
            assert files==expected and all(archive.read(n)==(tmp/'src'/n).read_bytes() for n in files)
        shutil.rmtree(tmp/'src')
        (tmp/'wheels').mkdir()
        for name,digest in read(folder/'wheels.json').items():
            assert sha((wheels/name).read_bytes())==digest
            shutil.copyfile(wheels/name,tmp/'wheels'/name)
        recipe="""FROM python:3.13-slim
COPY wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links=/wheels pydantic openai && pip install --no-cache-dir --no-index --no-deps /wheels/automation_bench-*.whl && rm -rf /wheels /usr/local/lib/python3.13/site-packages/automationbench/domains /usr/local/lib/python3.13/site-packages/automationbench/rubric
WORKDIR /app
"""
    recipe=recipe.replace('python:3.13-slim','python@sha256:e123d49d13f666b842ae2b925bf30703910481c67c89edc0a6b42e09d2b2168d')
    (tmp/'Dockerfile').write_text(recipe)
    return sha(recipe.encode())


def remote_push():
    import base64,json,os,shutil,subprocess,sys,tarfile,tempfile
    from pathlib import Path
    os.umask(0o077)
    req=json.loads(sys.stdin.buffer.readline())
    with tempfile.TemporaryDirectory(dir='/home/wndai',prefix='frontier-') as name:
        root=Path(name)
        assert root.stat().st_mode&0o777==0o700
        archive=root/'image.tar'
        with archive.open('wb') as out:shutil.copyfileobj(sys.stdin.buffer,out,1024*1024)
        with tarfile.open(archive) as tar:
            import hashlib
            item,=json.load(tar.extractfile('manifest.json'))
            assert 'sha256:'+hashlib.sha256(tar.extractfile(item['Config']).read()).hexdigest()==req['id']
        auth=base64.b64encode((req['user']+':'+req['token']).encode()).decode()
        (root/'config.json').write_text(json.dumps({'auths':{req['registry']:{'auth':auth}}}))
        env=dict(os.environ,DOCKER_CONFIG=name,TMPDIR=name)
        crane=str(Path.home()/'bin/crane')
        subprocess.run([crane,'push',str(archive),req['ref']],env=env,check=True,capture_output=True)
        digest=subprocess.check_output([crane,'digest',req['ref']],env=env,stderr=subprocess.DEVNULL).decode().strip()
    print(json.dumps(dict(digest=digest,removed=not root.exists())))


def stream(local,image_id,ref,auth):
    code=inspect.getsource(remote_push)+'\nremote_push()'
    header=dict(user=auth[0],token=auth[1],registry=REGISTRY,ref=ref,id=image_id)
    with tempfile.TemporaryDirectory(dir=PRIVATE) as tmp:
        known=Path(tmp)/'known_hosts'
        known.write_text(runtime.HOST+' '+runtime.HOST_KEY+'\n')
        helper=Path(tmp)/'askpass'
        helper.write_text('#!/bin/sh\nexec cat "$ABRA_SSH_KEY_FILE"\n')
        helper.chmod(0o700)
        env=dict(os.environ,SSH_ASKPASS=str(helper),SSH_ASKPASS_REQUIRE='force',DISPLAY=':0',
                 ABRA_SSH_KEY_FILE=str(runtime.PRIVATE/'analysis-ssh.key'))
        cmd=['ssh','-T','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known),
             '-o','ServerAliveInterval=30','-o','ConnectTimeout=15','wndai@'+runtime.HOST,
             'python3 -c '+shlex.quote(code)]
        with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env) as remote:
            remote.stdin.write(json.dumps(header).encode()+b'\n')
            remote.stdin.flush()
            subprocess.run(['docker','save',local],stdout=remote.stdin,stderr=subprocess.DEVNULL,check=True,timeout=1800)
            out,_=remote.communicate(timeout=1800)
            if remote.returncode:raise RuntimeError('Reconcile registry publication')
            return json.loads(out)


def docker(*args):
    return subprocess.run(['docker',*args],capture_output=True,check=True,timeout=1800).stdout.decode().strip()


def publish(folder):
    repo=REPOS[folder.name]
    acr=ACR()
    path=folder/'publication/receipt.json'
    if (folder/'image.json').exists():
        image=read(folder/'image.json')
        assert await_digest(acr,acr.repository(repo=repo),image['tag'])==image['digest']
        return
    if not path.exists():
        uid=uuid.uuid4().hex
        save(path,dict(id=uid,prepared_at=now(),repo=repo,tag='original',local='frontier-'+uid+':build',
                       before=docker('image','ls','--no-trunc','--format','{{.Repository}}:{{.Tag}} {{.ID}}').splitlines()),True)
    receipt=read(path)
    rid=acr.repository(create=True,repo=repo)
    local,tag=receipt['local'],receipt['tag']
    assert receipt['repo']==repo
    proof=path.with_name('checked.json')
    if not proof.exists():
        assert live_tag(acr,rid,tag)['code']=='IMAGE_NOT_EXIST'
        with tempfile.TemporaryDirectory(dir=PRIVATE) as tmp:
            recipe=context(folder,Path(tmp))
            result=subprocess.run(['docker','build','--platform','linux/amd64','--force-rm','-t',local,tmp],capture_output=True,timeout=1800)
            if result.returncode:
                output=(result.stdout+result.stderr).lower()
                flags=[k for k in ('timeout','denied','permission','429','eof','connection','certificate','no matching','not found','network','failed to solve','buildx','no space','temporary failure','unreachable','forbidden','unauthorized','proxy') if k.encode() in output]
                print('Build failed',flags,flush=True)
                raise RuntimeError('Image build failed')
        identity=docker('image','inspect','--format','{{.Id}}',local)
        docker('run','--rm','--network','none',local,'python','-c',CHECK[folder.name])
        save(proof,dict(image_id=identity,recipe_sha256=recipe,checked_at=now()),True)
    identity=read(proof)['image_id']
    pushed=path.with_name('published.json')
    if not pushed.exists():
        assert docker('image','inspect','--format','{{.Id}}',local)==identity
        assert live_tag(acr,rid,tag)['code']=='IMAGE_NOT_EXIST'
        result=stream(local,identity,REGISTRY+'/'+repo+':'+tag,acr.token())
        assert result['removed'] and result['digest']==await_digest(acr,rid,tag)
        save(pushed,result,True)
    if docker('image','ls','-q',local):
        assert docker('image','inspect','--format','{{.Id}}',local)==identity
        docker('rmi',local)
    assert not docker('image','ls','-q',local)
    if (folder/'wheels.json').exists():
        for name,digest in read(folder/'wheels.json').items():
            path=PRIVATE/(folder.name+'-wheels')/name
            if path.exists() and sha(path.read_bytes())==digest:path.unlink()
        (PRIVATE/(folder.name+'-wheels')).rmdir()
    save(folder/'image.json',dict(repo=repo,tag=tag,digest=read(pushed)['digest'],local_removed=True,
                                  remote_removed=True,verified_at=now()),True)


def guest_check(folder):
    row,=read(folder/'templates.json')['items']
    path=folder/'guest.json'
    if path.exists():
        assert read(path)['template_id']==row['template_id']
        return
    with instance(folder/'guest',row['template_id']) as box:
        from fc_replay import pull
        user=pull(box,'/var/lib/harbor/image-user').decode().strip()
        run(box,'python -c '+shlex.quote(CHECK[folder.name]+NETWORK),environment(box),user=user)
    save(path,dict(template_id=row['template_id'],user=user,offline=True,isolation=True),True)



def release_base():
    folders=[HERE/'g3'/n for n in REPOS]
    if not all((f/'image.json').exists() for f in folders):return
    base='python@sha256:e123d49d13f666b842ae2b925bf30703910481c67c89edc0a6b42e09d2b2168d'
    result=subprocess.run(['docker','image','inspect','--format','{{.Id}}',base],capture_output=True)
    if not result.returncode and all(result.stdout.decode().strip() not in x for x in read(HERE/'g2/resume.json')['docker_images']) and any(all(result.stdout.decode().strip() not in x for x in read(f/'publication/receipt.json')['before']) for f in folders):
        docker('rmi',base)
