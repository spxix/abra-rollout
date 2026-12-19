"""Detect prompt-only overlap with existing evaluations without returning source text."""

import base64
import json
import unicodedata
from collections import Counter, defaultdict
from hashlib import sha256


def user(messages):
    texts = []
    images = []
    for m in messages:
        if m["role"] != "user":
            continue
        blocks = m["content"]
        for b in [blocks] if isinstance(blocks, str) else blocks:
            if isinstance(b, str):
                texts.append(b)
            elif b["type"] == "text":
                texts.append(b["text"])
            else:
                assert b["type"] == "image_url"
                header, raw = b["image_url"]["url"].split(",", 1)
                assert header.endswith(";base64")
                images.append(sha256(base64.b64decode(raw, validate=True)).hexdigest())
    s = " ".join(unicodedata.normalize("NFKC", " ".join(texts)).casefold().split())
    assert s or images
    return s, images


def digest(s):
    return sha256(s.encode()).hexdigest()


def windows(s, step):
    return (digest(s[i : i + 128]) for i in range(0, len(s) - 127, step))


def run(payload):
    from concurrent.futures import ThreadPoolExecutor

    from traces import load

    root, rows = json.loads(payload)
    assert root.startswith("/mnt/agenticfs/eval-pre/") and root.endswith("/sessions")

    def inspect(r):
        events, _, _ = load(root, r)
        c = next(z["data"] for z in events if z.get("customType") == "abra.context")
        assert c["hash"] == r["request_context"]
        s, imgs = user(c["messages"])
        return [
            r["key"],
            digest(s) if s else None,
            imgs,
            list(windows(s, 64)),
        ]

    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(inspect, rows))


def collect():
    from audit import CACHE, remote
    from evidence import by_lane

    lanes = by_lane(["kd", "genv1"])
    rows = list(lanes["kd"].values())
    assert len(rows) == 2679 and all(
        r["request_context"] == lanes["genv1"][r["key"]]["request_context"]
        for r in rows
    )
    out = []
    for i in range(0, len(rows), 150):
        batch = rows[i : i + 150]
        value = remote(batch, mode="overlap")
        assert [r["key"] for r in batch] == [a[0] for a in value]
        out.extend(value)
        print(len(out), flush=True)
    (CACHE / "anchors.json").write_text(json.dumps(out, separators=(",", ":")))


def compare():
    from audit import CACHE
    from corpus import records
    from evidence import by_lane, read

    cases = by_lane(["kd"])["kd"]
    data = read(CACHE / "anchors.json")
    assert len(data) == len(cases) == 2679 and set(cases) == {r[0] for r in data}
    texts = defaultdict(set)
    imgs = defaultdict(set)
    anchors = defaultdict(set)
    for k, t, images, seq in data:
        if t:
            texts[t].add(k)
        for h in images:
            imgs[h].add(k)
        for h in seq:
            anchors[h].add(k)
    events = []
    train = Counter()
    for _, _, r, ms, _ in records():
        s, images = user(ms)
        train.update(rows=1, chars=len(s), eligible=len(s) >= 128, images=len(images))
        matches = defaultdict(Counter)
        for k in texts.get(digest(s), []):
            matches[k]["full"] += 1
        for h in images:
            for k in imgs.get(h, []):
                matches[k]["image"] += 1
        found = set()
        for h in windows(s, 1):
            if h in anchors:
                found.add(h)
        for h in sorted(found):
            for k in anchors[h]:
                matches[k]["shared"] += 1
                matches[k]["rare"] += len(anchors[h]) == 1
        for k, y in sorted(matches.items()):
            events.append([r["item"], cases[k]["unit"], r["projection_sha256"], k, y])
    assert train["rows"] == 7146
    pairs = Counter((a, b) for a, b, *_ in events)
    result = {
        "train": train,
        "eval": len(data),
        "eligible": sum(bool(r[-1]) for r in data),
        "eval_images": sum(len(r[2]) for r in data),
        "pairs": len(events),
        "by_domain": [[a, b, n] for (a, b), n in sorted(pairs.items())],
        "training_rows": len({r[2] for r in events}),
        "eval_rows": len({r[3] for r in events}),
        "hits": {
            m: sum(row[-1][m] > 0 for row in events)
            for m in ("full", "image", "rare", "shared")
        },
        "max_shared": max((r[-1]["shared"] for r in events), default=0),
        "max_rare": max((r[-1]["rare"] for r in events), default=0),
    }
    (CACHE / "overlap.json").write_text(json.dumps(result))


if __name__ == "__main__":
    collect()
    compare()
