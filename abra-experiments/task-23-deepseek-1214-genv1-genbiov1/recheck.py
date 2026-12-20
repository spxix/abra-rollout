"""Re-run only the frozen independent verifier, without a model or a new patch."""

import os
import sys
import time
from pathlib import Path
from backends import abra
from backends.abra import require
from benchmarks import adapter
from core import archive, campaign, controller, dispatch, grade, ledger, replay
from core.files import read, declared, sha, freeze, encoded, write
from supplement import BASE, SUP, targets, inventory


def repeat(base, rows, s, meta):
    before = base / s.path
    old = read(before / "verification.json")
    old_answer = read(before / "answer.json")
    require(meta["answer"] == sha((before / "answer.json").read_bytes()))
    require(
        replay.recorded_score(base, s, rows[s]) == read(before / "score.json")["result"]
    )
    tag = sha(encoded([base.name, vars(s), old["identity"]]))[:18]
    root = SUP / "verification" / ("t23-test-" + tag)
    with ledger.locked(root):
        c = read(base / "config.json")
        schedule = read(base / "schedule.json")
        freeze(root / "config.json", c)
        freeze(root / "schedule.json", {"order": ["deepswe"]})
        original = read(before / "verify-ready.json")
        old_receipt = read(base / "runs" / old["identity"]["run"] / "receipt.json")
        require(old_receipt["kind"] == "verify")
        (prior,) = [m for m in old_receipt["inputs"].values() if m["sample"] == vars(s)]
        require(
            prior["files"] == original
            and original["model.patch"]
            == old_answer["artifacts"]["files"]["model.patch"]
        )
        source = archive.inputs(base, s, "verify", "dind")
        dest = archive.inputs(root, s, "verify", "dind")
        inputs = declared(source, original)
        # The restricted input bundle is immutable. Each attempt has an isolated output directory.
        dest.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(dest.resolve() == dest and (dest.stat().st_mode & 0o777) == 0o700)
        for name in inputs:
            require((source / name).stat().st_mode & 0o777 == 0o600)
            if not (dest / name).exists():
                os.link(source / name, dest / name)
        require(declared(dest, original) == inputs)
        freeze(root / s.path / "verify-ready.json", original)
        spec = read(dest / "task_spec.json")
        require(
            spec["mode"] == "verify"
            and spec["timeout_sec"] == 1820
            and not spec["tools"]
            and spec["allow_internet"] is False
        )
        clear = abra.preflight(c)
        details, payload = controller.request(
            root, rows, [s], "verify", c, schedule, clear
        )
        import json

        body = json.loads(payload)
        providers = json.loads(body["env"]["ABRA_MODELS_JSON"])["providers"]
        require(
            list(providers) == ["offline"]
            and providers["offline"]["apiKey"] == "unused"
            and body["concurrency"] == 1
        )
        require(
            body["commit"] == c["commit"] == old_receipt["commit"]
            and c["image"] == old_receipt["image"]
        )
        candidates = list(root.glob("runs/*/receipt.json"))
        if not candidates:
            inv = inventory()
            freeze(
                root / "preflight.json",
                dict(
                    at=abra.now(),
                    inventory=inv["at"],
                    original=old["identity"],
                    answer=old_answer["identity"],
                    patch=original["model.patch"],
                    inputs=sha(encoded(original)),
                    episode=body["episodeTimeoutS"],
                    deadline=body["deadlineS"],
                    model_calls=0,
                ),
            )
            rec = abra.reserve(root, c, "verify", details, payload)
            print(
                "verify-only",
                rec["run_id"],
                "original",
                old["identity"]["run"],
                flush=True,
            )
            require(abra.send(root, rec, payload, None))
        else:
            (path,) = candidates
            rec = read(path)
            require(sha(payload) == rec["payload_sha256"] and rec["inputs"] == details)
        rid = rec["run_id"]
        while True:
            st = abra.cli("status", rid, "--json")
            require(st["runId"] == rid)
            if (
                st["status"] in dispatch.TERMINAL
                and st["cleanup"]["state"] == "completed"
            ):
                break
            time.sleep(20)
        require(st["status"] == "COMPLETED")
        (item,) = st["result"]
        require(item["state"] == "completed" and item["image"] == c["image"])
        proof = archive.capture(root, rec, item)
        archive.validate(root, rec, item, proof)
        a, files = grade.original(base, s, old_answer["artifacts"], "answer")
        require(sha(files["model.patch"]) == original["model.patch"])
        ref = archive.material(base, s) / "reference.json"
        require(sha(ref.read_bytes()) == rows[s]["reference"])
        mod = adapter(s.dataset)[0]
        result = replay.recorded_verification(
            root, s, rows[s], mod, read(ref), a, files
        )
        receipt, logs = grade.original(root, s, proof, "verify")
        direct = mod.verified(logs, files, receipt["receipt"]["verifier_issues"])
        require(result == direct and not result.get("reward_conflict"))
        summary = dict(
            batch=base.name,
            case=meta["case_sha256"],
            sample=s.index,
            original_answer=old_answer["identity"],
            original_verification=old["identity"],
            verification=proof["identity"],
            model_calls=0,
            original_patch=original["model.patch"],
            replayed_patch=sha(files["model.patch"]),
            archive=proof["archive_sha256"],
            inputs=sha(encoded(original)),
            result=result,
            verified=True,
            cleanup=st["cleanup"]["state"],
        )
        freeze(root / "result.json", summary)
        print("verified", rid, result["label"], result["score"], flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    b = Path(sys.argv[1]).resolve() if sys.argv[1:] else BASE
    records = ledger.manifest(b, campaign.BASE, archived=True)
    for sample, data in targets(b, "tests_timeout").items():
        repeat(b, records, sample, data)
