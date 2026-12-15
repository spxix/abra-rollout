"""Replay pinned whole-trajectory policies against source data, without mutating history."""

import importlib.util
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

from batches import (
    HERE,
    WORK,
    HISTORY,
    PIN,
    historical,
    protect,
    series,
    need,
    digest,
    read,
    encoded,
    freeze,
    sha,
)
from core import campaign, ledger, decisions
from backends import analysis_host
from proof import rebuild

REVISIONS = {
    "whole-v1": "6600aa2456e63d786fe41e4fa0d084478a225dfe",
    "whole-v1.1": "df20c474fc4340cd7bbb58020cb592ebb1967417",
}


def load_training(folder, version):
    # The source-side bundle must contain the matching scanner as well.
    tree = Path(folder) / "training"
    tree.mkdir()
    for name in (
        "post_rollout.py",
        "post_scan.py",
        "__init__.py",
        "tokenizer.json",
        "reader.py",
    ):
        data = subprocess.check_output(
            ["git", "show", REVISIONS[version] + ":general-rollout/training/" + name],
            cwd=WORK,
        )
        (tree / name).write_bytes(data)
    spec = importlib.util.spec_from_file_location("training", tree / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    for name in list(sys.modules):
        if name == "training" or name.startswith("training."):
            del sys.modules[name]
    sys.modules["training"] = module
    spec.loader.exec_module(module)
    from training import post_rollout

    return module, post_rollout


def ordered_rows(root, b):
    rows = {}
    for name in campaign.experiment(root)["shards"]:
        batch = root / name
        manifest = read(batch / "manifest.json")
        need(digest(batch / "manifest.json") == read(batch / "manifest.sha256"))
        samples = {
            ledger.Sample(x["dataset"], x["case"], 1): x for x in manifest["cases"]
        }
        effective = decisions.effective(batch, samples)
        for s, row in effective.items():
            need(
                s not in rows and row["selected"] == all(decisions.select(row).values())
            )
            rows[s] = batch, s, row
    result = [rows.pop(ledger.Sample(r["dataset"], r["id"], 1)) for r in b["rows"]]
    need(not rows and len(result) == 1000)
    return result


def replay(root, b, training, post):
    folder = root / "post-rollout" / b["screen"]
    policy = read(folder / "protocol.json")["policy"]
    need(post.policy(campaign.experiment(root)["config"]["judge"]) == policy)
    analysis_host.configure(read(root / "runtime.json"))
    ordered = ordered_rows(root, b)

    def compare_only(path, obj):
        need(path.parent == folder and path.read_bytes() == encoded(obj))

    with (
        patch.object(post, "freeze", compare_only),
        patch.object(post, "fetch", side_effect=AssertionError) as fetch,
    ):
        kept, report = post.screen(folder, policy, ordered, offline=True)
        need(fetch.call_count == 0)
    want, retained = rebuild(ordered, read(folder / "decisions.json"))
    ref = b["info"]
    need([r for _, _, r in kept] == retained and want == ref["sha256"])
    need(sha(encoded([r["sample_sha256"] for r in retained])) == ref["selected_order"])
    receipt = training.verify_index(WORK / ref["path"], want)
    need(receipt == {k: ref[k] for k in receipt})
    return dict(
        campaign=root.name,
        version=post.VERSION,
        revision=REVISIONS[post.VERSION],
        planned=len(ordered),
        eligible=report["eligible"],
        dropped=report["dropped"],
        cached=report["requests"],
        new_judge_requests=0,
        decisions=report["decisions_sha256"],
        order=ref["selected_order"],
        **receipt,
    )


def main():
    os.environ["K3_WHEELS_DIR"] = str(WORK / ".local/omni/tokenizer-wheels")
    protect()
    batches = historical()
    folder = HERE / "checks/history"
    for version in REVISIONS:
        with TemporaryDirectory() as tmp:
            training, post = load_training(tmp, version)
            for root in HISTORY:
                b = batches[root.name]
                if b["screen"] != version:
                    continue
                print("checking", root.name, version, flush=True)
                path = folder / (root.name + ".json")
                if path.exists():
                    rec = read(path)
                    need(
                        rec["revision"] == REVISIONS[version]
                        and rec["sha256"] == b["info"]["sha256"]
                        and rec["new_judge_requests"] == 0
                        and rec["order"] == b["info"]["selected_order"]
                    )
                else:
                    rec = replay(root, b, training, post)
                    freeze(path, rec)
                print(root.name, rec["rows"], rec["supervision_tokens"], flush=True)
    freeze(
        folder / "verified.json",
        dict(
            baseline=PIN,
            batches={r.name: digest(folder / (r.name + ".json")) for r in HISTORY},
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception as e:
        series.fail(e)
