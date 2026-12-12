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


from registry import D, PRIVATE, sha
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


def source(record, index):
    item = read(record)[index]
    group, ref = read(PRIVATE / "runtime" / record.name.removeprefix("registry-"))[
        index
    ]
    if "." not in ref.split("/")[0]:
        ref = "docker.io/" + ref
    assert group == item["group"] and sha(ref.encode()) == item["source_sha256"]
    assert item["dev"]["platform"] == "linux/amd64"
    repo = {
        "terminal": "terminal-bench-2.1",
        "ultra-hard": "ultraterminal",
        "swe_rebench": "swe-rebench-v21",
        "tmax": "tmax-v11",
    }.get(group, "swe-smith")
    return item, ref, repo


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

    folder = D / "mirror/round4/docker"
    cache = PRIVATE / "runtime/round4-manifests"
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
        path = PRIVATE / "runtime/round4-manifests" / h[7:]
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


def mirror(record, index):
    item, ref, name = source(record, index)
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
        receipt = path / "receipt.json"
        if not receipt.exists():
            if tag in tags:
                raise RuntimeError("preexisting")
            freeze(
                receipt,
                dict(
                    uuid=str(uuid.uuid4()),
                    time=now(),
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
    with tempfile.TemporaryDirectory(dir=PRIVATE / "runtime") as td:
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
                    summary="Task 13 pinned benchmark images",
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
    import base64, io, json, os, subprocess, sys, tarfile, tempfile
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


def bind(record, index):
    import zipfile, inspect, shlex

    item, ref, name = source(record, index)
    group = item["group"]
    manifest = "sha256:" + item["dev"]["manifest"]["sha256"]
    tag = "sha-" + manifest[7:31]
    folder = D / "mirror" / name / tag
    rec = read(folder / "receipt.json")
    published = read(folder / "published.json")
    repo = rec["repo"]
    acr = api.ACR()
    rid = acr.repository(repo)
    if published["repo_id"] != rid or acr.tag(rid, tag)["digest"] != manifest:
        raise ValueError("base identity")
    if item.get("manifest_sha256"):
        sys.path.insert(0, str(D.parent))
        from round4 import harbor_rows

        (row,) = [
            r
            for h, b, r in harbor_rows(item.get("round", "round4"))
            if h == item["manifest_sha256"]
            and b == group
            and sha(r["id"].encode()) == item["case_sha256"]
        ]
        raw = row["image"]
        assert (raw if "." in raw.split("/")[0] else "docker.io/" + raw) == ref
    else:
        (pilot,) = (PRIVATE / "pools/alignment").glob(group + "-pilot-*.jsonl")
        assert digest(pilot) == "sha256:" + pilot.stem.split("-")[-1]
        if item.get("control_sha256"):
            pilot = (
                PRIVATE / "runtime" / ("control-" + item["control_sha256"] + ".jsonl")
            )
            assert digest(pilot) == "sha256:" + item["control_sha256"]
        (row,) = [
            r
            for r in map(json.loads, pilot.open())
            if (
                r["image"]
                if "." in r["image"].split("/")[0]
                else "docker.io/" + r["image"]
            )
            == ref
        ]
    key = sha(row["id"].encode())
    actual = manifest
    if group == "tmax":
        archive = PRIVATE / "data/raw/TMaxxx/tmax-13k-v1.1-harbor/tasks.zip"
        with zipfile.ZipFile(archive) as z:
            recipe = z.read(row["folder"] + "environment/Dockerfile")
        assert recipe.decode().strip().splitlines() == [
            "FROM --platform=linux/amd64 " + row["image"],
            "USER root",
            "RUN mkdir -p /workspace /output /logs/verifier /root && ([ -d /app ] || ln -sf /workspace /app)",
            "WORKDIR /app",
        ]
        tag = "task-" + key[:24] + "-" + manifest[7:19]
        out = folder / tag
        with locked(out):
            tags = api.tags(acr, rid)
            if not (out / "receipt.json").exists():
                assert tag not in tags
                freeze(
                    out / "receipt.json",
                    dict(
                        uuid=str(uuid.uuid4()),
                        at=now(),
                        base=manifest,
                        repo_id=rid,
                        tag=tag,
                        recipe=sha(recipe),
                        before=tags,
                    ),
                )
            owner = read(out / "receipt.json")
            assert (
                owner["repo_id"] == rid
                and owner["base"] == manifest
                and owner["recipe"] == sha(recipe)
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
            else:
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
            freeze(out / "published.json", dict(digest=actual, **proof))
    with locked(D / "mirror" / name):
        from core.files import write

        path = D.parents[2] / "general-rollout/benchmarks" / group / "source.json"
        lock = read(path)
        value = dict(image=dict(repo=repo, digest=actual, tag=tag))
        if item.get("control_sha256"):
            value["control_only"] = True
        assert lock["cases"].setdefault(key, value) == value
        write(path, encoded(lock), replace=True)


def expand(index, *, images_only=False, round_name="round4"):
    """Advance one frozen case. A retry reconciles the tag and original control UUID."""
    import registry

    sys.path.insert(0, str(D.parent))
    from round4 import harbor_rows, calibrated

    if round_name == "round5" and not images_only:
        raise ValueError("round five uses shared route acceptance")
    jobs = list(harbor_rows(round_name))
    if not 0 <= index < len(jobs):
        raise ValueError("invalid image index")
    h, group, row = jobs[index]
    key = sha(row["id"].encode())
    entry = dict(manifest_sha256=h, case_sha256=key)
    if round_name != "round4":
        review = read(D.parent / "checks/round5/harbor-review.json")
        baseline = read(D.parent / "checks/round5/mirror-baseline.json")
        if review["manifest_sha256"] != h or baseline["manifest_sha256"] != h:
            raise ValueError("mirror manifest mismatch")
        if any(r["case_sha256"] == key and r["disposition"] == "held" for r in review["reviewed"]):
            raise ValueError("sample held in original denominator")
        entry["round"] = round_name
    folder = D / "mirror" / round_name / key
    with locked(folder):
        # The full registry probe may still be running, or one endpoint may
        # have failed. Reuse only a successful probe of this exact source.
        raw = row["image"]
        ref = raw if "." in raw.split("/")[0] else "docker.io/" + raw
        candidates = []
        for path in sorted(D.glob(f"registry-{round_name}-*.json")):
            for i, item in enumerate(read(path)):
                if (
                    item.get("manifest_sha256"),
                    item.get("case_sha256"),
                    item.get("source_sha256"),
                ) != (h, key, sha(ref.encode())):
                    continue
                if item["dev"].get("platform") == "linux/amd64":
                    candidates.append((path, i, item["dev"]["manifest"]["sha256"]))
        if not candidates:
            name = round_name + "-one-" + now().replace(":", "-") + ".json"
            freeze(PRIVATE / "runtime" / name, [[group, raw]])
            dev = (
                docker_probe(ref)
                if ref.startswith("docker.io/")
                else registry.probe(ref, False)
            )
            record = D / ("registry-" + name)
            freeze(
                record,
                [dict(entry, group=group, source_sha256=sha(ref.encode()), dev=dev)],
            )
            if dev.get("platform") != "linux/amd64":
                raise ValueError("registry probe")
            candidates.append((record, 0, dev["manifest"]["sha256"]))
        if len({x[2] for x in candidates}) != 1:
            raise ValueError("conflicting source digest")
        chosen = folder / "source.json"
        if not chosen.exists():
            path, i, m = candidates[0]
            freeze(
                chosen, dict(entry, index=index, record=path.name, offset=i, manifest=m)
            )
        pin = read(chosen)
        record, i = D / pin["record"], pin["offset"]
        if pin["index"] != index or (record, i, pin["manifest"]) not in candidates:
            raise ValueError("case identity")
        bound = folder / "bound.json"
        if not bound.exists():
            mirror(record, i)
            bind(record, i)
            lock = read(
                D.parents[2] / "general-rollout/benchmarks" / group / "source.json"
            )
            freeze(
                bound,
                dict(entry, at=now(), index=index, image=lock["cases"][key]["image"]),
            )
        else:
            lock = read(
                D.parents[2] / "general-rollout/benchmarks" / group / "source.json"
            )
            if lock["cases"][key]["image"] != read(bound)["image"]:
                raise ValueError("binding drift")
        print(index, "bound", flush=True)
        if images_only:
            return
        subprocess.run(
            [
                sys.executable,
                "-B",
                str(D.parent / "guest_gate.py"),
                "round4",
                str(index),
            ],
            check=True,
        )
        if not calibrated(group, row["id"], row["split"]):
            raise ValueError("control not accepted")
        if not (folder / "ready.json").exists():
            freeze(folder / "ready.json", dict(entry, at=now(), index=index))


if __name__ == "__main__":
    os.umask(0o077)
    action = (
        expand
        if sys.argv[1] in ("--expand", "--images-only", "--round5-images")
        else bind
        if "--bind" in sys.argv
        else mirror
    )
    if action is bind:
        sys.argv.remove("--bind")
    record = Path(sys.argv[1])
    failed = False
    for index in map(int, sys.argv[2:]):
        try:
            if action is expand:
                expand(index, images_only=sys.argv[1] in ("--images-only", "--round5-images"),
                       round_name="round5" if sys.argv[1] == "--round5-images" else "round4")
            else:
                action(record, index)
            print(index, "verified", flush=True)
        except Exception as e:
            import traceback
            failed = True

            detail = (
                str(e)
                if isinstance(e, ValueError) and re.fullmatch("copy [a-z0-9 ]*", str(e))
                else None
            )
            result = dict(
                record=record.name,
                index=index,
                error=type(e).__name__,
                detail=detail,
                lines=[
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(e.__traceback__)[-4:]
                ],
            )
            freeze(D / "mirror" / (now().replace(":", "-") + ".json"), result)
            print(result, flush=True)
    if failed and record.name == "--round5-images":
        raise SystemExit(1)
