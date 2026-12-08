"""Read platform and FC occupancy. Persist transitions without prompts or replies."""

import collections, json, sys, time
from release import H, q, live_sandboxes

F = H / "office"


def observe(folder):
    rec = q.read(folder / "receipt.json")
    s = q.abra_json("status", rec["run_id"], "--json")
    p = s.get("progress") or {}
    rows = s.get("result") or p.get("cases") or []
    live = live_sandboxes()
    snap = dict(
        run_id=rec["run_id"],
        status=s["status"],
        stage=p.get("stage"),
        states=dict(collections.Counter(x["state"] for x in rows)),
        sandboxes=live,
        cases=[
            {
                k: x[k]
                for k in ("id", "sample", "state", "sessionId", "taskId")
                if k in x
            }
            for x in rows
        ],
    )
    path = folder / "progress.jsonl"
    last = json.loads(path.read_text().splitlines()[-1]) if path.exists() else {}
    if last.get("snapshot") != snap:
        with path.open("a") as f:
            f.write(json.dumps(dict(at=q.now(), snapshot=snap)) + "\n")
    print(q.now(), s["status"], p.get("stage"), snap["states"], len(live), flush=True)
    return s["status"] not in ("RUNNING", "PENDING", "QUEUED", "CREATED")


if __name__ == "__main__":
    folder = F / "waves" / sys.argv[1]
    while True:
        try:
            if observe(folder) or "--wait" not in sys.argv:
                break
        except Exception as e:
            print(type(e).__name__, flush=True)
            if "--wait" not in sys.argv:
                raise SystemExit(1)
        time.sleep(60)
