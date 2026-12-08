"""One real FC calibration, with an ownership receipt before creation."""

import fcntl, inspect, json, os, re, shlex, sys, uuid
import httpx
from storage import mount, manifest, verify
from tools_image import F
from release import P, q, live_sandboxes
from fc_replay import environment, run, pull, stop_owned
from sync_and_build import Sandbox, fc_options, DOMAIN


def guest(samples):
    import errno, hashlib, json, os, pathlib, shutil, socket, subprocess, time, pwd

    root = pathlib.Path("/app/corpus")
    assert pwd.getpwuid(os.getuid()).pw_name == "reader" and os.getuid() != 0
    blocked = []
    for host in (
        "example.com",
        "github.com",
        "1.1.1.1",
        "oss-cn-shanghai.aliyuncs.com",
    ):
        try:
            conn = socket.create_connection((host, 443), timeout=5)
        except OSError:
            blocked.append(host)
        else:
            conn.close()
            raise ValueError("public egress available")
    files = list(root.iterdir())
    assert len(files) == 1435 and all(
        p.suffix == ".pdf" and p.is_file() and not p.is_symlink() for p in files
    )
    free = shutil.disk_usage("/app").free
    assert free >= 13 * 2**30
    checks = []
    for name, n, h in samples:
        path = root / pathlib.Path(name).name
        start = time.monotonic()
        assert (
            path.stat().st_size == n
            and hashlib.sha256(path.read_bytes()).hexdigest() == h
        )
        elapsed = time.monotonic() - start
        out = "/app/check.jpg"
        subprocess.run(
            ["pdf-page", str(path), "1", out], check=True, capture_output=True
        )
        data = pathlib.Path(out).read_bytes()
        assert data.startswith(b"\xff\xd8\xff")
        checks.append(
            dict(bytes=n, sha256=h, read_seconds=elapsed, jpeg_bytes=len(data))
        )
    denied = {}
    new = root / ".task6-write-check"
    assert not new.exists()
    for op, fn in [
        ("create", lambda: new.open("xb")),
        ("append", lambda: path.open("ab")),
        ("rename", lambda: path.rename(new)),
        ("unlink", path.unlink),
    ]:
        try:
            fn()
        except OSError as e:
            assert e.errno in (errno.EROFS, errno.EACCES, errno.EPERM)
            denied[op] = errno.errorcode[e.errno]
        else:
            raise ValueError("writable mount")
    print(
        json.dumps(
            dict(
                user="reader",
                files=len(files),
                free_bytes=free,
                blocked=blocked,
                reads=checks,
                denied=denied,
            )
        )
    )


def main():
    path = F / "calibration/receipt.json"
    if path.exists():
        raise RuntimeError("reconcile the existing UUID")
    assert not q.active_runs() and not live_sandboxes()
    verify()
    batch = q.read(F / "templates.json")
    assert batch["status"] == "ready"
    (row,) = batch["items"]
    m = mount()
    rec = dict(
        id=str(uuid.uuid4()),
        batch_id=batch["batch_id"],
        template_id=row["template_id"],
        prepared_at=q.now(),
        mount=m,
        allowInternetAccess=False,
    )
    q.save(path, rec, True)
    point = dict(m)
    role = point.pop("roleArn")
    metadata = {
        "verification": rec["id"],
        "fc.sandbox.auth.role": role,
        "fc.sandbox.storage.oss": json.dumps(
            {"mountPoints": [point]}, separators=(",", ":")
        ),
    }
    for k in ("NO_PROXY", "no_proxy"):
        os.environ[k] = os.environ.get(k, "") + "," + DOMAIN + ",." + DOMAIN
    original = httpx.Client.send

    def observe(client, request, *args, **kwargs):
        response = original(client, request, *args, **kwargs)
        if request.method == "POST" and request.url.path.rstrip("/").endswith(
            "/sandboxes"
        ):
            body = response.read().decode(errors="replace")
            ids = [
                v
                for k, v in response.headers.items()
                if "request-id" in k.lower() or "requestid" in k.lower()
            ]
            ids += re.findall(
                r"(?i)request[-_ ]?id[^a-z0-9]{1,15}([a-z0-9-]{12,80})", body
            )
            rec.update(
                http=response.status_code,
                request_ids=sorted(
                    set(x for x in ids if re.fullmatch("[a-zA-Z0-9-]{12,100}", x))
                ),
                pass_role_denied=response.status_code == 403
                and "passrole" in body.lower(),
                observed_at=q.now(),
            )
            q.save(path, rec)
        return response

    httpx.Client.send = observe
    try:
        box = Sandbox.create(
            row["template_id"],
            timeout=900,
            allow_internet_access=False,
            metadata=metadata,
            **fc_options(),
        )
    finally:
        httpx.Client.send = original
    try:
        rec.update(sandbox_id=box.sandbox_id)
        q.save(path, rec)
        assert pull(box, "/var/lib/harbor/image-user").decode().strip() == "reader"
        rows = manifest()
        samples = [rows[0], rows[-1], max(rows, key=lambda x: x[1])]
        code = inspect.getsource(guest) + "\nguest(" + repr(samples) + ")"
        rec["checks"] = json.loads(
            run(
                box,
                "python -c " + shlex.quote(code),
                environment(box),
                timeout=360,
                user="reader",
            )
        )
        q.save(path, rec)
    finally:
        stop_owned(path, rec)
    assert rec["termination_http"] == 404 and rec["checks"]
    q.save(F / "calibration/verified.json", rec, True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(1)
    try:
        with (P / "run.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            main()
    except Exception as e:
        import traceback

        print(
            type(e).__name__,
            [(t.name, t.lineno) for t in traceback.extract_tb(e.__traceback__)],
        )
        sys.exit(1)
