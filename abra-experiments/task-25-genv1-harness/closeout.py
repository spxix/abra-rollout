"""Independently certify observed scores where a full-ledger export is inapplicable."""

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from backends import abra, analysis_host, audit
from backends.abra import require
from core import allocation, archive, campaign, decisions, grade, ledger
from core.files import encoded, freeze, read, sha
from training import measure

import finish
import native
from fleet import END, cohort
from history import remote

FAILURE = "248bd658-b59e-40d7-9c23-939f771daac4"
NULL_DEVICE = r"""
root,(ident,src)=json.load(sys.stdin)
(name,)=src
p=Path(root)/ident["session"]/"state"/name
need(p.resolve()==p)
buf=p.read_bytes()
need(digest(buf)==src[name])
data=[json.loads(line) for line in buf.splitlines() if line.strip()]
need([v['data']['id'] for v in data if v.get('customType')=='runner_request_start']==[ident['task']])
actions=[t for v in data if v.get("customType")=="abra.native.actions" for t in v["data"]]
need(all(t["function"]["name"]=="bash" for t in actions))
commands={v["id"]:json.loads(v["function"]["arguments"])["command"] for v in actions}
pairs=[(m["tool_call_id"],str(m["content"]))for v in data if v.get("customType")=="abra.native.observations" for m in v["data"]["messages"]]
need(len(commands)==len(actions) and all(k in commands for k,_ in pairs))
i=next(i for i,(k,t) in enumerate(pairs) if 'OCI runtime exec failed' in t and '/dev/null' in t)
before,reply=pairs[i-1]
need('&& rm -f /dev/null &&' in commands[before] and "open /dev/null" in reply and "no such file or directory" in reply)
need("mknod /dev/null" in commands[pairs[i][0]])
need(len(set(t for k,t in pairs[i:]))==1 and "no such file or directory" in pairs[i][1])
r=dict(actions=len(actions),observations=len(pairs),blocked=len(pairs)-i,blocked_ids=len(set(k for k,v in pairs[i:])),cause="removed_null_device",deletion=digest(commands[before].encode()),recovery=digest(commands[pairs[i][0]].encode()),failure=digest(pairs[i][1].encode()))
sys.stdout.buffer.write(gzip.compress(json.dumps(r).encode()))
"""


def failed_export(batch, cfg, s, rid):
    """A strict 3-hour timeout closes scoring before the patch is consulted."""
    require(batch.name == "t25-mini-gen" and rid == FAILURE)
    d = batch / "runs" / rid
    rec = read(d / "receipt.json")
    (cid,) = rec["ids"]
    require(rec["kind"] == "answer" and rec["inputs"][cid]["sample"] == vars(s))
    require(all(rec[k] == cfg[k] for k in ("owner", "tenant", "commit", "image")))
    path = archive.packet(batch, s, "answer") / rid / "archive.json"
    x = read(path)
    r = x["receipt"]
    src = x["source"]
    n = r["native"]
    q = read(batch / "quarantine" / s.path / "incident.json")
    require(q["sample"] == vars(s) and q["incident"]["stage"] == "archive")
    st = abra.cli("status", rid, "--json")
    (v,) = st["result"]
    require(
        st["runId"] == rid
        and st["cleanup"]["state"] == "completed"
        and v["id"] == cid
        and v["image"] == rec["image"]
    )
    ident = dict(
        run=rid,
        session=v["sessionId"],
        task=v["taskId"],
        execution=x["execution"],
        layout=x["layout"],
    )
    require(
        src["verified"]
        and src["session"] == ident["session"]
        and src["task"] == ident["task"]
    )
    require(
        n["harness"] == "mini"
        and n["version"] == "3.1.0"
        and n["calls"] == len(x["assistants"])
        and not n["quota"]
    )
    require(
        r["network"] == "none"
        and r["kill_ok"]
        and r["budget_exhausted"]
        and not r["oom_observed"]
        and not r["export_ok"]
        and not r["archive_verified"]
    )
    require(
        r["timeout_sec"] == 10800
        and r["answer_finished_ms"] - r["started_ms"] >= 10800000
    )
    require(
        not (path.parent / "files/model.patch").exists() and not r.get("patch_sha256")
    )
    require(
        cfg["scoring"]["require_complete"]
        and grade.incomplete_reason(x) == "timeout"
        and not x["ready_conflict"]
    )
    require(x["users"] == [r["prompt_sha256"]] and r["solve_user"] == r["image_user"])
    entry = abra.entry(cfg, read(batch / "schedule.json"), s.dataset, tools=True)
    audit.audit_wire(x["wire"], entry, r["active_tools"])
    diagnostic = remote(NULL_DEVICE, [ident, src["sources"]])
    art = dict(archive_sha256=sha(path.read_bytes()))
    header = dict(artifacts=art, identity=ident, termination=r["stop_reason"])
    result = dict(label="timeout", score=0)
    row = finish.describe(
        cfg,
        s,
        header,
        x,
        result,
        dict(patch_bytes=None, worktree_bytes=None, verify=None, f2p=None, p2p=None),
        True,
    )
    (trace,) = finish.native_trace([(header, x)])
    require(
        not trace["uses"]
        and not trace["commit_commands"]
        and trace["actions"] == diagnostic["actions"]
    )
    row.update(
        journal=trace,
        exported=False,
        adjudication=dict(
            at=q["incident"]["at"],
            trace=diagnostic,
            stage="archive",
            reason="strict_timeout",
            run_seconds=round((r["answer_finished_ms"] - r["started_ms"]) / 1000, 3),
            export_error=r["export_error"],
            kill_ok=True,
            additional_answers=0,
        ),
    )
    freeze(finish.OUT / "mini-timeout.json", row)
    return row


def identity(label):
    if label.startswith("terminal-"):
        import terminal

        terminal.bind()
        name = label.replace("terminal", "dsh")
    else:
        name = label
    h, m = name.split("-")
    b, c = cohort(label)
    native.align(h, m)
    native.install(h, m)
    cfg = read(b / "config.json")
    analysis_host.configure(cfg)
    return name, b, c, cfg


def check_timeout():
    _, b, c, cfg = identity("mini-gen")
    rec = read(b / "runs" / FAILURE / "receipt.json")
    s = ledger.Sample(**next(iter(rec["inputs"].values()))["sample"])
    row = failed_export(b, cfg, s, FAILURE)
    print(row["case"][:12], row["label"], row["adjudication"]["trace"]["blocked_ids"])


def audit_column(label):
    name, b, c, cfg = identity(label)
    with ledger.locked(b):
        require(not (b / "pause-controller").exists() or time.time() >= END)
        snapshot = read(b / "status.json")
        require(
            not any(
                snapshot[k]
                for k in (
                    "reserved_runs",
                    "holds",
                    "unknown",
                    "verify_backlog",
                    "quota_paused",
                )
            )
        )
        require(
            allocation.charge(read(b.parent / "allocation.json")[b.name])
            == allocation.ZERO
        )
        require(
            not (b / "retirement.json").exists()
            and not (b / "evaluation.json").exists()
        )
        require(
            read(c / "expanded.json")["proof"] == sha((c / "pilot.json").read_bytes())
        )
        rows = ledger.manifest(b, campaign.BASE, archived=True)
        require(len(rows) == finish.count(name))
        planned = list(rows)
        runs = {}
        for path in b.glob("runs/*/receipt.json"):
            rec = read(path)
            (cid,) = rec["ids"]
            entry = rec["inputs"][cid]
            s = ledger.Sample(**entry["sample"])
            require(
                s in rows
                and entry["backend"] == "dind"
                and rec["run_id"] == path.parent.name
            )
            key = (s, rec["kind"])
            require(key not in runs and (path.parent / "settled.json").exists())
            runs[key] = (path.parent, cid)
        sent = [s for s in rows if (s, "answer") in runs]
        require(sent == planned[: len(sent)])
        if len(sent) < len(rows):
            require(
                time.time() >= END
                and snapshot["waiting"]["deepswe"] == len(rows) - len(sent)
            )
        ordinary = [s for s in sent if (b / s.path / "score.json").exists()]
        require(len(ordinary) == snapshot["scored"])
        exceptional = {
            s: failed_export(b, cfg, s, runs[s, "answer"][0].name)
            for s in sent
            if s not in ordinary
        }
        require(len(exceptional) == snapshot["quarantined"])
        require(len(sent) == len(ordinary) + len(exceptional))
        schedule = read(b / "schedule.json")
        sources = {
            s: read(b / s.path / "answer.json")["artifacts"]["source"] for s in ordinary
        }
        stamps = dict(measure(sources, b / "checks/counts"))

        def review(s):
            return decisions.resolve(b, s, rows[s], stamps[s], "deepswe", cfg, schedule)

        with ThreadPoolExecutor(4) as pool:
            decisions_all = dict(zip(ordinary, pool.map(review, ordinary), strict=True))
        finish.extract(name, b, decisions_all, exceptional)

        def terminal_state(pair):
            (s, kind), (d, cid) = pair
            st = abra.cli("status", d.name, "--json")
            require(
                st["runId"] == d.name
                and st["status"] in ("COMPLETED", "FAILED")
                and st["cleanup"]["state"] == "completed"
            )
            if s in exceptional:
                require(
                    kind == "answer" and d.name == exceptional[s]["identity"]["run"]
                )
            else:
                proof = read(d / (cid + ".validated.json"))
                doc = read(
                    b
                    / s.path
                    / ("answer.json" if kind == "answer" else "verification.json")
                )
                require(proof == (doc["artifacts"] if kind == "answer" else doc))
                raw, _ = grade.original(b, s, proof, kind)
                require(
                    raw["receipt"]["kill_ok"] and proof["identity"]["run"] == d.name
                )
            return d.name

        with ThreadPoolExecutor(4) as pool:
            settled = sorted(pool.map(terminal_state, runs.items()))
        require(
            not campaign.job_list(b.parent)
            and not list(b.glob("resources/*/templates.json"))
        )
        report = dict(
            at=abra.now(),
            readback=True,
            terminal=len(settled),
            ids=sha(encoded(settled)),
            cloud_delete_calls=0,
            ordinary=len(ordinary),
            exceptional=len(exceptional),
            submitted=len(sent),
            unsubmitted=len(rows) - len(sent),
            results=sha((finish.OUT / (name + ".json")).read_bytes()),
        )
        freeze(c / "readback.json", report)
        print(name, report, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "check":
        check_timeout()
    else:
        audit_column(sys.argv[1])
