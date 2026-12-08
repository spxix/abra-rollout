"""Ordered allocation and durable, sanitized exception decisions."""

import traceback
from pathlib import Path
from suite import FC, ops, now, read, save, sha


def allocate(
    ids, submitted, graded, held, ready, free, creating, width, *, fc_spacing=False
):
    """Reserve one pilot for every ready, unverified protocol, then fill in order."""
    pending = {
        b: [c for c in order if c not in submitted and c not in held]
        for b, order in ids.items()
    }
    pilots, bulk, blocked = [], [], {}
    for b, order in ids.items():
        if not pending[b]:
            continue
        if b not in ready:
            blocked[b] = "preparation_or_hold"
        elif b in FC and fc_spacing:
            blocked[b] = "fc_spacing"
        elif any(c in graded for c in order):
            bulk.append((b, pending[b]))
        elif any(c in submitted and c not in held for c in order):
            blocked[b] = "pilot"
        else:
            pilots.append((b, pending[b][:1]))
    waves = []
    for b, candidates in pilots + bulk:
        room = max(0, width - creating) if b in FC else len(candidates)
        take = min(len(candidates), room, max(0, free))
        if b in FC and room < len(candidates):
            blocked[b] = "fc_window"
        if take:
            waves.append((b, candidates[:take]))
            free -= take
            if b in FC:
                creating += take
    return waves, blocked


def admission(rows, live, initialized, fc_ids, unknown):
    # Terminal evidence releases inference independently of scoring. A live
    # sandbox and its outer attempt share one reservation.
    busy = {
        c
        for c, row in rows.items()
        if row.get("state") not in ("completed", "failed")
        and not (row.get("state") == "canceled" and row.get("verified_cancellation"))
    } | set(unknown)
    return busy | set(live), (busy & fc_ids) - initialized - set(live)


class Audit:
    def __init__(self, folder):
        self.folder = folder
        self.items = {p.stem: read(p) for p in folder.glob("*.json")}
        self.open = {k: v for k, v in self.items.items() if v["status"] == "open"}

    def record(self, scope, key, stage, exc, **identity):
        token = sha(repr((scope, key, stage, identity.get("run_id"))).encode())[:20]
        if token in self.open:
            return token
        frames = [
            dict(file=Path(f.filename).name, line=f.lineno, function=f.name)
            for f in traceback.extract_tb(exc.__traceback__)[-5:]
        ]
        item = dict(
            token=token,
            scope=scope,
            key=key,
            stage=stage,
            status="open",
            reason=type(exc).__name__,
            frames=frames,
            at=now(),
            **identity,
        )
        self.change(item)
        return token

    def change(self, item):
        token = item["token"]
        save(self.folder / (token + ".json"), item)
        self.items[token] = item
        if item["status"] == "open":
            self.open[token] = item
        else:
            self.open.pop(token, None)
        ops.event("audit", decision=item)

    def close(self, token, status):
        self.change(dict(self.open[token], status=status, at=now()))

    def keys(self, scope, stage=None):
        return {
            v["key"]
            for v in self.open.values()
            if v["scope"] == scope and (stage is None or v["stage"] == stage)
        }

    def resolve(self, scope, key, stage):
        for token, item in list(self.open.items()):
            if (item["scope"], item["key"], item["stage"]) == (scope, key, stage):
                self.close(token, "reconciled")
