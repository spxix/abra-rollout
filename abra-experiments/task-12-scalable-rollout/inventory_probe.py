"""Read-only inventory capability probe. Persist counts and hashes only."""

import collections, datetime, hashlib, http.client, json, os, time, urllib.parse
from pathlib import Path


def probe():
    session = json.loads(
        (
            Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))
            / "spx-lab-orchestrator/session.json"
        ).read_bytes()
    )
    host = "eval-pre.simplexfoundry.com"
    if session["baseUrl"].rstrip("/") != "https://" + host:
        raise ValueError("environment")
    c = http.client.HTTPSConnection(host, timeout=30)

    def get(path):
        c.request("GET", path, headers={"Cookie": session["cookie"]})
        r = c.getresponse()
        data = r.read()
        return r.status, json.loads(data) if r.status == 200 and "json" in r.getheader(
            "Content-Type", ""
        ) else {}

    base = "/api/lab/runs"
    status, who = get("/api/v1/auth/me")
    if status != 200 or who.get("email") != "rollout-01@pre.internal.simplex.co":
        raise ValueError("identity")
    out = {
        "http": {
            q: get(base + q)[0]
            for q in (
                "?status=RUNNING",
                "?state=running",
                "?active=true",
                "?limit=1",
                "?filter=active",
                "?running=true",
                "/active",
                "?statuses=RUNNING",
                "?nonTerminal=true",
            )
        },
        "scans": [],
    }
    for _ in range(2):
        start = time.monotonic()
        pages = 0
        boundaries = []
        seen = set()
        rows = []
        path = base
        while True:
            code, d = get(path)
            if code != 200:
                raise ValueError("inventory unavailable")
            pages += 1
            if rows:
                boundaries.append(len(rows))
            rows.extend((r["runId"], r["startedAt"], r["status"]) for r in d["runs"])
            cursor = d.get("cursor")
            if not cursor:
                break
            if cursor in seen:
                raise ValueError("cursor repeated")
            seen.add(cursor)
            path = base + "?" + urllib.parse.urlencode({"cursor": cursor})
        times = [
            datetime.datetime.fromisoformat(t.replace("Z", "+00:00"))
            for _, t, _ in rows
        ]
        out["scans"].append(
            dict(
                observed_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                pages=pages,
                seconds=time.monotonic() - start,
                rows=len(rows),
                unique=len(set(r[0] for r in rows)),
                states=collections.Counter(r[2] for r in rows),
                later_than_first_page=sum(t > max(times[:50]) for t in times[50:]),
                overlapping_boundaries=sum(
                    max(times[i:]) > min(times[:i]) for i in boundaries
                ),
                ties=len(times) - len(set(times)),
                inversions=sum(a < b for a, b in zip(times, times[1:])),
                sha256=hashlib.sha256(json.dumps(rows).encode()).hexdigest(),
            )
        )
    c.close()
    return out


if __name__ == "__main__":
    try:
        print(json.dumps(probe(), indent=2))
    except Exception as e:
        raise SystemExit(type(e).__name__) from None
