"""Lifetime checks for the task's Shanghai FC templates and immutable ACR tags."""

import re
import time
from evidence import HERE, OLD, now, read, save
from runtime import PROTECTED, active_runs
from sync_and_build import ACR, DIGEST, fc, fc_build_tag, inventory, live_sandboxes

RETENTION = OLD / "batches/acr-image-retention.json"


def originals():
    from evidence import sha

    if (
        sha(RETENTION.read_bytes())
        != read(HERE / "gate-1.json")["retention_manifest_sha256"]
    ):
        raise ValueError("Retained image manifest changed")
    data = read(RETENTION)
    return {r["instance_id"]: r["source_digest"] for r in data["items"]}


def live_tag(acr, rid, name):
    for n in range(6):
        try:
            return acr.tag(rid, name)
        except RuntimeError as exc:
            if "Throttling" not in str(exc) or n == 5:
                raise
            time.sleep(2**n)


def require_preserved(
    manifest, expected, templates, original, get_tag, runs, sandboxes, pending
):
    if (
        not expected
        or manifest.get("batch_id") != expected
        or runs
        or sandboxes
        or pending
        or not original
        or not manifest.get("items")
        or not PROTECTED.issubset(manifest.get("pre_existing_tids", []))
        or not set(manifest["pre_existing_tids"]).issubset(templates)
    ):
        raise ValueError("Invalid batch or outstanding references")
    rows = manifest["items"]
    if len(rows) != len(manifest["requested_instances"]) or {
        r["instance_id"] for r in rows
    } != set(manifest["requested_instances"]):
        raise ValueError("Incomplete ownership ledger")
    for tag, digest in original.items():
        if get_tag(tag) != {"code": "success", "digest": digest}:
            raise ValueError("Retained original missing or changed")
    tids = set()
    tags = set(original)
    for row in rows:
        tid = row["template_id"]
        image = row["instance_id"]
        build = row["build_id"]
        tag = row["tag"]
        auto = fc_build_tag(build)
        t = templates.get(tid, {})
        if (
            row["batch_id"] != expected
            or row["repo_id"] != manifest["repo_id"]
            or tid in tids
            or tid in manifest["pre_existing_tids"]
            or row["source_digest"] != original.get(image)
            or row.get("tag_before") != {"code": "IMAGE_NOT_EXIST", "digest": None}
            or t.get("public") is not False
            or t.get("build_id") != build
            or row["template_alias"] not in t.get("aliases", [])
            or tag != "v2r1-" + row["source_digest"][7:19] + "-" + expected
            or not auto
            or row.get("fc_build_tag") != auto
            or tag in tags
            or auto in tags
            or auto in manifest["pre_existing_tags"]
            or tag in manifest["pre_existing_tags"]
            or not row.get("private_confirmed_at")
        ):
            raise ValueError("Template or tag ownership mismatch")
        for key, digest in [
            (tag, row["derived_digest"]),
            (auto, row["fc_build_digest"]),
        ]:
            if not DIGEST.fullmatch(digest) or get_tag(key) != {
                "code": "success",
                "digest": digest,
            }:
                raise ValueError("Temporary tag identity changed")
        tids.add(tid)
        tags.update([tag, auto])


def retire(
    manifest,
    expected,
    templates,
    original,
    get_tag,
    runs,
    sandboxes,
    pending,
    delete_template,
    delete_tag,
    checkpoint,
):
    require_preserved(
        manifest, expected, templates, original, get_tag, runs, sandboxes, pending
    )
    for row in manifest["items"]:
        if delete_template(row["template_id"]) not in (200, 204):
            raise RuntimeError("Template deletion unconfirmed")
        row["template_deleted_at"] = now()
        checkpoint()
        for tag in [row["tag"], row["fc_build_tag"]]:
            if delete_tag(tag) != "success":
                raise RuntimeError("Tag deletion unconfirmed")
            row.setdefault("deleted_tags", []).append(tag)
            checkpoint()


def cleanup(batch, expected):
    if not re.fullmatch(r"[a-z0-9-]{1,40}", batch) or batch != expected:
        raise ValueError("Invalid expected batch")
    path = HERE / "batches" / batch / "templates.manifest.json"
    m = read(path)
    outcome = read(path.parent / "outcomes.json")
    ids = m["requested_instances"]
    if (
        m["status"] != "ready"
        or outcome["batch_id"] != batch
        or set(outcome["decisions"]) != set(ids)
        or any(score not in [0, 1] for score in outcome["decisions"].values())
    ):
        raise ValueError("Unsettled scoring references")
    pending = list(outcome["pending_retries"])
    for other in HERE.glob("batches/*/templates.manifest.json"):
        if other != path and read(other)["status"] != "retired":
            pending.append(other.parent.name)
    original = originals()
    acr = ACR()
    rid = acr.repository()
    if rid != m["repo_id"]:
        raise ValueError("ACR repository changed")
    tag = lambda name: live_tag(acr, rid, name)
    retire(
        m,
        expected,
        inventory(),
        original,
        tag,
        active_runs(),
        live_sandboxes(),
        pending,
        lambda tid: fc("DELETE", "/templates/" + tid),
        lambda t: acr.call("delete_repo_tag", repo_id=rid, tag=t).code,
        lambda: save(path, m),
    )
    remain = inventory()
    if not set(m["pre_existing_tids"]).issubset(remain):
        raise RuntimeError("Pre-existing template missing")
    for row in m["items"]:
        if row["template_id"] in remain or any(
            tag(t)["code"] != "IMAGE_NOT_EXIST"
            for t in [row["tag"], row["fc_build_tag"]]
        ):
            raise RuntimeError("Temporary resource still present")
    for name, digest in original.items():
        if tag(name)["digest"] != digest:
            raise RuntimeError("Original digest mismatch after cleanup")
    m.update(
        status="retired",
        retired_at=now(),
        retained_originals=len(original),
        remaining_template_ids=sorted(remain),
    )
    save(path, m)


def image_metadata():
    """Read only the pinned Shanghai image metadata from inside the Shanghai VPC."""
    import json, os, subprocess, sys, tempfile
    from pathlib import Path

    req = json.load(sys.stdin)
    registry = req["registry"]
    with tempfile.TemporaryDirectory(dir=Path.home()) as directory:
        folder = Path(directory)
        (folder / "config.json").write_text(
            json.dumps({"credHelpers": {registry: "task4"}})
        )
        helper = folder / "docker-credential-task4"
        helper.write_text(
            "#!/usr/bin/env python3\nimport json,sys,os\nif sys.argv[1]!='get' or sys.stdin.read().strip()!=os.environ['TARGET_REGISTRY']: sys.exit(1)\nprint(json.dumps({'Username':os.environ['R_USER'],'Secret':os.environ['R_TOKEN']}))\n"
        )
        helper.chmod(0o700)
        env = dict(
            os.environ,
            PATH=directory + ":" + os.environ["PATH"],
            DOCKER_CONFIG=directory,
            TARGET_REGISTRY=registry,
            R_USER=req["user"],
            R_TOKEN=req["token"],
        )

        def get(op):
            p = subprocess.run(
                [str(Path.home() / "bin/crane"), op, req["ref"]],
                env=env,
                capture_output=True,
                timeout=60,
            )
            if p.returncode:
                raise RuntimeError("Internal ACR metadata read failed")
            return json.loads(p.stdout)

        cfg = get("config")
        layers = [l["digest"] for l in get("manifest")["layers"]]
        if [cfg["os"], cfg["architecture"]] != ["linux", "amd64"]:
            raise ValueError("Invalid image platform")
        print(
            json.dumps(
                {
                    "config": cfg["config"],
                    "layers": layers,
                    "last_diff_id": cfg["rootfs"]["diff_ids"][-1],
                }
            )
        )


def capture_layer(config):
    import io, tarfile

    cwd = config["WorkingDir"]
    user = config.get("User") or "root"
    if cwd not in {"/app", "/testbed"} or not re.fullmatch(r"[\w.-]+", user):
        raise ValueError("Unexpected image execution metadata")
    excluded = set("HOME USER LOGNAME PWD OLDPWD SHLVL SHELL PS1 TERM _".split())
    env = [
        v
        for v in config["Env"]
        if v.partition("=")[0] not in excluded and not v.startswith("E2B_")
    ]
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for k, v in dict(
            env="\0".join(env) + "\0", user=user + "\n", workdir=cwd + "\n"
        ).items():
            info = tarfile.TarInfo("var/lib/harbor/image-" + k)
            data = v.encode()
            info.mode = 0o600 if k == "env" else 0o644
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return cwd, out.getvalue()


def build(batch, ids, workers):
    import inspect, json, shlex, threading, tomllib, uuid
    from concurrent.futures import ThreadPoolExecutor
    from e2b import Template
    from e2b.template.types import BuildInfo
    from runtime import DATA, RELEASE, checked_inputs, sha, ssh
    from sync_and_build import REGISTRY, REPO, fc_options, push, private_owned_template
    from evidence import encoded
    import subprocess

    if not re.fullmatch(r"g4-[a-z0-9-]{1,24}", batch) or not 1 <= workers <= 8:
        raise ValueError("Invalid batch parameters")
    lines = subprocess.check_output(
        ["git", "show", RELEASE + ":v2/hard51_ids.txt"], cwd=DATA, text=True
    ).splitlines()
    if (
        len(lines) != 51
        or not ids
        or len(set(ids)) != len(ids)
        or not set(ids) <= set(lines)
    ):
        raise ValueError("Invalid HARD-51 sample selection")
    for cid in lines:
        checked_inputs(cid)
    if active_runs() or live_sandboxes():
        raise ValueError("Capacity in use")
    before = inventory()
    original = originals()
    if set(before) != PROTECTED:
        raise ValueError("Unexpected FC starting inventory")
    acr = ACR()
    rid = acr.repository()
    for tag, digest in original.items():
        if live_tag(acr, rid, tag)["digest"] != digest:
            raise ValueError("Original ACR identity mismatch")
    page = acr.call("list_repo_tag", repo_id=rid, page_no=1, page_size=100)
    names = {r.tag for r in page.images}
    if (
        page.code != "success"
        or len(names) != int(page.total_count)
        or names != set(original)
    ):
        raise ValueError("Unexpected ACR starting inventory")
    path = HERE / "batches" / batch / "templates.manifest.json"
    m = dict(
        batch_id=batch,
        started_at=now(),
        requested_instances=ids,
        pre_existing_tids=sorted(before),
        pre_existing_tags=sorted(names),
        repo_id=rid,
        items=[],
        status="preparing",
    )
    save(path, m, frozen=True)
    gate = threading.Lock()

    def update(row, **values):
        with gate:
            row.update(values)
            if row not in m["items"]:
                m["items"].append(row)
            m["items"].sort(key=lambda v: ids.index(v["instance_id"]))
            save(path, m)

    old_rows = {
        r["instance_id"]: r
        for p in (OLD / "batches").glob("hard51-*/templates.manifest.json")
        for r in read(p)["items"]
    }

    def prepare(cid):
        client = ACR()
        auth = client.token()

        def meta(digest):
            return json.loads(
                ssh(
                    "python3 -c "
                    + shlex.quote(
                        inspect.getsource(image_metadata) + "\nimage_metadata()"
                    ),
                    encoded(
                        dict(
                            registry=REGISTRY,
                            ref=f"{REGISTRY}/{REPO}@{digest}",
                            user=auth[0],
                            token=auth[1],
                        )
                    ),
                    timeout=120,
                )
            )

        digest = original[cid]
        tag = f"v2r1-{digest[7:19]}-{batch}"
        cfg = tomllib.loads((DATA / "v2/tasks" / cid / "task.toml").read_text())[
            "environment"
        ]
        src = meta(digest)
        cwd, layer = capture_layer(src["config"])
        if len(layer) != 10240 or sha(layer) != old_rows[cid]["layer_sha256"]:
            raise ValueError("Capture layer differs from frozen Task-3 layer")
        prior = live_tag(client, rid, tag)
        if prior["code"] != "IMAGE_NOT_EXIST":
            raise ValueError("Immutable tag already present")
        row = dict(
            batch_id=batch,
            repo_id=rid,
            instance_id=cid,
            source_digest=digest,
            tag=tag,
            tag_before=prior,
            cwd=cwd,
            layer_sha256=sha(layer),
            template_alias="abra-" + uuid.uuid4().hex[:24],
        )
        update(row, push_requested_at=now())
        push(digest, tag, layer, auth)
        update(row, push_acknowledged_at=now())

        def await_tag(name):
            for pause in (0, 1, 2, 4, 8, 16, 30, 30):
                time.sleep(pause)
                result = live_tag(client, rid, name)
                if result["code"] == "success":
                    return result["digest"]
            raise RuntimeError("Tag not visible after registry write")

        derived = await_tag(tag)
        details = meta(derived)
        if details["layers"][:-1] != src["layers"] or details[
            "last_diff_id"
        ] != "sha256:" + sha(layer):
            raise ValueError("Derived layer does not match capture")
        update(row, derived_digest=derived, template_requested_at=now())
        tmpl = Template().from_image(
            f"{REGISTRY}/{REPO}@{derived}", username=auth[0], password=auth[1]
        )
        opts = fc_options()
        info = Template.build_in_background(
            tmpl,
            name=row["template_alias"],
            cpu_count=cfg["cpus"],
            memory_mb=cfg["memory_mb"],
            **opts,
        )
        auto = fc_build_tag(info.build_id)
        update(
            row, template_id=info.template_id, build_id=info.build_id, fc_build_tag=auto
        )
        until = time.monotonic() + cfg["build_timeout_sec"]
        while time.monotonic() < until:
            state = Template.get_build_status(info, **opts).status.value
            if state == "ready":
                break
            if state == "error":
                raise RuntimeError("FC build failed")
            time.sleep(4)
        else:
            raise RuntimeError("FC build timed out")
        private = private_owned_template(row, m)
        if auto in names or not auto:
            raise ValueError("Unexpected FC tag")
        update(row, private_confirmed_at=private, fc_build_digest=await_tag(auto))

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(prepare, ids))
    m.update(status="ready", ready_at=now())
    save(path, m)


if __name__ == "__main__":
    import argparse
    from evidence import lock

    a = argparse.ArgumentParser(description=__doc__)
    sub = a.add_subparsers(dest="action", required=True)
    b = sub.add_parser("build")
    b.add_argument("batch")
    b.add_argument("ids", nargs="+")
    b.add_argument("--workers", type=int, default=1)
    c = sub.add_parser("cleanup")
    c.add_argument("batch")
    c.add_argument("--expected-batch", required=True)
    v = a.parse_args()
    try:
        with lock():
            if v.action == "build":
                build(v.batch, v.ids, v.workers)
            else:
                cleanup(v.batch, v.expected_batch)
    except Exception as exc:
        import traceback
        frame = traceback.extract_tb(exc.__traceback__)[-1]
        raise SystemExit(f"Cloud {v.action} stopped ({type(exc).__name__} in {frame.name}:{frame.lineno}); reconcile the existing ledger") from None
