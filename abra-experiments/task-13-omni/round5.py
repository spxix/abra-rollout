"""Bind round-five batches to the frozen sample and the verified live template."""

from contextlib import contextmanager
import fcntl
import argparse
import json
import os
import re
import sys
import traceback
from collections import defaultdict
from pathlib import Path

import live
import round4
from core.files import encoded, freeze, read, sha
from core import units as gates
from preflight import inspect_inputs

D = live.D
CHECKS = D / "checks/round5"
COMMIT = round4.COMMIT
SERVICE = round4.SERVICE
ZERO = dict.fromkeys(gates.CAPACITY, 0)


def manifest():
    raw = (live.private / "round5/manifest.json").read_bytes()
    digest = sha(raw)
    live.need(digest == read(D / "data/round5.json")["manifest_sha256"])
    rows = json.loads(raw)["rows"]
    live.need(
        len(rows) == len({(r["dataset"], r["id"]) for r in rows}) == 1312
        and not any(r["reuse"] for r in rows)
    )
    return digest, rows


def root_for(name):
    live.need(re.fullmatch(r"round5-[a-z0-9-]+", name))
    return D / name


@contextmanager
def allocation_lock():
    folder = CHECKS / "allocation"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def select(a, root, digest, rows):
    live.need(bool(a.items) and set(a.items) <= {r["item"] for r in rows})
    live.need(a.limit is None or a.limit > 0)
    with allocation_lock():
        path = root / "selection.json"
        if path.is_file():
            prior = read(path)
            live.need(
                prior["items"] == a.items
                and prior["limit"] == a.limit
                and prior["manifest_sha256"] == digest
            )
            return prior
        occupied = set()
        pending_admission = set()
        for f in D.glob("round5-*/selection.json"):
            r = read(f)
            live.need(r["manifest_sha256"] == digest)
            superseded = f.parent / "superseded-before-dispatch.json"
            if superseded.is_file():
                marker = read(superseded)
                live.need(
                    not (f.parent / "runs").exists()
                    and read(f.parent / "manifest.sha256") == marker["manifest_sha256"]
                )
            for unit, group in r["units"].items():
                technical = set()
                check = f.parent / "checks" / ("inputs-" + unit + ".json")
                if check.exists() and (
                    (f.parent / "runtime.json").exists()
                    or (f.parent / "admission-only.json").exists()
                ):
                    verdicts = read(check).get("held", {})
                    technical = {
                        key
                        for key, label in verdicts.items()
                        if label in ("audit", "retry", "paused", "quota")
                    }
                    if a.retry_admission:
                        from round5_admission import reviewed_keep

                        technical.update(
                            key
                            for key, label in verdicts.items()
                            if label == "DROP"
                            and reviewed_keep(group["dataset"], key, digest)
                        )
                    schedule = f.parent / "schedule.json"
                    scheduled = (
                        read(schedule)["ids"].get(group["dataset"], [])
                        if schedule.exists()
                        else []
                    )
                    live.need(schedule.exists() or not (f.parent / "runs").exists())
                    live.need(
                        not any(sha(cid.encode()) in technical for cid in scheduled)
                    )
                for cid in group["ids"]:
                    pair = group["dataset"], cid
                    prior_schedule = f.parent / "schedule.json"
                    if superseded.is_file() and cid in read(prior_schedule)["ids"].get(
                        group["dataset"], []
                    ):
                        if a.retry_admission:
                            pending_admission.add(pair)
                        else:
                            occupied.add(pair)
                    elif a.retry_admission and sha(cid.encode()) in technical:
                        pending_admission.add(pair)
                    else:
                        occupied.add(pair)
        if a.retry_admission:
            rows = [r for r in rows if (r["dataset"], r["id"]) in pending_admission]
        if set(a.items).intersection(round4.HARBOR):
            from round5_admission import held_harbor

            blocked = held_harbor(digest)
            for r in rows:
                b, cid = r["dataset"], r["id"]
                if b not in round4.HARBOR or r["item"] not in a.items:
                    continue
                key = sha(cid.encode())
                binding = live.adapter(b)[1]["cases"].get(key)
                receipt = D / "runtime/mirror/round5" / key / "bound.json"
                if receipt.is_file():
                    proof = read(receipt)
                    live.need(
                        proof["manifest_sha256"] == digest
                        and proof["case_sha256"] == key
                        and binding
                        and binding["image"] == proof["image"]
                    )
                if (
                    key in blocked
                    or not receipt.is_file()
                    or not binding
                    or binding.get("control_only")
                ):
                    occupied.add((b, cid))
        eligible_items = a.items
        if a.retry_admission:
            available = {
                r["item"] for r in rows if (r["dataset"], r["id"]) not in occupied
            }
            eligible_items = [u for u in a.items if u in available]
        units = (
            round4.select(rows, eligible_items, occupied, a.limit)[0]
            if eligible_items
            else {}
        )
        validated = {}
        if a.evidence:
            evidence = (CHECKS / a.evidence).resolve()
            live.need(evidence.is_relative_to(CHECKS) and evidence.is_file())
            proof = read(evidence)
            live.need(
                proof["manifest_sha256"] == digest
                and proof["commit"] == COMMIT
                and proof["accepted"]
            )
            for u in units:
                live.need(
                    proof["path"] == ("swe-offline" if u == "swe_rebench" else "common")
                )
                validated[u] = dict(
                    path=os.path.relpath(evidence, root),
                    sha256=sha(evidence.read_bytes()),
                )
        data = dict(
            manifest_sha256=digest,
            units=units,
            items=a.items,
            limit=a.limit,
            validated_units=validated,
        )
        freeze(path, data)
        return data


def register(root, digest, a):
    snapshot = read(root / "runtime.json")
    manifest_sha = read(root / "manifest.sha256")
    live.need(
        snapshot["manifest"]
        == manifest_sha
        == sha((root / "manifest.json").read_bytes())
    )
    config = read(root / "config.json")
    live.need(config["commit"] == COMMIT and all(config.get(k, 0) == 0 for k in ZERO))
    marker = dict(
        manifest_sha256=manifest_sha,
        round_manifest_sha256=digest,
        commit=COMMIT,
        priority=a.priority,
        max_answers=a.limit or 128,
    )
    with allocation_lock():
        if not (root / "capacity.json").exists():
            live.need(not list(root.glob("runs/*/receipt.json")))
            freeze(root / "capacity.json", ZERO)
        freeze(root / "dispatch-ready.json", marker)


def prepare(a):
    digest, rows = manifest()
    root = root_for(a.batch)
    if (root / "runtime.json").exists():
        live.need(not (root / "superseded-before-dispatch.json").exists())
        selection = read(root / "selection.json")
        live.need(
            selection["items"] == a.items
            and selection["limit"] == a.limit
            and selection["manifest_sha256"] == digest
        )
        register(root, digest, a)
        return
    selection = select(a, root, digest, rows)
    kept = {}
    from round5_admission import admit, matched_text, review_path

    for u, group in selection["units"].items():
        b = group["dataset"]
        labels = {}
        official = (
            matched_text(group["ids"]) if a.matched_text and u == "mmmu_pro" else {}
        )

        def inspect(b, cid, src, spec):
            if b == "swe_rebench":
                live.need(
                    spec.get("allow_internet") is False and spec.get("post_verify")
                )
            labels[cid] = admit(b, cid, src, spec, review=official.get(cid))

        proof = inspect_inputs({b: group["ids"]}, canonical=True, input_check=inspect)
        accepted = [cid for cid in group["ids"] if labels[cid] == "KEEP"]
        held = {
            sha(cid.encode()): verdict
            for cid, verdict in labels.items()
            if verdict != "KEEP"
        }
        if a.retry_admission:
            reviews = {}
            for cid in accepted:
                key = sha(cid.encode())
                path = review_path(b, key)
                if path.is_file():
                    record = read(path)
                    reviews[key] = dict(
                        evidence=str(path.relative_to(D)),
                        sha256=sha(path.read_bytes()),
                        task_intent=record["task_intent"],
                        source_intent=record["source_intent"],
                    )
            if reviews:
                freeze(root / "checks" / ("review-" + u + ".json"), reviews)
        if b == "swe_rebench":
            proof[b]["offline_count"] = len(accepted)
        freeze(root / "checks" / ("inputs-" + u + ".json"), dict(**proof, held=held))
        if accepted:
            kept[u] = dict(dataset=b, ids=accepted)
    if not kept:
        freeze(root / "admission-only.json", dict(manifest_sha256=digest, submitted=0))
        return
    ids = defaultdict(list)
    for group in kept.values():
        ids[group["dataset"]].extend(group["ids"])
    live.prepare(COMMIT, a.batch, dict(ids), service=SERVICE, units=kept, capacity=ZERO)
    register(root, digest, a)


def accept(a):
    digest, _ = manifest()
    root = root_for(a.batch)
    (s,) = sum(gates.partition(read(root / "schedule.json")).values(), [])
    ap = root / s.path / "answer.json"
    sp = root / s.path / "score.json"
    answer, score = read(ap), read(sp)
    proof = answer["artifacts"]
    live.need(
        score["sample"] == answer["sample"] == vars(s)
        and score["answer_sha256"] == sha(ap.read_bytes())
    )
    live.need(
        proof["identity"] == answer["identity"]
        and proof["source"]["verified"]
        and isinstance(score["result"]["score"], (float, int))
    )
    raw, _ = live.grade.original(root, s, proof, "answer")
    http = [v.get("status") for k, v in raw["wire"] if k == "abra.http"]
    live.need(
        200 in http
        and raw["receipt"]["stop_reason"]
        in ("stop", "end_turn", "toolUse", "tool_use", "length", "max_tokens")
    )
    lane = "swe-offline" if s.dataset == "swe_rebench" else "common"
    if lane == "swe-offline":
        live.need(
            raw["receipt"].get("network") == "none"
            and raw["receipt"].get("post_verify_sha256")
        )
    identity = answer["identity"]
    path = CHECKS / (lane + "-accepted.json")
    freeze(
        path,
        dict(
            manifest_sha256=digest,
            commit=COMMIT,
            path=lane,
            accepted=True,
            identity=identity,
            sample_sha256=sha(encoded(vars(s))),
            archive_sha256=proof["archive_sha256"],
            score_sha256=sha(sp.read_bytes()),
            http_200=http.count(200),
        ),
    )
    print(path.name, identity["run"])


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="act", required=True)
    q = sub.add_parser("prepare")
    q.add_argument("batch")
    q.add_argument("items", nargs="+")
    q.add_argument("--limit", type=int)
    q.add_argument("--priority", type=int, default=10)
    q.add_argument("--evidence")
    q.add_argument("--retry-admission", action="store_true")
    q.add_argument("--matched-text", action="store_true")
    sub.add_parser("accept").add_argument("batch")
    a = p.parse_args()
    try:
        (prepare if a.act == "prepare" else accept)(a)
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(x.filename).name, x.lineno)
                for x in traceback.extract_tb(exc.__traceback__)[-8:]
            ],
            file=sys.stderr,
        )
        sys.exit(1)
