"""Project live first requests and completed latency records. No model content in outputs."""

import sys
import statistics
from study import (
    LABELS,
    OUT,
    PEER,
    campaign,
    cohort,
    freeze,
    ledger,
    read,
    require,
    sha,
)
from backends import analysis_host, audit
import gates
import history
from verify import matched as compare

LIVE = r"""
root,records=json.load(sys.stdin)
out=[]
for record in records:
 sid=record["session"]
 need(re.fullmatch(r'ses_[a-zA-Z0-9_-]+',sid))
 folder=Path(root)/sid/'state'
 need(folder.resolve()==folder)
 hits=[]
 for f in folder.glob("*.jsonl"):
    need(f.resolve()==f)
    with f.open('rb') as src:
        init=False
        first=None
        task=None
        tools=None
        for line in src:
            if not line.endswith(b'\n'): break
            row=json.loads(line)
            t=row.get("customType")
            if t=='runner_request_start': task=row['data']['id']
            if t=='abra.context' and first is None:
                tools=[v.get('function',{}).get('name') for v in row['data'].get('tools',[])]
            if t=='abra.request':
                req=row['data']
                if first is None:
                    first=req
                elif init and req.get('replay'):
                    hits.append(dict(task=task,context=first['context'],model=first['params']['model'],limit=first['output_limit'],sample={k:first['params'].get(k) for k in ('stream','stream_options','store','reasoning_effort')},tools=tools,first_input=inp,reasoning=reason,replay=req['replay'][0]==reason))
                    break
            if t=='abra.response' and not init:
                reason=row['data']['reasoning']
                inp=row['data']['prompt_tokens']
                init=True
 need(len(hits)==1)
 out.extend(hits)
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""


def inspect(h):
    labels = [k for k in LABELS if k.startswith(h + "-")]
    payload = []
    for k in labels:
        b, checks = cohort(k)
        c = read(b / "config.json")
        analysis_host.configure(c)
        require(analysis_host.sessions(c) == history.HOST)
        rid = read(checks / "launch.json")["run"]
        item = read(b / "runs" / rid / "receipt.json")
        require(item["run_id"] == rid and item["kind"] == "answer")
        obs = read(b / "runs" / rid / "observed.json")
        (case,) = obs["cases"]
        require(case["id"] in item["inputs"])
        s = ledger.Sample(**item["inputs"][case["id"]]["sample"])
        require(s == next(iter(ledger.manifest(b, campaign.BASE))))
        payload.append(dict(run=rid, session=case["sessionId"]))
    data = history.remote(LIVE, payload)
    pi = gates.packet(PEER, s)[1]
    ref = next(x for t, x in pi["wire"] if t == "abra.request")
    for x, k, v in zip(data, labels, payload, strict=True):
        c = read(cohort(k)[0] / "config.json")
        require(
            x["model"] == audit.fingerprint(c["model"])
            and x["limit"] == 65536
            and x["task"]
        )
        require(all(ref["params"][key] == val for key, val in x["sample"].items()))
        require(x["replay"] and x["reasoning"]["reasoning_content"] != sha(b""))
        if h == "pi":
            require(x["context"] == ref["context"])
            x["tools"] = ref["tools"]
        else:
            from verify import LOCAL

            require(set(x["tools"]) == (LOCAL if h == "agy" else {"bash"}))
        x.update(v)
    pair = None
    if h != "pi":
        (pair,) = history.remote(
            compare.CONTEXTS,
            [[dict(session=x["session"], initial=x["context"]) for x in data]],
        )
        require(
            pair["tools"] == "exact"
            and pair["context"]
            in (
                ["exact"]
                if h != "agy"
                else ["exact", "temp_path", "path_uuid", "time_or_run_metadata"]
            )
        )
    freeze(
        OUT / "checks" / f"{h}-wire.json",
        dict(first=dict(zip(labels, data)), pair=pair),
    )
    print(h, "ok", pair and pair["context"], [v["first_input"] for v in data])


LATENCY = r"""
from datetime import datetime
root,records=json.load(sys.stdin)
out=[]
def stamp(v):return round(datetime.fromisoformat(v['timestamp'].replace('Z','+00:00')).timestamp()*1000)
for ident,sources in records:
  (f,)=sources
  path=Path(root)/ident['session']/'state'/f
  need(path.resolve()==path)
  body=path.read_bytes()
  need(digest(body)==sources[f])
  turns=[]
  first={}
  calls={}
  for v in map(json.loads,filter(bytes.strip,body.splitlines())):
    k=v.get('customType')
    d=v.get('data',{})
    if k=='abra.request':
        turns.append([stamp(v),None,None,None,None,None,bool(d.get('checkpoint'))])
    if k=='abra.http' and turns:
        turns[-1][1]=stamp(v)
    if k=='abra.native.first' and turns:
        turns[-1][2]=d['first_ms']
    if k=='abra.response' and turns:
        turns[-1][3:6]=[stamp(v),d.get('prompt_tokens'),d.get('completion_tokens')]
  out.append(turns)
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""


def timing(packets):
    import math

    inputs = [(a["identity"], x["source"]["sources"]) for a, x in packets]
    for turns in history.remote(LATENCY, inputs):

        def quant(v):
            return (
                [
                    round(statistics.median(v), 2),
                    round(sorted(v)[math.ceil(len(v) * 0.95) - 1], 2),
                ]
                if v
                else None
            )

        yield dict(
            n=len(turns),
            first_ms=quant([f - t for t, h, f, *_ in turns if f]),
            header_ms=quant([h - t for t, h, *_ in turns if h]),
            long_rate=quant(
                [
                    1000 * out / (r - t)
                    for t, h, f, r, inp, out, c in turns
                    if r and r > t and (out or 0) >= 500 and not c
                ]
            ),
            elapsed=sum(r - t for t, h, f, r, *_ in turns if r),
            begin=turns[0][0],
            end=turns[-1][3],
            slow=sum((h or t) - t > 10000 for t, h, *_ in turns),
            summary_ms=sum(r - t for t, h, f, r, inp, out, c in turns if r and c),
            complete=sum(bool(r) for t, h, f, r, *_ in turns),
        )


if __name__ == "__main__":
    inspect(sys.argv[1])
