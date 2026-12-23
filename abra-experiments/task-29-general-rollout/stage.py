"""Read back the selected cohort while deferred items retain their recovery references."""
from settlement import *
from backends import analysis_host
from subscription import failure


def export(n):
    r=root_for(n)
    c=read(r/"runtime.json")
    analysis_host.configure(c)
    snap=read(checkpoint(n))
    summary=snap["training"]
    index=FRAMEWORK/"experiments"/r.name/"exports"/("training-"+summary["sha256"]+".jsonl")
    d.protected(index,0o600)
    require(sha(index.read_bytes())==summary["sha256"])
    rows=list(map(json.loads,index.read_bytes().splitlines()))
    require(len(rows)==len({x["sample_sha256"] for x in rows})==summary["rows"])
    require(all(x["selected"] and all(decisions.select(x).values()) and x["version"]==d.training.version() and
                sha(encoded(x["source"]))==x["source_sha256"] for x in rows))
    for key in ["supervision_tokens","images","full_tokens"]:
        require(sum(x["k3"][key] for x in rows)==summary[key])
    name=r.name+"-interim"
    lock=d.protect()
    try:
        with ThreadPoolExecutor(2) as pool:
            coverage=pool.submit(coverage_metrics.summarize,d,rows)
            proof=d.run({f"part-{n-1:05}.parquet":rows},name)
            require(proof["totals"]["supervision_tokens"]==summary["supervision_tokens"])
            freeze(r/"checks/interim-coverage.json",coverage.result())
    finally:
        lock.close()
    print(now(),name,proof["totals"],flush=True)


if __name__=="__main__":
    os.umask(0o077)
    try:
        export(int(sys.argv[1]))
    except Exception as exc:
        failure(exc)
        sys.exit(1)
