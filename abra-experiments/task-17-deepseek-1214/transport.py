"""Recheck Task-17 interrupted streams against the frozen, per-request audit.

The controller and archives stay unchanged. A failed turn can disappear from
replay only when a verified transport failure has no delivery, finish or usage.
For thinking-only fragments also require the original wire and journal hashes
to agree. Preserve every error and partial reasoning digest in the evidence.
"""

import argparse
import inspect
import json
import os
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / "general-rollout"))
import capacity
from backends import abra, analysis_host, audit, collect
from core import archive, campaign, decisions, grade, ledger
from core.files import encoded, freeze, read, sha

ERRORS = {
    sha(b"upstream error"): "upstream_error",
    sha(b"ConnectTimeout: HTTP unknown"): "connect_timeout",
    sha(b"Upstream connection error: ReadError"): "upstream_read_error",
    "1cf2da40e515e6ecc45b0bf6999362448d842cc4059e46ea5ce2896b50b77fd0": "upstream_connection",
    "b86105ed25801e70ccd557831b9156bd1e01241c5db8bb6f6fc90f917786d78a": "upstream_timeout",
    "02d40ca2ad493f4733c61233201191a854fc90410d5258536cf33dc0a142a33f": "unavailable_503",
}
PARTIAL = sha(b"Stream ended without finish_reason")
# Only metadata exits the analysis host. Reconstruct rotated journals with the
# same helper and SHA-256 bindings as the source-side reader.
REMOTE = (
    "import sys,json,hashlib\nfrom pathlib import Path\n"
    + "\n".join(
        inspect.getsource(f)
        for f in (collect.require, collect.sha, collect.join_sessions)
    )
    + """
src=json.load(sys.stdin)
folder=Path(src['path'])/'state'
logs=[]
for name,expected in sorted(src['sources'].items()):
    p=folder/name
    require(p.resolve()==p and p.parent==folder and p.suffix=='.jsonl')
    data=p.read_bytes()
    require(sha(data)==expected)
    logs.append((p,expected,[json.loads(line) for line in data.splitlines() if line.strip()]))
((_,_,rows,parts),)=join_sessions(logs)
require(parts==src['sources'] and not rows[0].get('parentSession'))
msgs=[x['message'] for x in rows if (x.get('message') or {}).get('role')=='assistant']
fragments=[]
for i,m in enumerate(msgs):
    parts=m.get('content') or []
    if m.get('stopReason')=='error' and len(parts)==1 and parts[0].get('type')=='thinking':
        text=parts[0].get('thinking')
        if text and not parts[0].get('redacted'):
            fragments.append([i,sha((m.get('errorMessage') or '').encode()),sha(text.encode())])
print(json.dumps(dict(turns=len(msgs),fragments=fragments,empty=[
  [i,sha((m.get('errorMessage') or '').encode())] for i,m in enumerate(msgs)
  if m.get('stopReason')=='error' and m.get('content')==[]])))
"""
)


def identify(raw, source):
    replies = [x for k, x in raw["wire"] if k == "abra.response"]
    messages = raw["assistants"]
    abra.require(source["turns"] == len(messages))
    if len(messages) != len(replies):
        receipt = raw["receipt"]
        abra.require(
            len(messages) == len(replies) + 1
            and messages[-1]["stopReason"] == "error"
            and (receipt.get("step_limit_reached") or receipt.get("budget_exhausted"))
            and grade.incomplete_reason(raw) in ("step_limit", "timeout")
            and len(replies) == sum(k == "abra.request" for k, _ in raw["wire"])
        )
    added = {}
    candidates = [(i, h, None) for i, h in source["empty"]] + source.get(
        "fragments", []
    )
    for i, h, digest in candidates:
        m = messages[i]
        if m.get("empty_transport") or i >= len(replies):
            continue
        if digest is None:
            if h not in ERRORS:
                continue
            abra.require(not any(replies[i].values()))
        else:
            abra.require(
                h == PARTIAL
                and i + 1 < len(replies)
                and digest != sha(b"")
                and replies[i].get("reasoning") == {"reasoning_content": digest}
                and not any(v for k, v in replies[i].items() if k != "reasoning")
            )
        u = m.get("usage") or {}
        abra.require(
            m.get("stopReason") == "error"
            and all(
                u.get(k) == 0
                for k in ("input", "cacheRead", "cacheWrite", "output", "totalTokens")
            )
        )
        added[str(i)] = h
    abra.require(added)
    return added


def classify(batch, record):
    s = ledger.Sample(**record["sample"])
    incident = record["incident"]
    abra.require(incident["stage"] == "audit" and incident["error"] == "ValueError")
    rid, cid = incident["target"].split("/")
    folder = batch / "runs" / rid
    rec = read(folder / "receipt.json")
    abra.require(
        rec["run_id"] == rid
        and rec["kind"] == "answer"
        and rec["inputs"][cid]["sample"] == vars(s)
    )
    proof = read(folder / (cid + ".archive.json"))
    src = proof["source"]
    c = read(batch / "config.json")
    ident = proof["identity"]
    abra.require(
        ident["run"] == rid
        and ident["session"] == src["session"]
        and ident["task"] == src["task"]
    )
    raw, files = grade.original(batch, s, proof, "answer")
    abra.require(src["verified"])
    if required := raw["receipt"].get("required_artifact"):
        abra.require(raw["receipt"]["export_ok"] and required in files)
    if "model.patch" in files:
        abra.require(raw["receipt"]["patch_sha256"] == sha(files["model.patch"]))
    empty = json.loads(
        analysis_host.ssh(
            "python3 -B -c " + shlex.quote(REMOTE), encoded(src), timeout=120
        )
    )
    new = identify(raw, empty)
    supplement = {
        "sample_sha256": sha(encoded(vars(s))),
        "identity": ident,
        "archive_sha256": proof["archive_sha256"],
        "source_sha256": sha(encoded(src)),
        "wire_sha256": sha(encoded(raw["wire"])),
        "manifest": read(batch / "manifest.sha256"),
        "error_sha256_by_zero_based_turn": new,
        "incident_sha256": sha(encoded(record)),
        "additional_generation": 0,
        "service": c["service"],
    }
    if fragments := {
        str(i): digest for i, _, digest in empty["fragments"] if str(i) in new
    }:
        supplement["interrupted_thinking_sha256_by_turn"] = fragments
    return s, rec, cid, proof, supplement


def marked(raw, extra):
    abra.require(sha(encoded(raw["wire"])) == extra["wire_sha256"])
    messages = [dict(m) for m in raw["assistants"]]
    for i in extra["error_sha256_by_zero_based_turn"]:
        messages[int(i)]["empty_transport"] = True
    return dict(raw, assistants=messages)


def validate(batch, info, restore):
    _s, rec, cid, proof, extra = info
    status = abra.cli("status", rec["run_id"], "--json")
    abra.require(status["runId"] == rec["run_id"])
    (item,) = [
        v for v in status.get("result") or status["progress"]["cases"] if v["id"] == cid
    ]
    identity = proof["identity"]
    abra.require(
        item["sessionId"] == identity["session"]
        and item["taskId"] == identity["task"]
        and item.get("executionId") == identity.get("execution")
        and item["state"] == proof["platform"]
        and item["state"] in ("completed", "failed")
    )

    def audit_with_evidence(raw, *args):
        audit.audit(marked(raw, extra), *args)
        if not restore:
            raise Verified

    # Local to this single-process offline check. The full native profile,
    # tool, parameter, model and replay checks must all return before publishing.
    original = archive.audit
    try:
        archive.audit = audit_with_evidence
        archive.validate(batch, rec, item, proof)
    except Verified:
        abra.require(not restore)
    finally:
        archive.audit = original


class Verified(Exception):
    pass


def review(batch, restore):
    rows = ledger.manifest(batch, campaign.BASE)
    abra.require(
        not (batch / "decisions.json").exists()
        and not (batch / "retirement.json").exists()
    )
    for path in sorted((batch / "quarantine").glob("*/*/*/incident.json")):
        record = read(path)
        if record["incident"]["stage"] != "audit":
            continue
        s = ledger.Sample(**record["sample"])
        ref = sha(encoded(vars(s)))
        try:
            info = classify(batch, record)
            extra = info[-1]
            abra.require(
                path == batch / "quarantine" / s.path / "incident.json" and s in rows
            )
            abra.require(not (batch / s.path / "score.json").exists())
            dest = batch / "transport" / ref
            validate(batch, info, restore)
            if restore:
                freeze(dest / "evidence.json", extra)
                freeze(dest / "incident.json", record)
                hold = batch / "answer-holds" / s.dataset
                if hold.exists() and read(hold) == record:
                    freeze(dest / "hold.json", record)
                    hold.unlink()
                path.unlink()
            print(
                s.dataset,
                ref[:12],
                "restored" if restore else "verified",
                len(extra["error_sha256_by_zero_based_turn"]),
                flush=True,
            )
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            import traceback

            print(
                s.dataset,
                ref[:12],
                "pending",
                type(exc).__name__,
                [
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-4:]
                ],
                flush=True,
            )


def certify(batch):
    extra = {}
    for path in (batch / "transport").glob("*/evidence.json"):
        info = classify(batch, read(path.with_name("incident.json")))
        proof = info[-1]
        abra.require(proof == read(path) and proof["sample_sha256"] == path.parent.name)
        extra[proof["wire_sha256"]] = set(
            map(int, proof["error_sha256_by_zero_based_turn"])
        )

    def replay(wire, entry, tools, skipped=()):
        verified = extra.get(sha(encoded(wire)), set())
        audit.audit_wire(wire, entry, tools, set(skipped) | verified)

    original = decisions.audit_wire
    try:
        decisions.audit_wire = replay
        campaign.certify(batch)
    finally:
        decisions.audit_wire = original


if __name__ == "__main__":
    capacity.install()
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("lane", choices=["kd", "suwen"])
    parser.add_argument("action", choices=["check", "restore", "certify"])
    args = parser.parse_args()
    name = "t17-" + args.lane
    batch = ROOT / name / (name + "-main")
    analysis_host.configure(read(batch / "config.json"))
    if args.action == "check":
        review(batch, False)
    else:
        with ledger.locked(batch):
            if args.action == "restore":
                review(batch, True)
            else:
                certify(batch)
