"""Sealed Native V1 (2026-12-27-v1) audited OCC capture wrapper.

Combines:
- All 11,912 already-OCC-verified R1-R4 tracks from t33-b01..t33-b07 (reusing SHA-verified
  cached projections from occ/inputs to avoid redundant SSH), strictly excluding the 347
  R1-R4 tracks that were rejected/unresolved in the preliminary OCC audit and re-rolled in t33-ext.
- All 579 structurally clean R5-R8 tracks from t33-ext-r01..r04 (excluding only the 23 verified
  mid-stream SSE error-turn rows in checks/capture-integrity-audit-ext.json).

Verifies 100% strict disjointness on both projection_sha256 and (item, question_id).
All downstream stages (ingest, review, measure, release, mix, verify, extract-recipe) run
100% unmodified general-rollout/occ.
"""

import json
import shutil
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

OLD_WORK = BASE / ".data/processed/task-33-deepseek-1214-v3-native-rollout/occ"


def load_r14_kept_ids():
    """Return exact set of 11,912 (projection_sha256, item, question) released in preliminary v1.0."""
    kept = {}
    sample = OLD_WORK / "mixtures/2026-12-25-v1.0/sample.jsonl"
    for raw in sample.read_bytes().splitlines():
        if not raw.strip():
            continue
        r = json.loads(raw)
        kept[r["id"]] = (r["item"], r["question"])
    check(len(kept) == 11912)
    return kept


def load_ext_exclusions():
    audit_path = HERE / "checks/capture-integrity-audit-ext.json"
    rows = json.loads(audit_path.read_text())
    check(len(rows) == 23)
    excluded = {}
    for row in rows:
        check(row["batch"] == "t33-ext-r02" and "zip() argument 2 is longer than argument 1" in row["reason"])
        excluded[row["h"]] = row
    return excluded


def load_old_cached_projections():
    """Load verified cached projections from OLD_WORK/inputs for instant reuse of the 11,912 R1-R4 tracks."""
    manifest = read(OLD_WORK / "inputs/manifest.json")
    old_events = read(OLD_WORK / "events.json")
    old_gaming = read(OLD_WORK / "game-views.json")
    proj_map = {}  # h -> (meta_record, [raw_jsonl_lines])
    for part in manifest["parts"]:
        pjson = OLD_WORK / "inputs" / part["file"]
        check(sha(pjson) == part["sha256"])
        spec = read(pjson)
        pjsonl = Path(spec["file"])
        check(sha(pjsonl) == spec["sha256"])
        with pjsonl.open("rb") as fp:
            lines = fp.read().splitlines(keepends=True)
        it = iter(lines)
        for rec in spec["records"]:
            nseg = len(rec["segments"])
            seg_lines = [next(it) for _ in range(nseg)]
            h = rec["source"]["id"]
            proj_map[h] = (rec, seg_lines)
        check(next(it, None) is None)
    return proj_map, old_events, old_gaming


def capture_r14_from_cache(spec, folder, root, kept_ids, proj_map, old_events, old_gaming):
    experiment = read(root / "experiment.json")
    check(sha(root / "experiment.json") == read(root / "experiment.sha256"))
    providers = [t["provider"] for t in experiment["config"]["teachers"].values()]
    check(len(providers) == 1 and providers[0] == spec["model"])
    info = read(root / "training.json")
    policy = info["post_rollout"]["version"]
    path = PRIVATE / "experiments" / root.name / "exports" / info["file"]
    check(path.name == "training-" + info["sha256"] + ".jsonl" and sha(path) == info["sha256"])
    with path.open("rb") as f:
        records = list(map(json.loads, f))

    kept_records = [r for r in records if r["projection_sha256"] in kept_ids]
    jobs = []
    events = {}
    views = {}
    qkeys = set()
    for n, chunk in enumerate(batched(kept_records, 32)):
        file = folder / f"{root.name}-{n:05d}.json"
        raw = file.with_suffix(".jsonl")
        refs = [(r["projection_sha256"], r["source"]) for r in chunk]
        signature = digest(encoded([spec, info, refs]))
        meta = []
        ev = {}
        tmp = raw.with_suffix(".partial")
        with tmp.open("wb") as stream:
            for r in chunk:
                h = r["projection_sha256"]
                rec_old, seg_lines = proj_map[h]
                item, qid = kept_ids[h]
                check(rec_old["item"] == r["item"] == item and rec_old["question"] == qid and rec_old["batch"] == root.name)
                for sl in seg_lines:
                    stream.write(sl)
                meta.append(rec_old)
                ev[h] = old_events[h]
                views[h] = old_gaming[h]
                qkeys.add((item, qid))
        tmp.replace(raw)
        save(
            file,
            {
                "signature": signature,
                "version": spec["version"],
                "file": str(raw),
                "sha256": sha(raw),
                "records": meta,
                "events": ev,
            },
        )
        jobs.append({"file": file.name, "sha256": sha(file), "count": len(chunk)})
        events.update(ev)
    return jobs, events, views, qkeys


def capture_ext_campaign(spec, folder, root, excluded_by_h, workers):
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
    check(path.name == "training-" + info["sha256"] + ".jsonl" and sha(path) == info["sha256"])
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
    selected = [(d["sample_sha256"], d["projection_sha256"]) for d in evidence if d["action"] == "KEEP"]
    check(len(records) == info["rows"] == verdict["kept"])
    check([(r["sample_sha256"], r["projection_sha256"]) for r in records] == selected)

    kept_records = []
    skipped = []
    qkeys = set()
    for r in records:
        h = r["projection_sha256"]
        if h in excluded_by_h:
            ex = excluded_by_h[h]
            check(ex["batch"] == root.name and ex["item"] == r["item"] and ex["sample_sha256"] == r["sample_sha256"])
            views.pop(h)
            skipped.append(h)
            continue
        check(r["selected"] and r["complete"] and r["replay_verified"] and r["archive_verified"])
        check(r["teacher"]["model"] == spec["model"]["model"] and r["teacher"]["service"] == spec["model"]["service"])
        check(digest(encoded(r["source"])) == r["source_sha256"])
        check(cases[r["case_sha256"]]["item"] == r["item"])
        qkeys.add((r["item"], cases[r["case_sha256"]]["id"]))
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
            ev = {}
            tmp = raw.with_suffix(".partial")
            with tmp.open("wb") as stream:
                for r, (h, tools, parts, flags, cuts) in zip(rows, occ_capture.remote(refs), strict=True):
                    check(h == r["projection_sha256"] and len(cuts) == r["source"]["compactions"])
                    label = spec["items"][r["item"]]
                    seq = []
                    for i, (ms, lo, start, end) in enumerate(parts):
                        rid = fingerprint([ms, tools])
                        seq.append({
                            "id": rid,
                            "original_id": h,
                            "segment": i,
                            "retained_from": lo,
                            "target_start": start,
                            "target_end": end,
                        })
                        stream.write(line({"id": rid, "dataset": label["name"], "messages": ms, "tools": tools}))
                    ev[h] = [flags, cuts]
                    meta.append({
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
                    })
            tmp.replace(raw)
            save(file, {
                "signature": signature,
                "version": spec["version"],
                "file": str(raw),
                "sha256": sha(raw),
                "records": meta,
                "events": ev,
            })
        cached = read(file)
        check(cached["signature"] == signature and sha(raw) == cached["sha256"])
        return {"file": file.name, "sha256": sha(file), "count": len(rows)}, cached["events"]

    jobs = []
    events = {}
    with ThreadPoolExecutor(workers) as pool:
        for job, flags in pool.map(group, enumerate(batched(kept_records, 32))):
            check(not events.keys() & flags.keys())
            jobs.append(job)
            events.update(flags)
    return jobs, events, views, qkeys, skipped


def main():
    work = Path(sys.argv[1]).resolve()
    config = Path(sys.argv[2]).resolve()
    workers = int(sys.argv[3]) if len(sys.argv) > 3 else 6

    kept_ids = load_r14_kept_ids()
    ext_excluded = load_ext_exclusions()
    proj_map, old_events, old_gaming = load_old_cached_projections()

    spec = yaml.safe_load(config.read_bytes())
    spec.setdefault("root", str(DEFAULT))
    folder = private(work / "inputs")

    # Seed verified judge review cache from OLD_WORK so the 11,912 already-reviewed tracks hit cache
    for sub in ("judge", "post-rollout"):
        src_sub = OLD_WORK / sub
        dst_sub = work / sub
        if src_sub.is_dir() and not dst_sub.exists():
            shutil.copytree(src_sub, dst_sub)

    jobs = []
    events = {}
    gaming = {}
    seen_qkeys = set()
    ext_skipped = []

    for name in spec["campaigns"]:
        path = Path(name)
        path = path if path.is_absolute() else ROOT / path
        cfg = read(path / "experiment.json")["config"]
        (provider,) = cfg["teachers"].values()
        spec.setdefault("model", provider["provider"])

        if path.name.startswith("t33-ext-"):
            c_jobs, c_ev, c_views, c_qkeys, skipped = capture_ext_campaign(
                spec, folder, path, ext_excluded, workers
            )
            ext_skipped.extend(skipped)
        else:
            c_jobs, c_ev, c_views, c_qkeys = capture_r14_from_cache(
                spec, folder, path, kept_ids, proj_map, old_events, old_gaming
            )
            skipped = []

        check(not gaming.keys() & c_views.keys())
        check(not events.keys() & c_ev.keys())
        check(not seen_qkeys & c_qkeys)
        gaming.update(c_views)
        events.update(c_ev)
        seen_qkeys.update(c_qkeys)
        jobs.extend(c_jobs)
        print(f"captured {path.name}: {len(c_ev)} rows (skipped {len(skipped)})", flush=True)

    check(set(ext_skipped) == set(ext_excluded))
    check(len(events) == len(seen_qkeys) == 11912 + (602 - 23) == 12491)
    check(gaming.keys() == events.keys())
    save(work / "game-views.json", gaming)
    save(work / "events.json", events)
    save(folder / "manifest.json", {"pin": PIN, "parts": jobs, "unique": len(events)})
    save(work / "config.json", spec)
    print(f"accepted originals {len(events)} (11912 R1-R4 + 579 R5-R8; 23 R6 SSE drops excluded)", flush=True)


if __name__ == "__main__":
    main()
