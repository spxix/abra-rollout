"""Read-only BFF requests, with a TLS connection per polling thread."""

import http.client, json, os, threading, urllib.parse, uuid
from pathlib import Path
from core.files import read
from core.errors import RolloutError

_local = threading.local()
_expected = None


def session():
    return read(
        Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))
        / "spx-lab-orchestrator/session.json"
    )


def bind(url):
    global _expected
    _expected = url.rstrip("/")


def get(path):
    s = session()
    url = s["baseUrl"].rstrip("/")
    u = urllib.parse.urlsplit(url)
    if (
        (_expected and url != _expected)
        or u.scheme != "https"
        or not u.hostname
        or u.username
        or u.password
        or u.query
        or u.fragment
    ):
        raise ValueError("platform origin")
    for attempt in range(2):
        if getattr(_local, "url", None) != url:
            _local.connection = http.client.HTTPSConnection(
                u.hostname, u.port, timeout=70
            )
            _local.url = url
        c = _local.connection
        try:
            c.request(
                "GET",
                u.path + "/api/lab/" + path,
                headers={"Cookie": s["cookie"], "Origin": u.scheme + "://" + u.netloc},
            )
            response = c.getresponse()
            body = response.read()
            if response.status != 200:
                raise RolloutError("transport", "poll", status=response.status)
            return json.loads(body)
        except (OSError, http.client.HTTPException):
            c.close()
            if attempt:
                raise


def inventory():
    rows = []
    seen = set()
    path = "runs"
    while True:
        page = get(path)
        rows.extend(page["runs"])
        cursor = page.get("cursor")
        if not cursor:
            return rows
        if cursor in seen:
            raise ValueError("repeated inventory cursor")
        seen.add(cursor)
        path = "runs?" + urllib.parse.urlencode({"cursor": cursor})


def run_path(rid):
    if str(uuid.UUID(rid)) != rid:
        raise ValueError("invalid run identity")
    return "runs/" + rid
