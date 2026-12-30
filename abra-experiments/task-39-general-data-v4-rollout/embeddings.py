"""Resume bounded HTTP ranges into one private file. Never unpickle publisher data."""
from sources import RAW, read, secure, sha, save
from concurrent.futures import ThreadPoolExecutor
import os, urllib.request, time, fcntl, shutil

folder=RAW/'orindex'
pin=read(folder/'tree.json')
assert pin['revision']=='a4240938a009d3dc6a6f733439928cd7a112609c'
meta,=[x for x in pin['files'] if x['rfilename']=='qwen3-embedding-8b/corpus.pkl']
length=meta['size']
url='https://huggingface.co/datasets/OpenResearcher/OpenResearcher-Indexes/resolve/'+pin['revision']+'/'+meta['rfilename']
dest=folder/'corpus.pkl'
tmp=folder/'corpus.partial'
size=64*1024**2


def block(i):
    p=folder/'ranges'/str(i)
    if p.exists():
        secure(p)
        return True
    start=i*size
    end=min(length,start+size)-1
    for turn in range(12):
        if shutil.disk_usage(folder).free < 45*1024**3:
            print("disk pressure",flush=True)
            return False
        try:
            req=urllib.request.Request(url+'?download=true&ts='+str(time.time_ns()),headers={'Range':f'bytes={start}-{end}'})
            with urllib.request.urlopen(req,timeout=100) as r:
                if r.status!=206 or r.headers.get('Content-Range')!=f'bytes {start}-{end}/{length}':
                    raise ValueError('range')
                while data:=r.read(1024**2):
                    if start+len(data)>end+1: raise ValueError('size')
                    start+=os.pwrite(fd,data,start)
            if start==end+1:
                os.fdatasync(fd)
                save(p,dict(end=end))
                if i%10==0: print(i,end,flush=True)
                return True
        except Exception as e:
            print(i,type(e).__name__,getattr(e,'code',None),flush=True)
            time.sleep(min(60,2**turn))
    return False


if __name__=='__main__':
    secure(folder)
    with (folder/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not dest.exists():
            (folder/'ranges').mkdir(exist_ok=True)
            secure(folder/'ranges')
            fd=os.open(tmp,os.O_CREAT|os.O_WRONLY|os.O_NOFOLLOW,0o600)
            secure(tmp)
            n=(length+size-1)//size
            with ThreadPoolExecutor(8) as pool:
                done=sum(pool.map(block,range(n)))
            os.close(fd)
            assert done==n and sha(tmp)==meta['lfs']['sha256']
            tmp.rename(dest)
        secure(dest)
        print("complete",dest.stat().st_size)
