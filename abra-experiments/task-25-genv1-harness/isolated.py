"""Resume the original ledger. The experiment accepts exactly one sample per Run."""

import os
import sys

from core import controller
from core.files import freeze, read, sha

from experiment import abra, campaign, ledger, require
from fleet import cohort


class Singleton(controller.Merge):
    def batches(self, key, ready, tail, initial):
        if key[0] == "verify":
            return [[s] for s in ready]
        return super().batches(key, ready, tail, initial)


def check_and_resume(label):
    b, c = cohort(label)
    with ledger.locked(b):
        flag = b / "pause-controller"
        require(flag.exists())
        incident = b / "holds/deepswe"
        if incident.is_file():
            h = read(incident)
            require((h["stage"], h["error"]) == ("prepare", "ValueError"))
            s = ledger.Sample(**h["sample"])
            cfg = read(b / "config.json")
            rows = ledger.manifest(b, campaign.BASE)
            ans = read(b / s.path / "answer.json")
            require(not (b / s.path / "verification.json").exists())
            require(
                not any(
                    r["kind"] == "verify"
                    and any(i["sample"] == vars(s) for i in r["inputs"].values())
                    for r in map(read, b.glob("runs/*/receipt.json"))
                )
            )
            _, data = controller.request(
                b,
                rows,
                [s],
                "verify",
                cfg,
                read(b / "schedule.json"),
                abra.preflight(cfg),
            )
            record = c / ("prepare-" + sha(incident.read_bytes())[:12] + ".json")
            freeze(
                c / ("prepare-" + sha(incident.read_bytes())[:12] + ".json"),
                {
                    "at": h["at"],
                    "reported": read(record)["reported"]
                    if record.exists()
                    else abra.now(),
                    "sample": s.index,
                    "case": sha(s.case.encode()),
                    "answer": ans["identity"],
                    "archive": ans["artifacts"]["archive_sha256"],
                    "verify_reserved": False,
                    "single_payload": sha(data),
                    "prior_max_batch": cfg["max_batch"],
                    "stage": h["stage"],
                    "error": h["error"],
                    "action": "split_pending_verifiers",
                },
            )
            (b / "incidents").mkdir(exist_ok=True)
            incident.rename(
                b / "incidents" / ("prepare-" + sha(incident.read_bytes()) + ".json")
            )
        flag.unlink()
    controller.Merge = Singleton
    if label == "swap":
        import experiment

        experiment.run()
    elif label.startswith("terminal-"):
        import terminal

        terminal.bind()
        terminal.n.run("dsh", label.split("-")[1])
    else:
        import native

        native.run(*label.split("-"))


if __name__ == "__main__":
    os.umask(0o077)
    check_and_resume(sys.argv[1])
