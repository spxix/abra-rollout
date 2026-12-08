"""Stream one public GHCR layer, in order, to an analysis-host registry upload."""

import concurrent.futures
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def source_location(digest, repo="scaleapi/swe-bench_pro-v2"):
    url = "https://ghcr.io/token?" + urllib.parse.urlencode(
        {"service": "ghcr.io", "scope": "repository:" + repo + ":pull"}
    )
    with urllib.request.urlopen(url, timeout=30) as resp:
        token = json.load(resp)["token"]

    # Never forward the GitHub registry token to the signed CDN URL.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    request = urllib.request.Request(
        "https://ghcr.io/v2/" + repo + "/blobs/" + digest,
        headers={"Authorization": "Bearer " + token, "Range": "bytes=0-0"},
    )
    try:
        resp = urllib.request.build_opener(NoRedirect).open(request, timeout=30)
    except urllib.error.HTTPError as exc:
        resp = exc
    with resp:
        if resp.status not in (302, 307):
            raise RuntimeError(
                "Unexpected GHCR blob redirect status " + str(resp.status)
            )
        target = resp.headers["Location"]
    u = urllib.parse.urlsplit(target)
    if u.scheme != "https" or not (u.hostname or "").endswith(
        (".githubusercontent.com", ".github.com", ".blob.core.windows.net")
    ):
        raise ValueError("Unexpected GitHub release storage host")
    return target


def probe_fast_cdn(url, size):
    """Return current IPv4 CDN endpoints ordered by probe latency for GitHub packages."""
    import socket

    host = urllib.parse.urlsplit(url).hostname
    if host != "pkg-containers.githubusercontent.com" or size <= 0:
        return [None]
    try:
        addrs = sorted(
            {entry[4][0] for entry in socket.getaddrinfo(host, 443, socket.AF_INET)}
        )
    except OSError:
        return [None]
    probe_end = min(1024 * 1024, size) - 1
    ranked = []
    for addr in addrs:
        t0 = time.monotonic()
        try:
            fetch_range(url, 0, probe_end, size, address=addr)
            ranked.append((time.monotonic() - t0, addr))
        except (OSError, ValueError, RuntimeError):
            continue
    if not ranked:
        return [None]
    ranked.sort()
    return [addr for _, addr in ranked[:2]]


def fetch_range(url, start, end, size, address=None):
    if address:
        import ipaddress
        import socket
        import subprocess

        # Use a current DNS answer for the same TLS origin. Signed URLs stay on stdin.
        host = urllib.parse.urlsplit(url).hostname
        if (
            host != "pkg-containers.githubusercontent.com"
            or ipaddress.ip_address(address).version != 4
            or address
            not in {
                entry[4][0] for entry in socket.getaddrinfo(host, 443, socket.AF_INET)
            }
        ):
            raise ValueError("Unverified CDN address")
        length = end - start + 1
        result = subprocess.run(
            [
                "curl",
                "--silent",
                "--ipv4",
                "--proto",
                "=https",
                "--include",
                "--max-time",
                "35",
                "--connect-timeout",
                "6",
                "--max-filesize",
                str(length),
                "--resolve",
                host + ":443:" + address,
                "--header",
                "Accept-Encoding: identity",
                "--range",
                f"{start}-{end}",
                "--config",
                "-",
            ],
            input=("url = " + json.dumps(url) + "\n").encode(),
            capture_output=True,
            timeout=40,
        )
        headers, split, body = result.stdout.partition(b"\r\n\r\n")
        lines = headers.lower().splitlines()
        expected = f"content-range: bytes {start}-{end}/{size}".encode()
        if (
            result.returncode
            or not split
            or not lines
            or not re.match(rb"http/[0-9.]+ 206(?: |$)", lines[0])
            or expected not in lines
            or len(body) != length
        ):
            raise ValueError("Source range read failed")
        return body
    req = urllib.request.Request(
        url, headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"}
    )
    with urllib.request.urlopen(req, timeout=70) as r:
        if (
            r.status != 206
            or r.headers.get("Content-Range") != f"bytes {start}-{end}/{size}"
        ):
            raise ValueError("Content-Range mismatch")
        data = r.read(end - start + 2)
    if len(data) != end - start + 1:
        raise ValueError("Truncated source range")
    return data


def stream(digest, size, output):
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest) or size <= 0:
        raise ValueError("Invalid published layer")
    first_url = source_location(digest)
    chunk = 8 * 1024 * 1024
    workers = 6

    def get(offset):
        target = first_url
        for attempt in range(3):
            try:
                return fetch_range(target, offset, min(offset + chunk, size) - 1, size)
            except (OSError, ValueError, RuntimeError):
                if attempt == 2:
                    raise
                time.sleep(attempt + 1)
                target = source_location(digest)

    checksum = hashlib.sha256()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {
            p: pool.submit(get, p) for p in range(0, min(workers * chunk, size), chunk)
        }
        for p in range(0, size, chunk):
            data = pending.pop(p).result()
            output.write(data)
            checksum.update(data)
            ahead = p + workers * chunk
            if ahead < size:
                pending[ahead] = pool.submit(get, ahead)
    if "sha256:" + checksum.hexdigest() != digest:
        raise ValueError("Published layer digest mismatch")
    output.flush()


if __name__ == "__main__":
    try:
        stream(sys.argv[1], int(sys.argv[2]), sys.stdout.buffer)
    except (OSError, ValueError, RuntimeError) as error:
        status = getattr(error, "code", None)
        print(
            "source read failed",
            type(error).__name__,
            int(status) if status else "",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
