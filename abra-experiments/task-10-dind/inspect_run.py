"""Read allowlisted platform, ownership and lifecycle evidence for a single probe."""

import json, re, shlex, sys
from gate import D, cli, ssh, save, read, encoded, check, ns

REMOTE = r"""
import json,sys,hashlib
from pathlib import Path
c=json.load(sys.stdin)
root=Path(c["root"])/c["sid"]
attempt=root
if c.get("eid"):attempt=root/".attempts"/c["eid"]
elif (root/".attempts").exists():(attempt,)=(root/".attempts").glob("exe_*")
assert attempt.resolve().is_relative_to(root.resolve())
folder=attempt/"work/outputs"
p=folder/"sandbox_receipt.json"
out=dict(session_exists=root.exists(),attempt_exists=attempt.exists(),receipt=p.is_file(),requests=0,assistant=0,journals=0)
for f in (attempt/"state").glob("*.jsonl"):
 if f.name in ("runner.jsonl","events.jsonl"):continue
 out["journals"]+=1
 for line in f.open():
  if not line.strip():continue
  row=json.loads(line)
  out["requests"]+=row.get("customType")=="abra.request"
  out["assistant"]+=(row.get("message") or {}).get("role")=="assistant"
if p.is_file():
 r=json.loads(p.read_bytes())
 out["sandbox"]={k:r.get(k) for k in ("status","stop_reason","execution_env","sandbox_id","image","image_id","image_user","uid","disk_free_bytes","container_exit","oom_observed","daemon_oom_events","active_timeout","stats_limit_bytes","cgroup_limit_bytes","sampled_memory_bytes","guest_disk_free_bytes","oom_kill","initial_oom_kill","oom_killed","injected_exit","memory_peak_bytes","network","running","kill_ok","cleanup","quiesced","archive_verified","export_ok","export_error","budget_exhausted","step_limit_reached","patch_bytes","worktree_bytes","model_requests","initial_diff","probe")}
 out["failed_stage"]=r.get("initialization",{}).get("failed_stage")
 out["files"]={}
 for name in ("sandbox_receipt.json","model.patch","worktree.patch","exit-code","reward.json","ctrf.json","test-stdout.txt","run.log"):
  f=folder/name
  if not f.is_file():continue
  assert f.resolve().is_relative_to(folder.resolve())
  s=f.stat()
  out["files"][name]=dict(uid=s.st_uid,gid=s.st_gid,size=s.st_size,sha256=hashlib.sha256(f.read_bytes()).hexdigest())
print(json.dumps(out))
"""


def inspect(name, rid=None, cid=None):
    out = D / name if rid else D / "probes" / name
    (path,) = out.glob("runs/" + (rid or "*") + "/receipt.json")
    rid = path.parent.name
    c = read(out / "config.json")
    status = cli("status", rid, "--json")
    result = status.get("result") or (status.get("progress") or {}).get("cases", [])
    if cid:
        result = [r for r in result if r["id"] == cid]
    check(len(result) <= 1, "membership")
    r = result[0] if result else {}
    raw = json.dumps([status.get("failure"), r.get("failure"), r.get("error")]).lower()
    data = dict(
        at=ns["now"](),
        run_id=rid,
        status=status["status"],
        state=r.get("state"),
        session=r.get("sessionId"),
        task=r.get("taskId"),
        cleanup=status.get("cleanup", {}).get("state")
        if isinstance(status.get("cleanup"), dict)
        else None,
        categories=[
            k
            for k in (
                "config_invalid",
                "harness_error",
                "resource",
                "memory",
                "quota",
                "permission",
                "unauthorized",
                "timeout",
                "invalid",
                "not found",
                "dind",
                "docker",
                "initialization",
                "model",
                "build",
                "cancel",
                "oom",
                "image",
                "network",
                "unsupported",
                "deadline",
                "capacity",
            )
            if k in raw
        ],
    )
    sid = r.get("sessionId")
    if sid:
        check(re.fullmatch("ses_[a-zA-Z0-9_-]+", sid), "session")
        req = dict(
            root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",
            sid=sid,
            eid=r.get("executionId"),
        )
        data.update(
            json.loads(
                ssh("python3 -c " + shlex.quote(REMOTE), encoded(req), timeout=60)
            )
        )
    save(
        path.parent / (("diagnostic-" + cid + ".json") if cid else "diagnostic.json"),
        data,
    )
    return data


if __name__ == "__main__":
    print(json.dumps(inspect(*sys.argv[1:])))
