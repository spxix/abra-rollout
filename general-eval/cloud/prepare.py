"""Prepare independent FC inputs and validate shared guests."""

import fcntl, json, os, shlex, sys, traceback
from pathlib import Path
from . import api, cases, verify
from .resources import create, save, require

OFFICE = """import errno,os,pathlib,stat,numpy,scipy,sympy,shutil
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
AUTOMATION = """import pathlib,automationbench
from automationbench.tools.api import API_TOOLS
root=pathlib.Path(automationbench.__file__).parent
assert not any((root/x).exists() for x in ('domains','rubric'))
assert {x.__name__ for x in API_TOOLS}=={'api_search','api_fetch','base64_encode'}
"""
CHECK = {"office": OFFICE, "automation": AUTOMATION}
NETWORK = """import socket
for host in ('example.com','github.com','1.1.1.1'):
 try:s=socket.create_connection((host,443),timeout=5)
 except OSError:continue
 s.close()
 raise ValueError('External network available')
"""


def shared(out, b):
    folder = out / b
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        src = cases.lock(b)
        im = src["image"]
        ledger = create(
            folder / "templates.json", im["repo"], {im["tag"]: im["digest"]}
        )
        tid = ledger["items"][im["tag"]]["template_id"]
        path = folder / "guest.json"
        sandbox = folder / "guest/sandbox.json"
        if not path.exists():
            box = verify.instance(sandbox, tid)
            try:
                user = verify.pull(box, "/var/lib/harbor/image-user").decode().strip()
                code = CHECK[b] + NETWORK
                if b == "office":
                    code += "\nimport hashlib,json\nprint(json.dumps({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in files}))"
                text = verify.run(
                    box,
                    "python -c " + shlex.quote(code),
                    verify.environment(box),
                    user=user,
                )
                if b == "office":
                    require(
                        json.loads(text)
                        == {
                            Path(k).name: v
                            for k, v in src["files"].items()
                            if k.endswith(".txt")
                        }
                    )
                save(
                    path,
                    dict(template_id=tid, user=user, offline=True, verified=api.now()),
                )
            finally:
                verify.close(sandbox)
        require(
            json.loads(path.read_bytes())["template_id"] == tid
            and json.loads(sandbox.read_bytes())["termination_http"] == 404
        )
        private = api.PRIVATE / out.name
        rows = {cid: cases.inputs(private, b, cid, tid) for cid in src["order"]}
        cases.freeze(private / (b + ".json"), cases.encoded(rows))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        shared(Path(sys.argv[1]).resolve(), sys.argv[2])
    except Exception as exc:
        sys.exit(
            str(
                [
                    (Path(x.filename).name, x.lineno)
                    for x in traceback.extract_tb(exc.__traceback__)[-5:]
                ]
            )
            + type(exc).__name__
        )
