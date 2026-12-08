"""Build and retire an owned batch of SWE-bench Pro FC templates."""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import io
import json
import os
import re
import shlex
import subprocess
import tarfile
import time
from threading import Lock
import tomllib
import urllib.error
import urllib.request
import uuid

from alibabacloud_cr20181201.client import Client
from alibabacloud_cr20181201 import models
from alibabacloud_tea_openapi.models import Config
from e2b import Sandbox, Template
from e2b.sandbox.sandbox_api import SandboxQuery, SandboxState
from e2b.template.types import BuildInfo

from runtime import (
    API,
    DOMAIN,
    HERE,
    PROTECTED,
    active_runs,
    aliyun_keys,
    checked_inputs,
    lock,
    now,
    read,
    safe_save,
    secret,
    sha,
    ssh,
)

INSTANCE = "cri-mpl1ccvmfkrbw3wp"
REGISTRY = "acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com"
REPO = "spx-sandbox/swe-bench-pro-v2"
DIGEST = re.compile(r"sha256:[a-f0-9]{64}")
SOURCE = "ghcr.io/scaleapi/swe-bench_pro-v2"
os.environ["NO_PROXY"] = ",".join(
    filter(None, [os.environ.get("NO_PROXY"), ".aliyuncs.com", "aliyuncs.com"])
)


def fc(method, path, payload=None):
    req = urllib.request.Request(
        API + path,
        method=method,
        headers={
            "X-API-Key": secret("direct-e2b.key"),
            "Content-Type": "application/json",
        },
        data=json.dumps(payload).encode() if payload is not None else None,
    )
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            req, timeout=30
        ) as r:
            return json.load(r) if method == "GET" else r.status
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"FC {method} HTTP {exc.code}") from None


def fc_options():
    return {
        "api_key": secret("direct-e2b.key"),
        "domain": DOMAIN,
        "api_url": API,
        "validate_api_key": False,
    }


def live_sandboxes():
    pager = Sandbox.list(
        query=SandboxQuery(state=[SandboxState.RUNNING, SandboxState.PAUSED]),
        limit=100,
        **fc_options(),
    )
    rows = {}
    while pager.has_next:
        for sb in pager.next_items():
            rows[sb.sandbox_id] = sb.template_id
    if not rows:
        return rows
    lookup = {}
    for tid, entry in inventory().items():
        for ref in [tid, *entry["aliases"]]:
            if ref in lookup and lookup[ref] != tid:
                raise RuntimeError("Ambiguous FC template alias")
            lookup[ref] = tid
    for sid, ref in rows.items():
        if ref.removesuffix(":latest") not in lookup:
            raise RuntimeError("Cannot reconcile active sandbox template")
        rows[sid] = lookup[ref.removesuffix(":latest")]
    return rows


def inventory():
    return {
        r["templateID"]: {
            "build_id": r["buildID"],
            "public": r["public"],
            "aliases": r.get("aliases", []),
        }
        for r in fc("GET", "/templates")
    }


def private_owned_template(row, batch):
    tid = row["template_id"]
    if (
        tid in PROTECTED
        or tid in batch["pre_existing_tids"]
        or row["batch_id"] != batch["batch_id"]
    ):
        raise RuntimeError("Refused to change template outside the current batch")
    current = inventory()[tid]
    detail = fc("GET", "/templates/" + tid)
    if (
        current["build_id"] != row["build_id"]
        or row["template_alias"] not in current["aliases"]
        or detail.get("templateID") != tid
        or detail.get("accountID") != "1961882798746698"
        or {b["buildID"] for b in detail.get("builds", [])} != {row["build_id"]}
    ):
        raise RuntimeError("Template ownership or build identity mismatch")
    if current["public"] is True and detail.get("public") is True:
        if fc("PATCH", "/templates/" + tid, {"public": False}) not in (200, 204):
            raise RuntimeError("Private template visibility request failed")
    for delay in (0, 1, 2, 4, 8, 16):
        if delay:
            time.sleep(delay)
        listed = inventory()[tid]
        observed = fc("GET", "/templates/" + tid)
        if listed["build_id"] != row["build_id"] or observed.get("templateID") != tid:
            raise RuntimeError("Template identity changed during visibility readback")
        if listed["public"] is False and observed.get("public") is False:
            return now()
    raise RuntimeError("Private template visibility could not be confirmed")


class ACR:
    def __init__(self):
        ak, sk = aliyun_keys()
        self.client = Client(
            Config(
                access_key_id=ak,
                access_key_secret=sk,
                region_id="cn-shanghai",
                endpoint="cr.cn-shanghai.aliyuncs.com",
                connect_timeout=10000,
                read_timeout=30000,
            )
        )

    def call(self, action, **kwargs):
        request = getattr(
            models, "".join(w.title() for w in action.split("_")) + "Request"
        )(instance_id=INSTANCE, **kwargs)
        for attempt in range(3):
            try:
                return getattr(self.client, action)(request).body
            except Exception as exc:
                if (
                    attempt < 2
                    and action.startswith(("get_", "list_"))
                    and type(exc).__name__ == "UnretryableException"
                ):
                    time.sleep(2**attempt)
                    continue
                raise RuntimeError(
                    f"ACR {action} failed ({type(exc).__name__})"
                ) from None

    def repository(self, create=False, repo=REPO):
        namespace, name = repo.split("/")
        args = {"repo_namespace_name": namespace, "repo_name": name}
        body = self.call("get_repository", **args)
        if create and body.code == "REPO_NOT_EXIST":
            created = self.call(
                "create_repository",
                **args,
                repo_type="PRIVATE",
                summary=f"Evaluation task images ({repo})",
                tag_immutability=True,
            )
            if created.code != "success":
                raise RuntimeError("ACR private repository creation failed")
            body = self.call("get_repository", **args)
        if (
            body.code != "success"
            or body.repo_type != "PRIVATE"
            or body.tag_immutability is not True
        ):
            raise RuntimeError(
                "ACR requires the requested private immutable repository"
            )
        return body.repo_id

    def tag(self, rid, name):
        r = self.call("get_repo_tag", repo_id=rid, tag=name)
        if r.code == "IMAGE_NOT_EXIST":
            return {"code": r.code, "digest": None}
        if r.code == "success" and re.fullmatch(
            r"(?:sha256:)?[0-9a-f]{64}", r.digest or ""
        ):
            return {
                "code": r.code,
                "digest": "sha256:" + r.digest.removeprefix("sha256:"),
            }
        raise RuntimeError("ACR tag lookup failed")

    def token(self):
        r = self.call("get_authorization_token")
        if r.code != "success" or not (r.temp_username and r.authorization_token):
            raise RuntimeError("ACR token unavailable")
        return r.temp_username, r.authorization_token


def skopeo(*args):
    r = subprocess.run(
        [
            "skopeo",
            "--override-os",
            "linux",
            "--override-arch",
            "amd64",
            "inspect",
            "--retry-times",
            "2",
            *args,
        ],
        capture_output=True,
        timeout=150,
    )
    if r.returncode:
        raise RuntimeError("Could not inspect GHCR manifest")
    return r.stdout


def image_config(ref):
    raw = skopeo("--raw", "docker://" + ref)
    manifest = json.loads(raw)
    if "manifests" in manifest:
        (amd,) = [
            m["digest"]
            for m in manifest["manifests"]
            if (m.get("platform") or {}).get("os") == "linux"
            and m["platform"].get("architecture") == "amd64"
        ]
        raw = skopeo("--raw", "docker://" + SOURCE + "@" + amd)
        if "sha256:" + sha(raw) != amd:
            raise RuntimeError("GHCR platform digest mismatch")
    digest = "sha256:" + sha(raw)
    config_blob = skopeo("--config", "docker://" + SOURCE + "@" + digest)
    cfg = json.loads(config_blob)
    if (cfg["os"], cfg["architecture"]) != ("linux", "amd64"):
        raise RuntimeError("Unexpected platform")
    config = cfg["config"]
    cwd = config.get("WorkingDir")
    if cwd not in ("/app", "/testbed"):
        raise RuntimeError("Unsupported repository working directory")
    exclude = {
        "HOME",
        "USER",
        "LOGNAME",
        "PWD",
        "OLDPWD",
        "SHLVL",
        "SHELL",
        "PS1",
        "TERM",
        "_",
    }
    env = [
        x
        for x in config["Env"]
        if x.partition("=")[0] not in exclude and not x.startswith("E2B_")
    ]
    user = config.get("User") or "root"
    if not re.fullmatch(r"[\w.-]+", user):
        raise RuntimeError("Unsupported OCI User")
    layer = io.BytesIO()
    with tarfile.open(fileobj=layer, mode="w") as tar:
        for name, data in {
            "env": "\0".join(env) + "\0",
            "user": user + "\n",
            "workdir": cwd + "\n",
        }.items():
            b = data.encode()
            hdr = tarfile.TarInfo("var/lib/harbor/image-" + name)
            hdr.size = len(b)
            hdr.mode = 0o600 if name == "env" else 0o644
            tar.addfile(hdr, io.BytesIO(b))
    return digest, cwd, layer.getvalue()


def stage_registry_layers(payload, root, env):
    """Stream published OCI layers to ACR in bounded chunks, without a disk copy."""
    import hashlib
    import json
    from pathlib import Path
    import subprocess
    import sys
    import threading

    tool = Path.home() / "bin/regctl-task3-v0.11.7"
    expected = "3737fbbdd791e04e7a831640b681f3397a376498e80e2ad9b1b2d27296f239bc"
    if hashlib.sha256(tool.read_bytes()).hexdigest() != expected:
        return ["tool_identity"]
    config = root / "regctl.json"
    config.write_text(
        json.dumps(
            {
                "hosts": {
                    payload["registry"]: {
                        "tls": "enabled",
                        "hostname": payload["registry"],
                        "credHelper": "docker-credential-abra",
                        "blobChunk": 8388608,
                        "blobMax": 1,
                    }
                }
            }
        )
    )
    env = {**env, "REGCTL_CONFIG": str(config)}
    source, target = payload["src"].split("@")[0], payload["dst"].rsplit(":", 1)[0]

    def head(digest):
        return subprocess.run(
            [tool, "blob", "head", target, digest],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode

    for digest in payload.get("stage_layers", []):
        if head(digest) == 0:
            continue
        flags = set()

        def diagnostic(pipe):
            markers = {
                "http_401": ("401", "unauthorized"),
                "http_403": ("403", "forbidden"),
                "throttled": ("429", "too many requests"),
                "timeout": ("timeout", "deadline exceeded"),
                "network": ("connection reset", "unexpected eof", "broken pipe"),
                "gateway": ("bad gateway", "service unavailable", "gateway timeout"),
                "blob": (
                    "blob unknown",
                    "range invalid",
                    "digest invalid",
                    "416",
                    "413",
                    "411",
                ),
            }
            for raw in pipe:
                line = raw.decode(errors="replace").lower()
                flags.update(
                    k for k, terms in markers.items() if any(t in line for t in terms)
                )

        get_command = [tool, "blob", "get", source, digest]
        if digest in payload.get("ranged_layers", {}):
            script = root / "registry_ranges.py"
            script.write_text(payload["range_program"])
            get_command = [
                sys.executable,
                str(script),
                digest,
                str(payload["ranged_layers"][digest]),
            ]
        get = subprocess.Popen(
            get_command,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        put = subprocess.Popen(
            [tool, "blob", "put", target, "--digest", digest],
            env=env,
            stdin=get.stdout,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        get.stdout.close()
        threads = [
            threading.Thread(target=diagnostic, args=(proc.stderr,))
            for proc in (get, put)
        ]
        for thread in threads:
            thread.start()
        while put.poll() is None:
            try:
                put.wait(timeout=25)
            except subprocess.TimeoutExpired:
                print("layer stream active", file=sys.stderr, flush=True)
        if put.returncode and get.poll() is None:
            get.terminate()
        get.wait()
        for thread in threads:
            thread.join()
        if (
            put.returncode
            or get.returncode
            or put.stdout.read().decode().strip() != digest
            or head(digest)
        ):
            return sorted(flags | {"chunk_upload" if put.returncode else "source_read"})
    return []


# Only the credential helper program and registry host name go into the temporary directory.
# Secret input arrives on SSH stdin. The registry helper receives its values from the process.
import inspect

REMOTE_PUSH = (
    inspect.getsource(stage_registry_layers)
    + """
import base64,json,os,pathlib,subprocess,sys,tempfile,threading
p=json.load(sys.stdin)
with tempfile.TemporaryDirectory(dir='/dev/shm') as d, tempfile.TemporaryDirectory(dir=pathlib.Path.home()) as bindir:
    root=pathlib.Path(d)
    (root/'config.json').write_text(json.dumps({'credHelpers':{p['registry']:'abra'}}))
    if 'layer' in p: (root/'meta.tar').write_bytes(base64.b64decode(p['layer']))
    helper=pathlib.Path(bindir)/'docker-credential-abra'
    helper.write_text('#!/usr/bin/env python3\\nimport json,os,sys\\nif sys.argv[1] != "get" or sys.stdin.read().strip() != os.environ["TASK_REGISTRY"]: sys.exit(1)\\nprint(json.dumps({"Username":os.environ["TASK_USER"],"Secret":os.environ["TASK_TOKEN"]}))\\n')
    helper.chmod(0o700)
    env={**os.environ,'PATH':bindir+':'+os.environ['PATH'],'DOCKER_CONFIG':d,'TASK_USER':p['user'],'TASK_TOKEN':p['token'],'TASK_REGISTRY':p['registry']}
    crane=str(pathlib.Path.home()/'bin/crane')
    if p.get('operation')=='derived':
        out={}
        for action in ('digest','manifest','config'):
            run=subprocess.run([crane,action,p['ref']],env=env,capture_output=True)
            if run.returncode:sys.exit(run.returncode)
            if action=='digest':out['digest']=run.stdout.decode().strip()
            elif action=='manifest':out['original_layers']=[v['digest'] for v in json.loads(run.stdout)['layers'][:-1]]
            else:
                cfg=json.loads(run.stdout)
                out['platform']=[cfg['os'],cfg['architecture']]
                out['last_diff_id']=cfg['rootfs']['diff_ids'][-1]
        print(json.dumps(out))
        sys.exit(0)
    if p.get('operation')=='inspect':
        cmd=[crane,'config','--platform','linux/amd64',p['ref']]
        proc=subprocess.run(cmd,env=env,capture_output=True)
        if proc.returncode:sys.exit(proc.returncode)
        cfg=json.loads(proc.stdout)
        print(json.dumps({'architecture':cfg.get('architecture'),'os':cfg.get('os'),'revision':cfg.get('config',{}).get('Labels',{}).get('org.opencontainers.image.revision'),'contract':cfg.get('config',{}).get('Labels',{}).get('io.simplex.agent-contract')}))
        sys.exit(0)
    if p.get('stage_layers'):
        flags=stage_registry_layers(p,root,env)
        if flags or p.get('operation')=='stage-layers':
            print(json.dumps({'crane_exit':1 if flags else 0,'flags':flags}))
            sys.exit(0)
    crane_cmd = (
        [crane, "copy", "--platform", "linux/amd64", p["src"], p["dst"]]
        if p.get("operation") == "copy"
        else [
            crane,
            "mutate",
            p["src"],
            "--append",
            str(root / "meta.tar"),
            "--tag",
            p["dst"],
        ]
    )
    r = subprocess.Popen(
        crane_cmd,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    observed = set()

    def diagnostic():
        markers = {
            "timeout": (b"timeout", b"deadline exceeded"),
            "http_401": (b"401", b"unauthorized"),
            "http_403": (b"403", b"forbidden"),
            "throttled": (b"429", b"too many requests"),
            "network": (
                b"connection reset",
                b"unexpected eof",
                b"broken pipe",
                b"tls handshake",
            ),
            "storage": (b"no space left", b"insufficient storage"),
            "gateway": (
                b"502 bad gateway",
                b"503 service unavailable",
                b"504 gateway timeout",
            ),
            "immutable": (b"immutable", b"already exists"),
            "blob": (b"blob upload invalid", b"blob unknown", b"blob upload unknown"),
        }
        for line in r.stderr:
            lowered = line.lower()
            observed.update(
                k
                for k, terms in markers.items()
                if any(word in lowered for word in terms)
            )

    thread = threading.Thread(target=diagnostic)
    thread.start()
    while r.poll() is None:
        try:
            r.wait(timeout=25)
        except subprocess.TimeoutExpired:
            print("transfer in progress", file=sys.stderr, flush=True)
    thread.join()
    print(json.dumps({"crane_exit": r.returncode, "flags": sorted(observed)}))

"""
)


def image_identity(image):
    if not re.fullmatch(
        re.escape(REGISTRY) + r"/spx-sandbox/abranext@sha256:[0-9a-f]{64}", image
    ):
        raise ValueError("Unexpected runtime image repository or unpinned reference")
    user, token = ACR().token()
    payload = {
        "operation": "inspect",
        "registry": REGISTRY,
        "user": user,
        "token": token,
        "ref": image,
    }
    return json.loads(
        ssh(
            "python3 -c " + shlex.quote(REMOTE_PUSH),
            json.dumps(payload).encode(),
            timeout=120,
        )
    )


class ImageTransferError(RuntimeError):
    pass


def fc_build_tag(build_id):
    match = re.fullmatch(
        r"([0-9a-f]{8})-([0-9a-f]{3})[0-9a-f]-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        build_id or "",
    )
    return f"latest-fce2b-{match.group(1)}-{match.group(2)}" if match else None


def retain_source(
    digest,
    instance,
    auth,
    *,
    source=SOURCE,
    repo=REPO,
    get_token=None,
    stage_large=False,
    ranged=False,
):
    def copy_once(creds):
        user, token = creds
        payload = {
            "operation": "copy",
            "src": source + "@" + digest,
            "dst": f"{REGISTRY}/{repo}:{instance}",
            "user": user,
            "token": token,
            "registry": REGISTRY,
        }
        if stage_large:
            raw = skopeo("--raw", "docker://" + source + "@" + digest)
            if "sha256:" + sha(raw) != digest:
                raise ValueError("Source manifest changed before layer recovery")
            payload["stage_layers"] = [
                layer["digest"]
                for layer in json.loads(raw)["layers"]
                if layer["size"] >= 32 * 1024 * 1024
            ]
        if ranged:
            payload["ranged_layers"] = {
                row["digest"]: row["size"]
                for row in json.loads(raw)["layers"]
                if row["digest"] in payload["stage_layers"]
            }
            payload["range_program"] = (HERE / "registry_ranges.py").read_text()
        try:
            result = json.loads(
                ssh(
                    "python3 -c " + shlex.quote(REMOTE_PUSH),
                    json.dumps(payload).encode(),
                    timeout=7200,
                )
            )
        except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError) as exc:
            raise ImageTransferError("SSH transfer receipt unavailable") from exc
        if result.get("crane_exit") != 0:
            flags = set(result.get("flags", [])) & {
                "timeout",
                "http_401",
                "http_403",
                "throttled",
                "network",
                "storage",
                "gateway",
                "immutable",
                "blob",
                "chunk_upload",
                "source_read",
                "tool_identity",
            }
            raise ImageTransferError(
                "Registry transfer failed: " + ",".join(sorted(flags))
            )

    try:
        copy_once(auth)
        return
    except ImageTransferError:
        if not (source.startswith("ghcr.io/") and get_token is not None):
            raise
    from registry_upload import upload_missing_large_layers

    raw = skopeo("--raw", "docker://" + source + "@" + digest)
    if "sha256:" + sha(raw) != digest:
        raise ValueError("Source manifest changed before resumable layer fallback")
    try:
        upload_missing_large_layers(
            source.removeprefix("ghcr.io/"),
            repo,
            json.loads(raw)["layers"],
            get_token,
            ssh,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        raise ImageTransferError("Resumable large-layer fallback failed") from exc
    copy_once(get_token())


def push(digest, tag, layer, auth, *, stage_large=False, ranged=False):
    user, token = auth
    payload = {
        "src": f"{REGISTRY}/{REPO}@{digest}",
        "dst": f"{REGISTRY}/{REPO}:{tag}",
        "user": user,
        "token": token,
        "registry": REGISTRY,
        "layer": base64.b64encode(layer).decode(),
    }
    if stage_large:
        raw = skopeo("--raw", "docker://" + SOURCE + "@" + digest)
        if "sha256:" + sha(raw) != digest:
            raise ValueError("Source manifest changed before layer recovery")
        payload["stage_layers"] = [
            layer["digest"]
            for layer in json.loads(raw)["layers"]
            if layer["size"] >= 32 * 1024 * 1024
        ]
    if ranged:
        payload["ranged_layers"] = {
            row["digest"]: row["size"]
            for row in json.loads(raw)["layers"]
            if row["digest"] in payload["stage_layers"]
        }
        payload["range_program"] = (HERE / "registry_ranges.py").read_text()
    try:
        result = json.loads(
            ssh(
                "python3 -c " + shlex.quote(REMOTE_PUSH),
                json.dumps(payload).encode(),
                timeout=7200,
            )
        )
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError) as exc:
        raise ImageTransferError("SSH transfer receipt unavailable") from exc
    if result.get("crane_exit") != 0:
        flags = set(result.get("flags", [])) & {
            "timeout",
            "http_401",
            "http_403",
            "throttled",
            "network",
            "storage",
            "gateway",
            "immutable",
            "blob",
            "chunk_upload",
            "source_read",
            "tool_identity",
        }
        raise ImageTransferError("Registry transfer failed: " + ",".join(sorted(flags)))


def attest_derived(row, current, auth):
    ref = f"{REGISTRY}/{REPO}:{row['tag']}"
    data = dict(
        operation="derived", registry=REGISTRY, user=auth[0], token=auth[1], ref=ref
    )
    proof = json.loads(
        ssh(
            "python3 -c " + shlex.quote(REMOTE_PUSH),
            json.dumps(data).encode(),
            timeout=180,
        )
    )
    original = json.loads(
        skopeo("--raw", "docker://" + SOURCE + "@" + row["source_digest"])
    )
    if (
        current != {"code": "success", "digest": proof["digest"]}
        or proof["original_layers"] != [v["digest"] for v in original["layers"]]
        or proof["last_diff_id"] != "sha256:" + row["layer_sha256"]
        or proof["platform"] != ["linux", "amd64"]
    ):
        raise ValueError(
            "Derived image does not match the recorded source layers and capture"
        )
    return {
        "observed_at": now(),
        "source_layers": len(original["layers"]),
        "digest": proof["digest"],
        "capture_diff_id": proof["last_diff_id"],
        "platform": proof["platform"],
    }


def manifest_path(batch):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", batch):
        raise ValueError("Invalid batch identity")
    return HERE / "batches" / batch / "templates.manifest.json"


def build(batch, ids, workers=1):
    if not ids or len(set(ids)) != len(ids) or not 1 <= workers <= 8:
        raise ValueError("Expected distinct cases and 1 to 8 template workers")
    path = manifest_path(batch)
    if active_runs():
        raise RuntimeError("Review retained runs before allocating templates")
    before = inventory()
    if not PROTECTED.issubset(before):
        raise RuntimeError("Protected template inventory incomplete")
    m = (
        read(path)
        if path.exists()
        else {
            "batch_id": batch,
            "started_at": now(),
            "pre_existing_tids": sorted(before),
            "items": [],
            "status": "preparing",
        }
    )
    if (
        m["batch_id"] != batch
        or m["status"] != "preparing"
        or not set(m["pre_existing_tids"]).issubset(before)
        or m.get("requested_instances", ids) != ids
    ):
        raise RuntimeError("Reconcile batch resources before resuming")
    m["requested_instances"] = ids
    safe_save(path, m)
    acr = ACR()
    rid = acr.repository(create=True)
    m["repo_id"] = rid
    safe_save(path, m)
    indexes = {instance: i for i, instance in enumerate(ids)}
    saved = {r["instance_id"]: r.copy() for r in m["items"]}
    manifest_lock = Lock()

    def checkpoint(row):
        # Each worker owns its row. Serialize shared snapshots before cloud mutations.
        with manifest_lock:
            if any(
                r["instance_id"] != row["instance_id"] and r["tag"] == row["tag"]
                for r in m["items"]
            ):
                raise ValueError("Duplicate immutable tag across tasks")
            saved_rows = {r["instance_id"]: r for r in m["items"]}
            saved_rows[row["instance_id"]] = row.copy()
            m["items"] = sorted(
                saved_rows.values(), key=lambda r: indexes[r["instance_id"]]
            )
            safe_save(path, m)

    def prepare(instance):
        acr = ACR()
        task = checked_inputs(instance)
        cfg = tomllib.loads((task / "task.toml").read_text())["environment"]
        if cfg["docker_image"] != SOURCE + ":" + instance:
            raise ValueError("Unexpected source image")
        digest, cwd, layer = image_config(cfg["docker_image"])
        if (
            instance.startswith(
                "instance_internetarchive__openlibrary-08ac40d050a64e1d2646ece4959af0c42bf6b7b5-"
            )
            and digest
            != "sha256:d0cf406415ea88945fd23e4f050cb6df2e4f7f3faf8f0364d9d82ac4e524d8af"
        ):
            raise RuntimeError("Pilot platform digest changed since preflight")
        tag = f"v2r1-{digest[7:19]}-{batch}"
        row = saved.get(instance)
        auth = acr.token()
        retained = acr.tag(rid, instance)
        if retained["code"] == "IMAGE_NOT_EXIST":
            retain_source(digest, instance, auth, get_token=acr.token)
            for wait in (0, 1, 2, 4, 8, 16, 30, 30):
                if wait:
                    time.sleep(wait)
                retained = acr.tag(rid, instance)
                if retained["code"] == "success":
                    break
        if retained != {"code": "success", "digest": digest}:
            raise RuntimeError("Retained task image missing or digest mismatch")
        current = acr.tag(rid, tag)
        if row:
            if (
                row["batch_id"],
                row["repo_id"],
                row["tag"],
                row["source_digest"],
                row["layer_sha256"],
            ) != (batch, rid, tag, digest, sha(layer)):
                raise RuntimeError("Recorded image identity changed")
            if row["tag_before"] != {"code": "IMAGE_NOT_EXIST", "digest": None}:
                raise RuntimeError("The batch cannot claim a pre-existing tag")
            if row.get("acr_tag_created_by_batch") is True:
                if current != {"code": "success", "digest": row.get("derived_digest")}:
                    raise RuntimeError("Previously verified tag changed")
            elif not row.get("push_acknowledged_at"):
                recovery = row.get("push_retry_authorization", {})
                if (
                    recovery.get("tag") != tag
                    or recovery.get("source_digest") != digest
                    or recovery.get("observed_tag") != current
                    or current != {"code": "IMAGE_NOT_EXIST", "digest": None}
                    or not recovery.get("original_transport_closed_at")
                    or row.get("push_retry_requested_at")
                    and not recovery.get("ranged")
                    or row.get("range_retry_requested_at")
                ):
                    raise RuntimeError("Reconcile the unconfirmed push before resuming")
                timestamp_key = (
                    "range_retry_requested_at"
                    if recovery.get("ranged")
                    else "push_retry_requested_at"
                )
                row[timestamp_key] = now()
                checkpoint(row)
                push(
                    digest,
                    tag,
                    layer,
                    auth,
                    stage_large=recovery.get("chunked_layers", False),
                    ranged=recovery.get("ranged", False),
                )
                row["push_acknowledged_at"] = now()
                checkpoint(row)
        else:
            if current["code"] != "IMAGE_NOT_EXIST":
                raise RuntimeError("Derived tag already exists; retain it")
            row = {
                "instance_id": instance,
                "batch_id": batch,
                "repo_id": rid,
                "tag": tag,
                "source_digest": digest,
                "cwd": cwd,
                "source_image": cfg["docker_image"],
                "requested_resources": {
                    k: cfg[k] for k in ("cpus", "memory_mb", "storage_mb")
                },
                "layer_sha256": sha(layer),
                "tag_before": current,
                "acr_tag_created_by_batch": False,
                "template_alias": "abra-" + uuid.uuid4().hex[:24],
            }
            checkpoint(row)
            push(digest, tag, layer, auth)
            row["push_acknowledged_at"] = now()
            checkpoint(row)
        if not row.get("registry_attestation"):
            # Registry writes can precede the ACR management plane's tag index.
            for wait in (0, 1, 2, 4, 8, 16, 30, 30):
                if wait:
                    time.sleep(wait)
                current = acr.tag(rid, tag)
                if current["code"] == "success":
                    break
            else:
                raise RuntimeError(
                    "Acknowledged push is still absent from the ACR index"
                )
            attestation = attest_derived(row, current, auth)
            row.update(
                derived_digest=current["digest"],
                acr_tag_created_by_batch=True,
                registry_attestation=attestation,
            )
            checkpoint(row)
        name = row["template_alias"]
        opts = fc_options()
        if row.get("template_id"):
            current_template = before.get(row["template_id"], {})
            if (
                current_template.get("build_id") != row.get("build_id")
                or current_template.get("public") is not False
            ):
                raise RuntimeError("Recorded template build cannot be reconciled")
            info = BuildInfo(
                template_id=row["template_id"],
                build_id=row["build_id"],
                name=name,
                alias=name,
            )
        else:
            if row.get("template_requested_at") or any(
                name in t["aliases"] for t in before.values()
            ):
                raise RuntimeError(
                    "Reconcile the previous template request before resuming"
                )
            tmpl = Template().from_image(
                f"{REGISTRY}/{REPO}@{row['derived_digest']}",
                username=auth[0],
                password=auth[1],
            )
            row["template_requested_at"] = now()
            checkpoint(row)
            info = Template.build_in_background(
                tmpl,
                name=name,
                cpu_count=cfg["cpus"],
                memory_mb=cfg["memory_mb"],
                **opts,
            )
            row.update(
                template_id=info.template_id,
                build_id=info.build_id,
                fc_build_tag=fc_build_tag(info.build_id),
            )
            checkpoint(row)
        until = time.monotonic() + cfg["build_timeout_sec"]
        while time.monotonic() < until:
            st = Template.get_build_status(info, **opts)
            if st.status.value == "ready":
                row.setdefault("template_ready_at", now())
                private_at = private_owned_template(row, m)
                row.setdefault("private_confirmed_at", private_at)
                checkpoint(row)
                break
            if st.status.value == "error":
                raise RuntimeError("FC template build failed")
            time.sleep(10)
        else:
            raise RuntimeError("FC template build timed out")

    transfer_errors = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {pool.submit(prepare, instance): instance for instance in ids}
        try:
            for job in as_completed(pending):
                try:
                    job.result()
                except ImageTransferError as exc:
                    # Distinct immutable tags have independent writers. Keep the failed
                    # tag pending and finish unrelated transfers before reconciliation.
                    instance = pending[job]
                    transfer_errors[instance] = str(exc)
                    errors = path.parent / "transfer-errors.json"
                    history = read(errors)["events"] if errors.is_file() else []
                    history.append(
                        {"observed_at": now(), "instance": instance, "reason": str(exc)}
                    )
                    safe_save(errors, {"events": history})
        except BaseException:
            for job in pending:
                job.cancel()
            raise
    if transfer_errors:
        raise ImageTransferError("Reconcile the failed immutable tag transfers")
    m["status"] = "ready"
    safe_save(path, m)


def validate_cleanup(m, expected, live, get_tag, refs):
    if (
        not expected
        or m.get("batch_id") != expected
        or not m.get("items")
        or not isinstance(m.get("pre_existing_tids"), list)
        or not PROTECTED.issubset(live)
    ):
        raise ValueError("Invalid batch identity or incomplete inventory")
    before = set(m["pre_existing_tids"])
    if not before.issubset(live):
        raise ValueError("Prior templates missing")
    tids = set()
    tags = set()
    for r in m["items"]:
        tid = r.get("template_id")
        key = (r.get("repo_id"), r.get("tag"))
        fc_tag = r.get("fc_build_tag")
        cur = live.get(tid, {})
        if (
            r.get("batch_id") != expected
            or not tid
            or not all(key)
            or r.get("tag") == r.get("instance_id")
            or tid in tids
            or key in tags
            or tid in PROTECTED | before
            or cur.get("public") is not False
            or not r.get("build_id")
            or cur.get("build_id") != r["build_id"]
            or tid in refs
            or key in refs
            or (
                fc_tag is not None
                and (
                    fc_tag != fc_build_tag(r["build_id"])
                    or (r.get("repo_id"), fc_tag) in refs
                )
            )
            or (
                r.get("instance_id")
                and r.get("source_digest")
                and get_tag(r["repo_id"], r["instance_id"])
                != {"code": "success", "digest": r["source_digest"]}
            )
            or r.get("tag_before") != {"code": "IMAGE_NOT_EXIST", "digest": None}
            or r.get("acr_tag_created_by_batch") is not True
            or not DIGEST.fullmatch(r.get("derived_digest", ""))
            or get_tag(*key) != {"code": "success", "digest": r["derived_digest"]}
        ):
            raise ValueError("Resource ownership, reference or digest check failed")
        tids.add(tid)
        tags.add(key)


def retire(
    m, expected, live, get_tag, refs, delete_template, delete_tag, checkpoint=None
):
    validate_cleanup(m, expected, live, get_tag, refs)
    for r in m["items"]:
        status = delete_template(r["template_id"])
        if status not in (200, 204):
            raise RuntimeError("FC deletion not confirmed")
        r["template_delete"] = {"http_status": status, "acknowledged_at": now()}
        if checkpoint:
            checkpoint()
        if get_tag(r["repo_id"], r["tag"]) != {
            "code": "success",
            "digest": r["derived_digest"],
        }:
            raise RuntimeError("ACR tag changed")
        status = delete_tag(r["repo_id"], r["tag"])
        if status != "success":
            raise RuntimeError("ACR deletion not confirmed")
        r["tag_delete"] = {"code": status, "acknowledged_at": now()}
        if checkpoint:
            checkpoint()
        fc_tag = r.get("fc_build_tag")
        if fc_tag and get_tag(r["repo_id"], fc_tag)["code"] == "success":
            fc_status = delete_tag(r["repo_id"], fc_tag)
            if fc_status != "success":
                raise RuntimeError("FC build tag deletion not confirmed")
            r["fc_build_tag_delete"] = {
                "tag": fc_tag,
                "code": fc_status,
                "acknowledged_at": now(),
            }
            if checkpoint:
                checkpoint()


def hard51_outcomes(m, batch):
    """Resolve each case to its first valid answer and account for every retained retry."""
    base_cases = {
        f"case-{i:03d}": instance
        for i, instance in enumerate(m["requested_instances"], 1)
    }
    if set(base_cases.values()) != {r["instance_id"] for r in m["items"]}:
        raise ValueError("Official case set differs from the batch ledger")
    receipts = {}
    for p in HERE.glob("runs/*/receipt.json"):
        r = read(p)
        if r["batch_id"] == batch and r["stage"] == "solve":
            receipts[p.parent.name] = r
    history = {case: [] for case in base_cases}
    expected = set(base_cases)
    sequence = []
    chosen = {}
    parent = None
    for index in range(3):
        name = batch if not index else f"{batch}-infra-{index}"
        if not expected:
            break
        if name not in receipts:
            raise ValueError("Missing eligible sample or infrastructure retry")
        r = receipts[name]
        parent_ref = r.get("outer_retry")
        if index and (
            not parent_ref
            or parent_ref["index"] != index
            or parent_ref["parent_run_id"] != receipts[parent]["run_id"]
            or parent_ref["parent"] != parent
            or set(parent_ref["case_ids"]) != expected
        ):
            raise ValueError(
                "Outer retry provenance differs from the preceding evidence"
            )
        if not index and parent_ref:
            raise ValueError("Primary submission cannot be a retry")
        folder = HERE / "runs" / name
        reported = read(folder / "platform.json")
        grades = read(folder / "grades.json")["results"]
        eligible = read(folder / "outer-retry.json")
        if (
            not r["accepted"]
            or r["samples"] != 1
            or r["commit"] != receipts[batch]["commit"]
            or eligible["run_id"] != r["run_id"]
            or reported["status"] != "COMPLETED"
            or reported["cleanup"] != "completed"
            or len(grades) != len(expected)
            or {v["id"] for v in grades} != expected
            or {v["id"] for v in r["submission"]["cases"]} != expected
            or not set(eligible["case_ids"]).issubset(expected)
        ):
            raise ValueError("Missing or unexpected case and sample identities")
        for grade in grades:
            case = grade["id"]
            state = grade["category"]
            if grade["sample"] != 1 or grade["instance_id"] != base_cases[case]:
                raise ValueError("Grade does not belong to the original case")
            if state in ("model", "replay"):
                if (
                    type(grade["score"]) is not int
                    or grade["score"] not in (0, 1)
                    or case in eligible["case_ids"]
                ):
                    raise ValueError(
                        "Valid scores must be retained without outer retry"
                    )
            elif state != "infrastructure" or grade["score"] is not None:
                raise ValueError("Invalid infrastructure classification")
            elif case not in eligible["case_ids"] or index == 2:
                # Only an explicitly adjudicated terminal infrastructure outcome may close.
                closed = folder / "terminal-infrastructure.json"
                if (
                    not closed.is_file()
                    or case not in read(closed).get("closed_case_ids", [])
                    or read(closed).get("run_id") != r["run_id"]
                ):
                    raise ValueError(
                        "Unresolved infrastructure outcome requires review"
                    )
            history[case].append(
                {
                    "name": name,
                    "run_id": r["run_id"],
                    "session_id": grade.get("sessionId"),
                    "task_id": grade.get("taskId"),
                    "category": state,
                    "reason": grade["reason"],
                    "score": grade["score"],
                }
            )
            chosen[case] = {
                "case": case,
                "instance_id": base_cases[case],
                "selected_run": name,
                "grade": grade,
            }
        sequence.append(name)
        expected = set(eligible["case_ids"])
        parent = name
    if set(sequence) != set(receipts) or set(chosen) != set(base_cases):
        raise ValueError("Unexpected solve run or incomplete HARD-51 batch")
    results = [{**chosen[c], "attempts": history[c]} for c in sorted(chosen)]
    safe_save(
        manifest_path(batch).parent / "outcomes.json",
        {
            "batch_id": batch,
            "denominator": len(base_cases),
            "observed_at": now(),
            "results": results,
        },
    )
    return [receipts[name]["run_id"] for name in sequence]


def confirm_grades(m, batch):
    if m.get("batch_id") != batch:
        raise ValueError("Batch identity mismatch")
    items = {row["instance_id"] for row in m["items"]}
    pilot = len(items) == 1 and next(iter(items)).startswith(
        "instance_internetarchive__openlibrary-08ac40d050a64e1d2646ece4959af0c42bf6b7b5-"
    )
    if not pilot and batch in ("hard51-01", "hard51-02"):
        return hard51_outcomes(m, batch)
    expected_counts = [1, 2] if pilot else [1]
    samples = []
    runs = []
    for path in sorted(HERE.glob("runs/*/receipt.json")):
        rec = read(path)
        if rec["batch_id"] != batch or rec["stage"] != "solve":
            continue
        platform = read(path.parent / "platform.json")
        grades = read(path.parent / "grades.json")["results"]
        expected = {(i, s) for i in items for s in range(1, rec["samples"] + 1)}
        if (
            not rec.get("accepted")
            or platform.get("status") != "COMPLETED"
            or platform.get("cleanup") != "completed"
            or len(grades) != len(expected)
            or {(r["instance_id"], r["sample"]) for r in grades} != expected
            or any(
                r["category"] not in ("replay", "model") or r["score"] not in (0, 1)
                for r in grades
            )
        ):
            raise ValueError("Unresolved sample, replay or infrastructure retry")
        samples.append(rec["samples"])
        runs.append(rec["run_id"])
    if sorted(samples) != expected_counts:
        raise ValueError("Expected solve runs are incomplete")
    return runs


def cleanup(batch, expected):
    path = manifest_path(batch)
    m = read(path)
    if (
        not expected
        or expected != batch
        or m.get("status") not in ("ready", "graded")
        or active_runs()
    ):
        raise RuntimeError("Batch has unreconciled references")
    m.update(status="graded", graded_runs=confirm_grades(m, batch))
    safe_save(path, m)
    refs = set(live_sandboxes().values())
    for other in HERE.glob("batches/*/templates.manifest.json"):
        if other == path:
            continue
        record = read(other)
        if record["status"] == "retired":
            continue
        for r in record["items"]:
            refs.add(r.get("template_id"))
            refs.add((r.get("repo_id"), r.get("tag")))
            if r.get("fc_build_tag"):
                refs.add((r.get("repo_id"), r["fc_build_tag"]))
    acr = ACR()
    rid = acr.repository()
    if any(r.get("repo_id") != rid for r in m["items"]):
        raise RuntimeError("Repository mismatch")
    live = inventory()
    retire(
        m,
        expected,
        live,
        acr.tag,
        refs,
        lambda tid: fc("DELETE", "/templates/" + tid),
        lambda rid, tag: acr.call("delete_repo_tag", repo_id=rid, tag=tag).code,
        checkpoint=lambda: safe_save(path, m),
    )
    remain = inventory()
    if not (PROTECTED | set(m["pre_existing_tids"])).issubset(remain):
        raise RuntimeError("Prior inventory missing")
    for r in m["items"]:
        tag_after = acr.tag(rid, r["tag"])
        fc_tag = r.get("fc_build_tag")
        fc_after = acr.tag(rid, fc_tag) if fc_tag else None
        retained_after = acr.tag(rid, r["instance_id"])
        if (
            r["template_id"] in remain
            or tag_after["code"] != "IMAGE_NOT_EXIST"
            or (fc_after is not None and fc_after["code"] != "IMAGE_NOT_EXIST")
            or retained_after != {"code": "success", "digest": r["source_digest"]}
        ):
            raise RuntimeError("Batch retirement incomplete")
        r["readback"] = {
            "observed_at": now(),
            "fc_present": False,
            "acr_tag": tag_after,
            "fc_build_tag": fc_after,
            "retained_tag": retained_after,
        }
    m.update(status="retired", retired_at=now(), remaining_template_ids=sorted(remain))
    safe_save(path, m)


def retain_batch(source_repo, acr_repo, tags, workers=4):
    """Batch-import unmodified linux/amd64 images under original tags into Shanghai ACR."""
    if (
        not tags
        or len(set(tags)) != len(tags)
        or not 1 <= workers <= 8
        or not re.fullmatch(r"spx-sandbox/[a-z0-9][a-z0-9._-]{0,63}", acr_repo)
    ):
        raise ValueError("Expected distinct tags, 1 to 8 workers, and spx-sandbox repo")
    acr = ACR()
    rid = acr.repository(create=True, repo=acr_repo)

    def sync_one(tag):
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", tag):
            raise ValueError(f"Invalid OCI tag: {tag}")
        raw = skopeo("--raw", "docker://" + source_repo + ":" + tag)
        digest = "sha256:" + sha(raw)
        worker_acr = ACR()
        cur = worker_acr.tag(rid, tag)
        if cur == {"code": "success", "digest": digest}:
            return {"tag": tag, "digest": digest, "status": "already_retained"}
        if cur["code"] != "IMAGE_NOT_EXIST":
            raise RuntimeError(f"Existing tag digest mismatch for {tag}")
        retain_source(
            digest,
            tag,
            worker_acr.token(),
            source=source_repo,
            repo=acr_repo,
            get_token=worker_acr.token,
        )
        for wait in (0, 1, 2, 4, 8, 16, 30, 30):
            if wait:
                time.sleep(wait)
            cur = worker_acr.tag(rid, tag)
            if cur["code"] == "success":
                break
        if cur != {"code": "success", "digest": digest}:
            raise RuntimeError(f"Retained tag readback mismatch for {tag}")
        return {"tag": tag, "digest": digest, "status": "retained"}

    results = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(sync_one, tag): tag for tag in tags}
        for fut in as_completed(futs):
            results.append(fut.result())
    print(
        json.dumps(
            {
                "acr_repo": acr_repo,
                "repo_id": rid,
                "total": len(results),
                "retained": sum(1 for r in results if r["status"] == "retained"),
                "reused": sum(1 for r in results if r["status"] == "already_retained"),
            }
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="action", required=True)
    b = sub.add_parser("build")
    b.add_argument("batch")
    b.add_argument("ids", nargs="+")
    b.add_argument("--workers", type=int, default=1)
    r_cmd = sub.add_parser("retain")
    r_cmd.add_argument("--source-repo", default=SOURCE)
    r_cmd.add_argument("--acr-repo", default=REPO)
    r_cmd.add_argument("--workers", type=int, default=4)
    r_cmd.add_argument("tags", nargs="+")
    c = sub.add_parser("cleanup")
    c.add_argument("batch")
    c.add_argument("--expected-batch-id", required=True)
    a = p.parse_args()
    try:
        with lock():
            if a.action == "build":
                build(a.batch, a.ids, a.workers)
            elif a.action == "retain":
                retain_batch(a.source_repo, a.acr_repo, a.tags, a.workers)
            else:
                cleanup(a.batch, a.expected_batch_id)
    except Exception as exc:
        import traceback

        location = traceback.extract_tb(exc.__traceback__)[-1]
        raise SystemExit(
            f"{a.action} stopped ({type(exc).__name__}, {os.path.basename(location.filename)}:{location.lineno}); reconcile the batch ledger"
        ) from None
