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


def main(name, mode="scoring"):
    nemo = mode == "nemo"
    require(mode in ("nemo", "scoring") and (not nemo or name == "t39-02-mathv4"))
    root = HERE / name
    batch = root / (name + "-carbon")
    info = read(root / (mode + ".json"))
    analysis_host.configure(read(root / "runtime.json"))
    rows = ledger.manifest(batch, prepare.BASE)
    upgrade = batch / "recovery-update.json"
    require(
        (
            read(upgrade)["source_commit"]
            if upgrade.exists()
            else read(root / "offline.json")["source"]
        )
        == campaign.source_version()
    )
    old = OUT / (mode + "-history") / name
    judge = (
        OUT / "nemo-history" / name / "prior-judge"
        if (root / "nemo.json").exists()
        else prepare.PRIVATE / "experiments" / batch.name
    )
    data = read(old / "evidence.json")
    retired = {sha(p): p for p in batch.glob("runs/*/*.superseded.json")}
    for file, h in data["fixed"].items():
        path = batch / file
        if h in retired:
            require(
                path.name == "answer.json"
                and read(retired[h])["artifacts"]["stop"] == "error"
            )
        else:
            require(sha(path) == h)
    for section, folder in [
        ("evidence", old),
        ("judge", judge),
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
            else (
                read(q)["incident"].get("verifier_failure", "unresolved")
                if nemo
                else "unresolved"
            )
            if q.exists()
            else "pending"
        )
        h = data["fixed"][str(rel / "answer.json")]
        if h in retired:
            from core import grade, recovery

            p = retired[h]
            old_record = read(p)
            release = read(p.with_name(p.name.replace(".superseded.", ".released.")))
            require(
                release["answer"] == h
                and release["sample"] == old_record["sample"] == vars(s)
            )
            a, files = grade.original(batch, s, old_record["artifacts"], "answer")
            require(
                recovery.cause(a, files, dict(state="failed")) == release["failure"]
            )
            return before, "answer_error", digest(encoded([str(rel), "ValueError"]))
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
        except Exception as exc:
            from benchmarks._llm_judge import JudgeExhausted, TransportExhausted

            if isinstance(exc, (JudgeExhausted, TransportExhausted)):
                repeat = type(exc).__name__
            elif type(exc) is ValueError:
                from core import archive

                proof = read(batch / rel / "answer.json")["artifacts"]
                require(proof["stop"] == "error")
                source = read(
                    archive.packet(batch, s, "answer")
                    / proof["identity"]["run"]
                    / "archive.json"
                )
                require(
                    not source["ready_matches"]
                    and any(r.get("status") == 503 for r in source["http_attempts"])
                )
                repeat = "ValueError"
            else:
                raise
        require(observed == repeat)
        if isinstance(observed, dict):
            require(
                (
                    observed.get("protocol") == info["protocol"]
                    if nemo
                    else observed.get("validator") == "math-verify-0.9.0"
                )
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
        protocol=sha(root / (mode + ".json")),
        audit=digest(encoded(reviewed)),
        additional_carbon_calls=0,
    )
    if nemo:
        require(
            info["old_index"] == info["new_index"]
            and info["protocol"] == "nemo-skills-math-b123c1ac"
        )
        results = Counter(b for a, b, _ in reviewed)
        binary = {"CORRECT", "INCORRECT"}
        common = [
            (a, b)
            for a, b, _ in reviewed
            if a in ("pass", "fail", "extraction_failed") and b in binary
        ]
        down = sum(a == "pass" and b == "INCORRECT" for a, b in common)
        up = sum(a != "pass" and b == "CORRECT" for a, b in common)
        recovered = Counter(b for a, b, _ in reviewed if a == "math_reference")
        stats.update(
            outcomes=results,
            comparable=len(common),
            positive_changes=up,
            negative_changes=down,
            changed=down + up,
            agree=len(common) - up - down,
            reference_recheck=recovered,
            binary=sum(results[b] for b in binary),
            review=results["nemotron_review"],
            no_delivery_503=results["answer_error"],
        )
        require(sum(recovered.values()) == info["prior_failures"]["math_reference"])
    print(name, stats, flush=True)
    save(root / ("nemo-replay.json" if nemo else "replay.json"), stats)


def screened(root):
    """Read the verified whole-trajectory index, keyed by the original question."""
    import json

    if not (root / "training.json").exists():
        return None
    info = read(root / "training.json")
    index = prepare.PRIVATE / "experiments" / root.name / "exports" / info["file"]
    require(sha(index) == info["sha256"])
    rows = {}
    with index.open("rb") as f:
        for line in f:
            row = json.loads(line)
            require(
                all(
                    row[k]
                    for k in (
                        "complete",
                        "selected",
                        "archive_verified",
                        "replay_verified",
                    )
                )
                and row["score"] == 1
            )
            rows[row["case_sha256"]] = (row["projection_sha256"], row["source_sha256"])
    require(len(rows) == info["rows"])
    return rows


def retention(c, stamp, src, screened_in, delivered):
    """A missing measurement or an unfinished gate is never a negative observation."""
    if stamp:
        c["supervision_tokens"] = stamp["supervision_tokens"]
        c["full_tokens"] = stamp["full_tokens"]
    if src and src.get("compactions"):
        c["compressed"] = 1
    if screened_in is not None:
        c["screened"] = int(screened_in)
    if delivered is not None:
        require(not delivered or screened_in)
        c["delivered"] = int(delivered)
    for stage in ("correct", "screened", "delivered"):
        if not c[stage]:
            continue
        if stage != "correct":
            require(stamp and c["correct"] == 1)
        for field in (
            "compressed",
            "over_40k",
            "science_range",
            "turns_15",
            "supervision_tokens",
        ):
            c[stage + "_" + field] = c[field]


def groups(catalog=None):
    from collections import defaultdict
    from core import assets, pool, controller, recovery
    from core.files import write
    from sources import POOL
    from training import flash
    from backends.abra import now
    import json

    counts = defaultdict(Counter)
    metrics = defaultdict(list)
    failures = defaultdict(Counter)
    version = flash.version()
    delivered = None
    if catalog:
        catalog = Path(catalog)
        summary = read(catalog / "summary.json")
        require(summary["hashes"]["tracks.jsonl"] == sha(catalog / "tracks.jsonl"))
        delivered = {}
        with (catalog / "tracks.jsonl").open("rb") as f:
            for line in f:
                t = json.loads(line)
                k = (t["batch"], t["question"])
                require(k not in delivered)
                delivered[k] = t["id"]
        require(len(delivered) == summary["after"]["totals"]["tracks"])
    for root in sorted(p.parent for p in HERE.glob("t39-*/admission.json")):
        key = root.name.split("-")[-1]
        b = root / (root.name + "-carbon")
        attempts = recovery.counts(controller.receipts(b))
        selected = screened(root)
        require(delivered is None or selected is not None)
        cohorts = {}
        fields = {}
        if key in ("poly", "mathv4"):
            cohorts = read(OUT / "math-draw" / key / "cohorts.json")["cohorts"]
        elif key in ("sci266", "spark"):
            ds = "cisco_rl_reasoning" if key == "sci266" else "spark_234k"
            for raw in pool.records(ds, assets.binding(ds)["pool_index"]):
                row = json.loads(raw)
                fields[row["id"]] = (row["domain"], row["format"])
        for r in read(POOL / (root.name + ".index"))["rows"]:
            sample = ledger.Sample(r["dataset"], r["id"], 1)
            sub = sample.path
            idx = r["item"] if key == "dr" else key
            labels = [idx]
            if attempts[sample] > 1:
                labels.append(idx + "/retried")
            if cohorts:
                labels.append(idx + "/" + cohorts[sample.case])
            if fields:
                domain, kind = fields[sample.case]
                labels.append(idx + "/subject/" + domain)
                if key == "sci266":
                    labels.append(idx + "/" + kind)
            c = Counter(planned=1, submitted=int(sample in attempts))
            c["attempts"] = attempts[sample]
            answer = b / sub / "answer.json"
            score = b / sub / "score.json"
            q = b / "quarantine" / sub / "incident.json"
            stamp = None
            src = None
            issue = None
            if answer.exists():
                proof = read(answer)["artifacts"]
                c["archived"] = 1
                if proof["stop"] in ("stop", "end_turn"):
                    c["normal_stop"] = 1
                src = proof.get("source")
                path = b / "checks/counts" / (digest(encoded([version, src])) + ".json")
                if path.exists() and proof["stop"] != "error":
                    data = read(path)
                    require(
                        data["version"] == version
                        and data["source_sha256"] == digest(encoded(src))
                    )
                    stamp = data.get("flash1214")
                    if stamp:
                        c["metered"] = 1
                        t = stamp["thought"]
                        c["thought_tokens"] = t
                        c["over_40k"] = int(t > 40000)
                        c["science_range"] = int(30000 <= t <= 80000)
                        c["turns_15"] = int(stamp["assistant_turns"] >= 15)
            if score.exists():
                record = read(score)
                require(
                    record["answer_sha256"] == sha(answer)
                    and record["sample"] == vars(sample)
                )
                result = record["result"]
                if result["label"] not in (
                    "empty",
                    "timeout",
                    "length",
                    "step_limit",
                    "content_filter",
                ):
                    if key == "mathv4":
                        require(result["protocol"] == "nemo-skills-math-b123c1ac")
                    if key == "poly":
                        require(result["validator"] == "math-verify-0.9.0")
                    if key == "sci266":
                        require(
                            result["protocol"]
                            == (
                                "hle-science-v1"
                                if kind == "verifiable"
                                else "cisco-rubric-v1"
                            )
                        )
                    if key == "spark":
                        require(result["protocol"] == "spark-semantic-v1")
                c["scored"] = 1
                c["correct"] = int(result["score"] == 1)
                c["extraction_failed"] = int(result["label"] == "extraction_failed")
            elif q.exists():
                info = read(q)["incident"]
                issue = info.get("verifier_failure", info["error"])
                if issue in (
                    "science_review",
                    "science_format",
                    "science_rubric",
                    "nemotron_review",
                    "nemotron_reference",
                ):
                    c["review"] = 1
                elif (
                    not answer.exists()
                    or proof["stop"] == "error"
                    or info["stage"] != "grade"
                ):
                    c["answer_incident"] = 1
                else:
                    c["grading_incident"] = 1
            kept = exported = None
            if selected is not None:
                match = selected.pop(digest(sample.case.encode()), None)
                kept = match is not None
                if kept:
                    require(
                        stamp
                        and match == (data["projection_sha256"], data["source_sha256"])
                    )
                if delivered is not None:
                    original = delivered.pop((root.name, sample.case), None)
                    exported = original is not None
                    require(not exported or (kept and match[0] == original))
            retention(c, stamp, src, kept, exported)
            for name in labels:
                counts[name].update(c)
                if stamp:
                    metrics[name].append(stamp["thought"])
                if issue:
                    failures[name][issue] += 1
        require(not selected)
    require(not delivered)
    for name, c in counts.items():
        if c["metered"]:
            import statistics

            c["mean_thought"] = round(statistics.mean(metrics[name]), 1)
            c["median_thought"] = statistics.median(metrics[name])
        if "/subject/" not in name:
            print(
                name,
                *(
                    c[k]
                    for k in [
                        "planned",
                        "submitted",
                        "archived",
                        "scored",
                        "correct",
                        "review",
                        "grading_incident",
                        "answer_incident",
                        "metered",
                        "mean_thought",
                        "over_40k",
                    ]
                ),
            )
    write(
        HERE / ("balance/retention.json" if catalog else "balance/scoring.json"),
        encoded(dict(at=now(), observed=counts, issues=failures, tokenizer=version)),
        replace=True,
    )


if __name__ == "__main__":
    if sys.argv[1:2] == ["groups"]:
        groups(*sys.argv[2:])
    else:
        main(*sys.argv[1:])
