"""Replay pre-existing judge evidence and independently check the Task-14 redelivery."""

import json
import os
import sys
import subprocess
import traceback
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from core import campaign, ledger
from core.files import encoded, freeze, read, sha
from core.prepare import BASE
from training import post_rollout as post
import quality

ROOT = quality.ROOT
HERE = ROOT.parent
OLD = HERE / "traj-audit" / "whole"
CHECKS = HERE / "checks"
DEST = CHECKS / post.VERSION
RUN = ROOT / "post-rollout" / post.VERSION
TRIAL = "3d414f0721946e6df26ca442ba1015f0b501503d89b1a8e01624a7233745b859"


def check(ok):
    if not ok:
        raise ValueError("redelivery cross-check failed")


def file_digest(path):
    return sha(path.read_bytes())


def original():
    check(file_digest(OLD / "summary.json") == TRIAL)
    frozen = read(OLD / "summary.json")
    manifest = read(ROOT / "training.json")
    path = campaign.PRIVATE / "experiments" / ROOT.name / "exports" / manifest["file"]
    check(
        file_digest(path)
        == manifest["sha256"]
        == read(CHECKS / "delivery.sha256")
        == frozen["delivery"]
    )
    records = list(map(json.loads, path.read_bytes().splitlines()))
    check(len(records) == len({r["sample_sha256"] for r in records}) == 834)
    return records


def seed():
    # Import verdicts by exact request digest, never use the trial KEEP/DROP list.
    records = original()
    protocol = read(OLD / "protocol.json")
    version = post.policy(campaign.experiment(ROOT)["config"]["judge"])
    check(protocol["provider"] == version["judge"])
    hashes = read(OLD / "summary.json")["hashes"]
    used = set()
    for name in ("segments", "focus", "algorithm"):
        file = OLD / name / "labels.jsonl"
        check(file_digest(file) == hashes[str(file.relative_to(OLD.parent))])
        for event in map(json.loads, file.read_bytes().splitlines()):
            i = event["seq"]
            if not i or event["status"] != "ok":
                continue
            mode = "focus" if name == "focus" else event["mode"]
            key = post.cache_key(records[i - 1], mode, event["input_sha256"], version)
            check((i, mode) not in used and mode in post.PROMPTS)
            used.add((i, mode))
            result = dict(
                labels=event["result"][0],
                status="ok",
                receipt=event["uuid"],
                prompt_tokens=event["prompt_tokens"],
                completion_tokens=event["completion_tokens"],
            )
            freeze(post.cache_path(RUN, key), dict(key=key, result=result))
    print("cached", len(used))


def summarize(records, original_count):
    from metrics import distribution

    return dict(
        planned=original_count,
        selected=len(records),
        **{
            k: distribution([row["k3"][k] for row in records])
            for k in ("full_tokens", "supervision_tokens", "images")
        },
    )


def verify():
    from metrics import DOMAINS

    source = original()
    idx = quality.members()
    quality.check_delivery(idx)
    info = read(RUN / "training.json")
    report = read(RUN / "report.json")
    check(file_digest(RUN / "report.json") == info["post_rollout"]["report_sha256"])
    check(file_digest(RUN / "protocol.json") == report["protocol_sha256"])
    check(
        file_digest(RUN / "decisions.json")
        == read(RUN / "decisions.sha256")
        == report["decisions_sha256"]
    )
    check(not (RUN / "attempts").exists())
    check(
        file_digest(OLD / "decisions.json")
        == read(OLD / "summary.json")["decisions_sha256"]
    )
    trial = read(OLD / "decisions.json")
    actual = read(RUN / "decisions.json")
    kept = []
    votes = Counter()
    changes = Counter()
    usage = Counter()
    for row, v, prior in zip(source, actual, trial, strict=True):
        check(
            all(
                row[k] == v[k] == prior[k]
                for k in ("sample_sha256", "projection_sha256", "item")
            )
        )
        check(
            all(
                v[k] == prior[k]
                for k in ("action", "credential", "meta", "all_unseen_404", "tokens")
            )
        )
        expected = prior["reasons"]
        if "BLIND" in expected:
            expected = ["BLIND"]
        check(v["reasons"] == expected)
        if v["votes"]:
            check(
                v["confirmed_bins"] == prior["confirmed_bins"]
                and set(v["votes"]) == set(post.PROMPTS)
            )
            for mode, vote in v["votes"].items():
                key = post.cache_key(
                    row,
                    mode,
                    vote["input_sha256"],
                    read(RUN / "protocol.json")["policy"],
                )
                entry = post.cache_path(RUN, key)
                check(file_digest(entry) == vote["cache_sha256"])
                stamp = read(entry)["result"]
                check(vote["labels"] == stamp["labels"])
                usage.update(
                    {k: stamp[k] for k in ["prompt_tokens", "completion_tokens"]}
                )
        votes.update(v["reasons"])
        changes[v["action"]] += 1
        if v["action"] == "KEEP":
            kept.append(row)
    check(votes == report["reasons"] == {"GAME": 55, "CREDENTIAL": 4, "BLIND": 5})
    check(changes == {"KEEP": 770, "DROP": 64} and report["requests"] == 192)
    file = campaign.PRIVATE / "experiments" / ROOT.name / "exports" / info["file"]
    check(file.resolve() == file and file.stat().st_mode & 0o077 == 0)
    # Compute an external digest from the independently approved base rows, in initial order.
    raw = b"".join(
        (
            json.dumps(r, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            + "\n"
        ).encode()
        for r in kept
    )
    expected = sha(raw)
    check(expected == info["sha256"] == file_digest(file))
    check(sum(r["k3"]["supervision_tokens"] for r in kept) == 7994986)
    check(sum(r["k3"]["full_tokens"] for r in kept) == 21685475)
    freeze(DEST / "delivery.sha256", expected)
    summary = read(CHECKS / "metrics.json")
    by_item = {
        k: summarize([r for r in kept if r["item"] == k], v["planned"])
        for k, v in summary["groups"].items()
    }
    by_domain = {
        k: summarize(
            [r for r in kept if r["item"] in group], summary["domains"][k]["planned"]
        )
        for k, group in DOMAINS.items()
    }
    layer = {
        quality.fingerprint(s): m["layer"]
        for s, m in idx.items()
        if m["item"] == "deepmath"
    }
    bands = {
        k: summarize(
            [r for r in kept if layer.get(r["sample_sha256"]) == k], v["planned"]
        )
        for k, v in summary["bands"].items()
    }
    check(sum(b["selected"] for b in bands.values()) == by_item["deepmath"]["selected"])
    for k, z in by_item.items():
        q = report["by_item"][k]
        check(
            z["planned"] == q["planned"]
            and z["selected"] == q["KEEP"]
            and z["supervision_tokens"]["total"] == q["supervision_tokens"]
        )
    counts = summarize(kept, len(idx))
    freeze(
        DEST / "metrics.json",
        dict(
            all=counts,
            groups=by_item,
            domains=by_domain,
            bands=bands,
            examples={
                k: {
                    field: r[field]
                    for field in (
                        "case_sha256",
                        "sample",
                        "identity",
                        "item",
                        "score",
                        "k3",
                        "batch",
                    )
                }
                for k in by_item
                for r in [next(r for r in kept if r["item"] == k)]
            },
        ),
    )
    print("matched", len(actual), "readback", len(kept), expected, flush=True)
    with TemporaryDirectory() as d:
        verify = subprocess.run(
            [
                sys.executable,
                "-B",
                str(BASE / "rollout"),
                "read-training",
                str(file),
                "--sha256",
                read(DEST / "delivery.sha256"),
            ],
            cwd=d,
            check=True,
            capture_output=True,
        )
    receipt = json.loads(verify.stdout)
    check(
        receipt
        == {
            k: info[k]
            for k in ("sha256", "rows", "supervision_tokens", "full_tokens", "images")
        }
    )
    freeze(DEST / "readback.json", receipt)
    base = read(CHECKS / "delivery.json")["batches"][0]
    manifest = {
        k: base[k]
        for k in (
            "campaign",
            "projection",
            "tokenizer",
            "reader",
            "run_source",
            "harness",
            "index_sha256",
            "planned",
            "order",
        )
    }
    manifest.update(
        receipt,
        path=str(file.relative_to(BASE.parent)),
        selected_order=sha(encoded([r["sample_sha256"] for r in kept])),
        readback_sha256=file_digest(DEST / "readback.json"),
    )
    record = dict(
        batches=[manifest],
        totals={
            k: receipt[k]
            for k in ("rows", "full_tokens", "supervision_tokens", "images")
        },
        screen=dict(
            version=post.VERSION,
            protocol_sha256=report["protocol_sha256"],
            old_delivery=base["sha256"],
            compared=len(actual),
            decisions_sha256=report["decisions_sha256"],
            trial_sha256=file_digest(OLD / "decisions.json"),
            action_changes=0,
            removed=report["reasons"],
            reused=report["requests"],
            judge_usage=usage,
            new_judge_requests=0,
        ),
    )
    freeze(DEST / "delivery.json", record)
    print(receipt, usage)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1:] == ["seed"]:
            with ledger.locked(ROOT):
                seed()
        elif sys.argv[1:] == ["verify"]:
            verify()
        else:
            raise ValueError()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(x.filename).name, x.lineno)
                for x in traceback.extract_tb(exc.__traceback__)[-6:]
            ],
        )
        sys.exit(1)
