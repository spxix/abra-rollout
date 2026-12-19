"""In-memory Compact split, testing target conservation against the 1214 reference."""

import json


def repair(row):
    import reader
    from delivery import rendered

    e, _ = reader.source_rows(row["source"])
    ms, tools, _trace = reader.project(e)
    assert reader.fingerprint([ms, tools]) == row["id"]
    (cut,) = [i for i, x in enumerate(e) if x["type"] == "compaction"]
    first = next(
        i for i, x in enumerate(e) if x.get("id") == e[cut]["firstKeptEntryId"]
    )
    a = [i for i, x in enumerate(e) if x.get("message", {}).get("role") == "assistant"]
    at = sum(j < cut for j in a)
    if len(a) == at:
        return {"id": row["id"], "after": 0}
    removed = sum(j < first for j in a)
    ctx = next(x["data"] for x in e[cut:] if x.get("customType") == "abra.context")
    req = next(x["data"] for x in e[cut:] if x.get("customType") == "abra.request")
    assert ctx["hash"] == req["context"] and len(req["replay"]) == at - removed
    assert ctx["tools"] == tools and len(ctx["messages"]) == 2
    # Only an intact assistant group can be copied after the new user summary.
    start = next(
        i
        for i in range(first, len(e))
        if e[i].get("message", {}).get("role") in ("assistant", "toolResult")
    )
    assert start == a[removed]
    ids = [i for i, x in enumerate(ms) if x["role"] == "assistant"]
    assert len(ids) == len(a) and 0 < removed <= at
    after = ctx["messages"] + ms[ids[removed] :]
    mask_turns = at - removed

    def project(msg, skip):
        seq, spans, images, fail, extra = rendered(msg, tools)
        assert not (fail or extra or images)
        return (
            seq,
            [seq[lo:hi] for lo, mid, hi in spans[skip:]],
            spans[skip][0],
            spans[skip:],
        )

    seq, orig, _, spans = project(ms, 0)
    # Keep the original prefix including the previous tool returns, before Assistant + Think.
    size = len(seq)
    p = spans[at][0] - 2
    assert seq[p : p + 2] == [128804, 128821] and spans[at - 1][2] <= p
    prev = [seq[lo:hi] for lo, _, hi in spans[:at]]
    suffix, nxt, start, new = project(after, mask_turns)
    q = len(suffix)
    assert len(prev) + mask_turns + len(nxt) > len(
        orig
    )  # unmasked replay duplicates targets
    assert prev + nxt == orig and max(p, q) <= 400000
    return {
        "id": row["id"],
        "after": len(nxt),
        "old": size,
        "cut": at,
        "kept": mask_turns,
        "pre_size": p,
        "prefix_ids_sha256": reader.fingerprint(seq[:p]),
        "suffix_ids_sha256": reader.fingerprint(suffix),
        "post_size": q,
        "old_position": spans[at][0],
        "new_position": start,
        "supervised": sum(map(len, nxt)),
        "rescued": sum(len(x) for x, s in zip(nxt, spans[at:]) if s[0] >= 400000),
        "suffix_spans_sha256": reader.fingerprint(new),
        "targets_sha256": reader.fingerprint([t for seg in orig for t in seg]),
    }


def run(payload):
    return [repair(r) for r in json.loads(payload)]


if __name__ == "__main__":
    from audit import CACHE, remote, sources

    rows = [r for r in sources() if r["source"]["compactions"]]
    assert len(rows) == 11
    (CACHE / "repair.json").write_text(json.dumps(remote(rows, "repair")))
