"""Read verified training indexes and project archived conversations on their owner host."""

import base64
import gzip
import io
import json
import shlex
import zipfile
from concurrent.futures import ThreadPoolExecutor
from itertools import batched
from pathlib import Path

from backends import analysis_host
from core.files import encoded
from core.prepare import PRIVATE

import training
from training.reader import digest, fingerprint

from . import PIN, ROOT, check, line, private, read, save, sha
from .naming import SOURCES

BOOT = """
import base64, gzip, io, json, sys, tempfile, zipfile
with tempfile.TemporaryDirectory() as folder:
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(sys.stdin.buffer.readline()))) as z:
        z.extractall(folder)
    sys.path.insert(0,folder)
    import reader,segments
    result=[]
    for h,src in json.loads(gzip.decompress(sys.stdin.buffer.read())):
        rows,_=reader.source_rows(src)
        ms,tools,trace=reader.project(rows)
        reader.check(not any(trace[k] for k in ('unpaired','redacted','thinking_mismatch')))
        reader.check(reader.fingerprint([ms,tools])==h)
        parts,_=segments.split(rows,ms,tools,trace)
        flags,cuts=[],[]
        pos=len(next(r['data']['messages'] for r in rows if r.get('customType')=='abra.context'))
        replied=False
        for event in rows:
            msg=event.get("message") or {}
            if event['type']=='compaction':cuts.append(pos)
            role=msg.get('role')
            if role=='toolResult':flags.append(bool(msg.get('isError')))
            if role=='assistant':replied=True
            if role in ('assistant','toolResult') or (role=='user' and replied):pos+=1
        reader.check(pos==len(ms))
        result.append([h,tools,parts,flags,cuts])
    sys.stdout.buffer.write(gzip.compress(json.dumps(result,ensure_ascii=False,separators=(',',':')).encode(),compresslevel=2))
"""


def remote(group):
    buf = io.BytesIO(base64.b64decode(training.bundle(screen=True)))
    with zipfile.ZipFile(buf, "a") as archive:
        archive.write(training.HERE / "segments.py", "segments.py")
    payload = base64.b64encode(buf.getvalue()) + b"\n" + gzip.compress(line(group))
    return json.loads(
        gzip.decompress(
            analysis_host.ssh("umask 077; python3 -B -c " + shlex.quote(BOOT), payload)
        )
    )


def batch(spec, folder, root):
    experiment = read(root / "experiment.json")
    check(sha(root / "experiment.json") == read(root / "experiment.sha256"))
    providers = [t["provider"] for t in experiment["config"]["teachers"].values()]
    check(len(providers) == 1 and providers[0] == spec["model"])
    source = PRIVATE / "campaigns" / root.name / "index.json"
    check(sha(source) == experiment["config"]["index_sha256"])
    cases = {digest(r["id"].encode()): r for r in read(source)["rows"]}
    info = read(root / "training.json")
    policy = info["post_rollout"]["version"]
    report = root / "post-rollout" / policy / "report.json"
    check(sha(report) == info["post_rollout"]["report_sha256"])
    path = PRIVATE / "experiments" / root.name / "exports" / info["file"]
    check(
        path.name == "training-" + info["sha256"] + ".jsonl"
        and sha(path) == info["sha256"]
    )
    with path.open("rb") as f:
        records = list(map(json.loads, f))
    verdict = read(report)
    decisions = report.with_name("decisions.json")
    check(sha(decisions) == verdict["decisions_sha256"])
    from .verdict import budget

    evidence = read(decisions)
    views = {}
    for decision in evidence:
        budget(decision["votes"], 0)
        if decision["action"] == "KEEP":
            views[decision["projection_sha256"]] = sorted(decision["votes"])
    selected = [
        (d["sample_sha256"], d["projection_sha256"])
        for d in evidence
        if d["action"] == "KEEP"
    ]
    check(len(records) == info["rows"] == verdict["kept"])
    check([(r["sample_sha256"], r["projection_sha256"]) for r in records] == selected)
    for r in records:
        check(
            r["selected"]
            and r["complete"]
            and r["replay_verified"]
            and r["archive_verified"]
        )
        check(
            r["teacher"]["model"] == spec["model"]["model"]
            and r["teacher"]["service"] == spec["model"]["service"]
        )
        check(digest(encoded(r["source"])) == r["source_sha256"])
        check(cases[r["case_sha256"]]["item"] == r["item"])
    analysis_host.configure(read(root / "runtime.json"))

    def group(task):
        n, rows = task
        file = folder / f"{root.name}-{n:05d}.json"
        raw = file.with_suffix(".jsonl")
        refs = [(r["projection_sha256"], r["source"]) for r in rows]
        signature = digest(encoded([spec, info, refs]))
        if not file.exists():
            meta = []
            events = {}
            tmp = raw.with_suffix(".partial")
            with tmp.open("wb") as stream:
                for r, (h, tools, parts, flags, cuts) in zip(
                    rows, remote(refs), strict=True
                ):
                    check(
                        h == r["projection_sha256"]
                        and len(cuts) == r["source"]["compactions"]
                    )
                    label = spec["items"][r["item"]]
                    # Verify the original collection key above and only rename the release item.
                    item = label.get("source_key", r["item"])
                    if "source_key" in label:
                        check(SOURCES[item]["name"] == label["name"])
                    seq = []
                    for i, (ms, lo, start, end, *override) in enumerate(parts):
                        offered = override[0] if override else tools
                        rid = fingerprint([ms, offered])
                        seq.append(
                            {
                                "id": rid,
                                "original_id": h,
                                **({"tools_changed": True} if override else {}),
                                "segment": i,
                                "retained_from": lo,
                                "target_start": start,
                                "target_end": end,
                            }
                        )
                        stream.write(
                            line(
                                {
                                    "id": rid,
                                    "dataset": label["name"],
                                    "messages": ms,
                                    "tools": offered,
                                }
                            )
                        )
                    events[h] = [flags, cuts]
                    meta.append(
                        {
                            "source": {"id": h},
                            "item": item,
                            "name": label["name"],
                            "category": label["category"],
                            "question": cases[r["case_sha256"]]["id"],
                            "batch": root.name,
                            "policy": policy,
                            "stop": r["termination"],
                            "compact": len(cuts),
                            "turns": training.counts(r)["assistant_turns"],
                            "tool_errors": sum(flags),
                            "segments": seq,
                        }
                    )
            tmp.replace(raw)
            save(
                file,
                {
                    "signature": signature,
                    "version": spec["version"],
                    "file": str(raw),
                    "sha256": sha(raw),
                    "records": meta,
                    "events": events,
                },
            )
        cached = read(file)
        check(cached["signature"] == signature and sha(raw) == cached["sha256"])
        return {"file": file.name, "sha256": sha(file), "count": len(rows)}, cached[
            "events"
        ]

    return list(enumerate(batched(records, 32))), group, views


def run(root, config, workers):
    import yaml

    from .assets import DEFAULT

    spec = yaml.safe_load(config.read_bytes())
    spec.setdefault("root", str(DEFAULT))
    folder = private(root / "inputs")
    jobs = []
    events = {}
    gaming = {}
    for name in spec["campaigns"]:
        path = Path(name)
        path = path if path.is_absolute() else ROOT / path
        cfg = read(path / "experiment.json")["config"]
        (provider,) = cfg["teachers"].values()
        spec.setdefault("model", provider["provider"])
        work, process, views = batch(spec, folder, path)
        check(not gaming.keys() & views.keys())
        gaming.update(views)
        with ThreadPoolExecutor(workers) as pool:
            for job, flags in pool.map(process, work):
                check(not events.keys() & flags.keys())
                jobs.append(job)
                events.update(flags)
    check(events and sum(job["count"] for job in jobs) == len(events))
    check(gaming.keys() == events.keys())
    save(root / "game-views.json", gaming)
    save(root / "events.json", events)
    save(folder / "manifest.json", {"pin": PIN, "parts": jobs, "unique": len(events)})
    save(root / "config.json", spec)
    print("accepted originals", len(events))


def prepare_review(root, experiment=None, workers=128, offline=False):
    from training.post_rollout import policy

    from . import verdict
    from .review import examine

    native = (root / "config.json").exists()
    if native:
        spec = read(root / "config.json")
        files = [ROOT / entry / "experiment.json" for entry in spec["campaigns"]]
    else:
        check(experiment is not None)
        files = [experiment]
    profiles = [policy(read(f)["config"]["judge"])["judge"] for f in files]
    check(profiles and all(p == profiles[0] for p in profiles))
    if not (root / "findings.json").exists():
        examine(root)
    verdict.run(root, profiles[0], workers, offline)
    if not native:
        return
    errors = {}
    staging = {}
    for entry in read(root / "inputs/manifest.json")["parts"]:
        f = root / "stage" / entry["file"]
        staging[f.name] = sha(f)
        errors.update({x["id"]: x["errors"] for x in read(f)["tracks"] if x["errors"]})
    cfg = {
        "root": spec["root"],
        "model": spec["model"],
        "raw": spec["raw"],
        "finding_sha256": sha(root / "findings.json"),
        **verdict.binding(root),
        "source_errors": {spec["version"]: errors} if errors else {},
        "review": "Verified upstream audit and original-level Judge decisions.",
        "staging": staging,
    }
    if errors:
        # An unclassified validator failure might be a conversion bug. Refuse a silent mass drop.
        save(root / "release.pending.json", cfg)
        if not (root / "release.json").exists():
            raise ValueError("reconcile OCC source errors")
        check(read(root / "release.json") == cfg)
    else:
        save(root / "release.json", cfg)
