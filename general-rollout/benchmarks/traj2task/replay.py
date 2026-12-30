"""Read-only checks for Traj2Task incidents and interrupted assistant turns."""

import json
import shlex
from itertools import batched

from backends import analysis_host
from backends.abra import require
from core import archive
from core.files import encoded, read, sha

from . import grade

# Use the original projection including every assistant event. A failed turn is
# already disqualifying, and two adjacent assistants have no valid 1214 span.
TRACE = """
import base64,io,json,sys,tempfile,zipfile
with tempfile.TemporaryDirectory() as folder:
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(sys.stdin.buffer.readline()))) as z:
        z.extractall(folder)
    sys.path.insert(0,folder)
    import reader
    for src in json.load(sys.stdin):
        rows,events=reader.source_rows(src)
        ms,tools,trace=reader.project(rows)
        stops=[e["type"] for e in events if e["type"] in ("answer","run.started","run.completed","run.failed")]
        adjacent=sum(a['role']==b['role']=='assistant' for a,b in zip(ms,ms[1:]))
        print(json.dumps(dict(source=reader.fingerprint(src),trace=trace,adjacent=adjacent,
            projection_sha256=reader.fingerprint([ms,tools]),delivery=stops)))
"""


def interrupted(root, sources):
    from training import bundle, flash
    from training.reader import fingerprint

    failed = {}
    for s, src in sources.items():
        if s.dataset != "traj2task":
            continue
        proof = read(root / s.path / "answer.json")["artifacts"]
        dest = archive.packet(root, s, "answer") / proof["identity"]["run"]
        raw = (dest / "archive.json").read_bytes()
        require(sha(raw) == proof["archive_sha256"])
        count = sum(m["stopReason"] == "error" for m in json.loads(raw)["assistants"])
        if count:
            failed[s] = count
    version = flash.version()
    for group in batched(failed, 16):
        payload = (
            bundle(screen=True).encode() + b"\n" + encoded([sources[s] for s in group])
        )
        out = analysis_host.ssh(
            "umask 077; python3 -B -c " + shlex.quote(TRACE), payload
        )
        for s, raw in zip(group, out.splitlines(), strict=True):
            row = json.loads(raw)
            require(row.pop("source") == fingerprint(sources[s]))
            require(row["trace"]["error_turns"] == failed[s] > 0)
            yield (
                s,
                dict(
                    **row,
                    source_sha256=sha(encoded(sources[s])),
                    flash1214={},
                    version=version,
                    measurement_skipped="error_turns",
                ),
            )


def filtered(raw, files, proof, finishes, measurement):
    """Only adjudicate an interrupted response with a verified failing test and empty patch."""
    r = raw["receipt"]
    require(
        proof["platform"] == "failed"
        and proof["stop"] == "error"
        and not raw["ready_matches"]
        and not raw.get("ready_conflict")
        and finishes[-1:] == ["content_filter"]
        and measurement["trace"]["error_turns"] > 0
        and r["execution_env"] == "dind"
        and r["kill_ok"] is True
        and r["archive_verified"] is True
        and r["export_ok"] is True
        and r["post_verify_status"] == "passed_transport"
        and r["command_exit"] == 0
        and r["patch_sha256"] == sha(files["model.patch"]) == sha(b"")
        and r["verifier_files"]["reward.txt"] == sha(files["reward.txt"])
    )
    result = grade({}, raw, files, src=None, lock=None)
    require(result == dict(score=0, label="fail"))
    return dict(**result, origin="independent_replay"), dict(
        finish="content_filter",
        empty_patch=True,
        reward_sha256=sha(files["reward.txt"]),
        additional_generation=0,
    )


def missing_export(root, s, incident):
    """Bind a missing patch to the original receipt. Never synthesize a score."""
    rid, cid = incident["target"].split("/")
    folder = root / "runs" / rid
    require(
        s.dataset == "traj2task"
        and incident["key"] == ["archive", rid + "/" + cid, s.dataset]
    )
    require(
        folder.resolve().parent == root.resolve() / "runs"
        and (folder / cid).parent == folder
    )
    rec = read(folder / "receipt.json")
    require(
        rec["kind"] == "answer"
        and rec["run_id"] == rid
        and (folder / "settled.json").is_file()
    )
    require(
        rec["inputs"][cid]["sample"] == vars(s)
        and rec["inputs"][cid]["backend"] == "dind"
    )
    origin = read(folder / (cid + ".origin.json"))
    packet = archive.packet(root, s, "answer") / rid
    body = (packet / "archive.json").read_bytes()
    a = json.loads(body)
    r = a["receipt"]
    require(
        origin["run"] == rid
        and a["source"]["verified"]
        and all(a["source"][k] == origin[k] for k in ("session", "task", "execution"))
        and r["execution_env"] == "dind"
        and r["status"] == "finished"
        and r["kill_ok"] is True
        and r["cleanup"] == "kill_acknowledged"
        and r["required_artifact"] == "model.patch"
        and r["export_ok"] is False
        and r["archive_verified"] is False
        and r["post_verify_status"] == "unresolved"
        and not r.get("verifier_files")
        and not r.get("patch_sha256")
        and not any((packet / "files").glob("*"))
        and any(
            t["step"] == "stat" and t.get("reason") == "invalid_size"
            for t in r["export_attempts"]
        )
    )
    return dict(
        issue="patch_export_invalid_size",
        run=rid,
        session=origin["session"],
        task=origin["task"],
        archive_sha256=sha(body),
        kill_ok=True,
        receipt_sha256=sha(encoded(rec)),
        additional_generation=0,
    )
