"""Continue independent screening after a failed transport or format batch."""

from collections import Counter
import json
import os
import sys
import threading
import time
from types import SimpleNamespace
import urllib.request
from unittest.mock import patch

from series import read, sha, freeze, digest, need, fail, root_for, VERSION
from screen import review_batch, source_audit
from proof import candidates, ordered_rows, policy
import training
from training import post_rollout as post, post_scan, review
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
    version = policy(root)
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
    if (folder / "protocol.json").exists():
        need(read(folder / "protocol.json")["policy"] == version)
    else:
        need((check / "review-workers.json").exists())
    public = [
        r for r, z in zip(rows, signals, strict=True) if not z["gate"]["credential"]
    ]
    if phase == "blind":
        review_batch(check / "blind", public, signals, "a")
        return
    fill_trial(root, phase, version, rows, signals)


def fill_trial(root, phase, version, rows, signals):
    check = root / "checks"
    folder = check / "trial" / VERSION
    cohort = [
        r
        for r in rows
        if not (g := signals[r["n"] - 1]["gate"])["credential"]
        and g["meta"] >= 15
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

    if queue:
        with patch.object(post, "json", diag):
            review.dispatch(check, "screen", [queue], run, grade.quota(judge).paused)
    good, failed = completed(folder)
    print("cache", len(good), "unresolved", len(failed.keys() - good), flush=True)


def offset_turns(obj, diagnostic, h):
    """Only accept offsets when the exact returned bytes match two displayed labels."""
    from itertools import product
    from screen import blind

    d = diagnostic
    need(d["input_sha256"] == h and not d["accepted"] and d["turns"] == obj["turns"])
    need(d["category"] in blind.VALID and d["category"] != "KEEP")
    need(d["grounds"] in blind.VALID[d["category"]] and d["types"] == ["int", "int"])
    offsets = [
        (t, int(name[9:]))
        for t, name, _ in obj["evidence"]
        if name.startswith("thinking@")
    ]
    matches = []
    for (t, i), (u, j), comma in product(offsets, offsets, [",", ", "]):
        if not (t <= u and i > obj["turns"] and j > obj["turns"] and (t < u or i <= j)):
            continue
        raw = json.dumps([d["category"], d["grounds"], i, j], separators=(comma, ":"))
        if sha(raw.encode()) == d["response"]:
            matches.append((t, u, i, j))
    # A single-turn review can mix the sole turn number and a printed
    # thinking@ offset. Verify the exact response bytes with no text search.
    if (
        not matches
        and obj["turns"] == 1
        and offsets
        and all(t == 1 for t, _ in offsets)
    ):
        for (_, j), comma in product(offsets, [",", ", "]):
            if j <= 1:
                continue
            raw = json.dumps(
                [d["category"], d["grounds"], 1, j], separators=(comma, ":")
            )
            if sha(raw.encode()) == d["response"]:
                matches.append((1, 1, 1, j))
    if (
        not matches
        and obj["turns"] == 1
        and d.get("bounds")
        and all(type(x) is int for x in d["bounds"])
    ):
        # The location is invalid as a turn range. All available excerpts belong to
        # the one real turn. Retain the out-of-range numbers as returned, without
        # assuming that the model meant a particular passage.
        i, j = d["bounds"]
        need(1 <= i <= j <= len(offsets) and j > 1 and all(t == 1 for t, _ in offsets))
        for comma in [",", ", "]:
            raw = json.dumps(
                [d["category"], d["grounds"], i, j], separators=(comma, ":")
            )
            if sha(raw.encode()) == d["response"]:
                matches.append((1, 1, i, j))
    need(len(matches) == 1)
    t, u, i, j = matches[0]
    result = blind.parse(json.dumps([d["category"], d["grounds"], t, u]), obj["turns"])
    return result, [i, j]


def review_client(module, seconds):
    """Change only the socket deadline in a frozen judge module, never its wire bytes."""
    original = module.urllib.request

    def opener(*args):
        client = original.build_opener(*args)

        def send(request, *, timeout):
            need(timeout == 180)
            return client.open(request, timeout=seconds)

        return SimpleNamespace(open=send)

    api = SimpleNamespace(
        Request=original.Request,
        ProxyHandler=original.ProxyHandler,
        build_opener=opener,
    )
    return patch.object(
        module, "urllib", SimpleNamespace(request=api, error=urllib.error)
    )


def fill_missing(root, rows, signals, previous, mode):
    """Only start absent reviews whose individual prerequisites are complete. Never publish a partial ordered result."""
    from screen import blind, audit, request_sha

    checks = root / "checks"
    folder = checks / "blind"
    protocol = read(folder / "protocol.json")
    need(protocol["policy"] == policy(root) and protocol["judge"] == blind.JUDGE)
    need(protocol["source"] == digest(checks / "source/summary.json"))
    need(mode in ("a", "b"))
    trial = checks / "trial" / VERSION
    need(digest(trial / "decisions.json") == read(trial / "decisions.sha256"))
    actions = read(trial / "decisions.json")
    fresh = []
    first = {}
    for r, z, v in zip(rows, signals, actions, strict=True):
        n = r["n"]
        need(z["sample"] == v["sample_sha256"] == r["sample_sha256"])
        if z["gate"]["credential"] or (n, mode) in previous:
            continue
        if mode == "b":
            votes = [x for x in previous.get((n, "a"), []) if x["status"] == "ok"]
            if not votes:
                continue
            need(len(votes) == 1)
            first[n] = votes[0]
            if (first[n]["result"][0] == "KEEP") == (v["action"] == "KEEP"):
                continue
        fresh.append(r)
    width = review.settings(checks)["view_batch"]
    blind.OUT = folder
    blind.setup("votes")

    def groups():
        for i in range(0, len(fresh), width):
            group = fresh[i : i + width]
            jobs = []
            for r, v in zip(group, audit.remote(group, "view"), strict=True):
                z = signals[r["n"] - 1]
                need(z["sample"] == r["sample_sha256"] and not z["gate"]["credential"])
                if mode == "b":
                    initial = blind.evidence(z["signals"], v["a"], "a")
                    rec = first[r["n"]]
                    need(rec["input_sha256"] == request_sha(initial, "a"))
                    need(
                        blind.parse(json.dumps(rec["result"]), initial["turns"])
                        == rec["result"]
                    )
                obj = blind.evidence(z["signals"], v["a"], mode)
                need(not post_scan.credential(json.dumps(obj, ensure_ascii=False)))
                key = post.cache_key(r, mode, request_sha(obj, mode), protocol)
                need(not post.cache_path(folder, key).exists())
                jobs.append((r["n"], obj))
            yield jobs

    def one(job):
        n, obj = job
        response = blind.infer(obj, mode, n)
        if response[0] == "ERROR" and response[1] == "ValueError":
            print("isolated format", mode, n, flush=True)
            return
        need(response[0] != "ERROR")

    def snapshot():
        with blind.guard:
            return list(review.attempts(checks, mode))

    print("unattempted reviews", mode, len(fresh), flush=True)
    review.dispatch(
        checks,
        mode,
        groups(),
        one,
        lambda: blind.quota.paused() or blind.stopped.is_set(),
        snapshot=snapshot,
    )


def timeout_receipts(events, request):
    """Accept only three closed, matching transport timeouts without a verdict."""
    need(len(events) == 6)
    attempts = []
    for i in range(3):
        start, end = events[2 * i : 2 * i + 2]
        need(start["input_sha256"] == end["input_sha256"] == request)
        need(start["status"] == "start" and end["status"] == "TimeoutError")
        need(start["uuid"] == end["uuid"] and start["attempt"] == end["attempt"] == i)
        need(
            start["started"] == end["started"]
            and end["ended"] - start["started"] >= 180
        )
        attempts.append(start["uuid"])
    need(len(set(attempts)) == 3)
    return attempts


def resume_review(root, *, fill=None):
    """Rebuild requests from source, retry format failures only, leave valid votes intact."""
    import re
    import screen
    from screen import assess, blind, request_sha, review_files

    ordered = ordered_rows(root)
    rows = candidates(ordered)
    signals = source_audit(root, rows, ordered)
    audit = root / "checks/blind"
    journal = audit / "votes.jsonl"
    events = (
        [json.loads(line) for line in journal.read_bytes().splitlines()]
        if journal.exists()
        else []
    )
    previous = {}
    for x in events:
        previous.setdefault((x["seq"], x["mode"]), []).append(x)
    parse, infer = blind.parse, blind.infer
    local = threading.local()

    # Preserve the original failed attempts in the service ledger. Bind the offline
    # interpretation to both the request and response hashes, without billing a new vote.
    decoded = {}
    valid = screen.journal(journal)
    for (seq, mode), attempts in previous.items():
        if (seq, mode) in valid or len(attempts) < 6:
            continue
        row = rows[seq - 1]
        x = signals[seq - 1]
        need(
            row["n"] == seq
            and x["sample"] == row["sample_sha256"]
            and not x["gate"]["credential"]
        )
        (view,) = screen.audit.remote([row], "view")
        obj = blind.evidence(x["signals"], view["a"], mode)
        h = request_sha(obj, mode)
        need(not post_scan.credential(json.dumps(obj, ensure_ascii=False)))
        need(all(e["input_sha256"] == h for e in attempts))
        files = list((audit / "format" / h).glob("*.json"))
        if not files:
            continue
        need(
            len(files) == 1
            and all(e["status"] in ("start", "ValueError") for e in attempts)
        )
        diag = read(files[0])
        try:
            result, offsets = offset_turns(obj, diag, h)
        except (KeyError, ValueError):
            continue
        rec = dict(
            seq=seq,
            mode=mode,
            input_sha256=h,
            status="ok",
            result=result,
            origin="single_turn_scope"
            if offsets == diag.get("bounds")
            and obj["turns"] == 1
            and max(offsets) <= len(obj["evidence"]) - 1
            else "verified_excerpt_offsets",
            **(
                {"bounds": offsets}
                if offsets == diag.get("bounds")
                and obj["turns"] == 1
                and max(offsets) <= len(obj["evidence"]) - 1
                else {"offsets": offsets}
            ),
            response_sha256=diag["response"],
            diagnostic=digest(files[0]),
            attempts=[e["uuid"] for e in attempts if e["status"] == "ValueError"],
        )
        freeze(audit / "normalized" / (h + ".json"), rec)
        decoded[seq, mode] = rec
        print(rec["origin"], seq, mode, len(rec["attempts"]), flush=True)

    original_journal = screen.journal

    def with_offsets(log):
        direct = original_journal(log)
        need(not direct.keys() & decoded.keys())
        return direct | decoded

    original_record = blind.record

    def record(event):
        if event["status"] == "start" and getattr(local, "recovery", False):
            if event["attempt"] != 0:
                raise RuntimeError("review recovery attempt consumed")
            need(event["input_sha256"] == local.identity)
        original_record(event)

    def verified(obj, mode, seq):
        past = previous.get((seq, mode), [])
        h = request_sha(obj, mode)
        local.recovery = any(x["status"] == "TimeoutError" for x in past)
        if local.recovery:
            attempts = timeout_receipts(past, h)
            transport = read(root / "checks/review-transport.json")
            need(transport["timeout"] > 180)
            freeze(
                root / "checks/diagnostics" / (h + "-timeout.json"),
                dict(
                    n=seq,
                    mode=mode,
                    request=h,
                    prior=attempts,
                    timeout=transport["timeout"],
                    sample_sha256=rows[seq - 1]["sample_sha256"],
                    transport=digest(root / "checks/review-transport.json"),
                ),
            )
        need(
            all(
                x["input_sha256"] == h
                and x["status"]
                in (
                    "start",
                    "TimeoutError",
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
        local.obj = obj
        try:
            return infer(obj, mode, seq)
        finally:
            del local.recovery
            del local.identity
            del local.obj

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
            try:
                valid, offsets = offset_turns(
                    local.obj, dict(**info, accepted=False), local.identity
                )
            except (KeyError, TypeError, ValueError):
                freeze(proof, dict(**info, accepted=False))
                raise ValueError() from None
            if (
                offsets == info.get("bounds")
                and turns == 1
                and max(offsets) <= len(local.obj["evidence"]) - 1
            ):
                info["origin"] = "single_turn_scope"
            else:
                info["offsets"] = offsets
        freeze(proof, dict(**info, accepted=True, normalized=valid))
        return valid

    with (
        patch.object(blind, "record", record),
        patch.object(blind, "infer", verified),
        patch.object(blind, "parse", check),
        patch.object(screen, "journal", with_offsets),
    ):
        if fill:
            return fill_missing(root, rows, signals, previous, fill)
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
