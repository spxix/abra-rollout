"""Reconstruct first answers, verification and candidate order before offline delivery."""

import json
import os
import sys
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from series import (
    VERSION,
    WORK,
    digest,
    checked,
    read_index,
    need,
    read,
    freeze,
    encoded,
    sha,
    fail,
    root_for,
)
from core import campaign, ledger, decisions, controller, trajectories
from core.files import write
from backends import analysis_host
from training import post_rollout as post
import training
import quality
from transport import transport


def index_for(root):
    proof = read(root / "checks/draw.json")
    cfg = campaign.experiment(root)["config"]
    need(
        cfg == read(root / "checks/config.json")
        and cfg["index_sha256"] == proof["index_sha256"]
    )
    rows = read_index(root, cfg["index_sha256"], proof["order"])
    return {ledger.Sample(r["dataset"], r["id"], 1): r for r in rows}


def check_shard(root, index, n):
    batch = root / n
    checks = root / "checks/quality"
    rows = ledger.manifest(batch, campaign.BASE, archived=True)
    path = checks / (n + ".json")
    if not path.exists():
        with transport(batch):
            quality.check_batch(batch, index, checks)
    audit = read(path)
    need(digest(batch / "decisions.json") == audit["decisions"])
    evaluation = read(batch / "evaluation.json")
    need(evaluation["sha256"] == audit["export"])
    trajectories.verify_index(batch, rows, evaluation)
    current = decisions.effective(batch, rows)
    need(current is not None)
    for (s, d), a in zip(current.items(), audit["audit"], strict=True):
        need(
            a["item"] == index[s]["item"]
            and d["sample"] == 1
            and all(d[k] == v for k, v in a.items())
        )
        need(d["result"] is not None or d["review"].get("issue"))
    return current


def receipt_summary(root, index, ordered):
    slots = {}
    times = []
    runs = Counter()
    for name in campaign.experiment(root)["shards"]:
        b = root / name
        receipts = controller.receipts(b)
        owners = controller.owners(
            b, receipts, ledger.manifest(b, campaign.BASE, archived=True)
        )
        for rid, rec in receipts.items():
            folder = b / "runs" / rid
            ok = any(read(f)["accepted"] for f in folder.glob("submit-*.json"))
            need(
                (ok or (folder / "observed.json").is_file())
                and (folder / "settled.json").exists()
            )
            need(rec["run_id"] == rid and rec["experiment"] == name)
            runs[rec["kind"]] += 1
            if rec["kind"] == "answer":
                times.append(rec["prepared"])
        for key, rid in owners.items():
            need(key not in slots and key[1] in index and rid in receipts)
            slots[key] = rid
    answers = [slots["answer", s] for s in index]
    need(answers == [row["identity"]["run"] for _, s, row in ordered])
    return dict(
        verified=True,
        index=read(root / "checks/draw.json")["index_sha256"],
        first=min(times),
        last=max(times),
        counts=Counter(k[0] for k in slots),
        runs=runs,
        items=Counter(r["item"] for r in index.values()),
        answer_identity=sha(encoded(answers)),
    )


def ordered_rows(root, partial=False):
    index = index_for(root)
    analysis_host.configure(read(root / "runtime.json"))
    by_sample = {}
    scope = campaign.experiment(root)["shards"]
    for n in scope:
        if partial and not (root / n / "report.json").is_file():
            continue
        current = check_shard(root, index, n)
        need(not (by_sample.keys() & current.keys()))
        by_sample.update({s: (root / n, s, row) for s, row in current.items()})
    ordered = [by_sample[s] for s in index if s in by_sample]
    if not partial:
        need(len(ordered) == len(index) == 1000)
        freeze(root / "checks/dispatch.json", receipt_summary(root, index, ordered))
    return ordered


def candidates(ordered):
    rows = []
    for batch, s, d in ordered:
        if not d["selected"]:
            continue
        proof = read(batch / s.path / "answer.json")["artifacts"]
        src = proof["source"]
        need(
            proof["identity"] == d["identity"]
            and sha(encoded(src)) == d["source_sha256"]
        )
        need(all(decisions.select(d).values()) and training.version() == d["version"])
        rows.append(dict(d, source=src, n=len(rows) + 1))
    need(len(rows) == len({r["sample_sha256"] for r in rows}))
    return rows


def policy(root):
    cfg = campaign.experiment(root)
    current = post.policy(cfg["config"]["judge"])
    old = cfg["post_rollout"]
    need(current["version"] == VERSION)
    if current != old:
        need(root == root_for(3) and old["version"] == "whole-v1")
        change = read(root / "checks/revision.json")
        need(change["before"] == old and change["after"] == current)
        need(not any(r["changed"] for r in change["history"]))
    return current


def compare_public_example(root, ordered):
    """Compare the source gate on every candidate without sending any judge requests."""
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import patch

    need(root == root_for(3))
    cfg = campaign.experiment(root)
    old = cfg["post_rollout"]
    new = post.policy(cfg["config"]["judge"])
    need(old["version"] == "whole-v1" and new["version"] == "whole-v1.1")
    need(new["reader"] == old["reader"] and new["judge"] == old["judge"])
    need(
        sha(
            Path(post.__file__)
            .read_bytes()
            .replace(b'VERSION = "whole-v1.1"', b'VERSION = "whole-v1"')
        )
        == old["code"]
    )
    keys = ("meta", "all_unseen_404", "credential")
    history = []
    boot = training.BOOT.replace(
        "output=post_scan.inspect(reader,item)",
        "output=post_scan.inspect(reader,item)\n                output.pop('views',None)",
    )
    need(boot != training.BOOT)
    for i in range(4):
        p = root_for(i)
        analysis_host.configure(read(p / "runtime.json"))
        if i < 3:
            src = p / "post-rollout/whole-v1"
            previous = read(src / "protocol.json")["policy"]
            need(all(old[k] == previous[k] for k in ("scan", "code", "reader")))
            votes = read(src / "decisions.json")
            need(digest(src / "decisions.json") == read(src / "decisions.sha256"))
            expected = {v["sample_sha256"]: {k: v[k] for k in keys} for v in votes}
            jobs = []
            for name in campaign.experiment(p)["shards"]:
                b = p / name
                manifest = ledger.manifest(b, campaign.BASE, archived=True)
                for s, row in decisions.effective(b, manifest).items():
                    if row["sample_sha256"] in expected:
                        jobs.append((b, s, row))
            need(len(votes) == len(jobs) == len(expected))
        else:
            src = p / "checks/whole-v1/source"
            records = [
                z for path in sorted(src.glob("source-*.json")) for z in read(path)
            ]
            need(sha(encoded(records)) == read(src / "summary.json")["signals"])
            need(read(src / "protocol.json")["policy"] == old)
            expected = {v["sample"]: v["gate"] for v in records}
            jobs = ordered
        rows = candidates(jobs)
        need({r["sample_sha256"] for r in rows} == set(expected))
        requests = [
            {k: r[k] for k in ("source", "source_sha256", "projection_sha256", "item")}
            for r in rows
        ]
        with patch.object(training, "BOOT", boot), ThreadPoolExecutor(3) as pool:
            chunks = [requests[j : j + 40] for j in range(0, len(rows), 40)]
            actual = sum(pool.map(lambda c: training.run(c, screen=True), chunks), [])
        changes = []
        for row, observed in zip(rows, actual, strict=True):
            need(observed.pop("projection") == row["projection_sha256"])
            key = row["sample_sha256"]
            prior = expected[key]
            if prior != observed:
                need(
                    prior["credential"] == "opaque_assignment"
                    and not observed["credential"]
                )
                need(dict(observed, credential="opaque_assignment") == prior)
                changes.append(
                    dict(
                        sample_sha256=key,
                        projection=row["projection_sha256"],
                        archive=row["archive_sha256"],
                        tokens=row["k3"]["supervision_tokens"],
                        before=prior,
                        after=observed,
                    )
                )
        summary = dict(
            campaign=p.name,
            count=len(rows),
            changed=changes,
            before=sha(encoded(expected)),
            after=sha(encoded(actual)),
        )
        print(p.name, len(rows), "gate changes", len(changes), flush=True)
        if i < 3:
            need(not changes)
            history.append(summary)
    need(len(changes) == 1)
    freeze(
        root / "checks/revision.json",
        dict(
            before=old,
            after=new,
            history=history,
            current=summary,
            source="https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-files.html",
            public_sha256="78314b11be2e581549ac1c4f616563fad3fdf0c3b71678f6e2299182080e0598",
            requests=0,
        ),
    )


def transfer_cache(trial, final, version, rows, votes):
    """Bind each imported label to its request and the exact successful trial receipt."""
    expected = {}
    for row, v in zip(rows, votes, strict=True):
        need(
            all(
                row[k] == v[k]
                for k in ("sample_sha256", "teacher", "item", "projection_sha256")
            )
        )
        need(v["action"] == ("DROP" if v["reasons"] else "KEEP"))
        if not v["votes"]:
            continue
        need(set(v["votes"]) == set(post.PROMPTS))
        for mode, proof in v["votes"].items():
            key = post.cache_key(row, mode, proof["input_sha256"], version)
            path = post.cache_path(trial, key)
            raw = checked(path, proof["cache_sha256"])
            rec = json.loads(raw)
            need(
                rec["key"] == key
                and rec["result"]["status"] == "ok"
                and rec["result"]["labels"] == proof["labels"]
            )
            prefix = trial / "attempts" / rec["result"]["receipt"]
            start = read(prefix.with_suffix(".start"))
            done = read(prefix.with_suffix(".end"))
            need(
                start["request"] == key["request"]
                and start["mode"] == mode
                and done["status"] == "ok"
            )
            need(path.name not in expected)
            expected[path.name] = raw
    need({f.name for f in (trial / "cache").glob("*.json")} == expected.keys())
    need({f.name for f in (final / "cache").glob("*.json")} <= expected.keys())
    for name, raw in expected.items():
        write(final / "cache" / name, raw)
    return len(expected)


def rebuild(ordered, votes):
    base = [z for z in ordered if z[2]["selected"]]
    output = bytearray()
    retained = []
    for (b, s, d), v in zip(base, votes, strict=True):
        need(
            all(
                d[k] == v[k]
                for k in ("sample_sha256", "projection_sha256", "item", "teacher")
            )
            and d["k3"]["supervision_tokens"] == v["tokens"]
        )
        if v["action"] == "DROP":
            need(bool(v["reasons"]))
            continue
        need(v["action"] == "KEEP" and not v["reasons"])
        src = read(b / s.path / "answer.json")["artifacts"]["source"]
        need(sha(encoded(src)) == d["source_sha256"])
        row = dict(d, source=src)
        output.extend(
            (
                json.dumps(
                    row, ensure_ascii=False, allow_nan=False, separators=(",", ":")
                )
                + "\n"
            ).encode()
        )
        retained.append(d)
    return sha(output), retained


def training_info(root):
    if policy(root) != campaign.experiment(root)["post_rollout"]:
        return root / "post-rollout" / VERSION / "training.json"
    return root / "training.json"


def independent_read(root, expected, retained):
    info = read(training_info(root))
    path = campaign.PRIVATE / "experiments" / root.name / "exports" / info["file"]
    need(path.resolve() == path and path.stat().st_mode & 0o777 == 0o600)
    need(digest(path) == expected == info["sha256"])
    with tempfile.TemporaryDirectory() as d:
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                campaign.BASE / "rollout",
                "read-training",
                path,
                "--sha256",
                expected,
            ],
            cwd=d,
            capture_output=True,
            check=True,
            env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},
        )
    result = json.loads(p.stdout)
    counts = {
        k: sum(r["k3"][k] for r in retained)
        for k in ("full_tokens", "supervision_tokens", "images")
    }
    need(
        result
        == dict(sha256=expected, rows=len(retained), **counts)
        == {k: info[k] for k in result}
    )
    freeze(root / "checks/readback.json", result)
    return path, result, counts


def publish(root, ordered):
    checks = root / "checks"
    trial = checks / "trial" / VERSION
    final = root / "post-rollout" / VERSION
    qc = read(checks / "quality.json")
    need(qc["verified"] and not qc["unresolved"] and qc["campaign"] == root.name)
    version = policy(root)
    need(version == post.policy(campaign.experiment(root)["config"]["judge"]))
    need(
        digest(trial / "decisions.json")
        == qc["trial"]
        == read(trial / "decisions.sha256")
    )
    rows = candidates(ordered)
    votes = read(trial / "decisions.json")
    need(qc["reviewed"] == len(votes) == len(rows))
    need(qc["review_sha256"] == digest(checks / "review.json"))
    for f in ("confirmed.json", "confirmed.sha256"):
        if (trial / f).exists():
            write(final / f, (trial / f).read_bytes())
    reused = transfer_cache(trial, final, version, rows, votes)
    # Rebuild all three requests from the sources before allowing the official seal.
    _, report = post.screen(trial, version, ordered, offline=True)
    need(report["requests"] == reused)
    expected, retained = rebuild(ordered, votes)
    freeze(checks / "delivery.sha256", expected)
    with ledger.locked(root):
        if version == campaign.experiment(root)["post_rollout"]:
            campaign.deliver(root, offline=True)
        else:
            # Keep the original campaign and policy immutable. Write only the
            # reviewed replacement into its own versioned directory.
            selected, rebuilt = post.screen(final, version, ordered, offline=True)
            need(rebuilt == report and len(selected) == len(retained))
            target = decisions.delivery(root, selected)
            info = training.verify_index(target, expected)
            need(info["rows"] == rebuilt["kept"])
            freeze(
                training_info(root),
                dict(
                    file=target.name,
                    **info,
                    post_rollout=dict(
                        version=VERSION,
                        eligible=report["eligible"],
                        dropped=report["dropped"],
                        report_sha256=sha(encoded(report)),
                    ),
                ),
            )
    need(not (final / "attempts").exists())
    for f in ("protocol.json", "decisions.json", "decisions.sha256", "report.json"):
        need(digest(trial / f) == digest(final / f))
    path, receipt, counts = independent_read(root, expected, retained)
    draw = read(checks / "draw.json")
    runtime = read(root / "runtime.json")
    batch = dict(
        campaign=root.name,
        **training.version(),
        run_source=runtime["source_commit"],
        harness=runtime["commit"],
        index_sha256=draw["index_sha256"],
        planned=len(ordered),
        order=draw["order"],
        **receipt,
        path=str(path.relative_to(WORK)),
        selected_order=sha(encoded([r["sample_sha256"] for r in retained])),
        readback_sha256=digest(checks / "readback.json"),
    )
    screen = dict(
        version=VERSION,
        protocol_sha256=report["protocol_sha256"],
        compared=len(votes),
        decisions_sha256=report["decisions_sha256"],
        trial_sha256=qc["trial"],
        action_changes=0,
        removed=report["reasons"],
        reused=reused,
        new_judge_requests=0,
    )
    freeze(
        checks / "delivery.json",
        dict(batches=[batch], totals=dict(rows=len(retained), **counts), screen=screen),
    )
    print("readback", receipt, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        root = root_for(int(sys.argv[1]))
        need(root.name.startswith("t15-"))
        with ledger.locked(root / "checks/independent"):
            action = sys.argv[2]
            rows = ordered_rows(root, partial=action == "partial")
            print(
                "verified",
                len(rows),
                "candidates",
                sum(r["selected"] for _, _, r in rows),
                flush=True,
            )
            if action == "publish":
                publish(root, rows)
            elif action == "compare":
                compare_public_example(root, rows)
            else:
                need(action in ("partial", "replay"))
    except Exception as e:
        fail(e)
