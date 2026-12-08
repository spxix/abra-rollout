"""Retrieve only a completed, quiesced export within its original lease."""

import base64, json, re, time
from . import api, guest as verify
from .resources import require, save


def owned(r):
    sid = r["sandbox_id"]
    require(re.fullmatch("[a-zA-Z0-9-]+", sid))
    detail = api.fc("GET", "/sandboxes/" + sid)
    meta = detail["metadata"]
    require(
        detail["sandboxID"] == sid
        and api.live_sandboxes().get(sid) == r["template_id"]
        and detail["accountID"] == api.ACCOUNT
    )
    for field, key in (
        ("instance_id", "instance_id"),
        ("abra_session", "session_id"),
        ("abra_creation", "creation_id"),
    ):
        require(r[key] and meta[field] == r[key])


def retrieve(r, spec):
    cid = spec["instance_id"]
    require(r["status"] == "finished" and r["quiesced"] and r["answer_finished_ms"])
    require(
        r["instance_id"] == cid
        and r["template_id"] == spec["template_id"]
        and r["prompt_sha256"] == spec["prompt_sha256"]
    )
    owned(r)
    seconds = int(r["recovery"]["deadline_ms"] / 1000 - time.time())
    require(seconds > 0)
    box = api.Sandbox.connect(r["sandbox_id"], timeout=seconds, **api.fc_options())
    env = verify.environment(box)

    def run(cmd):
        return verify.run(box, cmd, env)

    if spec["artifact_mode"] == "git_patch":
        require(
            r["required_artifact"] == "model.patch"
            and spec["patch_source"] == "committed"
            and re.fullmatch("[0-9a-f]{40}", r["base_sha"])
        )
        path = run("mktemp /tmp/recover.XXXXXXXX")
        require(re.fullmatch(r"/tmp/recover[.][A-Za-z0-9]+", path))
        run(
            "git -c safe.directory=/app diff --binary --no-ext-diff --no-textconv "
            + r["base_sha"]
            + " HEAD > "
            + path
        )
        key = "patch"
    else:
        export = spec["guest"]["exports"][r["required_artifact"]]
        require(
            export["required"]
            and re.fullmatch(r"[A-Za-z0-9_][-A-Za-z0-9_.]*", export["name"])
        )
        path = "/tmp/abra-guest/" + export["name"]
        require(
            run("realpath -e -- " + path) == path
            and run("stat -c %h -- " + path) == "1"
        )
        key = None
    n = int(run("stat -c %s -- " + path))
    require(0 <= n <= 33554432)
    if key is None:
        require(n <= export["max_bytes"])
    data = verify.pull(box, path)
    digest = api.sha(data)
    require(len(data) == n and digest == run("sha256sum -- " + path).split()[0])
    if key:
        require(
            r.get(key + "_sha256") in (None, digest)
            and r.get(key + "_bytes") in (None, n)
        )
    else:
        saved = r.get("exports", {}).get(r["required_artifact"])
        require(saved is None or saved == dict(checksum=digest, size=n))
    return dict(
        artifact=base64.b64encode(data).decode(),
        recovered=dict(at=api.now(), sha256=digest, bytes=n),
    )


def finish(out, cid, a):
    r = a["receipt"]
    proof = a["recovered"]
    data = base64.b64decode(a["artifact"], validate=True)
    require(api.sha(data) == proof["sha256"] and len(data) == proof["bytes"])
    path = out / "exports" / (cid + ".json")
    sid = r["sandbox_id"]
    if path.exists():
        previous = json.loads(path.read_bytes())
        require(previous["sandbox_id"] == sid and previous["sha256"] == proof["sha256"])
    else:
        owned(r)
        save(path, dict(**proof, sandbox_id=sid, delete_requested=api.now()))
    try:
        owned(r)
    except RuntimeError as exc:
        if str(exc) != "FC GET HTTP 404":
            raise
    else:
        require(api.fc("DELETE", "/sandboxes/" + sid) in (200, 204))
    save(path, dict(**proof, sandbox_id=sid, termination_http=api.gone(sid)))
