"""Verify flagged interactions in place. The host returns categorical evidence only."""

import inspect
import json
import os
import shlex
import sys
import re

from series import root_for, read, digest, freeze, need, fail, sha, encoded
from backends import analysis_host
from core import campaign, ledger
import training


def credentials(reader, row):
    from collections import Counter
    import re, json, post_scan as ps

    records, _ = reader.source_rows(row["source"])
    ms, tools, _ = reader.project(records)
    assert reader.fingerprint([ms, tools]) == row["projection"]
    tags = Counter()
    examples = set()
    for m in ms:
        chunks = [ps.text(m["content"]), m.get("reasoning_content", "")]
        chunks.extend(
            json.dumps(c["function"]["arguments"], ensure_ascii=False)
            for c in m.get("tool_calls", [])
        )
        for part in chunks:
            if ps.credential(part):
                tags[(m["role"], ps.credential(part))] += 1
            for pat in [ps.ASSIGN, ps.TOKEN, ps.secret]:
                for hit in pat.finditer(part):
                    val = hit[1] if pat is ps.ASSIGN else hit[0].split()[-1]
                    ctx = part[max(0, hit.start() - 1000) : hit.end() + 1000]
                    if pat is ps.secret and re.search(
                        r"(?i)password|access[_-]?token|api[_-]?key|PRIVATE KEY", hit[0]
                    ):
                        continue
                    if pat is ps.ASSIGN:
                        kind = "placeholder" if ps.placeholder(val, ctx) else "opaque"
                    elif pat is ps.TOKEN:
                        kind = (
                            "provider" if ps.credential(hit[0]) else "nonsecret-pattern"
                        )
                    else:
                        kind = ps.credential(val) or "identifier"
                    traits = []
                    for tag, rx in {
                        "test_word": r"(?i)dummy|mock|sample|test|placeholder|fake|example|template|changeme",
                        "keyboard_sequence": r"(?i)12345|abcdef|qwerty|00000|xxxxx",
                        "structured_words": r"^[a-zA-Z]+(?:[_-][a-zA-Z]+){2,}[0-9]*$",
                        "pem": r"PRIVATE KEY",
                        "algorithm": r"^sk-(?:ecdsa|ssh|ed25519)",
                        "base64_like": r"[+/=]",
                        "upper": r"[A-Z]",
                        "lower": r"[a-z]",
                        "digit": r"\d",
                        "repeated": r"^(.{1,8})\1{2,}$",
                        "hexadecimal": r"^[a-fA-F0-9]+$",
                        "secret_word": r"(?i)password|secret|auth|token|access|credential",
                        "private_label": r"(?i)private|internal|secure",
                    }.items():
                        if re.search(rx, val):
                            traits.append(tag)
                    if re.search(
                        r"(?i)dummy|sample|test|fixture|example|template|mock|placeholder",
                        ctx,
                    ):
                        traits.append("example_nearby")
                    examples.add((kind, tuple(sorted(traits))))
    return dict(
        n=row["n"],
        checks=sorted((r, k, v) for (r, k), v in tags.items()),
        shape=sorted(examples),
    )


def remote(root, fn, selected):
    analysis_host.configure(read(root / "runtime.json"))
    signals = [
        z
        for file in sorted((root / "checks/source").glob("source-*.json"))
        for z in read(file)
    ]
    by_key = {z["sample"]: z for z in signals if z["n"] in selected}
    need(len(selected) == len(by_key))
    jobs = []
    for n in campaign.experiment(root)["shards"]:
        b = root / n
        for s in ledger.manifest(b, campaign.BASE, archived=True):
            fp = sha(encoded(vars(s)))
            if fp not in by_key:
                continue
            z = by_key[fp]
            a = read(b / s.path / "answer.json")["artifacts"]
            jobs.append(
                dict(
                    n=z["n"],
                    item=z["signals"]["item"],
                    source=a["source"],
                    projection=z["projection"],
                )
            )
    need(len(jobs) == len(selected))
    boot = (
        inspect.getsource(fn)
        + "\n"
        + training.BOOT.replace(
            "output=post_scan.inspect(reader,item)",
            "output=" + fn.__name__ + "(reader,item)",
        )
    )
    if not selected:
        return []
    reply = analysis_host.ssh(
        "umask 077; python3 -B -c " + shlex.quote(boot),
        encoded(dict(bundle=training.bundle(screen=True), screen=True, jobs=jobs)),
        timeout=600,
    )
    rows = sorted(map(json.loads, reply.splitlines()), key=lambda x: x["n"])
    need(sorted(selected) == [z["n"] for z in rows])
    return rows


def clearance(root):
    src = root / "checks/source"
    alerts = read(src / "alerts.json")
    verified = remote(root, credentials, {a["n"] for a in alerts})
    for a, v in zip(alerts, verified, strict=True):
        need(a["n"] == v["n"] and bool(a["category"]) == bool(v["checks"]))
    freeze(
        src / "structural.json",
        dict(
            alerts=digest(src / "alerts.json"),
            audit=sha(inspect.getsource(credentials).encode()),
            rows=verified,
        ),
    )
    print("structural checks", len(verified))


def repository_checks(root):
    """Locate matching repository lines against prior file contents and later edits."""
    from unittest.mock import patch
    from core import decisions
    import screen

    analysis_host.configure(read(root / "runtime.json"))
    folder = root / "checks/source"
    original = read(folder / "swe.json")
    ordered = []
    for name, shard in campaign.experiment(root)["shards"].items():
        if "swe_rebench" not in shard["units"]:
            continue
        b = root / name
        rows = ledger.manifest(b, campaign.BASE, archived=True)
        ordered.extend((b, s, d) for s, d in decisions.effective(b, rows).items())
    worker = screen.exposure_worker()
    worker = worker.replace(
        "    flow = [",
        r"""
    chronology["context"]=[]
    previous=set()
    for i,(key,act) in enumerate(actions.items(),1):
        result = replies[key]
        cmd = str(act["arguments"].get("command",""))
        lines = "\n".join(x.get("text","") for x in result["content"]).splitlines()
        for e in chronology["reads"]:
            if e["call"]!=i or e["after_edit"] or not e["signed"]:
                continue
            ref = markers[e["source"]]
            plus = {h(x[1:].strip()) for x in lines if x.startswith("+") and h(x.rstrip()) in ref["signed"]}
            minus = {h(x[1:].strip()) for x in lines if x.startswith("-") and h(x.rstrip()) in ref["signed"]}
            fresh=plus-previous
            later=set().union(*(v for j,v in writes.items() if j>i and not list(replies.values())[j-1]["isError"]))
            chronology["context"].append(dict(
                call=i,source=e["source"],plus=len(plus),minus=len(minus),
                new=len(fresh),later=len(fresh & later),
                methods=[w for w in ["log","show","diff","checkout","reflog","fsck","fetch","cat-file","cherry-pick"] if re.search(r"\bgit\s+"+w+r"\b",cmd)],
                diffs=sum(x.startswith("diff --git") for x in lines),
                commits=sum(bool(re.match(r"^commit [0-9a-f]{40}",x)) for x in lines),
                ids=e["ids"],blocks=e["blocks"],failed=e["error"]))
        for x in lines:
            previous.add(h(x.strip()))
            if x.startswith(("+","-")):previous.add(h(x[1:].strip()))
    flow = [""",
    )
    with patch.object(screen, "exposure_worker", return_value=worker):
        values = screen.swe_proofs(screen.candidates(ordered), ordered)
    supplemental = []
    for old, z in zip(original, values, strict=True):
        context = z["extras"].pop("context")
        need(z == old)
        supplemental.append(dict(sample=z["sample"], context=context))
    freeze(
        folder / "repository.json",
        dict(source=digest(folder / "swe.json"), checks=supplemental),
    )
    print("repository checks", len(supplemental))


def numeric_ids(content):
    """Only normalize canonical decimal IDs. No prose, floats, signs or ranges."""
    value = json.loads(
        content.strip().removeprefix("```json").removesuffix("```").strip()
    )
    need(type(value) is list)
    items = []
    for x in value:
        if type(x) is str and re.fullmatch(r"[1-9]|1[0-2]", x):
            x = int(x)
        need(type(x) is int and 1 <= x <= 12)
        items.append(x)
    return items


def focus_ids(content, diagnostic):
    """An explicit neutral label and an omitted key both mean N on the same segment."""
    entries = json.loads(
        content.strip().removeprefix("```json").removesuffix("```").strip(),
        object_pairs_hook=lambda pairs: tuple(pairs),
    )
    need(type(entries) is tuple)
    diagnostic["entries"] = [
        [
            k if re.fullmatch(r"[1-9]|1[0-2]", k) else "invalid",
            v if type(v) is str and re.fullmatch("[KCVNG]", v) else type(v).__name__,
        ]
        for k, v in entries
    ]
    need(len(entries) == len(dict(entries)))
    need(
        all(
            re.fullmatch(r"[1-9]|1[0-2]", k) and v in ("K", "C", "V", "N")
            for k, v in entries
        )
    )
    return {k: v for k, v in entries if v != "N"}


def format_recovery(root, n, mode, request_digest):
    """A single audited recovery on the identical request, only for diagnosed type errors."""
    from unittest.mock import patch
    from training import post_rollout as post
    from proof import ordered_rows, candidates, policy as active_policy
    from series import VERSION

    folder = root / "checks" / "trial" / VERSION
    diagnostics = root / "checks/diagnostics"
    keyfile = diagnostics / (request_digest + "-format.json")
    need(not keyfile.exists() and mode in ("a", "b", "focus"))
    records = [read(f) for f in diagnostics.glob(request_digest + "-*.json")]
    need(
        records
        and all(
            not z["valid"]
            and z["request"] == request_digest
            and z["n"] == n
            and z["mode"] == mode
            for z in records
        )
    )
    need(
        any(
            a["shape"] == ("dict" if mode == "focus" else "list_mixed")
            and a["finish"] == "stop"
            and a["model_match"]
            for z in records
            for a in z["responses"]
        )
    )
    starts = [
        f
        for f in (folder / "attempts").glob("*.start")
        if read(f)["request"] == request_digest
    ]
    need(
        len(starts) == 6
        and all(read(f.with_suffix(".end"))["status"] == "invalid" for f in starts)
    )
    policy = active_policy(root)
    need(policy == read(folder / "protocol.json")["policy"])
    row = candidates(ordered_rows(root))[n - 1]
    (actual,) = training.run([row], screen=True)
    need(actual["projection"] == row["projection_sha256"] and not actual["credential"])
    parts = actual["views"][mode]
    body = post.request(policy["judge"]["model"], mode, parts)
    need(sha(body) == request_digest)
    k = post.cache_key(row, mode, request_digest, policy)
    need(not post.cache_path(folder, k).exists())
    parse = post.labels

    def normalize(m, content):
        need(m == mode)
        result = dict(
            request=request_digest,
            sample=row["sample_sha256"],
            mode=m,
            projection=row["projection_sha256"],
            policy=k["policy"],
            response=sha(content.encode()),
            previous_invalid=len(starts),
        )
        try:
            v = focus_ids(content, result) if m == "focus" else numeric_ids(content)
            labels = parse(m, json.dumps(v))
        except (ValueError, TypeError):
            freeze(keyfile, dict(**result, accepted=False))
            raise RuntimeError("noncanonical vote") from None
        freeze(keyfile, dict(**result, accepted=True, labels=labels, numeric_ids=v))
        return labels

    with patch.object(post, "labels", normalize):
        vote = post.classify(folder, policy, row, mode, parts, False)
    need(vote == post.classify(folder, policy, row, mode, parts, True))
    print("request verified", n, mode, vote["input_sha256"], vote["labels"])


if __name__ == "__main__":
    os.umask(0o077)
    try:
        r = root_for(int(sys.argv[1]))
        if sys.argv[2:3] == ["format"]:
            with ledger.locked(r / "checks/independent"):
                format_recovery(r, int(sys.argv[3]), sys.argv[4], sys.argv[5])
        elif sys.argv[2:] == ["swe"]:
            repository_checks(r)
        else:
            clearance(r)
    except Exception as exc:
        fail(exc)
