"""Transfer one pinned linux/amd64 manifest unchanged, without importing it into Docker."""


def receive():
    import base64, json, os, subprocess, sys, tarfile, tempfile, shutil, re
    from pathlib import Path

    os.umask(0o077)
    req = json.loads(sys.stdin.buffer.readline())
    with tempfile.TemporaryDirectory(dir=Path.home(), prefix="omni-") as tmp:
        root = Path(tmp)
        layout = root / "layout"
        (layout / "blobs/sha256").mkdir(parents=True)
        with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as archive:
            for m in archive:
                if m.isdir():
                    continue
                if not m.isfile() or not re.fullmatch(
                    r"index.json|oci-layout|blobs/sha256/[a-f0-9]{64}", m.name
                ):
                    raise ValueError()
                with (layout / m.name).open("xb") as f:
                    shutil.copyfileobj(archive.extractfile(m), f)
        auth = base64.b64encode((req["user"] + ":" + req["token"]).encode()).decode()
        (root / "config.json").write_text(
            json.dumps({"auths": {req["registry"]: {"auth": auth}}})
        )
        env = dict(os.environ, DOCKER_CONFIG=tmp, TMPDIR=tmp)
        crane = str(Path.home() / "bin/crane")
        # Shared layers already exist in this same private repository. Read them
        # over the internal link and verify the bytes before publishing the tag.
        import hashlib

        reused = 0
        for h, size in req.get("reuse", {}).items():
            if not re.fullmatch("sha256:[a-f0-9]{64}", h):
                raise ValueError("layer identity")
            path = layout / "blobs/sha256" / h[7:]
            with path.open("xb") as f:
                subprocess.run(
                    [crane, "blob", req["ref"].rsplit(":", 1)[0] + "@" + h],
                    env=env,
                    stdout=f,
                    stderr=subprocess.DEVNULL,
                    timeout=900,
                    check=True,
                )
            with path.open("rb") as f:
                if (
                    path.stat().st_size != size
                    or hashlib.file_digest(f, "sha256").hexdigest() != h[7:]
                ):
                    raise ValueError("layer digest")
            reused += size
        cmd = subprocess.run(
            [crane, "push", str(layout), req["ref"]],
            capture_output=True,
            env=env,
            timeout=1800,
        )
        if cmd.returncode:
            print(
                json.dumps(
                    dict(
                        error="push",
                        flags=[
                            x
                            for x in (
                                "denied",
                                "unauthorized",
                                "unsupported",
                                "manifest",
                                "timeout",
                                "digest",
                                "invalid",
                                "403",
                                "429",
                                "quota",
                                "unknown",
                                "immutable",
                                "media type",
                            )
                            if x.encode() in cmd.stderr.lower()
                        ],
                    )
                )
            )
            return
        actual = (
            subprocess.check_output(
                [crane, "digest", req["ref"]], env=env, stderr=subprocess.DEVNULL
            )
            .decode()
            .strip()
        )
    print(
        json.dumps(dict(digest=actual, removed=not root.exists(), reused_bytes=reused))
    )


from core.files import sha
from core.pool import DATA

CACHE = DATA / "processed/registry"
from backends import analysis_host as host
from backends.fc import api
from core.files import read, freeze, encoded
import fcntl, contextlib


@contextlib.contextmanager
def locked(root):
    root.mkdir(parents=True, exist_ok=True)
    with (root / "lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


from pathlib import Path
import datetime, hashlib, inspect, json, os, re, shlex, subprocess, sys, tempfile, time, uuid


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def digest(path):
    with path.open("rb") as f:
        return "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()


def probe(ref, remote):
    import subprocess, os, json, hashlib

    # skopeo rejects tag@digest. Resolve the same immutable digest directly.
    if "@" in ref:
        repo, digest = ref.split("@", 1)
        if ":" in repo.rsplit("/", 1)[-1]:
            repo = repo.rsplit(":", 1)[0]
        ref = repo + "@" + digest

    def run(kind):
        if remote:
            cmd = [
                os.path.expanduser("~/bin/crane"),
                kind,
                "--platform",
                "linux/amd64",
                ref,
            ]
        else:
            cmd = [
                "skopeo",
                "inspect",
                "--override-os",
                "linux",
                "--override-arch",
                "amd64",
                "--raw" if kind == "manifest" else "--config",
                "docker://" + ref,
            ]
        proc = subprocess.run(cmd, capture_output=True, timeout=75)
        if proc.returncode:
            raw = proc.stderr.lower()
            flags = [
                x
                for x in (
                    "timeout",
                    "timed out",
                    "connection",
                    "denied",
                    "unauthorized",
                    "forbidden",
                    "unknown",
                    "tls",
                    "not found",
                    "no such host",
                    "401",
                    "403",
                    "404",
                    "429",
                    "502",
                    "unsupported",
                    "invalid",
                    "deadline",
                    "eof",
                    "authentication",
                    "rate limit",
                )
                if x.encode() in raw
            ]
            return None, dict(
                exit=proc.returncode,
                flags=flags,
                error_sha256=hashlib.sha256(raw).hexdigest(),
            )
        return json.loads(proc.stdout), dict(
            sha256=hashlib.sha256(proc.stdout).hexdigest()
        )

    result = {}
    try:
        manifest, result["manifest"] = run("manifest")
        if manifest and "manifests" in manifest:
            result["index"] = result.pop("manifest")
            (choice,) = [
                x
                for x in manifest["manifests"]
                if (
                    x.get("platform", {}).get("os"),
                    x.get("platform", {}).get("architecture"),
                )
                == ("linux", "amd64")
            ]
            ref = ref.split("@")[0].rsplit(":", 1)[0] + "@" + choice["digest"]
            manifest, result["manifest"] = run("manifest")
            if (
                manifest
                and "sha256:" + result["manifest"]["sha256"] != choice["digest"]
            ):
                raise ValueError()
        if manifest:
            result["compressed_bytes"] = (
                sum(x["size"] for x in manifest.get("layers", [])) or None
            )
            cfg, result["config"] = run("config")
            if cfg:
                user = cfg["config"].get("User", "") or "root"
                result.update(
                    platform=cfg["os"] + "/" + cfg["architecture"],
                    user=user,
                    cwd=cfg["config"].get("WorkingDir", "") or "/",
                    volumes=len(cfg["config"].get("Volumes") or {}),
                    entrypoint=bool(cfg["config"].get("Entrypoint")),
                    entrypoint_sha256=hashlib.sha256(
                        json.dumps(cfg["config"].get("Entrypoint")).encode()
                    ).hexdigest(),
                )
    except Exception as e:
        result["failure"] = type(e).__name__
    return result


def transfer(layout, dst, token, reuse=None):
    host.ssh("true")
    sock = (
        Path("/tmp")
        / ("abra-ssh-" + str(os.getuid()))
        / sha(repr((host.HOST, host.HOST_KEY, "wndai", "analysis-ssh.key")).encode())[
            :32
        ]
    )
    cmd = [
        "ssh",
        "-T",
        "-S",
        str(sock),
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "wndai@" + host.HOST,
        "python3 -c " + shlex.quote(RECEIVE_SOURCE + "\nreceive()"),
    ]
    with subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as p:
        p.stdin.write(
            json.dumps(
                dict(
                    user=token[0],
                    token=token[1],
                    registry=api.REGISTRY,
                    ref=dst,
                    reuse=reuse or {},
                )
            ).encode()
            + b"\n"
        )
        p.stdin.flush()
        subprocess.run(
            ["tar", "-C", layout, "-cf", "-", "index.json", "oci-layout", "blobs"],
            stdout=p.stdin,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=max(
                1800,
                sum(p.stat().st_size for p in (layout / "blobs/sha256").iterdir())
                // 524288,
            ),
        )
        out, _ = p.communicate(timeout=1900)
        if p.returncode:
            raise RuntimeError("ssh")
        return json.loads(out)


def docker_auth(repo, headers):
    import requests

    token = requests.get(
        "https://auth.docker.io/token",
        params={
            "service": "registry.docker.io",
            "scope": "repository:" + repo + ":pull",
        },
        timeout=45,
    )
    token.raise_for_status()
    headers["Authorization"] = "Bearer " + token.json()["token"]


def docker_manifest(repo, version, headers):
    """Serialize pull accounting, preserve pinned metadata and resume only after a successful probe."""
    import requests
    from core.files import write

    folder = D / "mirror/docker"
    cache = CACHE / "manifests"
    url = "https://registry-1.docker.io/v2/" + repo + "/manifests/" + version
    while True:
        with locked(folder):
            docker_auth(repo, headers)
            if re.fullmatch("sha256:[a-f0-9]{64}", version):
                path = cache / version[7:]
                if path.exists():
                    if digest(path) != version:
                        raise ValueError("manifest cache")
                    return path.read_bytes()
            state = folder / "state.json"
            old = read(state) if state.exists() else {}
            delay = old.get("next_probe", 0) - time.time()
            if delay <= 0:
                r = requests.head(url, headers=headers, timeout=45)
                if r.ok:
                    m = r.headers["Docker-Content-Digest"]
                    if not re.fullmatch("sha256:[a-f0-9]{64}", m):
                        raise ValueError("registry digest")
                    path = cache / m[7:]
                    if path.exists():
                        if digest(path) != m:
                            raise ValueError("manifest cache")
                        return path.read_bytes()
                    r = requests.get(url, headers=headers, timeout=45)
                exhausted = r.status_code == 429
                event = dict(
                    at=now(),
                    status=r.status_code,
                    limit=r.headers.get("ratelimit-limit"),
                    remaining=r.headers.get("ratelimit-remaining"),
                    paused=exhausted,
                    next_probe=time.time() + 300 if exhausted else 0,
                )
                if exhausted or r.ok:
                    freeze(folder / (event["at"].replace(":", "-") + ".json"), event)
                    write(state, encoded(event), replace=True)
                if not exhausted:
                    r.raise_for_status()
                    if "sha256:" + sha(r.content) != m or (
                        version.startswith("sha256:") and version != m
                    ):
                        raise ValueError("manifest digest")
                    write(path, r.content)
                    return r.content
                delay = 300
        time.sleep(min(delay, 300))


def docker_probe(ref):
    import requests

    raw = ref.removeprefix("docker.io/")
    repo = raw.split("@")[0].split(":")[0]
    version = (
        raw.split("@")[-1]
        if "@" in raw
        else raw.split(":")[-1]
        if ":" in raw
        else "latest"
    )
    headers = {
        "Accept": "application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json",
        "Accept-Encoding": "identity",
    }
    raw = docker_manifest(repo, version, headers)
    manifest = json.loads(raw)
    if "manifests" in manifest:
        (m,) = [
            x["digest"]
            for x in manifest["manifests"]
            if x.get("platform", {}).get("os") == "linux"
            and x.get("platform", {}).get("architecture") == "amd64"
        ]
        raw = docker_manifest(repo, m, headers)
        manifest = json.loads(raw)
    h = manifest["config"]["digest"]
    r = requests.get(
        "https://registry-1.docker.io/v2/" + repo + "/blobs/" + h,
        headers=headers,
        timeout=60,
    )
    r.raise_for_status()
    if "sha256:" + sha(r.content) != h:
        raise ValueError("config")
    cfg = r.json()
    return dict(
        manifest=dict(sha256=sha(raw)),
        config=dict(sha256=sha(r.content)),
        platform=cfg["os"] + "/" + cfg["architecture"],
        user=cfg["config"].get("User") or "root",
        cwd=cfg["config"].get("WorkingDir") or "/",
        compressed_bytes=sum(x["size"] for x in manifest["layers"]),
    )


def fetch_layers(tmp, ref, m, reuse):
    import requests, concurrent.futures as cf

    reg, repo = ref.split("/", 1)
    if reg == "docker.io":
        reg = "registry-1.docker.io"
    if reg not in ("registry-1.docker.io", "cr.hf.co"):
        raise ValueError("registry")
    repo = repo.split("@")[0].split(":")[0]
    url = "https://" + reg + "/v2/" + repo
    headers = {
        "Accept": "application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json",
        "Accept-Encoding": "identity",
    }

    def get():
        r = requests.get(url + "/manifests/" + m, headers=headers, timeout=45)
        if r.status_code == 401:
            args = requests.utils.parse_dict_header(
                r.headers["WWW-Authenticate"].split(" ", 1)[1]
            )
            realm = args.pop("realm")
            if not realm.startswith("https://"):
                raise ValueError("auth")
            t = requests.get(realm, params=args, timeout=45)
            t.raise_for_status()
            headers["Authorization"] = "Bearer " + t.json()["token"]
            r = requests.get(url + "/manifests/" + m, headers=headers, timeout=45)
        r.raise_for_status()
        if "sha256:" + sha(r.content) != m:
            raise ValueError("manifest")
        return r

    for attempt in range(3):
        try:
            raw = (
                docker_manifest(repo, m, headers)
                if reg == "registry-1.docker.io"
                else get().content
            )
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2**attempt)
    (tmp / "manifest.json").write_bytes(raw)
    manifest = json.loads(raw)
    chunks = []
    chunk = 12 * 1024**2
    for x in [manifest["config"], *manifest["layers"]]:
        h = x["digest"]
        n = x["size"]
        if not re.fullmatch("sha256:[0-9a-f]{64}", h):
            raise ValueError("digest")
        if h in reuse:
            continue
        p = tmp / h[7:]
        if p.exists():
            continue
        with p.open("xb") as f:
            f.truncate(n)
        chunks.extend((p, h, n, i, min(n, i + chunk) - 1) for i in range(0, n, chunk))
    stop = time.monotonic() + max(
        1800, sum(j - i + 1 for _, _, _, i, j in chunks) // 524288
    )
    import threading

    refresh = threading.Lock()

    def download(args):
        p, h, n, i, j = args
        for attempt in range(3):
            if time.monotonic() > stop:
                raise TimeoutError()
            try:
                with requests.get(
                    url + "/blobs/" + h,
                    headers=dict(headers, Range=f"bytes={i}-{j}"),
                    stream=True,
                    timeout=(15, 80),
                ) as r:
                    if r.status_code == 401:
                        with refresh:
                            if reg == "registry-1.docker.io":
                                docker_auth(repo, headers)
                            else:
                                get()
                    r.raise_for_status()
                    if r.status_code == 206:
                        if r.headers.get("Content-Range") != f"bytes {i}-{j}/{n}":
                            raise ValueError("range")
                    elif i or j + 1 != n:
                        raise ValueError("no range")
                    pos = i
                    with p.open("r+b") as f:
                        f.seek(pos)
                        for b in r.iter_content(256 * 1024):
                            pos += len(b)
                            if pos > j + 1:
                                raise ValueError("oversize")
                            f.write(b)
                    if pos != j + 1:
                        raise ValueError("length")
                return
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(2**attempt)

    with cf.ThreadPoolExecutor(12) as pool:
        jobs = [pool.submit(download, x) for x in chunks]
        try:
            for job in cf.as_completed(jobs):
                job.result()
        finally:
            for job in jobs:
                job.cancel()


def published_layers(root):
    # Only previously verified, content-addressed base manifests can supply
    # shared layers. Config and manifest bytes always come from the pinned source.
    available = set()
    for proof in root.glob("sha-*/published.json"):
        h = read(proof)["digest"]
        path = CACHE / "manifests" / h[7:]
        if path.exists() and digest(path) == h:
            available.update(
                r["digest"] for r in read(path)["layers"] if r["size"] >= 4 * 1024**2
            )
    return available


def stage(tmp, ref, m, available=()):
    fetch_layers(tmp, ref, m, available)
    f = tmp / "manifest.json"
    manifest = read(f)
    if digest(f) != m:
        raise ValueError("digest")
    reuse = {
        x["digest"]: x["size"] for x in manifest["layers"] if x["digest"] in available
    }
    blobs = tmp / "blobs/sha256"
    blobs.mkdir(parents=True)
    for x in [manifest["config"], *manifest["layers"]]:
        h = x["digest"]
        if not re.fullmatch("sha256:[a-f0-9]{64}", h):
            raise ValueError("digest")
        name = h[7:]
        if h in reuse or (blobs / name).exists():
            continue
        if digest(tmp / name) != h:
            raise ValueError("digest")
        (tmp / name).rename(blobs / name)
    cfg = read(blobs / manifest["config"]["digest"][7:])
    if (cfg["os"], cfg["architecture"]) != ("linux", "amd64"):
        raise ValueError("platform")
    f.rename(blobs / m[7:])
    freeze(tmp / "oci-layout", {"imageLayoutVersion": "1.0.0"})
    freeze(
        tmp / "index.json",
        dict(
            schemaVersion=2,
            manifests=[
                dict(
                    mediaType=manifest.get("mediaType")
                    or {
                        "application/vnd.docker.container.image.v1+json": "application/vnd.docker.distribution.manifest.v2+json",
                        "application/vnd.oci.image.config.v1+json": "application/vnd.oci.image.manifest.v1+json",
                    }[manifest["config"]["mediaType"]],
                    digest=m,
                    size=(blobs / m[7:]).stat().st_size,
                )
            ],
        ),
    )

    return reuse


def inventory_tag(name, tag):
    before = D / "before.json"
    if before.exists():
        return read(before)["repos"][name]["tags"].get(tag)
    return None


def mirror(item, ref, name):
    m = "sha256:" + item["dev"]["manifest"]["sha256"]
    tag = "sha-" + m[7:31]
    repo = "spx-sandbox/" + name
    root = D / "mirror" / name
    path = root / tag
    acr = api.ACR()
    with locked(root):
        args = dict(repo_namespace_name="spx-sandbox", repo_name=name)
        before = acr.call("get_repository", **args)
        if before.code not in ("success", "REPO_NOT_EXIST"):
            raise RuntimeError("lookup")
        tags = api.tags(acr, acr.repository(repo)) if before.code == "success" else {}
        existing = inventory_tag(name, tag)
        if existing is not None:
            rid = acr.repository(repo)
            if existing != m or tags.get(tag) != m:
                raise ValueError("preexisting digest")
            freeze(
                path / "reused.json", dict(digest=m, repo=repo, repo_id=rid, tag=tag)
            )
            return
        receipt = path / "receipt.json"
        if not receipt.exists():
            if tag in tags:
                raise RuntimeError("preexisting")
            freeze(
                receipt,
                dict(
                    uuid=str(uuid.uuid4()),
                    time=now(),
                    batch=item["manifest_sha256"],
                    source=item["source_sha256"],
                    group=item["group"],
                    manifest=m,
                    repo=repo,
                    tag=tag,
                    before=before.code,
                    existing_repo=getattr(before, "repo_id", None),
                    tags_before=tags,
                    tags_sha256=sha(encoded(tags)),
                ),
            )
        r = read(receipt)
        if (r["manifest"], r["repo"], r["tag"]) != (m, repo, tag):
            raise RuntimeError("identity")
        if tags.get(tag) == m:
            if not (path / "publishing.json").exists():
                raise RuntimeError("ownership")
            if not (path / "published.json").exists():
                freeze(
                    path / "published.json",
                    dict(
                        digest=m,
                        repo_id=acr.repository(repo),
                        time=now(),
                        reconciled=True,
                    ),
                )
            return
        if tag in tags or (path / "published.json").exists():
            raise RuntimeError("mismatch")
    with tempfile.TemporaryDirectory(dir=CACHE) as td:
        reuse = stage(
            Path(td),
            ref,
            m,
            published_layers(root) if item.get("manifest_sha256") else (),
        )
        # Existing repositories have stable IDs and immutable tags. Reserve
        # and publish one digest at a time per tag so transferring a large image
        # does not block source bindings or snapshots for unrelated images.
        scope = path if item.get("manifest_sha256") and r["existing_repo"] else root
        with locked(scope):
            current = acr.call("get_repository", **args)
            if current.code == "REPO_NOT_EXIST":
                if r["before"] != "REPO_NOT_EXIST":
                    raise RuntimeError("identity")
                if (root / "creating.json").exists():
                    raise RuntimeError("reconcile")
                freeze(root / "creating.json", dict(uuid=r["uuid"], time=now()))
                created = acr.call(
                    "create_repository",
                    **args,
                    repo_type="PRIVATE",
                    summary="Pinned benchmark images",
                    tag_immutability=True,
                )
                if created.code != "success":
                    raise RuntimeError("create")
                freeze(
                    root / "created.json",
                    dict(uuid=r["uuid"], repo_id=acr.repository(repo), time=now()),
                )
            rid = acr.repository(repo)
            if r["existing_repo"] and rid != r["existing_repo"]:
                raise RuntimeError("identity")
            if (root / "created.json").exists() and read(root / "created.json")[
                "repo_id"
            ] != rid:
                raise RuntimeError("identity")
            if acr.tag(rid, tag)["code"] != "IMAGE_NOT_EXIST":
                raise RuntimeError("reconcile")
            if not (path / "publishing.json").exists():
                freeze(
                    path / "publishing.json",
                    dict(uuid=r["uuid"], repo_id=rid, time=now()),
                )
            result = transfer(
                Path(td), api.REGISTRY + "/" + repo + ":" + tag, acr.token(), reuse
            )
            freeze(path / (now().replace(":", "-") + ".json"), result)
            if result.get("digest") != m or not result.get("removed"):
                raise RuntimeError("transfer")
            for _ in range(10):
                if acr.tag(rid, tag)["digest"] == m:
                    break
                time.sleep(2)
            else:
                raise RuntimeError("readback")
            freeze(path / "published.json", dict(digest=m, repo_id=rid, time=now()))


def wrap_remote():
    import base64, json, os, subprocess, sys, tarfile, tempfile
    from pathlib import Path

    req = json.load(sys.stdin)
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=Path.home()) as tmp:
        root = Path(tmp)
        auth = base64.b64encode((req["user"] + ":" + req["token"]).encode()).decode()
        (root / "config.json").write_text(
            json.dumps(dict(auths={req["registry"]: dict(auth=auth)}))
        )

        def crane(*args):
            subprocess.run(
                [Path.home() / "bin/crane", *args],
                env=dict(os.environ, DOCKER_CONFIG=tmp, TMPDIR=tmp),
                capture_output=True,
                check=True,
                timeout=900,
            )

        crane("export", req["src"], str(root / "base.tar"))
        with tarfile.open(root / "base.tar") as tar:
            existing = {
                m.name.removeprefix("./").rstrip("/"): m.isdir()
                for m in tar
                if m.name.removeprefix("./").rstrip("/")
                in ("workspace", "output", "logs", "logs/verifier", "root", "app")
            }
        if not all(existing.values()):
            raise ValueError("inspect non-directory base paths")
        with tarfile.open(root / "layer.tar", "w") as tar:
            for name in ("workspace", "output", "logs", "logs/verifier", "root", "app"):
                if name in existing:
                    continue
                info = tarfile.TarInfo(name)
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                if name == "app":
                    info.type = tarfile.SYMTYPE
                    info.mode = 0o777
                    info.linkname = "/workspace"
                tar.addfile(info)
        import hashlib

        layer = hashlib.sha256((root / "layer.tar").read_bytes()).hexdigest()
        if not req["check_only"]:
            crane(
                "mutate",
                req["src"],
                "--append",
                str(root / "layer.tar"),
                "--user",
                "root",
                "--workdir",
                "/app",
                "--tag",
                req["dst"],
            )
    print(
        json.dumps(
            dict(layer=layer, existing=sorted(existing), removed=not root.exists())
        )
    )


# Snapshot both remote programs once. A long-running worker must never
# resolve old code line offsets against a newer copy of this file.
RECEIVE_SOURCE = inspect.getsource(receive)
WRAP_SOURCE = inspect.getsource(wrap_remote)


def bind(item, name):
    import shlex

    manifest = "sha256:" + item["dev"]["manifest"]["sha256"]
    tag = "sha-" + manifest[7:31]
    folder = D / "mirror" / name / tag
    if inventory_tag(name, tag) is not None:
        rec = published = read(folder / "reused.json")
    else:
        rec = read(folder / "receipt.json")
        published = read(folder / "published.json")
    repo = rec["repo"]
    acr = api.ACR()
    rid = acr.repository(repo)
    if published["repo_id"] != rid or acr.tag(rid, tag)["digest"] != manifest:
        raise ValueError("base identity")
    key = item["case_sha256"]
    actual = manifest
    if item.get("recipe"):
        tag = "task-" + key[:24] + "-" + manifest[7:19]
        out = folder / tag
        with locked(out):
            tags = api.tags(acr, rid)
            existing = inventory_tag(name, tag)
            if existing is not None:
                if tags.get(tag) != existing:
                    raise ValueError("wrapper mismatch")
            elif not (out / "receipt.json").exists():
                assert tag not in tags
                freeze(
                    out / "receipt.json",
                    dict(
                        uuid=str(uuid.uuid4()),
                        at=now(),
                        base=manifest,
                        repo_id=rid,
                        tag=tag,
                        recipe=item["recipe"],
                        batch=item["manifest_sha256"],
                        before_sha256=sha(encoded(tags)),
                        before=tags,
                    ),
                )
            owner = (
                dict(repo_id=rid, base=manifest, recipe=item["recipe"])
                if existing
                else read(out / "receipt.json")
            )
            assert (
                owner["repo_id"] == rid
                and owner["base"] == manifest
                and owner["recipe"] == item["recipe"]
            )
            if tag not in tags:
                if (out / "publishing.json").exists():
                    # Reconcile a failed SSH call against both the publisher and
                    # the registry before retrying the identical immutable tag.
                    assert (
                        owner["tag"] == tag
                        and tag not in owner["before"]
                        and not (out / "published.json").exists()
                    )
                    dst = api.REGISTRY + "/" + repo + ":" + tag
                    probe = """import pathlib,sys
target=sys.stdin.buffer.read()
for p in pathlib.Path('/proc').glob('[0-9]*/cmdline'):
 try: args=p.read_bytes().split(bytes([0]))
 except (PermissionError,FileNotFoundError,ProcessLookupError): continue
 if target in args:sys.exit(1)
print('idle')"""
                    assert (
                        host.ssh(
                            "python3 -c " + shlex.quote(probe), dst.encode(), timeout=40
                        ).strip()
                        == b"idle"
                    )
                    assert acr.tag(rid, tag)["code"] == "IMAGE_NOT_EXIST"
                    freeze(
                        out / ("retry-" + now().replace(":", "-") + ".json"),
                        dict(
                            at=now(),
                            uuid=owner["uuid"],
                            repo_id=rid,
                            tag=tag,
                            absent=True,
                        ),
                    )
                else:
                    freeze(out / "publishing.json", dict(at=now()))
            elif not existing:
                assert (out / "publishing.json").exists()
            user, token = acr.token()
            prefix = api.REGISTRY + "/" + repo
            data = dict(
                user=user,
                token=token,
                registry=api.REGISTRY,
                src=prefix + "@" + manifest,
                dst=prefix + ":" + tag,
                check_only=tag in tags,
            )
            proof = json.loads(
                host.ssh(
                    "python3 -c "
                    + shlex.quote(
                        WRAP_SOURCE
                        + """
import json,traceback
try:wrap_remote()
except Exception as exc:
 raw=(getattr(exc,'stderr',None) or b'').lower()
 print(json.dumps(dict(error=type(exc).__name__,lines=[f.lineno for f in traceback.extract_tb(exc.__traceback__)],flags=[k for k in ('denied','timeout','unknown','invalid','not found','unauthorized','connection','too many','failed','quota','immutable','429','403','no space','permission','expired','eof','500','502','503') if k.encode() in raw])))
"""
                    ),
                    encoded(data),
                    timeout=1900,
                )
            )
            if "error" in proof:
                freeze(out / ("failure-" + now().replace(":", "-") + ".json"), proof)
                raise RuntimeError("wrapper failed")
            for _ in range(20):
                actual = acr.tag(rid, tag)["digest"]
                if actual:
                    break
                time.sleep(3)
            assert actual
            base = api.registry(acr, repo, manifest)
            built = api.registry(acr, repo, actual)
            assert (
                proof["removed"]
                and built["last"] == "sha256:" + proof["layer"]
                and built["layers"][:-1] == base["layers"]
            )
            assert (
                built["config"]["User"] == "root"
                and built["config"]["WorkingDir"] == "/app"
            )
            if existing:
                if actual != existing:
                    raise ValueError("wrapper digest")
                freeze(
                    out / "reused.json",
                    dict(digest=actual, repo_id=rid, recipe=item["recipe"], **proof),
                )
            elif (out / "published.json").exists():
                if read(out / "published.json")["digest"] != actual:
                    raise ValueError("wrapper readback")
            else:
                freeze(out / "published.json", dict(digest=actual, **proof))
    return dict(repo=repo, digest=actual, tag=tag)


def sync(job):
    key = job["case_sha256"]
    raw = job["image"]
    ref = raw if "." in raw.split("/")[0] else "docker.io/" + raw
    name = job["repo"]
    if not re.fullmatch("[a-f0-9]{64}", key) or not re.fullmatch("[a-z0-9_.-]+", name):
        raise ValueError("image identity")
    folder = DEST / job["group"] / key
    with locked(folder):
        try:
            source = folder / "source.json"
            identity = dict(
                manifest_sha256=job["manifest_sha256"],
                group=job["group"],
                case_sha256=key,
                source_sha256=sha(ref.encode()),
                recipe=job.get("recipe"),
                repo=name,
            )
            if not source.exists():
                metadata = (
                    docker_probe(ref)
                    if ref.startswith("docker.io/")
                    else probe(ref, False)
                )
                if metadata.get("platform") != "linux/amd64":
                    freeze(folder / (now().replace(":", "-") + ".json"), metadata)
                    raise ValueError("source manifest")
                freeze(source, dict(identity, dev=metadata))
            item = read(source)
            if not all(item[k] == v for k, v in identity.items()):
                raise ValueError("binding drift")
            bound = folder / "bound.json"
            if not bound.exists():
                mirror(item, ref, name)
                image = bind(item, name)
                freeze(bound, dict(identity, at=now(), image=image))
            else:
                receipt = read(bound)
                if not all(receipt[k] == v for k, v in identity.items()):
                    raise ValueError("bound drift")
                acr = api.ACR()
                image = receipt["image"]
                if (
                    acr.tag(acr.repository(image["repo"]), image["tag"])["digest"]
                    != image["digest"]
                ):
                    raise ValueError("published digest")
            print(job["group"], key[:12], "bound", flush=True)
            return True
        except Exception as exc:
            import traceback

            failure = dict(
                error=type(exc).__name__,
                lines=[
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-4:]
                ],
            )
            freeze(folder / ("failure-" + now().replace(":", "-") + ".json"), failure)
            print(job["group"], key[:12], failure, flush=True)
            return False


if __name__ == "__main__":
    import concurrent.futures as cf

    os.umask(0o077)
    D, baseline, pending = map(lambda p: Path(p).resolve(), sys.argv[1:4])
    batch = read(baseline)
    if (
        not re.fullmatch("[a-z0-9_-]+", batch["batch"])
        or sha(pending.read_bytes()) != batch["jobs_sha256"]
    ):
        raise ValueError("image manifest")
    DEST = D / "mirror" / batch["batch"]
    jobs = read(pending)
    if not all(job["manifest_sha256"] == batch["manifest_sha256"] for job in jobs):
        raise ValueError("sample manifest")
    with cf.ThreadPoolExecutor(int(sys.argv[4])) as pool:
        ok = list(pool.map(sync, jobs))
    print("verified", sum(ok), "of", len(ok))
    sys.exit(0 if all(ok) else 1)


def snapshot(names):
    acr = api.ACR()
    repos = {}
    for name in names:
        rid = acr.repository("spx-sandbox/" + name)
        repos[name] = dict(rid=rid, tags=api.tags(acr, rid))
    return dict(
        at=now(), repos=repos, templates=api.inventory(), sandboxes=api.live_sandboxes()
    )


def synchronize(folder, jobs, selected, workers=6, *, allow_shared_fc=False):
    """Use a single process per invocation, just as for the standalone mirror CLI."""
    from concurrent.futures import ThreadPoolExecutor

    global D, DEST
    D, DEST = folder, folder / "bindings"
    with locked(folder):
        before = read(folder / "before.json")
        if sha(encoded(jobs)) != before["jobs_sha256"] or (
            before["sandboxes"] and not allow_shared_fc
        ):
            raise ValueError("inventory")
        CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
        with ThreadPoolExecutor(workers) as pool:
            ok = list(pool.map(sync, [j for j in jobs if j["group"] in selected]))
        if not ok or not all(ok):
            raise ValueError("incomplete synchronization")


def reconcile(folder, jobs, current):
    """Bound immutable evaluation inputs remain referenced by the frozen protocol."""
    from core.assets import binding_for
    from backends.abra import require

    before = read(folder / "before.json")
    require(before["jobs_sha256"] == sha(encoded(jobs)))
    verified = {}
    for job in jobs:
        name = job["repo"]
        prev = before["repos"][name]
        after = current["repos"][name]
        require(after["rid"] == prev["rid"])
        proof = binding_for(job, folder / "bindings", after["tags"])
        base = "sha-" + proof["base_sha256"][:24]
        folder_base = folder / "mirror" / name / base
        for tag in {base, proof["image"]["tag"]}:
            loc = folder_base if tag == base else folder_base / tag
            digest = after["tags"][tag]
            created = tag not in prev["tags"]
            if created:
                rec = read(loc / "receipt.json")
                pub = read(loc / "published.json")
                start = read(loc / "publishing.json")
                require(
                    rec["batch"] == job["manifest_sha256"]
                    and rec["tag"] == tag
                    and pub["digest"] == digest
                )
                if tag == base:
                    require(
                        rec["tags_sha256"] == sha(encoded(rec["tags_before"]))
                        and tag not in rec["tags_before"]
                        and start["uuid"] == rec["uuid"]
                        and start["repo_id"] == pub["repo_id"] == prev["rid"]
                        and rec["manifest"] == digest
                    )
                else:
                    require(
                        rec["before_sha256"] == sha(encoded(rec["before"]))
                        and tag not in rec["before"]
                        and rec["recipe"] == job["recipe"]
                        and rec["repo_id"] == prev["rid"]
                        and start["at"]
                    )
            else:
                require(
                    prev["tags"][tag] == digest == read(loc / "reused.json")["digest"]
                    and not (loc / "receipt.json").exists()
                )
            verified[name, tag] = created
    result = {}
    for name, prev in before["repos"].items():
        tags = current["repos"][name]["tags"]
        require(prev["tags"].items() <= tags.items())
        known = {
            tag for (repo, tag), created in verified.items() if name == repo and created
        }
        result[name] = dict(
            before=len(prev["tags"]),
            after=len(tags),
            created=len(known),
            reused=sum(
                repo == name and not created
                for (repo, tag), created in verified.items()
            ),
            unowned=len(tags.keys() - prev["tags"].keys() - known),
            retained=len(known),
        )
    return dict(
        repos=result,
        templates_unchanged=current["templates"] == before["templates"],
        live=len(current["sandboxes"]),
        cloud_delete_calls=0,
    )
