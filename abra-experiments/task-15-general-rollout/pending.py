"""Continue independent whole-v1 requests after a failed transport or format batch."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
import sys
import threading
import time
from unittest.mock import patch

from series import read, sha, freeze, digest, need, fail, root_for, VERSION
from screen import review_batch, source_audit
from proof import candidates, ordered_rows
import training
from training import post_rollout as post, post_scan
from core import campaign, ledger, grade


def completed(folder):
    starts = {p.stem: read(p) for p in (folder / "attempts").glob("*.start")}
    good = set()
    failed = Counter()
    for key, z in starts.items():
        state = read(folder / "attempts" / (key + ".end"))
        if state["status"] == "ok":
            need(z["request"] not in good)
            good.add(z["request"])
        else:
            failed[z["request"]] += 1
    return good, failed


class Diagnostics:
    """Pass the original object through unchanged and retain no response text."""

    def __init__(self, folder):
        self.folder = folder
        self.local = threading.local()

    def __getattr__(self, name):
        return getattr(json, name)

    def load(self, response):
        data = json.load(response)
        state = self.local.info
        choice = (data.get("choices") or [{}])[0]
        reason = choice.get("finish_reason")
        content = (choice.get("message") or {}).get("content")
        status = (
            reason
            if reason in ("stop", "length", "content_filter", "error", "max_tokens")
            else "other"
        )
        shape = "empty"
        if isinstance(content, str) and content.strip():
            try:
                result = json.loads(
                    content.strip()
                    .removeprefix("\x60\x60\x60json")
                    .removesuffix("\x60\x60\x60")
                    .strip()
                )
                shape = type(result).__name__
                if isinstance(result, list):
                    shape += (
                        "_ints" if all(type(z) is int for z in result) else "_mixed"
                    )
            except ValueError:
                shape = "non_json"
        info = dict(
            finish=status,
            error=bool(data.get("error")),
            model_match=data.get("model") == state["model"],
            shape=shape,
            usage={
                k: v
                for k, v in (data.get("usage") or {}).items()
                if k in ("prompt_tokens", "completion_tokens") and type(v) is int
            },
        )
        state["responses"].append(info)
        return data


def collect(root, phase):
    check = root / "checks"
    folder = check / "trial" / VERSION
    version = campaign.experiment(root)["post_rollout"]
    ordered = ordered_rows(root)
    rows = candidates(ordered)
    signals = source_audit(root, rows, ordered)
    src = check / "source"
    alerts = read(src / "alerts.json")
    if alerts:
        a = read(src / "clearance.json")
        need(
            a["alerts"] == digest(src / "alerts.json")
            and a["structural"] == digest(src / "structural.json")
        )
        need({v["sample"] for v in alerts if v["category"]} == set(a["source_only"]))
        need(
            {v["sample"] for v in alerts if not v["category"]}
            == set(a["verified_placeholders"])
        )
    need(read(folder / "protocol.json")["policy"] == version)
    public = [
        r for r, z in zip(rows, signals, strict=True) if not z["gate"]["credential"]
    ]
    if phase == "blind":
        review_batch(check / "blind", public, signals, "a")
        return
    cohort = [
        r
        for r in public
        if (g := signals[r["n"] - 1]["gate"])["meta"] >= 15
        and not post_scan.blind(g["all_unseen_404"])
    ]
    judge = version["judge"]
    good, failed = completed(folder)
    diag = Diagnostics(folder)
    queue = []
    missing = []
    for i in range(0, len(cohort), 32):
        chunk = cohort[i : i + 32]
        for r, features in zip(chunk, training.run(chunk, screen=True), strict=True):
            n = r["n"]
            need(
                features["projection"] == r["projection_sha256"]
                and all(features[k] == v for k, v in signals[n - 1]["gate"].items())
            )
            for mode, parts in features["views"].items():
                body = post.request(judge["model"], mode, parts)
                h = sha(body)
                key = post.cache_key(r, mode, h, version)
                exists = post.cache_path(folder, key).exists()
                if exists:
                    post.classify(folder, version, r, mode, parts, True)
                    need(h in good)
                    continue
                need(h not in good)
                if failed[h]:
                    missing.append((n, mode, h, failed[h]))
                    if phase != "retry" or failed[h] != 3:
                        continue
                    # An explicit second pass is only for previously exhausted invalid outputs.
                    attempts = [
                        f
                        for f in (folder / "attempts").glob("*.start")
                        if read(f)["request"] == h
                    ]
                    need(
                        all(
                            read(f.with_suffix(".end"))["status"] == "invalid"
                            for f in attempts
                        )
                    )
                elif phase != "fill":
                    continue
                queue.append((r, mode, parts, h))
    print(
        "uncached",
        len(queue),
        "isolated",
        [(n, m, h[:12], z) for n, m, h, z in missing],
        flush=True,
    )
    need(len({z[-1] for z in queue}) == len(queue))

    def run(job):
        r, m, parts, h = job
        if grade.quota(judge).paused():
            raise RuntimeError("service paused")
        state = dict(
            n=r["n"],
            model=judge["model"],
            mode=m,
            request=h,
            started=time.time(),
            responses=[],
        )
        diag.local.info = state
        try:
            post.classify(folder, version, r, m, parts, False)
            state["valid"] = True
        except ValueError as e:
            if str(e) != "no valid post-rollout judgment":
                raise
            state["valid"] = False
            print("isolated", r["n"], m, state["responses"], flush=True)
        finally:
            freeze(check / "diagnostics" / (h + "-" + str(failed[h]) + ".json"), state)

    with patch.object(post, "json", diag), ThreadPoolExecutor(4) as pool:
        list(pool.map(run, queue))
    good, failed = completed(folder)
    print("cache", len(good), "unresolved", len(failed.keys() - good), flush=True)


def resume_review(root):
    """Rebuild requests from source, retry format failures only, leave valid votes intact."""
    import re
    from screen import assess, blind, request_sha, review_files

    ordered = ordered_rows(root)
    rows = candidates(ordered)
    signals = source_audit(root, rows, ordered)
    audit = root / "checks/blind"
    journal = audit / "votes.jsonl"
    events = [json.loads(line) for line in journal.read_bytes().splitlines()]
    previous = {}
    for x in events:
        previous.setdefault((x["seq"], x["mode"]), []).append(x)
    parse, infer = blind.parse, blind.infer
    local = threading.local()

    def verified(obj, mode, seq):
        past = previous.get((seq, mode), [])
        h = request_sha(obj, mode)
        need(
            all(
                x["input_sha256"] == h
                and x["status"]
                in (
                    "start",
                    "ValueError",
                    "KeyError",
                    "TypeError",
                    "IndexError",
                    "AttributeError",
                )
                for x in past
            )
        )
        need(sum(x["status"] == "start" for x in past) <= 3)
        local.identity = h
        try:
            return infer(obj, mode, seq)
        finally:
            del local.identity

    def check(content, turns):
        try:
            return parse(content, turns)
        except (KeyError, TypeError, ValueError):
            if not hasattr(local, "identity"):
                raise
        info = dict(
            input_sha256=local.identity, response=sha(content.encode()), turns=turns
        )
        try:
            v = json.loads(
                content.strip()
                .removeprefix("\x60\x60\x60json")
                .removesuffix("\x60\x60\x60")
                .strip()
            )
        except ValueError:
            v = None
        info["type"] = type(v).__name__
        if type(v) is list and len(v) == 4:
            allowed = set.union(*blind.VALID.values())
            info["category"] = (
                v[0] if type(v[0]) is str and v[0] in blind.VALID else "unknown"
            )
            info["grounds"] = (
                v[1] if type(v[1]) is str and v[1] in allowed else "unknown"
            )
            info["types"] = [type(i).__name__ for i in v[2:]]
            info["bounds"] = [
                i if type(i) is int and -1 <= i <= 1000 else None for i in v[2:]
            ]
            for i in (2, 3):
                if type(v[i]) is str and re.fullmatch("0|[1-9][0-9]{0,3}", v[i]):
                    v[i] = int(v[i])
        proof = audit / "format" / local.identity / (info["response"] + ".json")
        try:
            valid = parse(json.dumps(v), turns)
        except (KeyError, TypeError, ValueError):
            freeze(proof, dict(**info, accepted=False))
            raise ValueError() from None
        freeze(proof, dict(**info, accepted=True, normalized=valid))
        return valid

    with patch.object(blind, "infer", verified), patch.object(blind, "parse", check):
        assess(root, ordered, rows, signals)
    review_files(root)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        root = root_for(int(sys.argv[1]))
        phase = sys.argv[2]
        need(phase in ("fill", "retry", "blind", "assess"))
        with ledger.locked(root / "checks/independent"):
            if phase == "assess":
                resume_review(root)
            else:
                collect(root, phase)
    except Exception as exc:
        fail(exc)
