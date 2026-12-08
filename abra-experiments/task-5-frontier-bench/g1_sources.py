"""Fetch versioned sources and keep question-bearing files in the restricted task directory."""
import argparse
import concurrent.futures
import hashlib
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import quote

import requests
from probe import HERE, PRIVATE, ROOT, private_text, save

HF = {
    'hle_diamond': ('cais/hle-diamond', '04eeb7efa7e3e4f83a00cbd5ce436a38fd5dda23', 'data/test-00000-of-00001.parquet'),
    'aa': ('ArtificialAnalysis/AA-Omniscience-Public-v1.1', '1f9cbcec472000b28f9782205f1ef9498b45bd21', 'AA-Omniscience_dataset_public.csv'),
    'arxiv': ('MathArena/arxivmath', 'f0a9cf83259855c31b37168eca646ec6f0e2598c', 'data/train-00000-of-00001.parquet'),
    'arxiv_june': ('MathArena/arxivmath-0626', 'dca0d771ab20c1b8e8c50d0921bf693f7bfe663d', 'data/train-00000-of-00001.parquet'),
    'apex': ('MathArena/apex_2025', 'ac8a641db12cc87be39e61ea89f2e04c80c5f2e7', 'data/train-00000-of-00001.parquet'),
}
GH = {
    'hle_templates': ('centerforaisafety/hle', '22ed3074b1e7b134bcbc09028d0ba320839b0655',
                      ['hle_eval/run_judge_results.py', 'hle_eval/run_model_predictions.py']),
    'math_templates': ('eth-sri/matharena', 'd98156fa67822629b7554faabeeea5682f4ad0ca',
                       ['configs/competitions/arxiv/all.yaml','configs/competitions/arxiv/june.yaml','configs/competitions/apex/apex_2025.yaml']),
}


def store_private(path, data):
    if PRIVATE.resolve() not in path.resolve().parents or path.is_symlink():
        raise ValueError('Invalid private destination')
    path.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
    if any(d.stat().st_mode & 0o077 for d in [path.parent, *[a for a in path.parents if a.is_relative_to(PRIVATE)]]):
        raise ValueError('Private directory permissions')
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        try:
            f.write(data); f.flush(); os.fsync(f.fileno())
            try: os.link(tmp,path)
            except FileExistsError:
                if path.stat().st_mode & 0o077 or path.read_bytes()!=data: raise ValueError('Frozen private artifact changed')
        finally: tmp.unlink(missing_ok=True)


def get(url, headers=None):
    for attempt in range(3):
        try:
            r=requests.get(url,headers=headers,timeout=(10,150))
        except requests.RequestException:
            if attempt==2: raise RuntimeError('Source connection failed') from None
            continue
        if r.status_code==200: return r
        if r.status_code not in (429,500,502,503,504) or attempt==2:
            raise RuntimeError(f'Source returned HTTP {r.status_code}')
    raise RuntimeError('Source retrieval failed')


def checked(name, repo, rev, path, data, git_oid, lfs=None):
    blob=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
    digest=hashlib.sha256(data).hexdigest()
    if (lfs and digest!=lfs) or (not lfs and blob!=git_oid): raise ValueError('Source digest mismatch')
    target=PRIVATE/name/Path(path).name
    store_private(target,data)
    return dict(source=repo,revision=rev,path=path,bytes=len(data),sha256=digest)


def fetch(name):
    if name in HF:
        repo,rev,path=HF[name]
        h={'Authorization':'Bearer '+private_text(ROOT/'.private/hf_token.key').strip()} if name=='hle_diamond' else {}
        paths=[path,'README.md'] if name=='aa' else [path]
        root='https://huggingface.co'
        meta=get(f'{root}/api/datasets/{repo}/revision/{rev}?blobs=true',h).json()
        if meta['sha']!=rev: raise ValueError('Dataset revision mismatch')
        rows=[]
        for path in paths:
            item=next(s for s in meta['siblings'] if s['rfilename']==path)
            data=get(f'{root}/datasets/{repo}/resolve/{rev}/{path}?download=true',h).content
            rows.append(checked(name,repo,rev,path,data,item['blobId'],(item.get('lfs') or {}).get('sha256')))
        return rows
    repo,rev,paths=GH[name]
    tree=get(f'https://api.github.com/repos/{repo}/git/trees/{rev}?recursive=1').json()
    if tree['sha']!=rev or tree.get('truncated'):raise ValueError('Git tree incomplete')
    rows=[]
    for path in paths:
        blob=next(i['sha'] for i in tree['tree'] if i['path']==path)
        data=get(f'https://raw.githubusercontent.com/{repo}/{rev}/{quote(path)}').content
        rows.append(checked(name,repo,rev,path,data,blob))
    return rows


if __name__=='__main__':
    os.umask(0o077)
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        result=dict(zip([*GH,*HF],pool.map(fetch,[*GH,*HF])))
    save(HERE/'g1'/'sources.json',result,True)
    print('G1 sources verified:',sum(map(len,result.values())))
