"""Sample both controllers without taking their locks. Emit aggregate evidence only."""
import datetime as dt
import json
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / "general-eval"))
from cloud import api


def read(path):
    return json.loads(path.read_bytes())


def tail(path):
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - 65536))
        return f.read().splitlines()[1:]


def snapshot(single=None):
    platform = {x["runId"]: x for x in json.loads(subprocess.check_output(
        ["abra", "list", "--all"], stderr=subprocess.DEVNULL, timeout=90))}
    pager = api.Sandbox.list(limit=100, **api.fc_options())
    boxes = []
    while pager.has_next:
        boxes.extend(pager.next_items())
    data = {}
    for p in ([single] if single else sorted(ROOT.glob("task9-*"))):
        s, a, u = (read(p / (k + ".json")) for k in ("status", "activity", "summary"))
        events = [json.loads(x) for x in tail(p / "events.jsonl") if x.endswith(b"}")]
        log = p / "controller.log"
        receipts = [read(f) for f in p.glob("runs/*/receipt.json")]
        ledgers = [read(f) for f in p.rglob("templates.json")]
        refs = {i.get(k) for m in ledgers for i in m["items"].values()
                for k in ("template_id", "template_alias")}
        owned = [b for b in boxes if b.template_id.removesuffix(":latest") in refs]
        answers = api.PRIVATE / p.name / "answers"
        leases = [read(f)["recovery"]["deadline_ms"] / 1000 for f in answers.glob("*.lease")
                  if not f.with_suffix(".sha256").exists()]
        archived = {f.stem for f in answers.glob("*.sha256")}
        scored = {f.stem for f in p.glob("scores/*.json")}
        pending = archived - scored
        now = time.time()
        data[p.name] = dict(
            status_at=s["at"], age=round(now - (p / "status.json").stat().st_mtime),
            log_age=round(now - log.stat().st_mtime),
            log_errors_tail=sum(b"Traceback" in x or b"Error at " in x for x in tail(log)),
            runs=Counter(platform.get(r["run_id"], {}).get("status","unseen") for r in receipts),
            drift=sum(platform[r["run_id"]]["commit"] != r["commit"] for r in receipts
                      if r["run_id"] in platform),
            submitted=sum(len(r["ids"]) for r in receipts),
            reserved=s["reserved"], queued=s["queued"], running=s["running"],
            free=s["free"], eligible=s["eligible"], blocked=s["blocked_by"], paused=s["paused"],
            awaiting=sum(g["awaiting_grade"] for g in s["benchmarks"].values()),
            archived=len(archived), scored=len(scored), audit=s["audit"],
            oldest_ungraded_s=max((round(now-(answers/(i+".sha256")).stat().st_mtime)
                                   for i in pending), default=None),
            summary_scored=sum(g["scored"] for g in u["benchmarks"].values()),
            retired=u["retirement"], judge_failures=u["judge_failures"],
            activity_at=a["at"], waiting=a["pending_response"], missing_trace=a["missing_trace"],
            limited=a["limited"], http_errors=sum(v.get("http_errors",0) for v in a["sessions"].values()),
            recent_events=Counter(e["kind"] for e in events),
            templates=Counter(m["state"] for m in ledgers), live=len(owned),
            first_expiry_s=min((round(b.end_at.timestamp()-now) for b in owned),default=None),
            export_leases=len(leases), first_export_s=round(min(leases)-now) if leases else None,
        )
    return data


if __name__ == "__main__":
    os.umask(0o077)
    while True:
        try:
            single=ROOT/"supplement-eas-automation" if "--eas-automation" in sys.argv else ROOT/"supplement-eas-timeout" if "--eas-timeout" in sys.argv else None
            result = snapshot(single)
        except Exception as exc:
            result = {"error": type(exc).__name__}
        line = json.dumps(dict(at=dt.datetime.now(dt.timezone.utc).isoformat(), data=result))
        with ((single or ROOT) / "observations.jsonl").open("a") as f:
            f.write(line + "\n")
        print(line, flush=True)
        if "--watch" not in sys.argv:
            break
        time.sleep(60)
