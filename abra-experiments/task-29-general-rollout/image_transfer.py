"""Copy pinned Docker Hub manifests using the publisher's HTTPS layer redirects.

Only anonymous, public Registry v2 requests originate on the coordinator. The
analysis host verifies all bytes before crane can push a reserved immutable tag.
"""

import base64
from concurrent.futures import ThreadPoolExecutor
import fcntl, inspect, json, os, shlex, threading
import requests
import time
from backends import mirror as m
from backends.abra import require
from core.files import sha, read, encoded

LOCAL = threading.local()


def receive():
    import base64, concurrent.futures, hashlib, json, os, re, shutil, subprocess
    import sys, tempfile, time, traceback, urllib.request
    from pathlib import Path

    os.umask(0o077)
    q = json.load(sys.stdin)
    start = time.monotonic()
    phase = "layout"

    def check(ok):
        if not ok:
            raise ValueError()

    def digest(b):
        return "sha256:" + hashlib.sha256(b).hexdigest()

    try:
        with tempfile.TemporaryDirectory(prefix="omni-t29-", dir=Path.home()) as td:
            home = Path(td)
            layout = home / "layout"
            blobs = layout / "blobs/sha256"
            blobs.mkdir(parents=True)
            raw = base64.b64decode(q["raw"])
            pin = q["digest"]
            check(digest(raw) == pin)
            manifest = json.loads(raw)
            config = manifest["config"]
            items = {x["digest"]: x["size"] for x in [config, *manifest["layers"]]}
            check(shutil.disk_usage(home).free > sum(items.values()) + 2**30)
            (blobs / pin[7:]).write_bytes(raw)
            (layout / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}')
            media = (
                manifest.get("mediaType")
                or {
                    "application/vnd.docker.container.image.v1+json": "application/vnd.docker.distribution.manifest.v2+json",
                    "application/vnd.oci.image.config.v1+json": "application/vnd.oci.image.manifest.v1+json",
                }[config["mediaType"]]
            )
            (layout / "index.json").write_text(
                json.dumps(
                    dict(
                        schemaVersion=2,
                        manifests=[dict(mediaType=media, digest=pin, size=len(raw))],
                    )
                )
            )
            auth = base64.b64encode((q["user"] + ":" + q["token"]).encode()).decode()
            (home / "config.json").write_text(
                json.dumps({"auths": {q["registry"]: {"auth": auth}}})
            )
            env = dict(os.environ, DOCKER_CONFIG=td, TMPDIR=td)
            crane = str(Path.home() / "bin/crane")
            prefix = q["ref"].rsplit(":", 1)[0]
            work = []
            reused = 0
            phase = "sources"
            for h, n in items.items():
                check(re.fullmatch(r"sha256:[0-9a-f]{64}", h) and n >= 0)
                p = blobs / h[7:]
                if h in q["reuse"]:
                    with p.open("xb") as f:
                        subprocess.run(
                            [crane, "blob", prefix + "@" + h],
                            env=env,
                            stdout=f,
                            stderr=subprocess.DEVNULL,
                            check=True,
                            timeout=900,
                        )
                    reused += n
                elif h in q["inline"]:
                    p.write_bytes(base64.b64decode(q["inline"][h]))
                else:
                    link = q["links"][h]
                    check(link.startswith("https://"))
                    with p.open("xb") as f:
                        f.truncate(n)
                    chunk = 32 * 1024**2
                    work.extend(
                        (p, link, n, i, min(i + chunk, n) - 1)
                        for i in range(0, n, chunk)
                    )

            import http.client, urllib.parse, collections, threading

            backlog = collections.deque(work)
            mutex = threading.Lock()
            retries = collections.Counter()
            last = [time.monotonic()]
            fatal = threading.Event()

            def worker():
                sock = None
                host = None
                try:
                    while not fatal.is_set():
                        with mutex:
                            if not backlog:
                                return
                            p, link, n, lo, hi = backlog.popleft()
                        url = urllib.parse.urlsplit(link)
                        try:
                            if sock is None or host != url.hostname:
                                if sock:
                                    sock.close()
                                host = url.hostname
                                sock = http.client.HTTPSConnection(host, timeout=55)
                            target = url.path + ("?" + url.query if url.query else "")
                            sock.request(
                                "GET",
                                target,
                                headers={
                                    "Range": f"bytes={lo}-{hi}",
                                    "Accept-Encoding": "identity",
                                },
                            )
                            with sock.getresponse() as r:
                                if r.status in (500, 502, 503, 504):
                                    raise ConnectionError()
                                check(
                                    (
                                        r.status == 206
                                        and r.getheader("Content-Range")
                                        == f"bytes {lo}-{hi}/{n}"
                                    )
                                    or (r.status == 200 and (lo, hi) == (0, n - 1))
                                )
                                pos = lo
                                with p.open("r+b") as f:
                                    f.seek(lo)
                                    while data := r.read(512 * 1024):
                                        pos += len(data)
                                        check(pos <= hi + 1)
                                        f.write(data)
                                if pos != hi + 1:
                                    raise ConnectionError()
                            last[0] = time.monotonic()
                        except (OSError, http.client.HTTPException) as exc:
                            if sock:
                                sock.close()
                            sock = None
                            with mutex:
                                retries[type(exc).__name__] += 1
                                backlog.appendleft((p, link, n, lo, hi))
                            if (
                                time.monotonic() - last[0] > 240
                                or time.monotonic() - start > 2900
                            ):
                                raise
                            time.sleep(1.5)
                except Exception:
                    fatal.set()
                    raise
                finally:
                    if sock:
                        sock.close()

            phase = "download"
            with concurrent.futures.ThreadPoolExecutor(3) as pool:
                jobs = [pool.submit(worker) for _ in range(3)]
                for f in concurrent.futures.as_completed(jobs):
                    f.result()
            check(not backlog)
            downloaded = time.monotonic()
            # Signal only the end of public traffic, not image readiness.
            (home / q["marker"]).touch(mode=0o600, exist_ok=False)
            phase = "digest"
            for h, n in items.items():
                p = blobs / h[7:]
                check(p.stat().st_size == n)
                d = hashlib.sha256()
                with p.open("rb") as f:
                    while data := f.read(2**20):
                        d.update(data)
                check(d.hexdigest() == h[7:])
            cfg = json.loads((blobs / config["digest"][7:]).read_bytes())
            check((cfg["os"], cfg["architecture"]) == ("linux", "amd64"))
            phase = "push"
            subprocess.run(
                [crane, "push", str(layout), q["ref"]],
                env=env,
                capture_output=True,
                timeout=1800,
                check=True,
            )
            phase = "readback"
            actual = (
                subprocess.check_output(
                    [crane, "digest", q["ref"]],
                    env=env,
                    stderr=subprocess.DEVNULL,
                    timeout=90,
                )
                .decode()
                .strip()
            )
            check(actual == pin)
        print(
            json.dumps(
                dict(
                    digest=pin,
                    removed=not home.exists(),
                    reused_bytes=reused,
                    retries=dict(retries),
                    bytes=sum(items.values()),
                    download_seconds=round(downloaded - start, 3),
                    total_seconds=round(time.monotonic() - start, 3),
                )
            )
        )
    except Exception as exc:
        print(
            json.dumps(
                dict(
                    phase=phase,
                    error=type(exc).__name__,
                    code=getattr(exc, "code", None),
                    reason=type(getattr(exc, "reason", None)).__name__,
                    lines=[
                        x.lineno
                        for x in traceback.extract_tb(exc.__traceback__)
                        if x.filename == "<string>"
                    ],
                    removed=not Path(td).exists() if "td" in locals() else True,
                )
            )
        )


PROGRAM = "python3 -B -c " + shlex.quote(inspect.getsource(receive) + "\nreceive()")


def stage(tmp, ref, pin, available=()):
    require(ref.startswith("docker.io/"))
    repo = ref.split("/", 1)[1].split("@")[0].split(":")[0]
    path = m.CACHE / "manifests" / pin[7:]
    raw = path.read_bytes()
    require("sha256:" + sha(raw) == pin)
    doc = json.loads(raw)
    items = {x["digest"]: x["size"] for x in [doc["config"], *doc["layers"]]}
    reuse = {h: n for h, n in items.items() if h in available}
    headers = {"Accept-Encoding": "identity"}
    m.docker_auth(repo, headers)
    links, inline = {}, {}

    def request_layer(h):
        with requests.get(
            "https://registry-1.docker.io/v2/" + repo + "/blobs/" + h,
            headers=headers,
            allow_redirects=False,
            stream=True,
            timeout=40,
        ) as r:
            if r.status_code in (302, 307):
                url = r.headers["Location"]
                parsed = requests.utils.urlparse(url)
                require(
                    parsed.scheme == "https"
                    and parsed.hostname.endswith(
                        (
                            ".docker.com",
                            ".r2.cloudflarestorage.com",
                            ".docker.io",
                            ".cloudfront.net",
                        )
                    )
                )
                links[h] = url
            else:
                require(r.status_code == 200 and items[h] <= 2**20)
                b = r.content
                require(len(b) == items[h] and "sha256:" + sha(b) == h)
                inline[h] = base64.b64encode(b).decode()

    def locate(h):
        for i in range(3):
            try:
                return request_layer(h)
            except (requests.ConnectionError, requests.Timeout):
                if i == 2:
                    raise
                time.sleep(2**i)

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(locate, [h for h in items if h not in reuse]))
    LOCAL.plan = dict(
        digest=pin,
        raw=base64.b64encode(raw).decode(),
        links=links,
        inline=inline,
        reuse=reuse,
    )
    return reuse


def transfer(tmp, dst, token, reuse=None):
    job = LOCAL.plan
    del LOCAL.plan
    require(job["reuse"] == reuse and dst.startswith(m.api.REGISTRY + "/spx-sandbox/"))
    marker = "downloaded-" + os.urandom(16).hex()
    payload = encoded(
        dict(
            job,
            ref=dst,
            registry=m.api.REGISTRY,
            user=token[0],
            token=token[1],
            marker=marker,
        )
    )
    # The public download and the VPC push use different links. Keep the tag
    # lock until readback, but release bandwidth as soon as download completes.
    from concurrent.futures import wait

    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(m.host.ssh, PROGRAM, payload, timeout=3800)
        while not wait([job], timeout=30).done:
            try:
                probe = m.host.ssh(
                    f'for f in "$HOME"/omni-t29-*/{marker}; do if test -f "$f"; then echo ready; fi; done',
                    timeout=12,
                )
            except Exception:
                continue
            if probe.strip() == b"ready":
                for lane in LOCAL.lanes:
                    fcntl.flock(lane, fcntl.LOCK_UN)
                break
        return json.loads(job.result())


def reusable(root):
    # A previous batch may have published common base layers. Reuse only manifests
    # tied to this exact registry repository in the pre-flight inventory. The
    # receiver downloads by digest from that repository and verifies every layer.
    available = published(root)
    if OTHER is not None:
        # Both ledgers refer to the same ACR repository ID. A successful
        # readback in either can supply an already verified public layer.
        available.update(published(OTHER / "mirror" / root.name))
    before = read(m.D / "before.json")
    for tag, h in before["repos"][root.name]["tags"].items():
        if not tag.startswith("sha-") or tag != "sha-" + h[7:31]:
            continue
        path = m.CACHE / "manifests" / h[7:]
        if path.exists() and m.digest(path) == h:
            available.update(
                v["digest"] for v in read(path)["layers"] if v["size"] >= 4 * 1024**2
            )
    return available


published = m.published_layers
OTHER = None


def install(other=None):
    # Only in this dedicated process. The original ownership, tag and binding checks run unchanged.
    global OTHER
    OTHER = other
    m.published_layers = reusable
    m.stage = stage
    m.transfer = transfer
