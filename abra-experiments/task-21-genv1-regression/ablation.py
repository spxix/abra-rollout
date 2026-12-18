"""Plan training weights and a separate, reproducible row permutation for the authorized loader.
Numbers describe loss weights before any trainer-specific reductions.
"""

import argparse
import hashlib
import json
import math
import re
from pathlib import Path

SPECIAL = {"swe_rebench", "tmax"}
PARTS = ("reasoning", "call_body", "final_text", "control_labels")


def mix_indices(ids, *, seed=None, epoch=0):
    """Return flat indices into the original release. Use the same permutation on each rank before sharding."""
    if not ids or not all(
        isinstance(k, str) and re.fullmatch(r"[0-9a-f]{64}", k) for k in ids
    ):
        raise ValueError("expected a list of release content digests")
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate release row")
    if (
        type(epoch) is not int
        or epoch < 0
        or (seed is not None and type(seed) is not int)
    ):
        raise ValueError("expected integer seed and nonnegative integer epoch")
    if seed is None:
        if epoch:
            raise ValueError("set an explicit seed for an epoch-dependent permutation")
        return sorted(range(len(ids)), key=ids.__getitem__)

    def order(i):
        return hashlib.sha256(f"{seed}/{epoch}/{ids[i]}".encode("ascii")).digest()

    return sorted(range(len(ids)), key=order)


def design(snapshot, alpha=0.25):
    if not 0 < alpha < 1:
        raise ValueError("thought multiplier must lie between zero and one")
    domains = snapshot["domains"]
    target = snapshot["total"]["loss"]
    if sum(x["loss"] for x in domains.values()) != target:
        raise ValueError("invalid domain total")
    natural = sum(x["loss"] for k, x in domains.items() if k in SPECIAL) / target
    by_count = (
        sum(x["rows"] for k, x in domains.items() if k in SPECIAL)
        / snapshot["total"]["rows"]
    )

    def arm(rho, group_share, protect=False, terminal=1.0):
        normalized = {}
        aggregate = dict.fromkeys(PARTS, 0.0)
        for k, z in domains.items():
            if sum(z[f] for f in PARTS) != z["loss"]:
                raise ValueError("component totals")
            # Domain weights are fixed before moving mass from thought to the other components.
            factor = (
                group_share / natural
                if k in SPECIAL
                else (1 - group_share) / (1 - natural)
            )
            budget = z["loss"] * factor
            fixed = {"call_body", "control_labels"} if protect else set()
            flexible = z["loss"] - sum(z[f] for f in fixed)
            multiplier = (
                factor * flexible / (flexible - z["reasoning"] + rho * z["reasoning"])
            )
            m = {
                f: (
                    factor
                    if f in fixed
                    else multiplier * (rho if f == "reasoning" else 1.0)
                )
                for f in PARTS
            }
            # A separate control changes only the final transition to visible text.
            # Borrow its extra weight from thought in the same domain. No tool or EOS changes.
            extra = (terminal - 1) * m["control_labels"] * z["rows"]
            if extra:
                if extra >= m["reasoning"] * z["reasoning"]:
                    raise ValueError("not enough thought")
                m["reasoning"] -= extra / z["reasoning"]
            m["final_think_end"] = terminal * m["control_labels"]
            if not math.isclose(sum(m[f] * z[f] for f in PARTS) + extra, budget):
                raise ValueError("mass")
            for f in PARTS:
                aggregate[f] += m[f] * z[f]
            aggregate["control_labels"] += extra
            normalized[k] = {"mass_fraction": budget / target, "weight": m}
        if not math.isclose(sum(aggregate.values()), target):
            raise ValueError("mass")
        return {
            "group_share": group_share,
            "relative_thought": rho,
            "protect_tools": protect,
            "terminal_multiplier": terminal,
            "weight_sum": sum(aggregate.values()),
            "fraction": {k: v / target for k, v in aggregate.items()},
            "domains": normalized,
        }

    return {
        "token_reference": arm(1, natural),
        "blanket_discount": arm(alpha, natural),
        "answer_only": arm(alpha, natural, True),
        "domain_only": arm(1, by_count),
        "joint": arm(alpha, by_count, True),
        "terminal_boundary": arm(1, natural, True, terminal=4.0),
    }


def spans(turns, domain):
    """lo,mid,hi are target indices for thought, end-of-thought and one past EOS, before packing."""
    w = domain["weight"]
    previous = 0
    if not turns:
        raise ValueError("missing assistant")
    for i, (lo, mid, hi) in enumerate(turns):
        if lo < previous or not lo <= mid <= hi - 2:
            raise ValueError("invalid span")
        if mid > lo:
            yield lo, mid, w["reasoning"]
        yield (
            mid,
            mid + 1,
            w["final_think_end" if i == len(turns) - 1 else "control_labels"],
        )
        if hi - 1 > mid + 1:
            yield (
                mid + 1,
                hi - 1,
                w["final_text" if i == len(turns) - 1 else "call_body"],
            )
        yield hi - 1, hi, w["control_labels"]
        previous = hi


def verify(arms, reference):
    for rec in reference["cases"].values():
        for arm in arms.values():
            domain = arm["domains"][rec["item"]]
            # Reconstruct the disjoint pieces of the last turn from its released offsets.
            part = list(spans([rec["last"]], domain))
            if sum(j - i for i, j, w in part) != rec["last"][2] - rec["last"][0]:
                raise ValueError("turn")
            if not all(0 <= i < j <= rec["full"] and w > 0 for i, j, w in part):
                raise ValueError("coordinates")
            if (
                part[-1][1] != rec["full"]
                or part[-1][2] != domain["weight"]["control_labels"]
            ):
                raise ValueError("EOS")
            if (
                next(w for i, j, w in part if i == rec["last"][1])
                != domain["weight"]["final_think_end"]
            ):
                raise ValueError("transition")


def main():
    root = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--alpha", type=float, default=0.25)
    p.add_argument(
        "--write", type=Path, help="optional new file, contains only aggregate weights"
    )
    args = p.parse_args()
    arms = design(json.loads((root / "delivery.json").read_text()), args.alpha)
    verify(arms, json.loads((root / "loader_reference.json").read_text()))
    if args.write:
        with args.write.open("x") as file:
            json.dump(arms, file, indent=2, allow_nan=False)
    for k, z in arms.items():
        print(
            k,
            round(z["weight_sum"]),
            round(z["group_share"], 5),
            {p: round(v, 5) for p, v in z["fraction"].items()},
        )


if __name__ == "__main__":
    main()
