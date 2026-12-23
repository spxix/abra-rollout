"""Bind the four sealed releases to case IDs, screening receipts and source batches."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "json-replay"))
from redeliver import *
import batches, series
from training.occ import private, save, line, PIN

V0 = d.old.VERSION
DEST = PRIVATE / "occ"
HIST = [*batches.HISTORY, *(batches.root_for(i) for i in range(1, 6))]


def inputs():
    setup()
    root = private(DEST)
    folder = private(root / "inputs")
    d.original()
    for ver in (V1, V2, V3):
        v.validate_release(ver)
    ref = read(OUT / "parents.json")
    require(file_sha(BASE / "parents.json") == ref["content"])
    prior = read(BASE / "parents.json")["members"]
    changes = read(CHECKS / "effective/replacements.json")
    extra = {
        x["effective"]["case_sha256"]: x["effective"]["ledger"].split("/")[0]
        for x in changes["changes"]
    }
    parts = []
    ids = set()
    for ver in (V1, V2):
        files = prior[ver]
        existing = {}
        for n, (name, group) in enumerate(files.items(), 1):
            batch = HIST[n - 1] if ver == V1 else v.root_for(n)
            if ver == V1:
                index = series.index_path(batch)
                policy = read(d.old.MANIFEST)["batches"][n - 1]["screen"]
            else:
                index = PRIVATE / "effective" / batch.name / "index.json"
                require(file_sha(index) == changes["indexes"][batch.name])
                policy = post.VERSION
                group = group + [r for k in ALL for r in data(k, n)]
            refs = {sha(t["id"].encode()): t for t in read(index)["rows"]}
            for row in group:
                h = row[H]
                value = refs[row["case_sha256"]]
                require(value["item"] == row["item"] and h not in existing)
                if ver == V2:
                    require(
                        row["sample_sha256"] == v.effective.key(value)
                        and row["selected"]
                    )
                batch_id = (
                    extra.get(row["case_sha256"], batch.name)
                    if ver == V2
                    else batch.name
                )
                src = d.source(row)
                existing[h] = dict(
                    source=src,
                    part=name,
                    item=row["item"],
                    name=d.names[row["item"]],
                    category=DOMAIN.get(row["item"], "多模态理解"),
                    question=value["id"],
                    batch=batch_id,
                    policy=policy,
                    stop=row.get("termination", "stop"),
                    compact=row["source"]["compactions"],
                    turns=row["k3"]["assistant_turns"],
                    tool_errors=row["trace"].get("tool_errors", 0),
                )
        require(not ids & existing.keys())
        ids.update(existing)
        for release in [V0, V1] if ver == V1 else [V2]:
            base = d.old.BASE / release
            seen = set()
            byfile = defaultdict(list)
            metas = defaultdict(list)
            if release != V0:
                for l in (base / d.SEGMENTS).open():
                    m = json.loads(l)
                    metas[m["original_id"]].append(m)
            for l in (base / d.old.INDEX).open():
                x = json.loads(l)
                h = x["id"]
                info = existing[h]
                require(x == info["source"] and h not in seen)
                seen.add(h)
                meta = (
                    metas[h]
                    if release != V0
                    else [
                        dict(
                            id=h,
                            original_id=h,
                            segment=0,
                            retained_from=0,
                            target_start=0,
                            target_end=info["turns"],
                        )
                    ]
                )
                require(meta and meta[-1]["target_end"] == info["turns"])
                byfile[info["part"]].append(dict(**info, segments=meta))
            require(seen == existing.keys())
            for name, records in byfile.items():
                p = folder / (release + "-" + name + ".json")
                save(
                    p,
                    dict(
                        version=release,
                        file=str(base / name),
                        sha256=file_sha(base / name),
                        records=records,
                        cloud="Volc-BJ",
                    ),
                )
                parts.append(dict(file=p.name, sha256=file_sha(p), count=len(records)))
            print(
                release,
                len(seen),
                len(
                    set((x["batch"], x["item"], x["policy"]) for x in existing.values())
                ),
                flush=True,
            )
    roster = [json.loads(l) for l in (CHECKS / (V3 + "-tracks.jsonl")).open()]
    require(len(ids) == 14359 and all(x["id"] in ids for x in roster))
    require(
        file_sha(CHECKS / (V3 + "-tracks.jsonl"))
        == read(CHECKS / (V3 + "-mix.json"))["track_index"]
    )
    save(
        folder / "manifest.json",
        dict(
            parts=parts,
            unique=len(ids),
            prior_mix=dict(
                version=V3,
                rows=len(roster),
                index=file_sha(CHECKS / (V3 + "-tracks.jsonl")),
            ),
            pin=PIN,
        ),
    )


def tool_flags():
    """Read boolean errors and compact positions only, bound to archived event hashes."""
    import shlex, gzip, base64, zipfile, io
    from concurrent.futures import ThreadPoolExecutor, as_completed

    setup()
    folder = private(DEST / "events")
    prior = read(BASE / "parents.json")["members"]
    boot = (
        d.old.REMOTE.split("    project =")[0]
        + """
    records=json.loads(gzip.decompress(sys.stdin.buffer.read()))
    out={}
    for h,src in records.items():
        rows,_=reader.source_rows(src)
        ms,tools,t=reader.project(rows)
        reader.check(reader.fingerprint([ms,tools])==h)
        flags=[]
        cuts=[]
        cursor=len(next(r['data']['messages'] for r in rows if r.get('customType')=='abra.context'))
        responded=False
        for r in rows:
            msg=r.get('message') or {}
            if r['type']=='compaction': cuts.append(cursor)
            role=msg.get('role')
            if role=='toolResult': flags.append(bool(msg.get('isError')))
            if role=='assistant': responded=True
            if role in ('assistant','toolResult') or (role=='user' and responded): cursor+=1
        reader.check(len(ms)==cursor and len(cuts)==src['compactions'])
        out[h]=[flags,cuts]
    sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""
    )
    buf = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(base64.b64decode(d.bundle()))) as z,
        zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out,
    ):
        for filename in ["reader.py", "joined.py"]:
            out.writestr(filename, z.read(filename))
    code = base64.b64encode(buf.getvalue()) + b"\n"

    def work(key, group):
        path = folder / (key + ".json")
        if not path.exists():
            cmd = "umask 077; nice -n 10 python3 -B -c " + shlex.quote(boot)
            buffer = analysis_host.ssh(cmd, code + gzip.compress(encoded(group)))
            vals = json.loads(gzip.decompress(buffer))
            require(vals.keys() == group.keys())
            save(path, vals)
        return read(path)

    allflags = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = []
        for ver, files in prior.items():
            for n, (name, group) in enumerate(files.items(), 1):
                if ver == V2:
                    group = group + [r for k in ALL for r in data(k, n)]
                needed = {
                    r[H]: r["source"]
                    for r in group
                    if r["source"]["compactions"] or r["trace"].get("tool_errors")
                }
                futures.append(pool.submit(work, ver + "-" + name, needed))
        for f in as_completed(futures):
            allflags.update(f.result())
            print("verified event metadata", len(allflags), flush=True)
    save(DEST / "events.json", allflags)


def approvals():
    from training.occ import upstream, sha as filehash
    from training.occ.ingest import tracks, validate_rows
    import os

    findings = read(DEST / "findings.json")
    require(
        findings["audit"]
        == "843ea30f0db9d9ee439fe78372816e9c9fbbf908d87acff64c28b6e011b40f7c"
    )
    require(
        findings["review"]
        == "1eb257aa1d94d977d1d20875bde34ec52b5880a41818eaab55325e0462c72059"
    )
    sources = {}
    for b in (
        HIST
        + [v.root_for(i) for i in range(1, 11)]
        + [d.HERE / k for k in ["t29-b11-mix", "t29-b11-swe", "t29-b06-fill"]]
    ):
        provider = read(b / "experiment.json")["config"]["teachers"]["gemini"][
            "provider"
        ]
        sources[b.name] = provider
    require(len(set(sha(encoded(x)) for x in sources.values())) == 1)
    raw = {}
    approved = {}
    for entry in read(DEST / "inputs/manifest.json")["parts"]:
        f = entry["file"]
        spec = read(DEST / "inputs" / f)
        receipt = read(DEST / "stage" / f)
        version = spec["version"]
        # Verify every rejected field existed in the sealed messages, before conversion.
        for t, (meta, whole, tools, rows) in zip(
            receipt["tracks"], tracks(spec), strict=True
        ):
            raw[t["id"]] = meta["source"]["agenticfs_path"]
            require(meta["batch"] in sources)
            if not t["errors"]:
                continue
            require(
                all(
                    k
                    in {
                        "conversation_not_ending_on_assistant",
                        "handwritten_image_placeholder_in_text",
                        "handwritten_image_placeholder_in_reasoning",
                        "thinking_tag_in_assistant_content",
                    }
                    for k in t["errors"]
                )
            )
            if "conversation_not_ending_on_assistant" in t["errors"]:
                require(
                    len(rows) > 1
                    and meta["compact"]
                    and rows[0]["messages"][-1]["role"] == "tool"
                )
            else:
                require(len(rows) == 1)
                original = dict(rows[0], messages=whole, tools=tools)
                original_errors = validate_rows(line(original))["errors"]
                require(
                    all(original_errors.get(k) == n for k, n in t["errors"].items())
                )
            approved.setdefault(version, {})[t["id"]] = t["errors"]
    require(len(raw) == findings["unique"])
    from training.occ.verdict import binding
    target = d.old.BASE.parent
    save(
        DEST / "release.json",
        dict(
            root=str(target),
            model=next(iter(sources.values())),
            raw="阿里云上海 eval-pre: " + os.path.commonpath(list(raw.values())),
            history_only=[V0],
            finding_sha256=filehash(DEST / "findings.json"),
            **binding(DEST),
            source_errors=approved,
            review="Source validation failures reconciled to the sealed originals and Compact boundaries. All flagged originals bound to the final Judge review.",
            staging={
                e["file"]: filehash(DEST / "stage" / e["file"])
                for e in read(DEST / "inputs/manifest.json")["parts"]
            },
        ),
    )
    print("confirmed raw exclusions", {k: len(z) for k, z in approved.items()})


if __name__ == "__main__":
    try:
        {"events": tool_flags, "inputs": inputs, "approve": approvals}[sys.argv[1]]()
    except Exception as exc:
        failure(exc)
        sys.exit(1)
