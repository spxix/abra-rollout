"""Exclude only documented, terminal infrastructure attempts from logical sample membership."""

import base64, hashlib, json
from dispatch import TERMINAL

FAILURES = {
    "vm_oom",
    "eviction",
    "image_pull",
    "daemon",
    "platform",
    "network",
    "grading_environment",
}


def read(p):
    return json.loads(p.read_bytes())


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def require(ok):
    if not ok:
        raise ValueError("attempt evidence mismatch")


def excluded(out):
    result = {}
    limits = {}
    for p in sorted(out.glob("attempts/*/*.json")):
        d = read(p)
        rid, cid = p.parent.name, p.stem
        path = out / "runs" / rid / "receipt.json"
        rec = read(path)
        kind = rec.get("kind", "answer")
        require(
            d["run"] == rid
            and d["id"] == cid
            and d["kind"] == kind
            and d["failure"] in FAILURES
            and d["receipt_sha256"] == digest(path)
            and rec["run_id"] == rid
            and cid in rec["ids"]
            and d["terminal"] in TERMINAL
            and d["evidence_sha256"] == digest(out / d["evidence"])
        )
        key = kind, cid
        limits[key] = limits.get(key, 0) + 1
        require(limits[key] <= 2)
        result.setdefault(rid, set()).add(cid)
    return result


def release(out, private, rid, cid, reason, evidence, status, save, now):
    require(
        reason in FAILURES
        and evidence.is_file()
        and evidence.resolve().is_relative_to(out)
    )
    folder = out / "runs" / rid
    path = folder / "receipt.json"
    rec = read(path)
    kind = rec.get("kind", "answer")
    require(
        rec["run_id"] == rid == status["runId"]
        and status["status"] in TERMINAL
        and cid in rec["ids"]
        and rec["inputs"][cid].get("backend") == "dind"
        and not (folder / "settled.json").exists()
        and not (out / "scores" / (cid + ".json")).exists()
    )
    rows = status.get("result") or (status.get("progress") or {}).get("cases", [])
    matches = [r for r in rows if r["id"] == cid]
    require(len(matches) <= 1)
    completed = bool(matches and matches[0]["state"] == "completed")
    require(
        not matches
        or matches[0]["state"] in ("failed", "canceled")
        or (completed and kind == "verify")
    )
    detail = read(evidence)
    require(
        detail["run"] == rid
        and detail["id"] == cid
        and detail["failure"] == reason
        and detail["infra_confirmed"] is True
    )
    answer = private / "answers" / (cid + ".json")
    if kind == "answer":
        require(
            reason != "grading_environment"
            and detail["no_valid_answer"] is True
            and not answer.exists()
            and not (out / "pending-verification" / (cid + ".json")).exists()
        )
    else:
        require(
            kind == "verify"
            and digest(answer) == rec["inputs"][cid]["archive_sha256"]
            and not (out / "deep" / cid / "formal/result.json").exists()
        )
        archived = private / "verify-results" / rid / "archive.json"
        if completed or archived.exists():
            require(
                reason == "grading_environment"
                and detail["verification_sha256"] == digest(archived)
            )
            a = read(archived)
            files = a["files"]
            r = a["receipt"]
            hashes = r["verifier_files"]
            require(
                r["verification"]["files"]["model.patch"]
                == rec["inputs"][cid]["patch_sha256"]
                and files.keys() == hashes.keys()
            )
            raw = {
                n: base64.b64decode(data, validate=True) for n, data in files.items()
            }
            require(
                all(
                    hashlib.sha256(data).hexdigest() == hashes[n]
                    for n, data in raw.items()
                )
            )
            code = int(raw["exit-code"])
            require(code != 124 and (code != 0 or "reward.json" not in files))
    prior = excluded(out)
    require(
        cid not in prior.get(rid, set())
        and sum(
            cid in ids
            and read(out / "runs" / r / "receipt.json").get("kind", "answer") == kind
            for r, ids in prior.items()
        )
        < 2
    )
    audit = out / "audit" / (cid + ".json")
    save(
        out / "attempts" / rid / (cid + ".json"),
        dict(
            at=now(),
            run=rid,
            id=cid,
            kind=kind,
            failure=reason,
            terminal=status["status"],
            receipt_sha256=digest(path),
            evidence=str(evidence.resolve().relative_to(out)),
            evidence_sha256=digest(evidence),
            previous_audit=read(audit) if audit.exists() else None,
        ),
    )
    if audit.exists():
        audit.unlink()
