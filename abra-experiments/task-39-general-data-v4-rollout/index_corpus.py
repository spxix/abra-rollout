"""Analysis-host worker. Keep publisher text private and report only counts and digests."""
import sys,os,hashlib,unicodedata,json,struct,fcntl,subprocess,time,gzip
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
os.umask(0o077)
sys.path.insert(0,'deps')
import regex,numpy as np
import pyarrow as pa,pyarrow.parquet as pq

BREAK=regex.compile(r"[\p{P}\p{Z}\s]+")
CJK=regex.compile(r"[\p{Han}\p{Hiragana}\p{Katakana}\p{Hangul}\p{Bopomofo}]")
SHARDS=98
WINDOWS=[np.memmap(k+'.sorted',mode='r',dtype='V16') for k in ('prompts','documents')]


def fingerprint(parts):
    return hashlib.blake2b(repr(parts).encode(),digest_size=16).digest()


def grams(text):
    normalized=BREAK.sub(' ',unicodedata.normalize('NFKC',text).lower()).strip()
    words=normalized.split()
    for i in range(len(words)-12):
        yield fingerprint(('w',*words[i:i+13]))
    compact=normalized.replace(' ','')
    start=0
    for match in CJK.finditer(compact):
        first=max(start,match.start()-12)
        end=min(match.start()+1,len(compact)-12)
        for i in range(first,end):yield fingerprint(('c',compact[i:i+13]))
        start=max(start,end)


def blocked(rows):
    lens=[]
    buf=bytearray()
    for url,text in rows:
        for data in (url,text):
            for block in grams(data):buf.extend(block)
        lens.append(len(buf)//16)
    keys=np.frombuffer(buf,dtype='V16')
    bad=set()
    for window in WINDOWS:
        pos=np.searchsorted(window,keys)
        ok=pos<len(window)
        hits=np.nonzero(ok)[0][window[pos[ok]]==keys[ok]]
        bad.update(np.searchsorted(lens,hits,side='right').tolist())
    return bad


def check(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def prepare(i):
    p=Path(f'train-{i:05}-of-00098.parquet')
    receipt=Path(f'checks/{i}.json')
    if receipt.exists():return json.loads(receipt.read_bytes())
    actual=check(p)
    if actual!=json.loads(Path('expected.json').read_bytes())[p.name]:raise ValueError('drift')
    q=pq.ParquetFile(p)
    search=Path(f'collection/{i}.jsonl.gz')
    docs=Path(f'pages/{i}.zst')
    loc=Path(f'maps/{i}.bin')
    counts=dict(accepted=0,overlap=0,empty=0,rows=q.metadata.num_rows)
    with gzip.open(search,'wb',compresslevel=1) as s,docs.open('wb') as o,loc.open('wb') as m:
        for b in q.iter_batches(batch_size=16 if i==0 else 64,columns=['url','text'],use_threads=False):
            rows=list(zip(b.column(0).to_pylist(),b.column(1).to_pylist()))
            skip=blocked([(u or '',t or '') for u,t in rows])
            group=[]
            pos=o.tell()
            for j,(u,t) in enumerate(rows):
                if j in skip:
                    counts['overlap']+=1
                    continue
                if not u or not t or not t.strip():
                    counts['empty']+=1
                    continue
                idx=len(group)
                s.write((json.dumps(dict(id=f'{i}-{pos}-{idx}',contents=t),ensure_ascii=False)+'\n').encode())
                m.write(struct.pack('>16sBQB',hashlib.sha256(u.encode()).digest()[:16],i,pos,idx))
                group.append((u,t))
                counts['accepted']+=1
            if group:
                raw=json.dumps(group,ensure_ascii=False).encode()
                z=pa.compress(raw,codec='zstd')
                o.write(struct.pack('>II',len(z),len(raw)))
                o.write(z)
    if counts['accepted']+counts['overlap']+counts['empty']!=counts['rows']:raise ValueError('accounting')
    counts.update(source=actual,files={str(f):check(f) for f in (search,docs,loc)})
    tmp=receipt.with_suffix('.part')
    tmp.write_text(json.dumps(counts))
    tmp.rename(receipt)
    return counts


def main():
    for d in ('checks','pages','maps','collection'):
        Path(d).mkdir(exist_ok=True)
    with ProcessPoolExecutor(6) as pool:
        pending=set(range(SHARDS))
        active={}
        while active or pending:
            for i in sorted(pending):
                if len(active)>=6:break
                if Path(f'train-{i:05}-of-00098.parquet').exists():
                    pending.remove(i)
                    active[i]=pool.submit(prepare,i)
            for i,job in list(active.items()):
                if job.done():
                    x=job.result()
                    print(i,x['accepted'],x['overlap'],flush=True)
                    del active[i]
            if active or pending:time.sleep(10)
    if not Path('lucene').exists():
        status=subprocess.run(['java-runtime/bin/java','-Xmx6g','-XX:ActiveProcessorCount=6','-cp','anserini.jar','io.anserini.index.IndexCollection','-collection','JsonCollection','-input','collection','-index','index.partial','-threads','5','-memoryBuffer','1024'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if status.returncode:raise RuntimeError('Lucene build')
        Path('index.partial').rename('lucene')


if __name__=='__main__':
    with open('prepare.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:main()
        except Exception as exc:
            import traceback
            print(type(exc).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)[-5:]],flush=True)
            sys.exit(1)
