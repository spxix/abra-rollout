"""Rank the pinned math and science releases using publisher-side evidence."""
from collections import Counter
import heapq, re, json, sys
import pyarrow.parquet as pq
from sources import RAW, OUT, secure, save, read, sha
from isolate import digest
from backends.abra import require

PINS=dict(mathv4='6ff59db36a066c3382c1febb8d0b4a87d14320c6',
          poly='22e85180acdc366c18df90701fac7f70c1307dfb',
          sci266='b4539b997dcbeb49cfcbcbdbf5148bedc1a05b04',
          spark='9cbf7513c53bdb8d0074906d7db92edeb97aa706',
          researcher='1edca18c5d7c9c105762da4f3c5c2b83855b3c6e',
          envfactory='963ec0607c016b7fafbd81570987daaf8d571153')
BUDGET=dict(mathv4=800,poly=800,sci266=600,spark=600,researcher=1000,envfactory=250)


def files(name,mask,n):
    base=RAW/name
    secure(base)
    tree=read(base/'tree.json')
    require(tree['revision']==PINS[name])
    paths=sorted(base.glob(mask))
    require(len(paths)==n)
    ref={x['rfilename']:x.get('lfs',{}).get('sha256') for x in tree['files']}
    hashed={}
    for path in paths:
        secure(path)
        rel=path.relative_to(base).as_posix()
        hashed[rel]=sha(path)
        require(hashed[rel]==ref[rel])
    return paths,dict(tree,files=hashed)


def scan(paths,cols=None,batch=64):
    for f in paths:
        i=0
        for b in pq.ParquetFile(f).iter_batches(batch_size=batch,columns=cols,use_threads=False):
            for row in b.to_pylist():
                yield f,i,row
                i+=1


def nemotron():
    paths,src=files('mathv4','data/*.parquet',12)
    stats=Counter()
    # Retain the leading candidates per shard for inexpensive evaluation checks.
    for f in paths:
        out=OUT/(f.stem+'.rank')
        if out.exists():
            info=read(out)
            require(info['source']==src['files']['data/'+f.name])
            stats.update(info['counts'])
            continue
        ranks=[]
        c=Counter()
        for _,i,r in scan([f],['uuid','problem','expected_answer','messages','subset','license']):
            c['total']+=1
            q=r['problem']
            ans=r['expected_answer']
            if not (q and q.strip() and ans and ans.strip()):
                c['missing']+=1
                continue
            a=[m for m in r['messages'] if m['role']=='assistant']
            effort=sum(len(m['reasoning_content'] or '') for m in a)
            last=(a[-1]['content'] or '') if a else ''
            quality=bool(last.strip()) and (ans.strip().strip('$') in last or '\\boxed' in last)
            # Prioritize reference-supported, long and exploratory solutions.
            rank=(quality,effort,digest('39:'+r['uuid']))
            obj=dict(prompt=q,answer=ans,source_id=r['uuid'],offset=i,shard=f.name,
                     license=r['license'],subset=r['subset'],effort=effort)
            if len(ranks)<BUDGET['mathv4']*3:heapq.heappush(ranks,(rank,i,obj))
            elif rank>ranks[0][0]:heapq.heapreplace(ranks,(rank,i,obj))
        save(out,dict(source=src['files']['data/'+f.name],counts=c,rows=sorted(ranks,reverse=True)))
        stats.update(c)
        print(f.stem,dict(c),flush=True)
    save(OUT/'mathv4.ranked',dict(source=src,counts=stats))
    print('ranked',dict(stats),flush=True)


if __name__=='__main__':
    nemotron()
