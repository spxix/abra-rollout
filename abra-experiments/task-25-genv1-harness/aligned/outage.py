"""Certify unavailable-service attempts from immutable native and Pi journals."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os
import sys
import study
from study import OUT, abra, cohort, freeze, grade, ledger, read, require, sha
import history
from backends import analysis_host
from collections import Counter

NATIVE = r"""
root,rows=json.load(sys.stdin)
out=[]
for ident,src in rows:
 (file,)=src
 p=Path(root)/ident["session"]/"state"/file
 need(p.resolve()==p)
 raw=p.read_bytes()
 need(digest(raw)==src[file])
 tags=[(e.get('customType'),e.get('data'))for e in (json.loads(l)for l in raw.splitlines() if l.strip())]
 need([d["id"] for k,d in tags if k=="runner_request_start"]==[ident["task"]])
 out.append(dict(tail=[k for k,v in tags[-4:]],http=[(v["status"],v["quota"])for k,v in tags if k=="abra.native.failure"],errors=[v["kind"]for k,v in tags if k=='abra.native.incident']))
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""


def local(b, path):
    inc = read(path)
    s = ledger.Sample(**inc["sample"])
    e = inc["incident"]
    require(e["stage"] == "audit")
    rid, cid = e["key"][1].split("/")
    d = b / "runs" / rid
    rec = read(d / "receipt.json")
    require(rec["run_id"] == rid and rec["kind"] == "answer" and rec["ids"] == [cid])
    require(rec["inputs"][cid]["sample"] == vars(s) and (d / "settled.json").is_file())
    require(
        not (b / s.path / "score.json").exists()
        and not (b / s.path / "answer.json").exists()
    )
    proof = read(d / (cid + ".archive.json"))
    x, v = grade.original(b, s, proof, "answer")
    h = x["http_attempts"]
    r = x["receipt"]
    n = r.get("native", {})
    ident = proof["identity"]
    native = bool(n)
    require(ident["run"] == rid and x["source"]["verified"] and r["archive_verified"])
    require(r["kill_ok"] and r["export_ok"] and r["required_artifact"] == "model.patch")
    require(r["network"] == "none" and r["solve_user"] == r["image_user"])
    require(
        r["patch_sha256"] == sha(v["model.patch"])
        and r["patch_bytes"] == len(v["model.patch"])
    )
    require(
        r["stop_reason"] == proof["stop"] == "error"
        and not r["budget_exhausted"]
        and not x["ready_conflict"]
    )
    st = abra.cli("status", rid, "--json")
    require(
        st["status"] in ("COMPLETED", "FAILED")
        and st["runId"] == rid
        and st["cleanup"]["state"] == "completed"
    )
    (row,) = st["result"]
    require(
        row["sessionId"] == ident["session"]
        and row["taskId"] == ident["task"]
        and row["id"] == cid
    )
    req = [t for k, t in x["wire"] if k == "abra.request"]
    ans = [t for k, t in x["wire"] if k == "abra.response"]
    require(h and not any(t.get("finish_reason") == "length" for t in ans))
    if native:
        require(n["reason"] == "running" and not n["quota"] and n["calls"] == len(ans))
        require(
            len(req) == len(h) == len(ans) + 1
            and all(z["status"] == 200 for z in h[:-1])
        )
    else:
        require(h[-1]["status"] == 503 and ans and not ans[-1].get("finish_reason"))
    when = datetime.fromtimestamp(
        r["answer_finished_ms"] / 1000, timezone.utc
    ).isoformat()
    require("2026-12-20T12:58:40" < when < "2026-12-20T13:04:00")
    evidence = dict(
        case=sha(s.case.encode()),
        sample=s.index,
        identity=ident,
        stage=e["stage"],
        at=e["at"],
        finished=when,
        archive=proof["archive_sha256"],
        incident=sha(path.read_bytes()),
        patch_bytes=r["patch_bytes"],
        worktree_bytes=r["worktree_bytes"],
        patch=r["patch_sha256"],
        stop=proof["stop"],
        requests=len(req),
        responses=len(ans),
        headers=Counter(str(z["status"]) for z in h),
        last=h[-1]["status"],
        oom=r.get("oom_observed"),
        cleanup="completed",
        commit=read(b / "config.json")["commit"],
    )
    return evidence, [ident, x["source"]["sources"]]


def native_evidence(r, tag):
    require(tag["tail"][-1] == "abra.native.incident" and len(tag["errors"]) == 1)
    if tag["http"] == [[503, False]]:
        require(tag["tail"][-2] == "abra.native.failure" and r["last"] is None)
        return "service_503"
    require(
        not tag["http"] and r["last"] == 200 and tag["errors"] == ["AssertionError"]
    )
    require(
        tag["tail"][-3:] == ["abra.http", "abra.native.first", "abra.native.incident"]
    )
    return "stream_interrupted"


def collect(label):
    b, c = cohort(label)
    conf = read(b / "config.json")
    require(label.endswith("-bio") and conf["model"] == study.MODELS["bio"]["model"])
    analysis_host.configure(conf)
    require((c / "manual").is_file())
    proofs = sorted((OUT / "checks/outage").glob("*/result.json"))
    unavailable = [p for p in proofs if read(p).get("status") == 503]
    require(len(unavailable) >= 2)
    paths = [
        p
        for p in b.glob("quarantine/*/*/*/incident.json")
        if not (
            c / "pressure" / (read(p)["incident"]["key"][1].split("/")[0] + ".json")
        ).is_file()
    ]
    pending = []
    for p in paths:
        rid = read(p)["incident"]["key"][1].split("/")[0]
        if not (c / "outage" / (rid + ".json")).exists():
            pending.append(p)
    for i in range(0, len(pending), 6):
        with ThreadPoolExecutor(3) as pool:
            futures = [pool.submit(local, b, p) for p in pending[i : i + 6]]
            batch = []
            for p, f in zip(pending[i : i + 6], futures, strict=True):
                try:
                    batch.append(f.result())
                except Exception as e:
                    import traceback

                    print(
                        "review",
                        label,
                        read(p)["incident"]["key"][1][:8],
                        type(e).__name__,
                        [
                            (x.name, x.lineno)
                            for x in traceback.extract_tb(e.__traceback__)[-3:]
                        ],
                        flush=True,
                    )
        if not batch:
            continue
        tags = (
            [None] * len(batch)
            if label == "pi-bio"
            else history.remote(NATIVE, [v for _, v in batch])
        )
        for (ev, _), tag in zip(batch, tags, strict=True):
            reason = "service_503" if tag is None else native_evidence(ev, tag)
            ev.update(
                reason=reason,
                trace=tag,
                decision="verify_original_patch"
                if ev["patch_bytes"]
                else "repair_service",
                probes=[sha(p.read_bytes()) for p in unavailable[:2]],
            )
            freeze(c / "outage" / (ev["identity"]["run"] + ".json"), ev)
    results = list(map(read, (c / "outage").glob("*.json")))
    print(
        label,
        len(paths),
        Counter((r["reason"], r["decision"]) for r in results),
        flush=True,
    )
    require(len(results) == len(paths))


if __name__ == "__main__":
    os.umask(0o077)
    for k in sys.argv[1:]:
        try:
            collect(k)
        except Exception as e:
            import traceback

            print(
                k,
                type(e).__name__,
                [
                    (f.name, f.lineno)
                    for f in traceback.extract_tb(e.__traceback__)[-4:]
                ],
                flush=True,
            )
