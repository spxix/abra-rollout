"""Extract timings and finish flags for scored empty answers. No message text leaves the host."""
import json
import os
import shlex
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / "general-eval"))
from analysis_host import ssh

REMOTE = r"""
import datetime as dt,json,sys,re
from pathlib import Path
payload=json.load(sys.stdin)
root=Path(payload['root'])
def stamp(x):
    return dt.datetime.fromisoformat(x['timestamp'].replace('Z','+00:00')).timestamp()
def inspect(sid):
    assert re.fullmatch('ses_[A-Za-z0-9_-]+',sid)
    folder=root/sid
    journals=[]
    for f in folder.rglob('state/*.jsonl'):
        if f.name in ('events.jsonl','runner.jsonl'):continue
        assert f.resolve().is_relative_to(folder.resolve())
        with f.open() as stream:
            rows=[json.loads(line) for line in stream if line.strip()]
        if rows and rows[0].get('type')=='session' and not rows[0].get('parentSession'):
            journals.append(rows)
    rows,=journals
    req=[x for x in rows if x.get('customType')=='abra.request']
    res=[x for x in rows if x.get('customType')=='abra.response']
    msg=[x['message'] for x in rows if (x.get('message') or {}).get('role')=='assistant'][-1]
    assert stamp(req[-1]) <= stamp(res[-1])
    parts=msg['content']
    text=parts if isinstance(parts,str) else ''.join(i['text'] for i in parts if i['type']=='text')
    assert not text.strip()
    raw=msg.get('rawStopReason')
    def utc(x):
        return dt.datetime.fromtimestamp(stamp(x),dt.timezone.utc).isoformat(timespec='milliseconds')
    http=[x['data'].get('status') for x in rows if x.get('customType')=='abra.http']
    usage=res[-1]['data'].get('completion_tokens')
    rid=msg.get('responseId','') or ''
    return dict(request_utc=utc(req[-1]),response_utc=utc(res[-1]),
                response_id=rid if re.fullmatch(r'chatcmpl-[a-zA-Z0-9_-]+',rid) else None,
                last_http=http[-1] if http else None,output_tokens=usage if isinstance(usage,int) else None,
                requests=len(req),last_ms=round(1000*(stamp(res[-1])-stamp(req[-1]))),
                elapsed_ms=round(1000*(stamp(res[-1])-stamp(req[0]))),
                raw=raw if raw in (None,'stop','length','error','content_filter','end_turn') else 'other',
                thinking_only=bool(parts) and isinstance(parts,list) and all(i['type']=='thinking' for i in parts))
result={}
for sid in payload['sessions']:
    try:result[sid]=inspect(sid)
    except Exception as exc:result[sid]=dict(error=type(exc).__name__)
print(json.dumps(result))
"""


def inspect(p):
    config = json.loads((p/"config.json").read_bytes())
    target = p/"empty-timing.json"
    data = json.loads(target.read_bytes()) if target.exists() else {}
    pending = {}
    for f in p.glob("scores/*.json"):
        r = json.loads(f.read_bytes())
        if r["reason"] != "empty":
            continue
        sid = r["session_id"]
        if sid not in data or "response_utc" not in data[sid]:
            pending[sid] = {k:r[k] for k in ("id","sample","task_id","run_id","benchmark","sha256")}
    ids = sorted(pending)
    for start in range(0,len(ids),24):
        sessions = ids[start:start+24]
        payload = dict(root=f"/mnt/agenticfs/eval-pre/{config['tenant']}/{config['owner']}/sessions",
                       sessions=sessions)
        result = json.loads(ssh("python3 -c "+shlex.quote(REMOTE),json.dumps(payload).encode(),timeout=120))
        if set(result) != set(sessions):
            raise ValueError("missing session")
        data.update({sid:dict(**pending[sid],**v) for sid,v in result.items()})
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(data,indent=2)+"\n")
        tmp.replace(target)
    print(p.name,Counter((r.get("raw"),"missing" if "error" in r else
          "1800-1805" if 1800000<=r["last_ms"]<1805000 else
          "earlier" if r["last_ms"]<1800000 else "later") for r in data.values()))


if __name__ == "__main__":
    os.umask(0o077)
    for p in ROOT.glob("task9-*"):
        inspect(p)
