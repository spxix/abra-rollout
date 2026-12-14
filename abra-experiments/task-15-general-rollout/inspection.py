"""Verify flagged interactions in place. The host returns categorical evidence only."""

import inspect
import json
import os
import shlex
import sys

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
            jobs.append(dict(n=z["n"], source=a["source"], projection=z["projection"]))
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


if __name__ == "__main__":
    os.umask(0o077)
    try:
        r = root_for(int(sys.argv[1]))
        clearance(r)
    except Exception as exc:
        fail(exc)
