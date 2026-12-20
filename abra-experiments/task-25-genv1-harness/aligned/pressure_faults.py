"""Verify old DSH transport interruptions without editing scores, receipts or quarantines."""

import os
import sys

import incident
import history
from backends import analysis_host
from study import abra, bind, freeze, grade, ledger, read, require, sha

INITIAL = "5b4a920c6a0bffe0b62b6dcd7cebb8c12a836e7a"
# DSH 0.3.0rc2 replays zero-usage Pi objects. Mirror pi-ai 1.10.0
# estimate.js + simple-options.js. The unlogged final tool result is omitted.
SIZE = r"""
import math
root,records=json.load(sys.stdin)
def chars(s):return len(s.encode('utf-16-le'))//2
def estimate(n):return math.ceil(n/3.5)
def size(x):
 if isinstance(x,str):return chars(x)
 return sum(chars(t['text']) for t in x if t['type']=='text')
def cap(n):
 room=385536-n-max(4096,math.ceil(.15*n))
 if room<32768:room=min(32768,385536-n-4096)
 return max(1,min(65536,room))
out=[]
for ident,src in records:
 (name,)=src
 p=Path(root)/ident['session']/'state'/name
 need(p.resolve()==p)
 raw=p.read_bytes()
 need(digest(raw)==src[name])
 events=[json.loads(l) for l in raw.splitlines() if l.strip()]
 need([e['data']['id'] for e in events if e.get('customType')=='runner_request_start']==[ident['task']])
 prefix=history=tools=actions=0
 sizes=[]; reads=[]; cmds=0; observed=[]
 for e in events:
    tag=e.get('customType')
    data=e.get('data') or {}
    msg=e.get('message') or {}
    if tag=='abra.context':
        prefix=sum(estimate(size(m['content'])) for m in data['messages'] if m['role']=='user')
    if tag=='abra.native.observations':
        observed.extend(estimate(size(m['content'])) for m in data['messages'])
        tools+=sum(estimate(size(m['content'])) for m in data['messages'])
    if tag=='abra.native.actions':
        commands=[json.loads(a['function']['arguments']).get('command','') for a in data]
        cmds=len(commands)
        reads=[bool(re.search(r'\b(cat|sed|tail|head|rg|grep|diff|show|log|find|pytest|test|awk|nl|python3?|ls|make|cargo|npm|go|git|less|more)\b',s))for s in commands]
        actions=sum(chars(f['name'])+chars(json.dumps(json.loads(f['arguments']),ensure_ascii=False,separators=(',',':')))for f in [a['function']for a in data])
    if tag=='abra.request':
        need(not data['checkpoint'] and data['output_limit']==65536)
    if msg.get('role')=='assistant':
        sizes.append(prefix+history+tools)
        history+=estimate(actions+sum(chars(b.get('thinking')or b.get('text')or '')for b in msg['content']))
        actions=0
 n=prefix+history+tools
 need((events[-1].get('customType')=='abra.native.incident' and events[-1]['data']['kind']=='AssertionError'))
 out.append(dict(tool_count=cmds,reads=sum(reads),max_observed=max(observed or [0]),turns=len(sizes),prefix=prefix,previous=sizes[-1],estimated=n,output_bound=cap(n),needed=max(0,278261-n)))
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""


def identify(label):
    b, c, cfg = bind(label)
    require(cfg["commit"] == INITIAL and label.startswith("dsh-"))
    analysis_host.configure(cfg)
    candidates = []
    for p in sorted(
        list(b.glob("quarantine/*/*/*/incident.json"))
        + list(b.glob("incidents/*/incident.json"))
    ):
        inc = read(p)
        if inc["incident"]["stage"] != "audit":
            continue
        rid, cid = inc["incident"]["key"][1].split("/")
        file = c / "pressure" / (rid + ".json")
        if file.exists():
            continue
        s = ledger.Sample(**inc["sample"])
        proof = read(b / "runs" / rid / (cid + ".archive.json"))
        x, files = grade.original(b, s, proof, "answer")
        if x["receipt"]["native"]["harness"] != "dsh":
            continue
        old = c / "audit" / (rid + ".json")
        if old.exists():
            ev = read(old)
            require(
                sha(p.read_bytes()) == ev["incident"]
                and ev["identity"] == proof["identity"]
            )
            require(terminal(rid))
        else:
            # Invoke the same immutable receipt, sandbox, wire and event checks as the adjudicator.
            try:
                _, _, u, loc, ev = incident.inspect(label, rid)
            except (ValueError, RuntimeError) as err:
                print("separate review", rid, type(err).__name__, flush=True)
                continue
            require(loc == p and u == proof)
        require(
            all(z.get("status") == 200 for z in x["http_attempts"])
            and not x["receipt"]["oom_observed"]
        )
        require(
            ev["archive"] == proof["archive_sha256"]
            and ev["patch"] == sha(files["model.patch"])
        )
        require(
            ev["case"] == sha(s.case.encode())
            and ev["reason"] == "dsh_exit_after_tool_request"
        )
        require(
            ev["trace"]["error"] == "AssertionError" and not ev["trace"]["failures"]
        )
        require(ev["responses"] == ev["requests"] and ev["stop"] == "error")
        calls = [d for k, d in x["wire"] if k == "abra.response"]
        require(
            calls[-1]["finish_reason"] == "tool_calls"
            and all(x["finish_reason"] != "length" for x in calls)
        )
        ev = dict(
            ev,
            previous_decision=ev["decision"] if old.exists() else None,
            last_total=calls[-1]["total_tokens"],
        )
        candidates.append((file, ev, [proof["identity"], x["source"]["sources"]]))
    if not candidates:
        return
    for (file, ev, _), meta in zip(
        candidates, history.remote(SIZE, [x[-1] for x in candidates]), strict=True
    ):
        require(meta["turns"] == ev["responses"] and meta["tool_count"] > 0)
        decision = "verify_original_patch" if ev["patch_bytes"] else "pending"
        if not ev["patch_bytes"]:
            if meta["output_bound"] < 65536:
                decision = "repair_adapter"
            elif (
                meta["reads"]
                and meta["needed"] <= meta["max_observed"] * meta["tool_count"]
            ):
                decision = "inspect_missing_tool"
        print(ev["identity"]["run"][:8], meta, decision, flush=True)
        if "--save" in sys.argv and decision != "pending":
            freeze(
                file,
                dict(
                    ev,
                    decision=decision,
                    estimate=meta,
                    commit=INITIAL,
                    cleanup="completed",
                ),
            )


def terminal(rid):
    d = abra.cli("status", rid, "--json")
    return (
        d["runId"] == rid
        and d["status"] in ("FAILED", "COMPLETED")
        and d["cleanup"]["state"] == "completed"
    )


if __name__ == "__main__":
    os.umask(0o077)
    identify(sys.argv[1])
