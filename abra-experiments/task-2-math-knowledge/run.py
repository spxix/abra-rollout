"""Submit a frozen batch once, or collect its terminal rows using the saved UUID."""
import argparse
from datetime import datetime, timezone
import fcntl
import importlib.util
import json
import math
import sys
import uuid

from protocol import BENCHES, HERE, PRIVATE, load_inputs
from sources import encode, sha

TASK1 = HERE.parent / "task-1-easy-bench"
sys.path.insert(0, str(TASK1))
spec = importlib.util.spec_from_file_location("task_one", TASK1 / "run.py")
original = importlib.util.module_from_spec(spec)
try:
    spec.loader.exec_module(original)
finally:
    sys.path.remove(str(TASK1))
OUT = HERE / "results"
DONE = {"COMPLETED", "FAILED", "CANCELED", "CANCELLED", "TIMED_OUT", "TERMINATED"}
read, save = original.read, original.save


def batch_ids(cases):
    pilot = [f"{b}-001" for b in BENCHES]
    math_ids = [k for k in cases if k not in pilot and not k.startswith("gpqa")]
    gpqa_extra = ["gpqa_diamond-075"] if "gpqa_diamond-075" in cases else []
    gpqa_ids = [k for k in cases if k not in pilot and k.startswith("gpqa") and k not in gpqa_extra]
    batches = {"pilot": pilot, "math": math_ids, **{
        f"gpqa-{i // 64 + 1}": gpqa_ids[i:i + 64] for i in range(0, len(gpqa_ids), 64)}}
    if gpqa_extra:
        batches["gpqa-5"] = gpqa_extra
    return batches


def capacity():
    active = [r for r in original.checked_json("list", "--all") if r["status"] not in DONE]
    receipts = {r["runId"]:r for r in (read(f) for f in OUT.glob("*.receipt.json"))}
    reserved = 0
    for r in active:
        rec = receipts.get(r["runId"])
        if not rec:
            raise RuntimeError("Active run outside this experiment; check shared capacity")
        status = original.checked_json("status", r["runId"], "--json")
        rows = (status.get("progress") or {}).get("cases", [])
        completed = {c["id"] for c in rows if c["state"] == "completed" and c.get("sample") == 1}
        outstanding = len(set(rec["caseIds"]) - completed)
        reserved += min(rec["settings"]["concurrency"], outstanding)
    return 16 - reserved


def launch(name):
    original.check_endpoint()
    _, cases, _ = load_inputs()
    ids = batch_ids(cases)[name]
    receipt = OUT / f"{name}.receipt.json"
    if receipt.exists():
        conc = read(receipt)["settings"]["concurrency"]
    else:
        conc = min(len(ids), 1 if name == "pilot" else 16, capacity())
    if conc < 1:
        raise RuntimeError("All 16 generation slots are reserved")
    items = [cases[k] for k in ids]
    payload = {**original.public_payload(items), "concurrency": conc,
               "deadlineS": 10800 * math.ceil(len(items) / conc) + 3600}
    model = read(HERE / "models.json")
    fields = {"caseIds": ids, "settings": {k: v for k,v in payload.items() if k != "cases"},
              "modelSha256": sha((HERE / "models.json").read_bytes()), "casesSha256": sha(encode(items)),
              "sanitizedRequestSha256": sha(encode({**payload, "models": model}))}
    if receipt.exists():
        rec = read(receipt)
        if any(rec[k] != v for k,v in fields.items()):
            raise RuntimeError("Saved batch and requested inputs differ")
        prior = original.abra("status", rec["runId"], "--json")
        if not prior.returncode:
            assert json.loads(prior.stdout)["runId"] == rec["runId"]
            rec["accepted"] = True
            save(receipt, rec)
            print(name, rec["runId"], "existing")
            return
        if rec["accepted"] or "404" not in prior.stderr:
            raise RuntimeError("Could not reconcile prior submission")
    else:
        rec = {**fields, "runId": str(uuid.uuid4()), "accepted": False}
    if capacity() < conc:
        raise RuntimeError("Insufficient free generation slots")
    if name != "pilot" and not (OUT / "pilot.verified.json").is_file():
        raise RuntimeError("Pilot assessment pending")
    save(receipt, rec)
    rec["submittedFields"] = original.submit(rec["runId"], payload, model)
    rec["accepted"] = True
    rec["acceptedAt"] = datetime.now(timezone.utc).isoformat()
    save(receipt, rec)
    print(name, rec["runId"], len(items), conc)


def collect(name):
    receipt = OUT / f"{name}.receipt.json"
    rec = read(receipt)
    status = original.checked_json("status", rec["runId"], "--json")
    if status["status"] not in DONE:
        raise SystemExit(f"{name} is {status['status']}; collection pending")
    p = original.abra("result", rec["runId"])
    rows = json.loads(p.stdout) if not p.returncode else status.get("result") or status.get("progress", {}).get("cases", [])
    assert len({r["id"] for r in rows}) == len(rows)
    by_id = {r["id"]: r for r in rows}
    assert set(by_id) <= set(rec["caseIds"]) and all(r.get("sample") == 1 for r in rows)
    ordered = [by_id.get(k, dict(id=k, state="no_terminal_row", sample=1)) for k in rec["caseIds"]]
    # Keep raw platform responses private, including possible model content in error messages.
    save(PRIVATE / f"{name}.platform.json", ordered)
    keys = ("id", "sample", "state", "sessionId", "taskId", "image", "profileVersion", "revision", "stats")
    save(OUT / f"{name}.platform.json", [{k: r[k] for k in keys if k in r} for r in ordered])
    rec["status"] = status["status"]
    rec["cleanup"] = (status.get("cleanup") or {}).get("state")
    rec["platformStartedAt"] = status.get("startedAt")
    profile = original.checked_json("profile", "--run", rec["runId"], "--json")
    agent = profile["agentConfig"]
    model = next(m for m in agent["harnessSettings"]["models"] if m["id"] == original.MODEL)
    original.check_thinking(model, model["compat"], agent["harnessSettings"])
    assert agent["model"]["id"] == original.MODEL and agent["model"]["baseUrl"] == original.BASE_URL
    assert model["maxTokens"] == 65536
    rec["profile"] = {k: profile.get(k) for k in ["name", "revision", "image"]}
    rec["profile"].update(model=model["id"], maxTokens=model["maxTokens"], thinkingLevelMap=model["thinkingLevelMap"])
    save(receipt, rec)
    print(name, rec["status"], len(ordered))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["launch", "collect"])
    parser.add_argument("batch")
    a = parser.parse_args()
    with (OUT / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        (launch if a.action == "launch" else collect)(a.batch)
