"""Verify the shared template transition without rewriting frozen Task-17 receipts."""

import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRAMEWORK = ROOT.parents[1] / "general-rollout"
sys.path.insert(0, str(FRAMEWORK))
import capacity
from backends import abra
from core.files import encoded, freeze, read, sha

BASELINE = "8566430955a7def9"
# A verified transition of the default template, distinct from each Run's template.
REVISION = "9029aa6a0a35151b"
PAIRS = [
    ("de6bd8e7-cb2c-4068-b171-0615b097be64", "6ea90934-09cf-48de-88c9-14f5641b3d41"),
    ("f8338f84-429d-4dcb-9896-c2607102701e", "0d69d22d-1238-4fdb-8543-713b268f8bc8"),
    ("e1503131-0a5a-49a2-b839-d7e638d496f2", "8f41bf11-17f4-4c33-ad91-4ecdd1ee4ead"),
]
PREFLIGHT = abra.preflight


def verify(config):
    native = read(ROOT / "t17-suwen/runtime.json")
    abra.require(config["revision"] == BASELINE)
    abra.require(
        all(config[k] == native[k] for k in ("owner", "tenant", "image", "commit"))
    )
    clear = PREFLIGHT(dict(config, revision=REVISION))
    refs = []
    for pair in PAIRS:
        previous = None
        versions = []
        for rid in pair:
            receipt = read(
                ROOT / "t17-suwen/t17-suwen-main/runs" / rid / "receipt.json"
            )
            abra.require(receipt["run_id"] == rid and receipt["revision"] == BASELINE)
            abra.require(
                all(
                    receipt[k] == config[k]
                    for k in ("owner", "tenant", "image", "commit")
                )
            )
            abra.require(all(x["clear"] == clear for x in receipt["inputs"].values()))
            profile = abra.cli("profile", "--run", rid, "--json")
            abra.require(
                profile["image"] == config["image"] and not profile.get("startupEnv")
            )
            for k in ("env", "secretEnv"):
                abra.require(
                    all(profile["agentConfig"][k].get(n) is None for n in clear[k])
                )
            versions.append(profile["revision"])
            effective = {
                k: v
                for k, v in profile.items()
                if k not in ("name", "description", "state", "revision")
            }
            abra.require(previous is None or previous == effective)
            previous = effective
        refs.append(
            {"runs": list(pair), "revisions": versions, "effective_equal": True}
        )
    freeze(
        ROOT / ("profile-" + REVISION + ".json"),
        {
            "baseline": BASELINE,
            "current": REVISION,
            "clear_sha256": sha(encoded(clear)),
            "comparisons": refs,
            "image": config["image"],
            "commit": config["commit"],
        },
    )
    return clear


if __name__ == "__main__":
    capacity.install()
    os.umask(0o077)
    lane = Path(sys.argv[2]).resolve()
    abra.require(lane in [ROOT / ("t17-" + n) for n in ("suwen", "kd")])
    if sys.argv[1] == "check":
        verify(read(lane / "runtime.json"))
    else:
        abra.require(
            sys.argv[1]
            in (
                "run",
                "retire",
                "settle",
                "release-infra",
                "resume-unconfirmed",
                "report",
                "summary",
            )
        )
        if sys.argv[1] != "settle":
            sys.argv[2] = str(lane / (lane.name + "-main"))
        abra.preflight = verify
        runpy.run_path(str(FRAMEWORK / "rollout"), run_name="__main__")
