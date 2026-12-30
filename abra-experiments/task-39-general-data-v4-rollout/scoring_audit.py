"""Check regrades from immutable archived originals, never access an online judge."""

from pathlib import Path
import sys
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from sources import HERE, ROOT, OUT, read, sha, save
from core import prepare, ledger, replay, campaign
from core.errors import InconclusiveVerifier
from backends import analysis_host
from backends.abra import require
from core.files import encoded, sha as digest


def main(name):
    root = HERE / name
    batch = root / (name + "-carbon")
    info = read(root / "scoring.json")
    analysis_host.configure(read(root / "runtime.json"))
    rows = ledger.manifest(batch, prepare.BASE)
    require(read(root / "offline.json")["source"] == campaign.source_version())
    old = OUT / "scoring-history" / name
    data = read(old / "evidence.json")
    for section, folder in [
        ("fixed", batch),
        ("evidence", old),
        ("judge", prepare.PRIVATE / "experiments" / batch.name),
    ]:
        require(all(sha(folder / file) == h for file, h in data[section].items()))
    cases = {
        k.parent: k for path in data["fixed"] if (k := Path(path)).name == "answer.json"
    }
    require(len(cases) == info["answers"])

    def compare(s):
        rel = s.path
        prior = old / batch.relative_to(ROOT) / rel / "score.json"
        q = old / batch.relative_to(ROOT) / "quarantine" / rel / "incident.json"
        before = (
            read(prior)["result"]["label"]
            if prior.exists()
            else "unresolved"
            if q.exists()
            else "pending"
        )
        f = batch / rel / "score.json"
        if f.is_file():
            observed = read(f)["result"]
        else:
            problem = read(batch / "quarantine" / rel / "incident.json")["incident"]
            observed = problem.get("verifier_failure", problem["error"])
        try:
            repeat = replay.recorded_score(batch, s, rows[s])
        except InconclusiveVerifier as err:
            repeat = err.tag
        except ValueError:
            proof = read(batch / rel / "answer.json")["artifacts"]
            require(proof["stop"] == "error")
            repeat = "ValueError"
        require(observed == repeat)
        if isinstance(observed, dict):
            require(
                observed.get("validator") == "math-verify-0.9.0"
                or observed["label"]
                in ("empty", "content_filter", "length", "timeout", "step_limit")
            )
            state = observed["label"]
        else:
            state = "answer_error" if observed == "ValueError" else observed
        return before, state, digest(encoded([str(rel), repeat]))

    with ThreadPoolExecutor(4) as workers:
        reviewed = list(workers.map(compare, [s for s in rows if s.path in cases]))
    require(len(reviewed) == len(cases))
    transitions = Counter(a + "->" + b for a, b, _ in reviewed)
    stats = dict(
        archived=len(cases),
        replayed=len(reviewed),
        transitions=transitions,
        changed=sum(
            1
            for a, b, _ in reviewed
            if (a, b)
            in {
                ("CORRECT", "fail"),
                ("INCORRECT", "pass"),
                ("CORRECT", "extraction_failed"),
            }
        ),
        manifest=read(batch / "manifest.sha256"),
        protocol=sha(root / "scoring.json"),
        audit=digest(encoded(reviewed)),
        additional_carbon_calls=0,
    )
    print(name, stats, flush=True)
    save(root / "replay.json", stats)


if __name__ == "__main__":
    main(sys.argv[1])
