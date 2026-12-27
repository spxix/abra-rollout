"""Task-33 audited OCC capture wrapper.

Excludes only the 3 verified trajectories in checks/capture-integrity-audit.json
where the student model called an undeclared tool name (failing segments.validate_pairing),
while preserving all upstream checks in general-rollout/training/occ/capture.py unmodified.
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import batched
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
sys.path.insert(0, str(BASE / "general-rollout"))

import yaml
from backends import analysis_host
from core.files import encoded
from core.prepare import PRIVATE
from training.occ import PIN, ROOT, check, line, private, read, save, sha
from training.occ import capture as occ_capture
from training.occ.assets import DEFAULT
from training.occ.verdict import budget
from training.reader import digest, fingerprint


def load_exclusions():
    audit_path = HERE / "checks/capture-integrity-audit.json"
    rows = json.loads(audit_path.read_text())
    check(len(rows) == 3)
    excluded = {}
    for row in rows:
        extra = row["extra"]
        check(bool(extra.get("unknown_tools")) and extra.get("bad_args") == 0)
        excluded[row["h"]] = row
    return excluded


def audited_batch(spec, folder, root, excluded_by_h):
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

    # Filter ONLY verified undeclared-tool exclusions AFTER full provenance verification.
    kept_records = []
    skipped = []
    for r in records:
        h = r["projection_sha256"]
        if h in excluded_by_h:
            ex = excluded_by_h[h]
            check(ex["batch"] == root.name and ex["item"] == r["item"] and ex["sample_sha256"] == r["sample_sha256"])
            views.pop(h)
            skipped.append(h)
            continue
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
        kept_records.append(r)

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
                    rows, occ_capture.remote(refs), strict=True
                ):
                    check(
                        h == r["projection_sha256"]
                        and len(cuts) == r["source"]["compactions"]
                    )
                    label = spec["items"][r["item"]]
                    seq = []
                    for i, (ms, lo, start, end) in enumerate(parts):
                        rid = fingerprint([ms, tools])
                        seq.append(
                            {
                                "id": rid,
                                "original_id": h,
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
                                    "tools": tools,
                                }
                            )
                        )
                    events[h] = [flags, cuts]
                    meta.append(
                        {
                            "source": {"id": h},
                            "item": r["item"],
                            "name": label["name"],
                            "category": label["category"],
                            "question": cases[r["case_sha256"]]["id"],
                            "batch": root.name,
                            "policy": policy,
                            "stop": r["termination"],
                            "compact": len(cuts),
                            "turns": r["k3"]["assistant_turns"],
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

    return list(enumerate(batched(kept_records, 32))), group, views, skipped


def main():
    work = Path(sys.argv[1]).resolve()
    config = Path(sys.argv[2]).resolve()
    workers = int(sys.argv[3]) if len(sys.argv) > 3 else 6
    excluded = load_exclusions()

    spec = yaml.safe_load(config.read_bytes())
    spec.setdefault("root", str(DEFAULT))
    folder = private(work / "inputs")
    jobs = []
    events = {}
    gaming = {}
    actually_skipped = []

    for name in spec["campaigns"]:
        path = Path(name)
        path = path if path.is_absolute() else ROOT / path
        cfg = read(path / "experiment.json")["config"]
        (provider,) = cfg["teachers"].values()
        spec.setdefault("model", provider["provider"])
        work_items, process, views, skipped = audited_batch(spec, folder, path, excluded)
        actually_skipped.extend(skipped)
        check(not gaming.keys() & views.keys())
        gaming.update(views)
        with ThreadPoolExecutor(workers) as pool:
            for job, flags in pool.map(process, work_items):
                check(not events.keys() & flags.keys())
                jobs.append(job)
                events.update(flags)
        print(f"captured {path.name}: {sum(len(rows) for _, rows in work_items)} rows (skipped {len(skipped)})", flush=True)

    check(set(actually_skipped) == set(excluded))
    check(events and sum(job["count"] for job in jobs) == len(events) == 12256)
    check(gaming.keys() == events.keys())
    save(work / "game-views.json", gaming)
    save(work / "events.json", events)
    save(folder / "manifest.json", {"pin": PIN, "parts": jobs, "unique": len(events)})
    save(work / "config.json", spec)
    print(f"accepted originals {len(events)} (excluded undeclared_tool_name: {len(actually_skipped)})", flush=True)


if __name__ == "__main__":
    main()
