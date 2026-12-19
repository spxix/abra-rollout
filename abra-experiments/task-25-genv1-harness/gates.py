"""Verify the pilot against Task-20, replay verification, and check journal-only bindings."""

import importlib.util
import re
import sys

from backends import audit
from core import archive, replay
from core.files import freeze, read, sha

import native
from experiment import (
    BASE,
    HERE,
    KD,
    MAIN,
    ROOT,
    align,
    analysis_host,
    campaign,
    ledger,
    require,
)
from history import T22, remote


def cohort(label):
    if label == "swap":
        return MAIN, ROOT / "checks"
    h, m = label.split("-")
    root, batch = native.paths(h, m)
    return batch, root / "checks" / m


def packet(batch, s):
    folder = batch / s.path
    ans = read(folder / "answer.json")
    ident = ans["identity"]
    require(ans["sample"] == vars(s))
    path = archive.packet(batch, s, "answer") / ident["run"] / "archive.json"
    require(sha(path.read_bytes()) == ans["artifacts"]["archive_sha256"])
    a = read(path)
    require(
        a["source"]["verified"]
        and a["source"]["session"] == ident["session"]
        and a["source"]["task"] == ident["task"]
    )
    return ans, a


# Read only the identity-bound metadata needed to audit the running protocol.
TAGS = r"""
root,records=json.load(sys.stdin)
out=[]
for ident,sources in records:
  sid=ident['session']
  need(re.fullmatch(r'ses_[a-zA-Z0-9_-]+',sid))
  (file,)=sources
  need(Path(file).name==file and file.endswith('.jsonl'))
  path=Path(root)/sid/'state'/file
  need(path.resolve()==path)
  data=path.read_bytes()
  need(digest(data)==sources[file])
  entries=[json.loads(line) for line in data.splitlines() if line.strip()]
  need([e['data']['id'] for e in entries if e.get('customType')=='runner_request_start']==[ident['task']])
  tags=[(e.get('customType'),e.get('data')) for e in entries]
  uses=[{k:v[k] for k in ('model','limit','endpoint','effort','messages')} for t,v in tags if t=='abra.summary']
  cuts=[dict(before=e['tokensBefore'],output=e['usage']['output'],installed=digest(e['summary'].encode())) for e in entries if e.get('type')=='compaction']
  acts=[a for t,v in tags if t=='abra.native.actions' for a in v]
  obs=[m for t,v in tags if t=='abra.native.observations' for m in v['messages']]
  commands=[]
  for a in acts:
      try:commands.append(json.loads(a['function']['arguments']).get('command',''))
      except Exception:pass
  com=[v for v in commands if isinstance(v,str) and re.search(r'\bgit\s+(?:-\S+\s+)*commit\b',v)]
  out.append(dict(uses=uses,cuts=cuts,actions=len(acts),observations=len(obs),commit_commands=len(com),errors=sum(t=='abra.native.failure' for t,v in tags)))
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""


def trace(packets):
    return remote(TAGS, [(x["identity"], p["source"]["sources"]) for x, p in packets])


def routing(row):
    expect = read(HERE / "checks/kd/receipt.json")["sandbox"]
    for x in row["uses"]:
        require(
            x["model"] == KD["model"]
            and x["effort"] == "max"
            and x["endpoint"] == expect
            and x["limit"] in (8192, 13107)
            and re.fullmatch("[a-f0-9]{64}", x["messages"])
        )
    return len(row["uses"]) == len(row["cuts"])


def pilot(label):
    batch, checks = cohort(label)
    state = read(batch / "status.json")
    n = state["scored"]
    require(
        1 <= n <= 3
        and not any(
            state[k]
            for k in (
                "reserved_runs",
                "holds",
                "unknown",
                "quota_paused",
                "judge_paused",
                "quarantined",
            )
        )
    )
    require(read(batch.parent / "allocation.json")[batch.name]["target"]["slots"] == 0)
    c = read(batch / "config.json")
    analysis_host.configure(c)
    rows = ledger.manifest(batch, campaign.BASE)
    selected = list(rows)[:n]
    packets = [packet(batch, s) for s in selected]
    traces = trace(packets)
    if label == "swap":
        spec = importlib.util.spec_from_file_location("earlier", T22 / "experiment.py")
        mod = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(T22))
        spec.loader.exec_module(mod)
        mod.ROOT, mod.MAIN, mod.CHECKS, mod.THRESHOLD, mod.arm, mod.align = (
            ROOT,
            MAIN,
            checks,
            None,
            "swap",
            align,
        )
        require(all(routing(t) for t in traces))
        mod.accept()
    else:
        h, m = label.split("-")
        native.align(h, m)
        native.install(h, m)
        proofs = []
        for s, (ans, a), tr in zip(selected, packets, traces, strict=True):
            before, old = packet(BASE / "t20-main", s)
            require(
                all(
                    ans["identity"][k] != before["identity"][k]
                    for k in ("session", "task", "run")
                )
            )
            r = a["receipt"]
            require(
                all(
                    r[k] == old["receipt"][k]
                    for k in (
                        "image",
                        "image_id",
                        "base_sha",
                        "timeout_sec",
                        "network",
                        "solve_user",
                        "prompt_sha256",
                    )
                )
            )
            require(r["archive_verified"] and r["kill_ok"] and r["export_ok"])
            require(
                r["native"]["harness"] == h
                and r["native"]["actions"] == tr["actions"]
                and not tr["errors"]
                and not tr["uses"]
            )
            qs = [v for k, v in a["wire"] if k == "abra.request"]
            rs = [v for k, v in a["wire"] if k == "abra.response"]
            require(
                qs[0]["native"]
                and qs[0]["output_limit"] == 65536
                and qs[0]["params"]["model"] == audit.fingerprint(c["model"])
            )
            require(
                all(
                    q["params"]["reasoning_effort"] == audit.fingerprint("max")
                    for q in qs
                )
            )
            require(tr["actions"] > 0 and tr["observations"] > 0)
            score = read(batch / s.path / "score.json")
            require(
                score["answer_sha256"]
                == sha((batch / s.path / "answer.json").read_bytes())
                and score["result"] == replay.recorded_score(batch, s, rows[s])
            )
            vp = batch / s.path / "verification.json"
            proofs.append(
                dict(
                    case=sha(s.case.encode()),
                    sample=s.index,
                    identity=ans["identity"],
                    verify=read(vp)["identity"] if vp.exists() else None,
                    requests=len(qs),
                    max_output=qs[0]["output_limit"],
                    model=c["model"],
                    effort="max",
                    first_input=rs[0]["prompt_tokens"],
                    output=sum(v["completion_tokens"] for v in rs),
                    native=r["native"],
                    patch_bytes=r["patch_bytes"],
                    termination=ans["termination"],
                    score=score["result"]["score"],
                    label=score["result"].get("label"),
                    replayed=True,
                )
            )
        require(any(x["verify"] for x in proofs))
        freeze(checks / "pilot.json", proofs)
    freeze(checks / "journal.json", traces)
    print(label, "passed", n, len(traces[0]["uses"]), traces[0]["observations"])


if __name__ == "__main__":
    pilot(sys.argv[1])
