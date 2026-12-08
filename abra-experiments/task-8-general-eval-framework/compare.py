"""Recompute coverage and paired changes from receipts and checked artifacts."""

import collections, datetime, hashlib, json, os
from pathlib import Path

D = Path(__file__).resolve().parent
P = D.parents[1] / ".private" / D.name
N = dict(
    arxivmath=151,
    apex=12,
    hle_diamond=1000,
    aa=300,
    deepswe=113,
    office=133,
    automation=600,
)


def read(p):
    return json.loads(p.read_bytes())


def lines(p):
    return [json.loads(x) for x in p.read_bytes().splitlines() if x]


def require(ok):
    if not ok:
        raise ValueError("coverage or evidence mismatch")


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(name, data):
    path = D / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    os.replace(tmp, path)


def creation(rows):
    attempts = [r["creation_attempts"] for r in rows if r.get("creation_attempts")]
    return dict(
        scope="scored with creation receipt",
        observed=len(attempts),
        missing=len(rows) - len(attempts),
        first_success=sum(a[0].get("outcome") == "created" for a in attempts),
        retried=sum(len(a) > 1 for a in attempts),
        recovered=sum(
            len(a) > 1 and bool(r.get("sandbox_id"))
            for r in rows
            if (a := r.get("creation_attempts"))
        ),
        final_success=sum(
            bool(r.get("sandbox_id")) for r in rows if r.get("creation_attempts")
        ),
        http=collections.Counter(str(x.get("http")) for a in attempts for x in a),
    )


def compare():
    old = {}
    for source in ("math", "judge", "office", "automation", "patch"):
        for row in lines(D / (source + ".jsonl")):
            b = {
                "arxiv": "arxivmath",
                "arxiv_june": "arxivmath",
                "patch": "deepswe",
            }.get(row["benchmark"], row["benchmark"])
            cid = row["id"]
            require(cid not in old and row["sample"] == 1)
            row["benchmark"] = b
            if source == "patch":
                path = D / "deep" / cid / "comparison.json"
                if path.exists():
                    proof = read(path)
                    require(
                        proof["patch"] == row["sha256"]
                        and all(
                            proof[k] == row[k]
                            for k in ("id", "run_id", "task_id", "session_id", "sample")
                        )
                    )
                    row["result"] = dict(score=proof["score"])
            old[cid] = row
    require(collections.Counter(r["benchmark"] for r in old.values()) == N)
    partitions = read(D / "validation/partitions.json")
    images = {k for k, v in read(P / "hle_diamond.json").items() if len(v["files"]) > 3}
    require(len(images) == 272 and len(partitions) == 1000)
    versions = {}
    runs = {}
    for path in D.glob("runs/*/receipt.json"):
        r = read(path)
        require(
            path.parent.name == r["run_id"]
            and digest(D / "versions" / (r["identity"] + ".json")) == r["identity"]
        )
        for cid in r["ids"]:
            require(cid in old and cid not in runs)
            runs[cid] = r["run_id"]
            versions[cid] = r["identity"]
    new = {}
    paths = {p.stem: p for p in D.glob("scores/*.json")}
    revised = {}
    fixed = D / "hle-fixed"
    if (fixed / "complete.json").exists():
        proof = read(fixed / "complete.json")
        require(proof["ledger"] == digest(fixed / "ledger.json"))
        ledger = read(fixed / "ledger.json")["affected"]
        require(ledger.keys() == proof["scores"].keys())
        for cid, h in proof["scores"].items():
            path = fixed / "scores" / (cid + ".json")
            require(digest(path) == h)
            current = read(path)
            require(current["benchmark"] == "hle_diamond")
            revised[cid] = dict(
                previous=ledger[cid]["old"],
                current=current["reason"],
                attempts=len(current["judge_attempts"]),
            )
            paths[cid] = path
        save(
            "score-revisions.json",
            {
                i: dict(path=str(paths[i].relative_to(D)), sha256=proof["scores"][i])
                for i in revised
            },
        )
    for path in paths.values():
        r = read(path)
        cid = r["id"]
        require(
            cid == path.stem
            and r["run_id"] == runs[cid]
            and r["benchmark"] == old[cid]["benchmark"]
            and r["sample"] == 1
        )
        answer = P / "answers" / (cid + ".json")
        require(
            digest(answer) == r["sha256"]
            and all(r[k] == v for k, v in read(answer)["identity"].items())
        )
        new[cid] = r
    columns = {}
    total = 0
    for b, n in N.items():
        ids = [k for k, v in old.items() if v["benchmark"] == b]
        paired = [i for i in ids if i in new]
        reviewed = [i for i in ids if old[i].get("result")]
        if b not in ("aa", "hle_diamond"):
            total += len(reviewed)
        for key in ("score", "exact") if b == "office" else ("score",):
            name = b if key == "score" else "office_exact"
            historical = sum(old[i]["old"][key] for i in ids)
            current = sum(new[i][key] for i in paired)
            missing = n - len(paired)
            changed = [
                i for i in reviewed if old[i]["result"][key] != old[i]["old"][key]
            ]
            transitions = collections.Counter()
            for i in paired:
                a = old[i]["result"].get("label") if b == "aa" else old[i]["old"][key]
                z = new[i]["reason"] if b == "aa" else new[i][key]
                transitions[f"{a}->{z}"] += 1
            samples = {}
            strata = collections.defaultdict(collections.Counter)
            for i in paired:
                r = new[i]
                fields = ("id", "sample", "run_id", "session_id", "task_id")
                samples.setdefault(
                    str(r[key]) + "/" + r["reason"],
                    dict(
                        current={k: r[k] for k in fields},
                        historical={k: old[i][k] for k in fields},
                    ),
                )
                groups = [
                    "version/" + versions[i],
                    "stop/" + str(r["stop"]),
                    "tools/" + ("FC" if "steps" in r else "closed"),
                ]
                if b == "hle_diamond":
                    groups.extend(
                        [
                            "partition/" + partitions[int(i.split("-")[-1]) - 1],
                            "image/" + str(i in images),
                        ]
                    )
                if b == "arxivmath":
                    groups.append("set/" + ("June" if "june" in i else "base"))
                for group in groups:
                    stats = strata[group]
                    stats["paired"] += 1
                    stats["old"] += old[i]["old"][key]
                    stats["new"] += r[key]
                    stats["higher"] += int(r[key] > old[i]["old"][key])
                    stats["lower"] += int(r[key] < old[i]["old"][key])
            columns[name] = dict(
                n=n,
                submitted=sum(i in runs for i in ids),
                historical=historical,
                historical_pct=100 * historical / n,
                paired_old=sum(old[i]["old"][key] for i in paired),
                strata=strata,
                unpaired=[i for i in ids if i not in new],
                replayed=len(reviewed),
                replay_kind="parse" if b in ("aa", "hle_diamond") else "grade",
                differences=changed,
                scored=len(paired),
                missing=missing,
                observed_sum=current,
                known_contribution_pct=100 * current / n,
                score_pct=None if missing else 100 * current / n,
                delta_points=None if missing else 100 * (current - historical) / n,
                possible_pct=[
                    100 * (current - (missing if b == "aa" else 0)) / n,
                    100 * (current + missing) / n,
                ],
                paired=transitions,
                reasons=collections.Counter(new[i]["reason"] for i in paired),
                samples=samples,
                tokens={
                    k: sum(new[i][k] for i in paired)
                    for k in ("input_tokens", "output_tokens")
                },
            )
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    result = dict(
        at=now,
        denominator=sum(N.values()),
        submitted=len(runs),
        scored=len(new),
        historical_regraded=total,
        deterministic_denominator=1009,
        columns=columns,
        hle_revision=revised,
        judge_failures=sorted(
            k for k, v in new.items() if v["reason"] == "judge_failed"
        ),
        open_audits=sorted(
            str(p.relative_to(D))
            for p in [*D.glob("audit/*.json"), *D.glob("deep/*/audit.json")]
            if p.stem not in revised
        ),
        eligible_sampling_complete=len(runs) == 2301
        and all(
            (D / "runs" / rid / "settled.json").exists() for rid in set(runs.values())
        ),
        sampling_complete=len(runs) == 2309,
        fc_creation={
            b: creation([r for r in new.values() if r["benchmark"] == b])
            for b in ("office", "automation", "deepswe")
        },
        release=False,
    )
    save("comparison.json", result)
    print(now, len(runs), len(new), total, len(result["open_audits"]))


if __name__ == "__main__":
    os.umask(0o077)
    compare()
