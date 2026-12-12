"""Use Pyserini's SimpleSearcher and a bounded Parquet lookup in a loopback guest."""
import json,os,sys,sqlite3,subprocess,time,urllib.request
from pathlib import Path
from http.server import BaseHTTPRequestHandler,HTTPServer
host=('127.0.0.1',18544)
url='http://127.0.0.1:18544/'
def serve():
    root=Path('/app')
    java=root/'lib/jdk4py/java-runtime'
    os.environ.update(JAVA_HOME=str(java),JVM_PATH=str(java/'lib/server/libjvm.so'))
    import jnius_config
    jnius_config.set_classpath('/app/anserini.jar')
    jnius_config.add_options('-Xms256m','-Xmx1024m','-XX:ActiveProcessorCount=2')
    from jnius import autoclass
    import pyarrow.parquet as pq
    searcher=autoclass('io.anserini.search.SimpleSearcher')('/app/bm25')
    db=sqlite3.connect('file:/app/docs.db?mode=ro&immutable=1',uri=True)
    if searcher.get_total_num_docs()!=db.execute('select count(*) from docs').fetchone()[0]:raise ValueError('index coverage')
    def document(docid):
        row=db.execute('select shard,grp,offset from docs where id=?',(docid,)).fetchone()
        if row is None:return None
        shard,grp,offset=row
        for batch in pq.ParquetFile(root/'corpus'/shard).iter_batches(batch_size=8,row_groups=[grp],columns=['docid','text'],use_threads=False):
            if offset<len(batch):
                item=batch.slice(offset,1).to_pylist()[0]
                if str(item['docid'])!=docid:raise ValueError('offset drift')
                return item
            offset-=len(batch)
        raise ValueError('missing row')
    def search(query):
        hits=[]
        for hit in searcher.search(query,5):
            text=json.loads(hit.lucene_document.get('raw'))['contents']
            hits.append(dict(docid=hit.docid,score=hit.score,snippet=text))
        return hits
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            if self.path not in ('/search','/get_document'):return self.send_error(403)
            args=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            result=(search if self.path=='/search' else document)(**args)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(result,ensure_ascii=False).encode())
    server=HTTPServer(host,Handler)
    Path('/tmp/ready').touch()
    server.serve_forever()
def main(name):
    if name=='serve':return serve()
    if name=='init':
        p=subprocess.Popen([sys.executable,__file__,'serve'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        for _ in range(1200):
            if p.poll() is not None:break
            if Path('/tmp/ready').exists():return
            time.sleep(.1)
        raise RuntimeError('search startup failed')
    if name not in ('search','get_document'):raise ValueError('tool')
    with urllib.request.urlopen(url+name,sys.stdin.buffer.read(),timeout=90) as response:sys.stdout.buffer.write(response.read())
if __name__=='__main__':main(sys.argv[1])
