"""Verify the sealed membership, replay the recipe and stream all delivered rows."""

import io
import json
import os
from collections import Counter
from pathlib import Path

from PIL import Image
from ranking import decide, inputs
from scan import BASE, DEST, DR, ENG, HERE, ID, NAME, PARENT, VERSION, WORK, supply
from training.occ import check, digest, line, mix, read, recipe, save, sha
from training.occ.release import F, S, summarize, unique

CHECKS = HERE / "checks/occ"
TARGET = Path(read(WORK / "release.json")["root"]) / "mixtures" / ID
INDEX = WORK / "mixtures" / VERSION


def sealed_rows():
    check(inputs() == read(HERE / "bindings.json"))
    with (WORK / "signals.jsonl").open("rb") as f:
        rows = list(map(json.loads, f))
    selected = decide(rows)
    check(digest(b"".join(map(line, rows))) == sha(WORK / "decisions.jsonl"))
    for r in rows:
        if r["domain"] == "SWE" and r["level"] >= 5:
            check(any(t > r["last_test_error"] for t in r["green_turns"]))
        for failure, retry, followup, kind in r["retry_checks"]:
            check(
                failure in r["failures"]
                and failure < retry < followup
                and followup > max(r["last_change"], r["last_error"])
                and any(t == followup for t, _ in r["checks"])
                and kind in (1, 2)
            )
    return rows, selected


def replay():
    rows, selected = sealed_rows()
    tracks, base, _parents = supply()
    old, stats, _ = mix.prepare(PARENT, BASE / "recipe.yaml")
    stats["sample_sha256"] = sha(PARENT / "mixtures" / NAME / "sample.jsonl")
    check(stats == read(BASE / "statistics.json") and len(old) == len(base))
    for filename in ("recipe.yaml", "statistics.json"):
        check(
            recipe.contents(TARGET)[filename]
            == (WORK / "extracted" / filename).read_bytes()
            == (DEST / filename).read_bytes()
        )
    planned, stats, _ = mix.prepare(WORK, WORK / "extracted/recipe.yaml")
    path = INDEX / "sample.jsonl"
    with path.open("rb") as f:
        actual = list(map(json.loads, f))
    stats["sample_sha256"] = sha(path)
    check(stats == read(INDEX / "statistics.json") == read(DEST / "statistics.json"))
    check(len(actual) == len(selected) == len(planned) == stats["unique_tracks"])
    want = sorted(
        (r["id"] for r in selected),
        key=lambda h: digest(f"20261223/order/{h}".encode()),
    )
    check(want == [t["id"] for t in actual] == [t["id"] for t in planned])
    unique(actual)
    check(len({t["question"] for t in actual}) == len(actual))
    parent = {t["id"]: t for t in tracks}
    dr = {(t["id"], t["sha256"]) for t in tracks if t["item"] in DR}
    check(
        len(dr) == 453
        and dr == {(t["id"], t["sha256"]) for t in actual if t["item"] in DR}
    )
    for t in actual:
        p = parent[t["id"]]
        check(t["original_id"] == t["id"] and not t["repeat"])
        check(t["sha256"] == p["sha256"] == t["parent_sha256"])
        for k, v in p.items():
            check(t["parent_" + k if k in ("file", "offset", "sha256") else k] == v)
    result = summarize(actual)
    assets = read(TARGET.parent.parent / "reports/assets.json")["assets"]
    record = assets[ID]
    check(record["type"] == "mixture" and record["data_id"] == ID)
    check(bool(record["asset_id"]) == bool(record["oss_uri"]))
    if record["asset_id"]:
        receipt = read(CHECKS / "archive.json")
        check(
            receipt["matched_all_files"] and receipt["asset_sha256"] == record["sha256"]
        )
        for key in ("asset_id", "oss_uri", "data_id", "totals"):
            check(receipt[key] == record[key])
    check(
        record["totals"] == stats["totals"] == result["totals"]
        and stats["categories"] == result["categories"]
    )
    for s in stats["sampling"]:
        card = assets[s["data_id"]]
        check(
            card["type"] == "dataset"
            and card["version"] == s["version"]
            and card["totals"] == s["available"]
        )
    for item, total in result["sources"].items():
        check(
            total
            == stats["sources"][next(t["asset"] for t in actual if t["item"] == item)]
        )
    for field, k in (("tracks", None), (F, "full"), (S, "sup")):
        for domain, c in result["categories"].items():
            check(
                c[field]
                == sum(r[k] if k else 1 for r in selected if r["domain"] == domain)
            )
    check(sum(r["sup"] for r in rows if r["base"]) == 80016673)
    for d in ENG:
        g = [r for r in rows if r["domain"] == d]
        check(len(g) == len({r["rank"] for r in g}))
        check(
            min(r["rank"] for r in g if not r["take"])
            > max(r["rank"] for r in g if r["take"])
        )
    return actual, stats, record


def independent(actual, stats, record):
    evidence = read(INDEX / "validation.json")
    check(
        all(evidence[k] for k in ("paired", "source_equality", "loss_ranges"))
        and evidence["directory"]["ok"]
    )
    check(all(e["ok"] and e["error_count"] == 0 for e in evidence["files"]))
    bodies = set()
    images = Counter()
    calls = turns = 0
    it = iter(actual)
    for filepath in sorted(TARGET.glob("*.jsonl")):
        with filepath.open("rb") as f:
            for raw in f:
                t = next(it)
                check(t["file"] == filepath.name and t["offset"] == f.tell() - len(raw))
                check(len(raw) == t["bytes"] and digest(raw) == t["parent_sha256"])
                x = json.loads(raw)
                check(
                    x["trajectory_id"] == t["id"] and x["question_id"] == t["question"]
                )
                (part,) = t["parts"]
                check(x["id"] == part["id"] and x["metadata"]["item"] == t["item"])
                ms = x["messages"]
                bodies.add(digest(line([ms, x.get("tools", [])])))
                pending = {}
                n = 0
                for m in ms:
                    if m["role"] == "tool":
                        check(pending.pop(m["tool_call_id"]) == m["name"])
                    else:
                        check(not pending)
                    if m["role"] == "assistant":
                        check(
                            isinstance(m["reasoning_content"], str)
                            and not m.get("mask")
                        )
                        n += 1
                        for c in m.get("tool_calls", []):
                            fn = c["function"]
                            check(
                                c["id"] not in pending
                                and isinstance(json.loads(fn["arguments"]), dict)
                            )
                            pending[c["id"]] = fn["name"]
                            calls += 1
                    if isinstance(m["content"], list):
                        images.update(
                            b["image_url"]["url"]
                            for b in m["content"]
                            if b["type"] == "image_url"
                        )
                check(
                    not pending
                    and n == part["turns"] == x["metadata"]["target_end"]
                    and x["metadata"]["target_start"] == 0
                )
                turns += n
    check(next(it, None) is None and len(bodies) == len(actual))
    check(
        (TARGET / "benchmark_query_ids.txt").read_text().splitlines()
        == [t["question"] for t in actual]
    )
    check(
        turns == stats["totals"]["turns"]
        and sum(images.values()) == stats["totals"]["images"]
    )
    check(
        set(images)
        == {str(p.relative_to(TARGET)) for p in (TARGET / "images").iterdir()}
    )
    for url in images:
        file = TARGET / url
        data = file.read_bytes()
        check(digest(data) == file.stem)
        with Image.open(io.BytesIO(data)) as im:
            im.load()
    for folder in (WORK, TARGET):
        for p in [folder, *folder.rglob("*")]:
            check(
                not p.is_symlink()
                and p.stat().st_mode & 0o777 == (0o700 if p.is_dir() else 0o600)
            )
    CHECKS.mkdir(parents=True, exist_ok=True)
    report = {
        "data_id": ID,
        "totals": stats["totals"],
        "sample_sha256": stats["sample_sha256"],
        "recipe_sha256": stats["recipe_sha256"],
        "selection_sha256": sha(WORK / "selection.jsonl"),
        "validation_sha256": sha(INDEX / "validation.json"),
        "asset_sha256": record["sha256"],
        "payloads": [f["sha256"] for f in evidence["files"]],
        "parents": stats["parents"],
        "distinct_messages_tools": len(bodies),
        "distinct_questions": len(actual),
        "unique_images": len(images),
        "tool_pairs": calls,
        "supervised_turns": turns,
        "replayed_order": True,
        "byte_identical_to_parents": True,
        "fixed_dr_identical": 453,
        "published": bool(record.get("message_id")),
    }
    save(CHECKS / "verified.json", report)
    print(report["totals"], calls, len(images))


if __name__ == "__main__":
    os.umask(0o077)
    independent(*replay())
