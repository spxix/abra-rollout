"""Resume just the authorized subset with its source campaign's verified approvals."""

import os
from retry_scope import (
    BATCH,
    COUNTS,
    MAIN,
    ORIGINAL,
    RETRY,
    campaign,
    freeze,
    ledger,
    read,
    require,
    sha,
    verify,
)
import capacity
from core import controller, units


def resume():
    pool = verify()
    capacity.install()
    capacity.check(ORIGINAL)
    schedule = read(MAIN / "schedule.json")
    proof = {u: schedule["validated_units"][u] for u in COUNTS}
    groups = units.partition(read(BATCH / "schedule.json"))
    require(
        set(groups) == set(proof)
        and set(pool) == {s for g in groups.values() for s in g}
    )
    before = read(MAIN / "decisions.json")
    for unit, approval in proof.items():
        campaign.verify_approval(MAIN, unit, approval)
        require(
            any(
                v["item"] == unit
                and v["complete"]
                and v["archive_verified"]
                and v["replay_verified"]
                and v["teacher"]["service"] == "ds_flash_1214_suwen"
                and (unit != "browsecomp" or v["trace"]["calls"] > 0)
                for v in before
            )
        )
    freeze(
        RETRY / "approval.json",
        dict(
            source=MAIN.name,
            source_manifest=read(MAIN / "manifest.sha256"),
            approvals=proof,
            scope=sha((RETRY / "scope.json").read_bytes()),
            batch=BATCH.name,
            manifest=read(BATCH / "manifest.sha256"),
            run_script=sha(open(__file__, "rb").read()),
        ),
    )
    native = units.candidates

    def candidates(root, partition, progress, blocked, validated=(), denied=()):
        require(root == BATCH and groups == partition and not denied)
        return native(
            root, partition, progress, blocked, set(validated) | set(proof), denied
        )

    flag = BATCH / "pause-controller"
    if flag.exists():
        require(flag.read_text().strip() == "reuse-approved-suwen")
        flag.unlink()
    units.candidates = candidates
    try:
        controller.run(BATCH)
    finally:
        units.candidates = native


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(BATCH):
        resume()
