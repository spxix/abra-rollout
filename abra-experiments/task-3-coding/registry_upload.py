"""Resume a published OCI layer in Shanghai ACR across short-lived credentials."""

import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import base64
from concurrent.futures import ThreadPoolExecutor

REGISTRY = "acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com"
REPO = "spx-sandbox/swe-bench-pro-v2"
ROOT_URL = f"https://{REGISTRY}/v2/{REPO}"
CHUNK = 8 * 1024**2


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Registry:
    def __init__(self, user, password, repo=REPO):
        self.repo = repo
        self.root_url = f"https://{REGISTRY}/v2/{repo}"
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect()
        )
        query = urllib.parse.urlencode(
            {
                "service": "registry.aliyuncs.com:cn-shanghai:china:cri-mpl1ccvmfkrbw3wp",
                "scope": f"repository:{repo}:pull,push",
            }
        )
        header = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        target = "https://dockerauth-vpc.cn-shanghai.aliyuncs.com/auth?" + query
        with self.opener.open(
            urllib.request.Request(target, headers={"Authorization": header}),
            timeout=30,
        ) as response:
            self.bearer = json.load(response)["token"]

    def location(self, value):
        url = urllib.parse.urljoin(self.root_url + "/", value)
        u = urllib.parse.urlsplit(url)
        if (
            u.scheme != "https"
            or u.hostname != REGISTRY
            or u.port not in (None, 443)
            or u.username
            or not u.path.startswith("/v2/" + self.repo + "/blobs/")
        ):
            raise ValueError("Unexpected upload location")
        return url

    def request(self, method, url, data=None, headers=None):
        req = urllib.request.Request(
            self.location(url),
            data=data,
            method=method,
            headers={"Authorization": "Bearer " + self.bearer, **(headers or {})},
        )
        try:
            with self.opener.open(req, timeout=90) as r:
                return r.status, r.headers
        except urllib.error.HTTPError as exc:
            code, h = exc.code, exc.headers
            exc.close()
            return code, h


def remote_group(p):
    from registry_ranges import source_location, fetch_range, probe_fast_cdn

    digest, size = p["digest"], p["size"]
    target_repo = p.get("repo", REPO)
    source_repo = p.get("source_repo", "scaleapi/swe-bench_pro-v2")
    if (
        not re.fullmatch("sha256:[a-f0-9]{64}", digest)
        or not 0 < size < 32 * 1024**3
        or not re.fullmatch(r"spx-sandbox/[a-z0-9][a-z0-9._-]{0,63}", target_repo)
    ):
        raise ValueError("Invalid published layer")
    reg = Registry(p["user"], p["password"], repo=target_repo)
    private = Path.home() / ".private"
    folder = private / "abra-task-3-coding-upload"
    for parent in (private, folder):
        parent.mkdir(mode=0o700, exist_ok=True)
        if parent.is_symlink() or parent.stat().st_mode & 0o077:
            raise ValueError("Private upload directory permissions invalid")
    file = folder / (digest[7:] + ".json")

    def checkpoint(state):
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
            f.write(json.dumps(state).encode())
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, file)

    def verify_head():
        status, h = reg.request("HEAD", reg.root_url + "/blobs/" + digest)
        if status == 404:
            return False
        if (
            status != 200
            or h.get("Docker-Content-Digest") != digest
            or int(h.get("Content-Length", "-1")) != size
        ):
            raise ValueError("Published blob readback differs")
        return True

    if verify_head():
        if file.exists():
            file.unlink()
        return {"offset": size, "complete": True, "get_status": 200}

    if file.exists():
        if file.is_symlink() or file.stat().st_mode & 0o077:
            raise ValueError("Unsafe upload checkpoint")
        state = json.loads(file.read_bytes())
        if (state["digest"], state["size"], state["repo"]) != (
            digest,
            size,
            target_repo,
        ):
            raise ValueError("Upload checkpoint identity differs")
        code, h = reg.request("GET", state["location"])
        if code != 204:
            return {
                "offset": state["offset"],
                "failure": "upload_status",
                "http_status": code,
            }
        r = h.get("Range", "")
        if r in ("0-0", "") and state["offset"] == 0:
            offset = 0
        elif re.fullmatch(r"0-\d+", r):
            offset = int(r[2:]) + 1
        else:
            raise ValueError("Upload progress header invalid")
        if not state["offset"] <= offset <= min(state["offset"] + CHUNK, size):
            raise ValueError("Upload offset differs")
        state.update(
            offset=offset, location=reg.location(h.get("Location", state["location"]))
        )
        checkpoint(state)
    else:
        code, h = reg.request("POST", reg.root_url + "/blobs/uploads/", b"")
        if code != 202:
            return {"offset": 0, "failure": "begin_upload", "http_status": code}
        state = {
            "digest": digest,
            "size": size,
            "repo": target_repo,
            "offset": 0,
            "location": reg.location(h["Location"]),
        }
        checkpoint(state)
    initial = state["offset"]
    limit = min(initial + 8 * CHUNK, size)
    first = source_location(digest, repo=source_repo)
    routes = p.get("cdn_routes") or probe_fast_cdn(first, size)

    def fetch(start):
        url = first
        for i in range(3):
            try:
                route = routes[(start // CHUNK + i) % len(routes)]
                return fetch_range(
                    url, start, min(start + CHUNK, size) - 1, size, route
                )
            except (OSError, RuntimeError, ValueError):
                if i == 2:
                    raise
                url = source_location(digest, repo=source_repo)

    with ThreadPoolExecutor(max_workers=4) as pool:
        for data in pool.map(fetch, range(initial, limit, CHUNK)):
            start = state["offset"]
            end = start + len(data) - 1
            code, h = reg.request(
                "PATCH",
                state["location"],
                data,
                {
                    "Content-Type": "application/octet-stream",
                    "Content-Range": f"{start}-{end}",
                },
            )
            if code != 202:
                return {"offset": start, "failure": "upload_chunk", "http_status": code}
            if h.get("Range") != f"0-{end}":
                raise ValueError("Upload range acknowledgement differs")
            state.update(
                offset=end + 1,
                location=reg.location(h.get("Location", state["location"])),
            )
            checkpoint(state)
    if state["offset"] == size:
        loc = state["location"]
        url = (
            loc
            + ("&" if urllib.parse.urlsplit(loc).query else "?")
            + urllib.parse.urlencode({"digest": digest})
        )
        code, _ = reg.request("PUT", url, b"")
        if code != 201:
            return {"offset": size, "failure": "commit_digest", "http_status": code}
        if not verify_head():
            raise ValueError("Uploaded layer is absent")
        file.unlink()
        return {"offset": size, "complete": True, "get_status": 200}
    return {"offset": state["offset"], "complete": False}


def build_remote_script():
    from registry_ranges import __file__ as range_file

    contents = Path(__file__).read_text().split("\ndef build_remote_script(")[0]
    ranges = Path(range_file).read_text().split('if __name__ == "__main__":')[0]
    remote = contents.replace(
        "    from registry_ranges import source_location, fetch_range, probe_fast_cdn",
        "",
    )
    return (
        ranges
        + "\n"
        + remote
        + "\ntry:\n res=remote_group(json.load(sys.stdin));print(json.dumps(res))\nexcept Exception as e:\n print(json.dumps({'failure':type(e).__name__,'detail':str(e) if type(e) is ValueError and re.fullmatch('[A-Za-z ]{1,60}',str(e)) else None}))\n"
    )


def upload_missing_large_layers(
    source_repo, target_repo, layers, get_token, ssh_fn, *, min_size=128 * 1024**2
):
    """Upload large GHCR layers via 64 MiB credential-refreshed resumable groups."""
    import shlex
    import subprocess

    remote = build_remote_script()
    for layer in layers:
        size = layer.get("size", 0)
        digest = layer.get("digest", "")
        if size < min_size:
            continue
        offset = 0
        failures = 0
        while True:
            user, password = get_token()
            payload = {
                "repo": target_repo,
                "source_repo": source_repo,
                "digest": digest,
                "size": size,
                "user": user,
                "password": password,
            }
            try:
                result = json.loads(
                    ssh_fn(
                        "python3 -c " + shlex.quote(remote),
                        json.dumps(payload).encode(),
                        timeout=720,
                    )
                )
            except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
                result = {"failure": "ssh_or_transport", "detail": type(exc).__name__}
            pos = result.get("offset", offset)
            if type(pos) is not int or not offset <= pos <= size:
                raise ValueError("Remote progress is inconsistent")
            if (
                result.get("complete")
                and pos == size
                and result.get("get_status") == 200
            ):
                break
            failures = failures + 1 if pos == offset else 0
            if failures >= 3:
                raise RuntimeError("Three consecutive checks without upload progress")
            offset = pos


def recover(batch, case_num, digest):
    import shlex
    import subprocess
    from runtime import HERE, read, safe_save, now, sha, ssh, lock
    from sync_and_build import ACR, SOURCE, skopeo, image_config, push, attest_derived
    from registry_ranges import __file__ as range_file

    with lock():
        folder = HERE / "batches" / batch
        manifest = folder / "templates.manifest.json"
        m = read(manifest)
        row = m["items"][case_num - 1]
        if (
            batch != "hard51-02"
            or m["status"] != "preparing"
            or row["batch_id"] != batch
            or row["instance_id"] != m["requested_instances"][case_num - 1]
            or row.get("template_requested_at")
            or not row.get("range_retry_requested_at")
            or row["tag_before"] != {"code": "IMAGE_NOT_EXIST", "digest": None}
        ):
            raise ValueError("Unconfirmed transfer ownership or previous attempt")
        errors = read(folder / "transfer-errors.json")["events"]
        if not any(
            e["instance"] == row["instance_id"]
            and "http_401" in e["reason"]
            and e["observed_at"] > row["range_retry_requested_at"]
            for e in errors
        ):
            raise ValueError("Missing prior authorization failure evidence")
        acr = ACR()
        rid = acr.repository()
        if rid != row["repo_id"]:
            raise ValueError("Unexpected repository")
        raw = skopeo("--raw", "docker://" + SOURCE + "@" + row["source_digest"])
        if "sha256:" + sha(raw) != row["source_digest"]:
            raise ValueError("Original manifest differs")
        (layer,) = [l for l in json.loads(raw)["layers"] if l["digest"] == digest]
        size = layer["size"]
        event_path = folder / ("case-%03d-registry-upload.json" % case_num)
        event = (
            read(event_path)
            if event_path.exists()
            else {
                "batch": batch,
                "case": case_num,
                "tag": row["tag"],
                "digest": digest,
                "size": size,
                "started_at": now(),
                "segments": [],
            }
        )
        if event["digest"] != digest or event["size"] != size:
            raise ValueError("Progress ledger identity mismatch")
        safe_save(event_path, event)
        # The analysis host retains only the opaque OCI upload location and offset in
        # a private file. Each group gets fresh scoped credentials via SSH stdin.
        contents = Path(__file__).read_text().split("\ndef recover(")[0]
        ranges = Path(range_file).read_text().split('if __name__ == "__main__":')[0]
        remote = contents.replace(
            "    from registry_ranges import source_location, fetch_range", ""
        )
        remote = (
            ranges
            + "\n"
            + remote
            + "\ntry:\n res=remote_group(json.load(sys.stdin));print(json.dumps(res))\nexcept Exception as e:\n print(json.dumps({'failure':type(e).__name__,'detail':str(e) if type(e) is ValueError and re.fullmatch('[A-Za-z ]{1,60}',str(e)) else None}))\n"
        )
        offset = event["segments"][-1]["offset"] if event["segments"] else 0
        failures = 0
        while not event.get("blob_verified"):
            user, password = acr.token()
            p = {
                "batch": batch,
                "digest": digest,
                "size": size,
                "user": user,
                "password": password,
            }
            p["cdn_routes"] = (
                read(folder / "transfer-reconciliation.json")
                .get("cdn_route_probe", {})
                .get("verified_fast_addresses", [])
            )
            try:
                result = json.loads(
                    ssh(
                        "python3 -c " + shlex.quote(remote),
                        json.dumps(p).encode(),
                        timeout=720,
                    )
                )
            except (RuntimeError, subprocess.TimeoutExpired, OSError) as e:
                result = {"failure": "ssh_or_transport", "detail": type(e).__name__}
            pos = result.get("offset", offset)
            if type(pos) != int or not offset <= pos <= size:
                raise ValueError("Remote progress is inconsistent")
            item = {
                k: result[k]
                for k in (
                    "offset",
                    "complete",
                    "get_status",
                    "failure",
                    "http_status",
                    "detail",
                )
                if k in result
            }
            item.update(observed_at=now(), offset=pos)
            event["segments"].append(item)
            safe_save(event_path, event)
            print(
                "layer",
                pos,
                "of",
                size,
                item.get("failure", "ok"),
                item.get("http_status", ""),
                flush=True,
            )
            if (
                result.get("complete")
                and pos == size
                and result.get("get_status") == 200
            ):
                event["blob_verified"] = now()
                safe_save(event_path, event)
                break
            failures = failures + 1 if pos == offset else 0
            if failures >= 3:
                raise RuntimeError("Three consecutive checks without upload progress")
            offset = pos
        cur = acr.tag(rid, row["tag"])
        if cur["code"] == "IMAGE_NOT_EXIST":
            original, cwd, capture = image_config(row["source_image"])
            if (original, cwd, sha(capture)) != (
                row["source_digest"],
                row["cwd"],
                row["layer_sha256"],
            ):
                raise ValueError("Capture identity differs")
            push(original, row["tag"], capture, acr.token())
            row["push_acknowledged_at"] = now()
            safe_save(manifest, m)
            for delay in (0, 2, 4, 8, 16, 30, 30):
                time.sleep(delay)
                cur = acr.tag(rid, row["tag"])
                if cur["code"] == "success":
                    break
        att = attest_derived(row, cur, acr.token())
        row.update(
            registry_attestation=att,
            derived_digest=cur["digest"],
            acr_tag_created_by_batch=True,
        )
        safe_save(manifest, m)
        event["manifest_attested_at"] = now()
        event["derived_digest"] = cur["digest"]
        safe_save(event_path, event)


if __name__ == "__main__":
    try:
        recover(sys.argv[1], int(sys.argv[2]), sys.argv[3])
    except Exception as e:
        import traceback

        loc = traceback.extract_tb(e.__traceback__)[-1]
        print("Registry recovery stopped", type(e).__name__, loc.name, loc.lineno)
        sys.exit(1)
