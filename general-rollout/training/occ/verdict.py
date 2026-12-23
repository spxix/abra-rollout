"""Two quality decisions at most, in addition to the three original anti-gaming views."""

import fcntl
import importlib.util
from collections import Counter
from pathlib import Path

from core import grade
from core.files import encoded, freeze, read, sha

from training import post_rollout as post
from training import post_scan, review

from . import PIN, check, judge, private, upstream

GAME = ("a", "b", "focus")
QUALITY = ("context", "focused")
LIMIT = 5
LABELS = {
    2: "reasoning_loop",
    3: "summary_substitution",
    4: "corrupt_protocol",
    5: "tool_failure",
    6: "boundary",
    7: "abandonment",
}


def budget(votes, rounds):
    check(set(votes) <= set(GAME) and len(votes) <= 3)
    check(0 <= rounds <= len(QUALITY) == 2 and len(votes) + rounds <= LIMIT)


def client():
    # The frozen gaming policy iterates its prompt registry. Isolate quality prompts
    # in a separate instance of the same client, leaving those three views unchanged.
    check(tuple(post.PROMPTS) == GAME)
    spec = importlib.util.spec_from_file_location("training.occ_client", post.__file__)
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    api.PROMPTS = dict(zip(QUALITY, (judge.PROMPT, judge.FOCUSED), strict=True))
    return api


def interpret(vote, parts, scope, mode="context"):
    if vote is None:
        return dict(action="PENDING", reason="unavailable")
    ids = {i for i, x in enumerate(vote["labels"], 1) if x == "G"}
    if not ids:
        return dict(action="KEEP")
    if mode == "focused":
        codes = ids & set(LABELS)
        evidence = ids - set(LABELS)
        if (
            not codes
            or not codes <= scope
            or not evidence
            or any(i < 8 or not parts[i - 1].strip() for i in evidence)
        ):
            return dict(action="PENDING", reason="insufficient")
        return dict(
            action="DROP",
            reasons=sorted(LABELS[i] for i in codes),
            evidence=sorted(evidence),
            turns=sorted({parts[i - 1].split()[0] for i in evidence}),
        )
    if any(i > 10 or not parts[i - 1].strip() for i in ids):
        return dict(action="PENDING", reason="insufficient")
    # For mixed signals never ascribe a localized observation to every trigger.
    cause = LABELS[next(iter(scope))] if len(scope) == 1 else "multiple_signals"
    return dict(
        action="DROP",
        reasons=[cause],
        evidence=sorted(ids),
        turns=sorted({parts[i - 1].split()[0] for i in ids}),
    )


def decide(rounds):
    check(1 <= len(rounds) <= 2)
    first = rounds[0]
    if first["action"] == "KEEP":
        check(len(rounds) == 1)
        return "KEEP", []
    check(len(rounds) == 2)
    second = rounds[1]
    if first["action"] == "PENDING":
        return second["action"], second.get("reasons", [])
    if second["action"] == "DROP":
        common = set(first["reasons"]) & set(second["reasons"])
        combined = set(first["reasons"]) | set(second["reasons"])
        if "multiple_signals" in combined:
            if not set(first["turns"]) & set(second["turns"]):
                return "PENDING", []
            common = combined - {"multiple_signals"} or {"multiple_signals"}
        if common:
            return "DROP", sorted(common)
    return "PENDING", []


def evaluate(job, folder, version, api, offline, gaming=GAME):
    a, ctx, path, start, size, digest = job
    h = a["id"]
    key = sha(encoded([a, ctx, digest, version, list(gaming)]))
    dest = folder / "decisions" / (h + ".json")
    if dest.exists():
        result = read(dest)
        check(result["key"] == key and result["id"] == h)
        budget(gaming, len(result["rounds"]))
        return result
    with path.open("rb") as fp:
        fp.seek(start)
        raw = fp.read(size)
    check(sha(raw) == digest)
    ms = judge.original(raw)
    rounds = []
    if judge.reusable(a, ctx, ms):
        action, reasons, source = "KEEP", [], "full_grade_short_numeric"
    else:
        source = "judge"
        row = dict(sample_sha256=h, teacher={"source": "archived"}, projection_sha256=h)
        for index, mode in enumerate(QUALITY):
            budget(gaming, index + 1)
            receipt = folder / mode / (h + ".json")
            if receipt.exists():
                entry = read(receipt)
                check(entry["key"] == key and entry["mode"] == mode)
            else:
                parts = judge.evidence(a, ctx, ms, focused=mode == "focused")
                try:
                    vote = api.classify(folder, version, row, mode, parts, offline)
                except ValueError as err:
                    if str(err) != "no valid post-rollout judgment":
                        raise
                    vote = None
                entry = dict(
                    key=key,
                    mode=mode,
                    vote=vote,
                    **interpret(vote, parts, judge.scope(a), mode),
                )
                freeze(receipt, entry)
            rounds.append(entry)
            if entry["action"] == "KEEP":
                break
        action, reasons = decide(rounds)
    result = dict(
        id=h, key=key, action=action, reasons=reasons, source=source, rounds=rounds
    )
    freeze(dest, result)
    return result


def screen(batch, folder, config, workers=128, offline=False, *, gaming=None):
    api = client()
    version = dict(
        judge=post.policy(config)["judge"],
        upstream=PIN,
        prompts=sha(encoded(api.PROMPTS)),
        rules=sha(encoded([judge.RULES, judge.FOCUSED_RULES])),
        reader=sha(Path(judge.__file__).read_bytes()),
        redaction=sha(Path(post_scan.__file__).read_bytes()),
        policy="quality-2",
    )
    check(version["judge"]["model"].startswith("deepseek-"))
    check(len({a["id"] for a, *_ in batch}) == len(batch))
    freeze(folder / "policy.json", version)
    freeze(
        folder / "review-workers.json",
        dict(
            config=dict(
                initial=workers,
                probe=workers,
                view_batch=workers * 2,
                window=max(workers, 512),
                baseline_rps=dict(screen=0, a=0, b=0),
            )
        ),
    )

    def one(job):
        votes = GAME if gaming is None else gaming[job[0]["id"]]
        return evaluate(job, folder, version, api, offline, votes)

    def snapshot():
        return [
            (
                read(f.with_suffix(".start"))["time"],
                f.stat().st_mtime,
                str(read(f)["status"]),
            )
            for f in (folder / "attempts").glob("*.end")
        ]

    results = review.dispatch(
        folder,
        "screen",
        [batch],
        one,
        (lambda: False) if offline else grade.quota(config).paused,
        snapshot=snapshot,
    )
    return {x["id"]: x for x in results}, review.metrics(snapshot())


def run(root, config, workers=128, offline=False):
    upstream()
    with (root / ".judge.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        base = private(root / "judge")
        if (base / "report.json").exists():
            check(read(base / "policy.json")["judge"] == post.policy(config)["judge"])
            binding(root)
            print("reused", read(base / "report.json")["actions"])
            return
        votes = root / "game-views.json"
        batch = judge.jobs(root)
        final, metric = screen(
            batch,
            base,
            config,
            workers,
            offline,
            gaming=read(votes) if votes.exists() else None,
        )
        freeze(base / "final.json", final)
        report = dict(
            upstream=PIN,
            policy="quality-2",
            model=config["model"],
            workers=workers,
            coverage=len(final),
            settings=sha((base / "policy.json").read_bytes()),
            findings=sha((root / "findings.json").read_bytes()),
            decisions=sha((base / "final.json").read_bytes()),
            actions=Counter(v["action"] for v in final.values()),
            sources=Counter(v["source"] for v in final.values()),
            reasons=Counter(k for v in final.values() for k in v["reasons"]),
            valid_reviews=Counter(
                str(sum(x["vote"] is not None for x in v["rounds"]))
                for v in final.values()
            ),
            receipts=metric,
        )
        freeze(base / "report.json", report)
        binding(root)
        print("sealed", report["actions"])


def binding(root):
    path = root / "judge/report.json"
    report = read(path)
    file = root / "judge/final.json"
    findings = root / "findings.json"
    check(
        report["upstream"] == PIN
        and report["findings"] == sha(findings.read_bytes())
        and report["decisions"] == sha(file.read_bytes())
    )
    final = read(file)
    review = read(root / "review.json")
    check(
        final.keys() == review.keys()
        and len(final) == report["coverage"] == read(findings)["flagged"]
    )
    out = {}
    pending = []
    current = report.get("policy") == "quality-2"
    if current:
        check(report["settings"] == sha((root / "judge/policy.json").read_bytes()))
    else:
        # Read-only compatibility for the already sealed multi-pass archive.
        check(set(report.get("stages", {})) == {"judge", "confirmation", "resolution"})
    for h, v in final.items():
        check(
            v["id"] == h
            and v["action"] in ("KEEP", "DROP", "PENDING")
            and (v["action"] == "DROP") == bool(v["reasons"])
        )
        if current:
            stages = v["rounds"]
            budget(GAME, len(stages))
            check([s["mode"] for s in stages] == list(QUALITY[: len(stages)]))
            if stages:
                check(decide(stages) == (v["action"], v["reasons"]))
            else:
                check(
                    v["source"] == "full_grade_short_numeric" and v["action"] == "KEEP"
                )
        if v["action"] == "DROP":
            if not current:
                check(
                    v["source"] in ("confirmation", "recovery", "resolution")
                    and "G" in v["vote"]["labels"]
                    and v["evidence"]
                )
            out[h] = "traj-filter/" + ",".join(v["reasons"])
        elif v["action"] == "PENDING":
            pending.append(h)
    check(Counter(v["action"] for v in final.values()) == report["actions"])
    result = dict(judge_sha256=sha(path.read_bytes()), confirmed_exclusions=out)
    if current:
        result["unresolved"] = sorted(pending)
    return result
