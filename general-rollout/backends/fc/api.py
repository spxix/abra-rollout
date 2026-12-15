"""Shanghai FC and immutable registry operations."""

import csv, datetime, hashlib, inspect, json, os, re, shlex, time, urllib.request, urllib.error, urllib.parse
from alibabacloud_cr20181201.client import Client
from alibabacloud_cr20181201 import models
from alibabacloud_tea_openapi.models import Config
from e2b import Sandbox
from e2b import Template as Template
from e2b.template.types import BuildInfo as BuildInfo
from e2b.sandbox.sandbox_api import SandboxQuery, SandboxState
from backends.analysis_host import PRIVATE, ssh

DOMAIN = "cn-shanghai.e2b.fc.aliyuncs.com"
API = "https://api." + DOMAIN
INSTANCE = "cri-mpl1ccvmfkrbw3wp"
REGISTRY = "acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com"
PROTECTED = {"o38uplumsgfnfxn7i33g", "tl5tej2fd6hhdz0xiwsb"}
ACCOUNT = "1961882798746698"
REGION = "cn-shanghai"


def configure(config):
    global ACCOUNT, REGION, INSTANCE, REGISTRY, PROTECTED
    cloud = config.get("cloud", {})
    ACCOUNT = cloud.get("account", ACCOUNT)
    REGION = cloud.get("region", REGION)
    INSTANCE = cloud.get("acr_instance", INSTANCE)
    REGISTRY = cloud.get("registry", REGISTRY)
    PROTECTED = PROTECTED | set(cloud.get("protected_templates", []))
    if (
        not re.fullmatch(r"[0-9]+", ACCOUNT)
        or not re.fullmatch(r"[a-z0-9-]+", REGION)
        or not re.fullmatch(r"[a-z0-9.-]+[.]aliyuncs[.]com", REGISTRY)
    ):
        raise ValueError("cloud identity")
    from backends.analysis_host import configure as host

    host(config)


for key in ("NO_PROXY", "no_proxy"):
    os.environ[key] = os.environ.get(key, "") + ",.aliyuncs.com"


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(obj):
    return json.dumps(obj).encode()


def secret(name):
    p = PRIVATE / name
    if PRIVATE.stat().st_mode & 0o077 or p.stat().st_mode & 0o077 or p.is_symlink():
        raise RuntimeError("Private credential permissions invalid")
    return p.read_text().strip()


def aliyun_keys():
    rows = list(csv.reader(secret("Aliyun-AccessKey.csv").splitlines()))
    if len(rows) != 2 or len(rows[1]) != 2:
        raise RuntimeError("Unexpected Aliyun credential format")
    return rows[1]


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


class ACR:
    def __init__(self):
        ak, sk = aliyun_keys()
        self.client = Client(
            Config(
                access_key_id=ak,
                access_key_secret=sk,
                region_id=REGION,
                endpoint=f"cr.{REGION}.aliyuncs.com",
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
                # Retry only this page. A changed snapshot is still rejected by tags().
                if (
                    attempt < 2
                    and action == "list_repo_tag"
                    and type(exc).__name__ == "ThrottlingException"
                ):
                    time.sleep(8 * 2**attempt)
                    continue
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

    def repository(self, repo):
        namespace, name = repo.split("/")
        args = {"repo_namespace_name": namespace, "repo_name": name}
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


def fc_build_tag(build_id):
    match = re.fullmatch(
        r"([0-9a-f]{8})-([0-9a-f]{3})[0-9a-f]-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        build_id or "",
    )
    return f"latest-fce2b-{match.group(1)}-{match.group(2)}" if match else None


def inventory():
    opts = fc_options()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    seen = set()
    result = {}
    token = None
    while True:
        query = "?" + urllib.parse.urlencode({"nextToken": token}) if token else ""
        req = urllib.request.Request(
            opts["api_url"] + "/templates" + query,
            headers={"X-API-Key": opts["api_key"]},
        )
        with opener.open(req, timeout=30) as response:
            rows = json.load(response)
            token = response.headers.get("X-Next-Token")
        for row in rows:
            tid = row["templateID"]
            if tid in result:
                raise ValueError("Template list changed during pagination")
            result[tid] = dict(
                build_id=row["buildID"],
                public=row["public"],
                aliases=row.get("aliases", []),
            )
        if not token:
            return result
        if token in seen:
            raise ValueError("Repeated FC cursor")
        seen.add(token)


def live_sandboxes():
    pager = Sandbox.list(
        query=SandboxQuery(state=[SandboxState.RUNNING, SandboxState.PAUSED]),
        limit=100,
        **fc_options(),
    )
    rows = {}
    while pager.has_next:
        for box in pager.next_items():
            rows[box.sandbox_id] = box.template_id
    if not rows:
        return {}
    mapping = {}
    for tid, row in inventory().items():
        for ref in [tid, *row["aliases"]]:
            if ref in mapping and mapping[ref] != tid:
                raise ValueError("Ambiguous template alias")
            mapping[ref] = tid
    return {sid: mapping[ref.removesuffix(":latest")] for sid, ref in rows.items()}


def private_owned_template(row, batch):
    tid = row["template_id"]
    if (
        tid in PROTECTED
        or tid in batch["pre_existing_tids"]
        or row["batch_id"] != batch["batch_id"]
    ):
        raise ValueError("Template outside batch")
    for delay in (0, 1, 2, 4, 8, 16):
        time.sleep(delay)
        obj = fc("GET", "/templates/" + tid)
        if (
            obj["templateID"] != tid
            or obj["accountID"] != ACCOUNT
            or row["template_alias"] not in obj["aliases"]
            or {v["buildID"] for v in obj["builds"]} != {row["build_id"]}
        ):
            raise ValueError("Template identity mismatch")
        if obj["public"] is False:
            return now()
        if delay == 0 and obj["public"] is True:
            if fc("PATCH", "/templates/" + tid, {"public": False}) not in (200, 204):
                raise RuntimeError("Visibility change not acknowledged")
    raise RuntimeError("Private visibility unconfirmed")


def tags(acr, rid):
    # A changing repository can shift page boundaries. Never splice snapshots.
    for attempt in range(3):
        if attempt:
            time.sleep(attempt)
        result = {}
        total = None
        page = 1
        while True:
            value = acr.call("list_repo_tag", repo_id=rid, page_no=page, page_size=100)
            if value.code != "success":
                raise RuntimeError("Tag list unavailable")
            count = int(value.total_count)
            if total is None:
                total = count
            rows = value.images or []
            batch = {r.tag: "sha256:" + r.digest.removeprefix("sha256:") for r in rows}
            if (
                count != total
                or len(batch) != len(rows)
                or result.keys() & batch.keys()
            ):
                break
            result.update(batch)
            if len(result) == total:
                return result
            if not rows or len(result) > total:
                break
            page += 1
    raise RuntimeError("Inconsistent or incomplete tag pagination after 3 snapshots")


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


def gone(sid):
    if not re.fullmatch("[a-zA-Z0-9-]+", sid):
        raise ValueError("Invalid sandbox identity")
    for delay in (0, 1, 2, 4, 8, 16, 20, 30, 45):
        time.sleep(delay)
        try:
            fc("GET", "/sandboxes/" + sid)
        except RuntimeError as error:
            if str(error) == "FC GET HTTP 404":
                return 404
            if str(error) in ("FC GET HTTP 429", "FC GET HTTP 503"):
                continue
            raise
    raise RuntimeError("Sandbox still present: " + sid)


def registry_worker():
    import base64, json, os, subprocess, sys, tempfile
    from pathlib import Path

    req = json.load(sys.stdin)
    with (
        tempfile.TemporaryDirectory(dir="/dev/shm") as tmp,
        tempfile.TemporaryDirectory(dir=Path.home()) as bindir,
    ):
        root = Path(tmp)
        (root / "config.json").write_text(
            json.dumps({"credHelpers": {req["registry"]: "abra"}})
        )
        helper = Path(bindir) / "docker-credential-abra"
        helper.write_text("""#!/usr/bin/env python3
import json,sys,os
if sys.argv[1]!='get' or sys.stdin.read().strip()!=os.environ['TARGET_REGISTRY']:sys.exit(1)
print(json.dumps({'Username':os.environ['R_USER'],'Secret':os.environ['R_TOKEN']}))
""")
        helper.chmod(0o700)
        env = dict(
            os.environ,
            PATH=bindir + ":" + os.environ["PATH"],
            DOCKER_CONFIG=tmp,
            TARGET_REGISTRY=req["registry"],
            R_USER=req["user"],
            R_TOKEN=req["token"],
        )

        def crane(*args):
            proc = subprocess.run(
                [Path.home() / "bin/crane", *args],
                env=env,
                capture_output=True,
            )
            if proc.returncode:
                flags = [
                    x
                    for x in (
                        "401",
                        "403",
                        "404",
                        "429",
                        "unauthorized",
                        "denied",
                        "immutable",
                        "timeout",
                        "unknown",
                        "invalid",
                        "no space",
                        "connection",
                        "permission",
                        "quota",
                        "manifest",
                        "blob",
                        "tag",
                        "expired",
                        "forbidden",
                        "not found",
                        "unsupported",
                    )
                    if x.encode() in proc.stderr.lower()
                ]
                print(json.dumps(dict(error=proc.returncode, flags=flags)))
                sys.exit(0)
            return proc.stdout

        if "layer" in req:
            (root / "layer.tar").write_bytes(base64.b64decode(req["layer"]))
            crane(
                "mutate",
                req["ref"],
                "--append",
                root / "layer.tar",
                "--tag",
                req["dst"],
            )
            return
        cfg = json.loads(crane("config", req["ref"]))
        if (cfg["os"], cfg["architecture"]) != ("linux", "amd64"):
            raise ValueError("platform")
        layers = json.loads(crane("manifest", req["ref"]))["layers"]
        print(
            json.dumps(
                dict(
                    config=cfg["config"],
                    layers=[x["digest"] for x in layers],
                    last=cfg["rootfs"]["diff_ids"][-1],
                )
            )
        )


def registry(acr, repo, digest, **extra):
    user, token = acr.token()
    data = dict(
        registry=REGISTRY,
        ref=f"{REGISTRY}/{repo}@{digest}",
        user=user,
        token=token,
        **extra,
    )
    code = inspect.getsource(registry_worker) + "\nregistry_worker()"
    result = ssh("python3 -c " + shlex.quote(code), encoded(data), timeout=900)
    value = json.loads(result) if result else None
    if value and "error" in value:
        raise RuntimeError("registry " + str(value["flags"]))
    return value
