"""Compare a loader's unpadded, unpacked sequences and label positions to the DeepSeek reference.

A trainer may import fingerprint() without dependencies. Pass one row at a time, before any
intentional reweighting. Do not log prompt, token or label arrays. Only compare digests.
"""

import hashlib
import json
from pathlib import Path

ASSISTANT, THINK, END_THINK, EOS, IMAGE = 128804, 128821, 128822, 1, 129264
COMPARE = (
    "full",
    "loss",
    "turns",
    "ids_sha256",
    "targets_sha256",
    "spans_sha256",
    "supervised_eos",
    "supervised_think_end",
    "masked_input",
    "invalid_spans",
)


def stable(values):
    return hashlib.sha256(
        json.dumps(values, separators=(",", ":")).encode()
    ).hexdigest()


def _segments(input_ids, loss_mask, next_token):
    seq = list(map(int, input_ids))
    if not seq:
        raise ValueError("empty sequence")
    mask = [bool(v > 0) for v in loss_mask]
    if next_token:
        if len(mask) == len(seq):
            if mask[-1]:
                raise ValueError(
                    "last next-token position must not cross a row boundary"
                )
            mask = mask[:-1]
        mask = [False] + mask
    if len(seq) != len(mask):
        raise ValueError("mask length")
    positions = [i for i, v in enumerate(mask) if v]
    starts = [i for i in positions if i == 0 or not mask[i - 1]]
    ends = [i + 1 for i in positions if i + 1 == len(seq) or not mask[i + 1]]
    spans = []
    bad = 0
    for lo, hi in zip(starts, ends, strict=True):
        middle = [i for i in range(lo, hi) if seq[i] == END_THINK]
        bad += int(
            lo < 2
            or seq[lo - 2 : lo] != [ASSISTANT, THINK]
            or seq[hi - 1] != EOS
            or len(middle) != 1
            or IMAGE in seq[lo:hi]
        )
        spans.append((lo, middle[0] if middle else -1, hi))
    return seq, mask, spans, bad


def verified_turns(input_ids, loss_mask, *, next_token=False):
    """Boundaries for ablation.spans on a verified, complete, unpacked 1214 row.

    Stops on an inconsistent local mask. Compare fingerprints against the released
    reference separately to catch entirely missing inputs and changed text.
    """
    seq, _, spans, bad = _segments(input_ids, loss_mask, next_token)
    if (
        not spans
        or bad
        or spans[-1][2] != len(seq)
        or len(spans) != seq.count(EOS)
        or [a for a, _, _ in spans]
        != [
            i + 2
            for i, x in enumerate(seq[:-1])
            if x == ASSISTANT and seq[i + 1] == THINK
        ]
    ):
        raise ValueError(
            "expected complete 1214 assistant spans before truncation and packing"
        )
    return spans


def fingerprint(input_ids, loss_mask, *, next_token=False):
    """Use positive weights on target positions. With next_token, mask[i] predicts ids[i+1]."""
    seq, mask, spans, bad = _segments(input_ids, loss_mask, next_token)
    targets = [t for a, _, b in spans for t in seq[a:b]]
    return {
        "full": len(seq),
        "loss": len(targets),
        "turns": len(spans),
        "ids_sha256": stable(seq),
        "targets_sha256": stable(targets),
        "spans_sha256": stable(spans),
        "supervised_eos": targets.count(EOS),
        "supervised_think_end": targets.count(END_THINK),
        "masked_input": not any(mask[: max(0, seq.index(ASSISTANT) + 2)])
        if ASSISTANT in seq
        else False,
        "invalid_spans": bad,
    }


def compare(expected, observed):
    if not expected:
        raise ValueError("no reference cases")
    return {
        k: [field for field in COMPARE if ref[field] != observed[k].get(field)]
        if k in observed
        else ["missing"]
        for k, ref in expected.items()
        if k not in observed or any(ref[f] != observed[k].get(f) for f in COMPARE)
    }


def population(observed):
    """Digest a mapping of Parquet id to fingerprint in canonical order, without revealing ids."""
    if not observed:
        raise ValueError("no loader outputs")
    return {
        "rows": len(observed),
        "fields": {
            field: stable([(k, observed[k].get(field)) for k in sorted(observed)])
            for field in COMPARE
        },
    }


def compare_population(reference, observed):
    obs = population(observed)
    errors = ["rows"] if obs["rows"] != reference["rows"] else []
    return errors + [
        name for name, h in reference["fields"].items() if h != obs["fields"][name]
    ]


def generate(*, workers=2):
    from evidence import CACHE, DELIVERY, HERE, read, require, save
    from remote import PINS, process

    rows = {
        d["key"]: dict(d, part=p.name[:-5])
        for p in sorted((CACHE / "delivery").glob("*.json"))
        for d in read(p)["rows"]
    }
    meta = {
        r["key"]: r
        for p in sorted((CACHE / "contract").glob("*.json"))
        for r in read(p)["rows"]
    }
    require(len(rows) == 7146 and set(rows) == set(meta))
    picks = {}

    def take(what, score, filter_):
        key = min(
            (i for i, v in rows.items() if i not in picks and filter_(v, meta[i])),
            key=lambda i: (score(rows[i]), i),
        )
        picks[key] = what

    near = lambda r: abs(r["loss"] - 3000)
    take("single_math", near, lambda x, y: x["item"] == "deepmath")
    take(
        "no_system",
        near,
        lambda x, y: not y["system"] and x["turns"] == 1 and not x["images"],
    )
    take("user_image", near, lambda x, y: x["images"] > 0 and not y["tool_image"])
    take("tool_image", near, lambda x, y: y["tool_image"])
    take(
        "tools_declared_not_used", near, lambda x, y: y["tool_decl"] and x["turns"] == 1
    )
    take("no_visible_reasoning", near, lambda x, y: x["empty_think"] > 0)
    take(
        "parallel_typed",
        lambda r: r["full"],
        lambda x, y: x["mixed_args"] > 0 and x["parallel"] and x["item"] == "workplace",
    )
    take("text_before_tool", lambda r: r["full"], lambda x, y: x["preamble"] > 0)
    take(
        "swe_medium",
        lambda r: r["full"],
        lambda x, y: x["item"] == "swe_rebench" and x["parallel"],
    )
    take(
        "cross_131072",
        lambda r: r["full"],
        lambda x, y: x["k3_len"] <= 131072 < x["full"],
    )
    take("compacted_source", lambda r: r["full"], lambda x, y: x["compacted"] > 0)
    take("over_400k", lambda r: -r["full"], lambda x, y: x["full"] > 400000)
    reference = {}
    for k, reason in picks.items():
        row, x = rows[k], meta[k]
        reference[k] = dict(
            reason=reason,
            shard=row["part"],
            item=row["item"],
            k3=row["k3_len"],
            last=x["last"],
            image_slots=x["image_counts"],
            supervised_eos=x["turns"],
            supervised_think_end=x["turns"],
            masked_input=True,
            invalid_spans=0,
            **{
                n: x[n]
                for n in (
                    "full",
                    "turns",
                    "loss",
                    "ids_sha256",
                    "targets_sha256",
                    "spans_sha256",
                    "unexpanded_ids_sha256",
                    "control_totals",
                    "header_open",
                    "header_close",
                )
            },
        )
    full = {
        k: {
            "full": x["full"],
            "loss": x["loss"],
            "turns": x["turns"],
            "ids_sha256": x["ids_sha256"],
            "targets_sha256": x["targets_sha256"],
            "spans_sha256": x["spans_sha256"],
            "supervised_eos": x["turns"],
            "supervised_think_end": x["turns"],
            "masked_input": True,
            "invalid_spans": 0,
        }
        for k, x in meta.items()
    }
    # Re-render all rows. Verify the drop-in function and directed failure injections separately.
    import math

    from ablation import design

    snapshot = read(HERE / "delivery.json")
    arms = design(snapshot)
    from evidence import REPO

    files = read(
        REPO / "abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json"
    )["files"]
    observed = {}
    from concurrent.futures import ThreadPoolExecutor

    def verify(item):
        subset = {k: q["item"] for k, q in rows.items() if q["part"] == item["name"]}
        require(len(subset) == item["rows"])
        raw = (DELIVERY / item["name"]).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == item["sha256"])
        cfg = {
            "keys": subset,
            "datasets": snapshot["dataset_to_domain"],
            "hash": item["sha256"],
            "gate": True,
            "negative": list(reference),
            "arms": arms,
        }
        return process("contract", json.dumps(cfg).encode() + b"\n" + raw)

    with ThreadPoolExecutor(workers) as pool:
        for block in pool.map(verify, files):
            observed.update(block)
            print("checked", len(observed), flush=True)
    require(observed.keys() == full.keys() and not compare(reference, observed))
    require(not compare_population(population(full), observed))
    for k, res in observed.items():
        require(res["negative_cases"] == (3 if k in reference else 0))
    domains = sorted({r["item"] for r in rows.values()})
    for name, arm in arms.items():
        for domain in domains:
            value = math.fsum(
                v["mass"][name]
                for k, v in observed.items()
                if rows[k]["item"] == domain
            )
            require(
                math.isclose(
                    value,
                    arm["weight_sum"] * arm["domains"][domain]["mass_fraction"],
                    rel_tol=1e-11,
                )
            )
    save(
        HERE / "loader_reference.json",
        {
            "asset_sha256": PINS,
            "format": "1214/max/with_thinking/labels_at_targets/v1",
            "positive_checks": len(full),
            "negative_checks": 3 * len(reference),
            "cases": reference,
            "population": population(full),
            "weight_checks": {
                "profiles": list(arms),
                "dataset_labels": len(snapshot["dataset_to_domain"]),
                "domains": len(domains),
                "turns": sum(x["turns"] for x in full.values()),
            },
        },
    )
    print("verified", len(full), "positive and", 3 * len(reference), "negative checks")


if __name__ == "__main__":
    import argparse
    import os

    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--generate", action="store_true")
    group.add_argument(
        "--check",
        type=Path,
        help="JSON mapping from delivery id to a fingerprint() result",
    )
    group.add_argument(
        "--check-all", type=Path, help="Check all row fingerprints without printing ids"
    )
    args = p.parse_args()
    if args.generate:
        generate()
    elif args.check_all:
        ref = json.loads(
            Path(__file__).with_name("loader_reference.json").read_bytes()
        )["population"]
        obs = json.loads(args.check_all.read_bytes())
        diff = compare_population(ref, obs)
        print(
            json.dumps(
                {
                    "required": ref["rows"],
                    "observed": len(obs),
                    "different_fields": diff,
                }
            )
        )
        raise SystemExit(bool(diff))
    else:
        ref = json.loads(
            Path(__file__).with_name("loader_reference.json").read_bytes()
        )["cases"]
        obs = json.loads(args.check.read_bytes())
        fail = compare(ref, obs)
        print(
            json.dumps(
                {
                    "required": len(ref),
                    "different": len(fail),
                    "fields": {k[:12]: s for k, s in fail.items()},
                }
            )
        )
        raise SystemExit(bool(fail))
