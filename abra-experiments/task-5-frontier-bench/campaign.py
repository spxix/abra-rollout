"""Isolated entry for trusted benchmark adapters. No Task-5 cleanup or key rotation."""
import fcntl,hashlib,importlib.util,json,os,re
from pathlib import Path

import operations
from probe import read,save,sha,now

PHASES=('preflight','calibrate','pilot','evaluate','settle','summarize')


def identity(path):
    config=read(path)
    if set(config)!={'model','benchmark','commit','image_digest','adapter','inputs'}:
        raise ValueError('Unexpected campaign fields')
    if not re.fullmatch('[0-9a-f]{40}',config['commit']) or not re.fullmatch('sha256:[0-9a-f]{64}',config['image_digest']):
        raise ValueError('Pin commit and image')
    for key in ('model','benchmark'):
        if not re.fullmatch('[A-Za-z0-9_.:/-]{1,120}',config[key]):raise ValueError('Invalid public identifier')
    adapter=(path.parent/config['adapter']).resolve(strict=True)
    if adapter.suffix!='.py' or not isinstance(config['inputs'],list):raise ValueError('Invalid campaign')
    files=[path,adapter,*[(path.parent/name).resolve(strict=True) for name in config['inputs']]]
    hashes=[]
    for file in files:
        with file.open('rb') as stream:hashes.append(hashlib.file_digest(stream,'sha256').hexdigest())
    return config,adapter,dict(model=config['model'],benchmark=config['benchmark'],commit=config['commit'],
                               image_digest=config['image_digest'],sha256=hashes)


def report(root):
    result={}
    for name in ('identity','workflow','current',*PHASES):
        path=root/(name+'.json')
        if path.exists():result[name]=read(path)
    return result


def execute(path,stage):
    config,adapter,frozen=identity(path)
    root=operations.OPS
    root.mkdir(parents=True,exist_ok=True)
    with (root/'campaign.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        save(root/'identity.json',frozen,True)
        spec=importlib.util.spec_from_file_location('benchmark_adapter',adapter)
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for phase in PHASES:
            gate=root/(phase+'.json')
            if gate.exists():
                record=read(gate)
                assert record['passed'] and sha((root/record['evidence']).read_bytes())==record['sha256']
                continue
            # The adapter uses its own UUID receipts inside this same directory on every resume.
            folder=root/'batches'/phase
            folder.mkdir(parents=True,exist_ok=True)
            proof=Path(stage(phase,lambda:getattr(module,phase)(config,folder))).resolve(strict=True)
            if not proof.is_relative_to(root) or read(proof).get('passed') is not True:
                raise ValueError('Missing successful campaign evidence')
            save(gate,dict(passed=True,at=now(),evidence=str(proof.relative_to(root)),sha256=sha(proof.read_bytes())),True)
            operations.event('gate',gate=phase)
