"""Prepare the original FeatureBench environment for the affected frozen shard."""

import os
from pathlib import Path

import lane
import relay
import rolling
from account import current
from batch import HERE, PRIVATE, campaign, ledger, require, read, freeze, sha, encoded
from core import allocation, archive, grade, prepare
from sequence import busy
from subscription import failure


def start():
    r = HERE / "t29-b08"
    b = r / "t29-b08-feature"
    approval = lane.verify_live(b)
    require(
        approval == read(b / "checks/dispatch.json")
        and approval["approved"] == ["feature"]
    )
    cfg = read(b / "config.json")
    require(not grade.quota(cfg).paused() and busy(PRIVATE / "flow"))
    current(cfg, exclude=[])
    rows = read(b / "schedule.json")["bindings"]["feature"]
    cases = rows["cases"]
    require(len(cases) == 12 and not busy(b) and not any(b.glob("runs/*/receipt.json")))
    live = campaign.binding(r, "feature", read(b / "schedule.json")["ids"]["feature"])
    for key, case in cases.items():
        require(
            live["cases"][key]
            == dict(case, binding_sha256=live["cases"][key]["binding_sha256"])
        )
        img = case["image"]
        require(
            img["digest"] == "sha256:" + case["base_sha256"]
            and img["repo"] == "spx-sandbox/featurebench"
        )
        require(img["tag"] == "sha-" + case["base_sha256"][:24])
    adapter = prepare.adapter
    _, base, _ = adapter("feature", rows)
    (key,) = cases.keys() & base["compact"].keys()
    prev = base["compact"][key]
    original = cases[key]["image"]
    require(prev["base"]["digest"] == original["digest"] != prev["image"]["digest"])
    require(
        all(
            not j.get("recipe") for j in campaign.job_list(r) if j["group"] == "feature"
        )
    )
    freeze(
        b / "checks/original-preparation.json",
        dict(
            source=rows["source_sha256"],
            cases=sha(encoded(cases)),
            count=len(cases),
            case_sha256=key,
            original=original,
            legacy_override=prev["image"]["digest"],
            adapter=sha(Path(__file__).read_bytes()),
            schedule=sha((b / "schedule.json").read_bytes()),
            live=sha(encoded(live)),
            replacement=False,
        ),
    )

    def publisher(name, binding=None):
        mod, lock, backend = adapter(name, binding)
        if name == "feature" and binding is not None:
            require(binding == rows and lock == base)
            lock = dict(
                lock, compact={k: v for k, v in base["compact"].items() if k != key}
            )
        return mod, lock, backend

    def planned(root, name, ids):
        require(
            root == r
            and name == "feature"
            and ids == read(b / "schedule.json")["ids"]["feature"]
        )
        return rows

    with ledger.locked(b):
        require(
            not any(b.glob("runs/*/receipt.json"))
            and not (b / "pause-controller").exists()
        )
        require(
            allocation.charge(read(r / "allocation.json")[b.name]) == allocation.ZERO
        )
        if not (b / "manifest.sha256").exists():
            prepare.adapter = publisher
            original_binding = campaign.binding
            campaign.binding = planned
            try:
                campaign.prepare_batch(b)
            finally:
                prepare.adapter = adapter
                campaign.binding = original_binding
        manifest = ledger.manifest(b, campaign.BASE)
        require(len(manifest) == len(cases))
        for s, row in manifest.items():
            image = cases[sha(s.case.encode())]["image"]
            spec_path = archive.inputs(b, s, "answer", "dind") / "task_spec.json"
            require(
                row["image"] == image
                and sha(spec_path.read_bytes()) == row["files"]["task_spec.json"]
            )
            spec = read(spec_path)
            require(spec["image"].endswith("/" + image["repo"] + "@" + image["digest"]))
            require(spec["allow_internet"] is False and spec["timeout_sec"] == 10800)
            require(
                "rm -rf -- /root/my_repo\ntest ! -e /root/my_repo\n"
                in spec["setup_command"]
            )
            require(
                "git rm -f -- " in spec["setup_command"]
                and spec["pre_solve"]["sha256"] == row["files"]["initial.patch"]
            )
    print("original environments verified", len(cases), flush=True)
    relay.predecessors = rolling.predecessors
    relay.worker(b)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        with ledger.locked(PRIVATE / "t29-b08" / "feature-recovery"):
            start()
    except Exception as exc:
        failure(exc)
        raise SystemExit(1) from None
