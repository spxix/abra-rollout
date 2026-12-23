"""Read-only deepseek-v4.1-flash measurement of sealed Task-29 tracks."""
import ast
import base64
import gzip
import io
import json
import shlex
import sys
import traceback
import zipfile
from array import array
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from types import SimpleNamespace

MODEL = "deepseek-v4.1-flash"
REFERENCE = Path("/SPXvePFS/model/DeepSeek-V4.1-Flash-1214")
HERE = Path(__file__).resolve().parent
T21 = HERE.with_name("task-21-genv1-regression")


def encode(ms, tools, skip):
    import behavior
    import encoding as e
    import flash_reference as ref
    from reader import check, digest, fingerprint

    prompt, media = e.encode_messages(
        ref.attach(ms, tools), thinking_mode="thinking", reasoning_effort="max",
        drop_thinking=False, return_multi_modal_data=True,
    )
    tokenizer = behavior.tokenizer()
    ids = e.tokenize_prompt(prompt, tokenizer)
    a, b, c, d, i = [tokenizer.backend_tokenizer.token_to_id(x) for x in (
        e.ASSISTANT_SP_TOKEN, e.thinking_start_token, e.thinking_end_token,
        e.eos_token, e.IMAGE_PLACEHOLDER)]
    check(None not in (a, b, c, d, i))
    costs = list(map(ref.image_cost, media["images"]))
    check(ids.count(i) == len(costs))
    if costs:
        it = iter(costs)
        ids = [x for x in ids for _ in range(next(it) if x == i else 1)]
    if ms[-1]["role"] == "tool":
        # An incomplete context gets a generation header. It belongs to the next segment.
        check(ids[-2:] == [a, b])
        del ids[-2:]
    starts = [j + 2 for j, t in enumerate(ids) if t == a and ids[j + 1] == b]
    ends = [j + 1 for j, t in enumerate(ids) if t == d]
    check(len(starts) == ids.count(a) == len(ends) == sum(m["role"] == "assistant" for m in ms))
    check(ms[-1]["role"] == "tool" or len(ids) == ends[-1])
    check(0 <= skip < len(starts))
    targets, thoughts = [], []
    for start, end in zip(starts, ends, strict=True):
        thoughts.append(ids.index(c, start, end) - start)
        targets.append(digest(array("I", ids[start:end]).tobytes()))
    count = sum(t-s for s,t in zip(starts[skip:],ends[skip:],strict=True))
    truncated = sum(max(0,t-max(s,400000)) for s,t in zip(starts[skip:],ends[skip:],strict=True))
    return dict(id=fingerprint([ms, tools]), full_tokens=len(ids), supervision_tokens=count,
                thought=sum(thoughts[skip:]), last=thoughts[-1], turns=len(starts)-skip,
                images=len(costs), at=starts[skip], truncated=truncated,
                digest=digest(array("I", ids).tobytes())), targets, starts


def measure(r):
    import reader
    import segments
    import behavior
    import coverage_metrics
    from reader import check
    events, _ = reader.source_rows(r["source"])
    messages, tools, trace = reader.project(events)
    h = r["projection_sha256"]
    check(reader.fingerprint([messages, tools]) == h)
    parts, _ = segments.split(events, messages, tools, trace)
    ref, labels, starts = encode(messages, tools, 0)
    out = []
    for n, (ms, lo, start, end) in enumerate(parts):
        x, targets, _ = (ref, labels, starts) if len(parts) == 1 else encode(ms, tools, start-lo)
        check(targets == labels[lo:end] and x["turns"] == end-start)
        out.append(dict(x, segment=n, retained_from=lo, target_start=start,
                        target_end=end, original_at=starts[start]))
    check(sum(x["supervision_tokens"] for x in out) == ref["supervision_tokens"])
    flags = {}
    if "termination" in r:
        tok = SimpleNamespace(model=SimpleNamespace(encode_ordinary=behavior.tokenize))
        coverage = coverage_metrics.measure(tok, r)
        flags = coverage["flags"]
        check(coverage["thought"] == ref["thought"])
    return dict(original_id=h, original_tokens=ref["full_tokens"], parts=out, flags=flags)


def run(payload):
    result = []
    for item in json.loads(gzip.decompress(payload)):
        try:
            result.append(measure(item))
        except Exception as exc:
            result.append(dict(error=type(exc).__name__, at=[
                (Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)[-5:]]))
    return result


def pack(v):
    d = v.d
    literals = {n.targets[0].id: ast.literal_eval(n.value)
                for n in ast.parse((T21/"remote.py").read_text()).body
                if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                and n.targets[0].id in ("PINS", "ABI", "BOOT")}
    out = io.BytesIO()
    hashes = {}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        def put(name, data, lock=None):
            hashes[name] = v.sha(data)
            v.require(lock is None or lock == hashes[name])
            z.writestr(name, data)
        for path, h in literals["PINS"].items():
            put(Path(path).name, (REFERENCE/path).read_bytes(), h)
        lib = d.WORK/".local/omni/search-env/lib/python3.12/site-packages/tokenizers/tokenizers.abi3.so"
        put("tokenizers.abi3.so", lib.read_bytes(), literals["ABI"])
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(d.bundle()))) as t:
            for name in ("joined.py","reader.py","segments.py"):
                put(name, t.read(name))
        for name, p in [("flash_reference.py",T21/"delivery.py"),("behavior.py",T21/"behavior.py"),
                        ("coverage_metrics.py",HERE/"coverage_metrics.py"),("flash_measure.py",Path(__file__))]:
            put(name,p.read_bytes())
    return literals["BOOT"],out.getvalue(),hashes


def collect(v, parents):
    boot, code, pins = pack(v)
    root = v.PRIVATE/"flash-measure"
    root.mkdir(mode=0o700, exist_ok=True)
    v.d.protected(root,0o700)
    cmd = ("umask 077; export TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 "
           "RAYON_NUM_THREADS=1; nice -n 10 python3 -B -c "+shlex.quote(boot)+" flash_measure")
    def work(job):
        version, j, rows = job
        data = v.encoded(rows)
        key = v.sha(v.encoded(pins)+data)
        path = root/(version+"-"+str(j)+".json")
        if not path.exists():
            body = str(len(code)).encode()+b"\n"+code+gzip.compress(data, compresslevel=2)
            reply = json.loads(gzip.decompress(v.analysis_host.ssh(cmd,body)))
            if "error" in reply:
                print(reply["error"],reply["where"],flush=True)
                raise ValueError("worker")
            result = reply["result"]
            errors = Counter((x["error"],str(x["at"])) for x in result if "error" in x)
            if errors:
                print(version,j,errors.most_common(3),flush=True)
                raise ValueError("encoding")
            v.freeze(path,dict(key=key, rows=result))
        v.d.protected(path,0o600)
        stored=v.read(path)
        v.require(stored["key"]==key)
        v.require([x["original_id"] for x in stored["rows"]]==[x["projection_sha256"] for x in rows])
        return stored["rows"]
    jobs = []
    for version, shards in parents.items():
        keys = ["source","projection_sha256"]
        if version==v.V2:
            keys += ["termination","sample_sha256","k3"]
        rows = [{k:x[k] for k in keys} for group in shards.values() for x in group]
        for j in range(0,len(rows),180):
            jobs.append((version,j,rows[j:j+180]))
    measured={}
    with ThreadPoolExecutor(6) as pool:
        pending=[pool.submit(work,job) for job in jobs]
        try:
            for i, f in enumerate(as_completed(pending)):
                for x in f.result():
                    v.require(x["original_id"] not in measured)
                    measured[x["original_id"]]=x
                if i%6==0 or i+1==len(jobs):
                    print("measured",len(measured),flush=True)
        finally:
            for f in pending:
                f.cancel()
    return measured,pins


def main():
    import versions as v
    v.configure()
    v.analysis_host.configure(v.read(v.root_for(1)/"runtime.json"))
    lock = v.d.protect()
    for version in (v.V1,v.V2,v.V3):
        v.validate_release(version)
    parents = v.load_parts()
    measured, pins = collect(v, parents)
    print("verified parents",len(measured),flush=True)


if __name__=="__main__":
    from subscription import failure
    try:
        main()
    except Exception as e:
        failure(e)
        sys.exit(1)
