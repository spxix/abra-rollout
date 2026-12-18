"""Analyze selection and file order, keeping original K3 tokens separate from the projected 1214 tokens."""

import json
import sys
from collections import Counter
from itertools import groupby
from pathlib import Path
from statistics import median

from ablation import SPECIAL, mix_indices
from evidence import REPO, read, require, sha
from loader_gate import stable

SEAL = "305acc08b45f6d2f47442591bbe1b18463ccd40b10a95c499c6d6723156dee61"


def source_rows():
    sys.path.insert(0, str(REPO / "abra-experiments/task-16-general-rollout"))
    import retention

    batches = retention.batches
    root = batches.root_for(5)
    batches_by_name = batches.accepted(5)
    batches_by_name[root.name] = batches.series.contribution(root)
    path = root / "checks/retention.json"
    require(sha(path.read_bytes()) == SEAL)
    seal = read(path)
    data = []
    for p in batches.HISTORY + [batches.root_for(i) for i in range(1, 6)]:
        info = batches_by_name[p.name]
        sample = retention.scan(p, info)
        require(seal["batches"][p.name] == retention.summarize(sample))
        path = p / "post-rollout" / info["screen"] / "decisions.json"
        checks = (
            p.parent / "checks/whole-v1"
            if p.parent == batches.series.OLD
            else p / "checks"
        )
        release = (checks / "delivery.json").read_bytes()
        require(sha(release) == info["delivery"])
        seal_hash = json.loads(release)["screen"]["decisions_sha256"]
        payload = path.read_bytes()
        require(sha(payload) == seal_hash)
        votes = json.loads(payload)
        require(
            all(
                v["reasons"] in ([], ["GAME"], ["CREDENTIAL"], ["BLIND"])
                and v["action"] == ("DROP" if v["reasons"] else "KEEP")
                for v in votes
            )
            and Counter((v["item"], v["tokens"], v["action"] == "KEEP") for v in votes)
            == Counter(
                (i, totals[2], status == "retained")
                for i, _, status, totals in sample
                if status in ("retained", "screen_exclusion")
            )
        )
        yield (
            sample,
            [(v["item"], v["tokens"], v["reasons"][0]) for v in votes if v["reasons"]],
        )
        data.extend(sample)
    require(
        len(data) == 10000 and retention.summarize(data) == seal["cumulative"]["total"]
    )


def batch_profile(rows):
    total = sum(x["loss"] for x in rows)
    groups = [k for k, _ in groupby(x["item"] for x in rows)]
    return {
        "rows": len(rows),
        "runs": len(groups),
        "domains": len(set(groups)),
        "loss": total,
        "swe_tmax": sum(x["loss"] for x in rows if x["item"] in SPECIAL) / total,
        "final": sum(x["final_text"] for x in rows) / total,
    }


def order_profile(rows, width, offset=0):
    """Adjacent disjoint blocks of rows. Actual optimizer batch sizes are unknown."""
    blocks = [rows[i : i + width] for i in range(offset, len(rows) - width + 1, width)]
    composition = [{x["item"] for x in block} for block in blocks]
    return {
        "blocks": len(blocks),
        "width": width,
        "single": sum(len(c) == 1 for c in composition),
        "median_domains": median(len(c) for c in composition),
        "only_swe_tmax": sum(c <= SPECIAL for c in composition),
        "no_swe_tmax": sum(c.isdisjoint(SPECIAL) for c in composition),
    }


def order_check(rows):
    ids = [x["key"] for x in rows]
    ordered = mix_indices(ids)
    control = [rows[i] for i in ordered]
    seeded = mix_indices(ids, seed=1214, epoch=0)
    require(sorted(seeded) == sorted(ordered) == list(range(len(rows))))
    other = [rows[i] for i in seeded]
    return {
        "input_ids_sha256": stable(ids),
        "permutation_sha256": stable(ordered),
        "seed1214_epoch0_sha256": stable(seeded),
        "release": batch_profile(rows),
        "prefix": {str(n): batch_profile(rows[:n]) for n in (128, 256, 512, 1024)},
        "blocks": {
            str(n): {
                "release": order_profile(rows, n),
                "by_content_digest": order_profile(control, n),
                "seed1214_epoch0": order_profile(other, n),
                "fewest_single_across_offsets": min(
                    order_profile(rows, n, offset)["single"] for offset in range(n)
                ),
            }
            for n in (16, 32, 64, 128)
        },
    }


def marker_counter(tok):
    """Count exact spellings in stored strings, before rendering. No string data in the result."""
    import re

    seal = read(REPO / "general-rollout/training/tokenizer.json")
    raw = (Path("/SPXvePFS/model/Kimi-K3.1-Pro") / "tokenizer_config.json").read_bytes()
    require(sha(raw) == seal["assets"]["tokenizer_config.json"])
    k3 = {t["content"] for t in json.loads(raw)["added_tokens_decoder"].values()}
    native = {t.content for t in tok.get_added_tokens_decoder().values()}
    other = {"<thought>", "</thought>", "<|endoftext|>"}
    require(not (native | k3) & other)
    tags = native | k3 | other
    # Scan the two kinds of brackets separately to preserve nested or adjacent matches.
    patterns = [re.compile(r"<[^<>]{1,36}>"), re.compile(r"\[[^\[\]]{1,36}\]")]
    extra = [t for t in tags if not any(p.fullmatch(t) for p in patterns)]
    counts = {name: Counter() for name in ("assistant", "other", "tools")}

    def scan(x, group):
        if isinstance(x, str):
            for p in patterns:
                for m in p.finditer(x):
                    if m[0] in tags:
                        counts[group][m[0]] += 1
            for item in extra:
                if item in x:
                    counts[group][item] += x.count(item)
        elif isinstance(x, (list, dict)):
            for item in x:
                scan(item, group)
            if isinstance(x, dict):
                for item in x.values():
                    scan(item, group)

    def summarize():
        return {
            "k3_config": len(k3),
            "ds_added": len(native),
            "counts": {
                k: {
                    "k3": sum(n for t, n in tally.items() if t in k3),
                    "native": sum(n for t, n in tally.items() if t in native),
                    "thought_like": tally["<thought>"] + tally["</thought>"],
                    "unrelated_end": tally["<|endoftext|>"],
                }
                for k, tally in counts.items()
            },
            "token_lengths": {
                k: len(tok.encode(t, add_special_tokens=False).ids)
                for k, t in (
                    ("unrelated_end", "<|endoftext|>"),
                    ("thought_like", "<thought>"),
                    ("eos", "<｜end▁of▁sentence｜>"),
                )
            },
        }

    return scan, summarize


def tool_headers(rows):
    """Scan original values separately from the four synthetic tool-header probes."""
    from types import SimpleNamespace

    import pyarrow.parquet as pq
    import tokenizers
    from delivery import attach
    from evidence import DELIVERY, DS
    from remote import ABI, PINS

    require(sha(Path(tokenizers.tokenizers.__file__).read_bytes()) == ABI)
    for name in ("encoding/encoding.py", "tokenizer.json"):
        require(sha((DS / name).read_bytes()) == PINS[name])
    sys.path.insert(0, str(DS / "encoding"))
    import encoding

    require(
        Path(encoding.__file__).resolve() == (DS / "encoding/encoding.py").resolve()
    )
    tokenizer = SimpleNamespace(
        backend_tokenizer=tokenizers.Tokenizer.from_file(str(DS / "tokenizer.json"))
    )
    scan, markers = marker_counter(tokenizer.backend_tokenizer)

    def rendered(tools):
        prompt = encoding.encode_messages(
            attach([{"role": "user", "content": "ok"}], tools),
            thinking_mode="thinking",
            reasoning_effort="max",
            drop_thinking=False,
        )
        return encoding.tokenize_prompt(prompt, tokenizer)

    signatures = {}
    seen = 0
    files = read(
        REPO / "abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json"
    )["files"]
    for item in files:
        path = DELIVERY / item["name"]
        require(
            path.stat().st_mode & 0o777 == 0o600
            and sha(path.read_bytes()) == item["sha256"]
        )
        with pq.ParquetFile(path, page_checksum_verification=True) as source:
            for batch in source.iter_batches(
                batch_size=16, columns=["id", "tools", "messages"], use_threads=False
            ):
                for record in batch.to_pylist():
                    row = rows[seen]
                    seen += 1
                    require(record["id"] == row["key"])
                    tools = json.loads(record["tools"])
                    messages = json.loads(record["messages"])
                    require(
                        sha(
                            json.dumps(
                                [messages, tools],
                                ensure_ascii=False,
                                separators=(",", ":"),
                            ).encode()
                        )
                        == record["id"]
                    )
                    for m in messages:
                        scan(m, "assistant" if m["role"] == "assistant" else "other")
                    scan(tools, "tools")
                    require(bool(tools) == row["tool_decl"])
                    if not tools:
                        continue
                    signature = sha(
                        json.dumps(
                            tools, ensure_ascii=False, separators=(",", ":")
                        ).encode()
                    )
                    if signature not in signatures:
                        normalized = [
                            dict(
                                t,
                                function={
                                    **t["function"],
                                    "parameters": json.loads(
                                        json.dumps(
                                            t["function"]["parameters"], sort_keys=True
                                        )
                                    ),
                                },
                            )
                            for t in tools
                        ]
                        before, after = rendered(tools), rendered(normalized)
                        signatures[signature] = {
                            "domains": Counter(),
                            "turns": 0,
                            "changed": before != after,
                            "delta": len(after) - len(before),
                        }
                    summary = signatures[signature]
                    summary["domains"][row["item"]] += 1
                    summary["turns"] += row["turns"]
    require(
        seen == len(rows)
        and sum(sum(v["domains"].values()) for v in signatures.values())
        == sum(r["tool_decl"] for r in rows)
    )
    return signatures, markers()


def retention_summary(rows):
    sources = []
    exclusions = []
    i = 0
    shards = []
    for batch, dropped in source_rows():
        sources.extend(batch)
        exclusions.extend(dropped)
        expected = [
            (item, values[2])
            for item, _, status, values in batch
            if status == "retained"
        ]
        group = rows[i : i + len(expected)]
        require(expected == [(x["item"], x["k3_loss"]) for x in group])
        shards.append(batch_profile(group))
        i += len(expected)
    require(i == len(rows) and len(shards) == 10)

    def describe(item):
        items = [
            (status, values[2])
            for domain, _, status, values in sources
            if domain == item
        ]
        require(
            sum(label == "retained" for label, _ in items)
            == sum(x["item"] == item for x in rows)
        )
        return {
            "all": Counter(label for label, _ in items),
            "screen_reasons": {
                str(t): Counter(
                    reason
                    for domain, n, reason in exclusions
                    if domain == item and n >= t
                )
                for t in (0, 8192, 16384, 32768, 65536)
            },
            "unmeasured": sum(n is None for _, n in items),
            "k3_loss_at_least": {
                str(t): Counter(label for label, n in items if n is not None and n >= t)
                for t in (8192, 16384, 32768, 65536)
            },
        }

    return {
        "source": SEAL,
        "collected": len(sources),
        "retained": len(rows),
        "shards": shards,
        "datasets": {
            item: describe(item) for item in sorted({x["item"] for x in rows})
        },
    }
