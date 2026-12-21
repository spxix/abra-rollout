"""Supply the missing continuous metric validation callback for the frozen 8a3b9f9 batch."""

import runpy
from pathlib import Path
from benchmarks import hotpot


def valid_metric(key, result):
    if key not in ("f1", "sp_f1", "joint_f1"):
        return False
    if not all(
        type(result.get(k)) in (float, int) and 0 <= result[k] <= 1
        for k in ("f1", "sp_f1", "joint_f1")
    ):
        return False
    if (
        result["score"] != result["joint_em"]
        or result["joint_em"] != result["em"] * result["sp_em"]
    ):
        return False
    if result["sp_em"] and result["sp_f1"] != 1:
        return False
    return result["joint_f1"] <= min(result["f1"], result["sp_f1"]) + 1e-12


if __name__ == "__main__":
    if not hasattr(hotpot, "valid_metric"):
        hotpot.valid_metric = valid_metric
    runpy.run_path(
        str(Path(__file__).resolve().parents[2] / "general-rollout/rollout"),
        run_name="__main__",
    )
