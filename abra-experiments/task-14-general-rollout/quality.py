"""Task-14 read-only audit. Use the frozen inputs, first receipts and original sources."""

import json
import os
import sys
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import training
from backends import analysis_host
from backends.abra import require
from benchmarks._gym import AmbiguousGymVerdict
from benchmarks._llm_judge import JudgeExhausted, TransportExhausted
from core import archive, campaign, controller, ledger, replay, trajectories
from core.errors import InconclusiveVerifier
from core.files import encoded, freeze, read, sha
from core.prepare import PRIVATE

HERE = Path(__file__).resolve().parent
ROOT = HERE / "t14-b01"
CHECKS = HERE / "checks" / "quality"
BINARY = {"ifevalg", "docvqa", "infographicvqa", "textvqa"}
TRANSPORT = {
    "enabled": False,
    "maxRetries": 0,
    "providerRetries": 0,
    "timeoutMs": 7200000,
    "httpIdleTimeoutMs": 7200000,
}


def fingerprint(s):
    return sha(encoded(vars(s)))


def members():
    p = campaign.experiment(ROOT)
    path = campaign.private(ROOT) / "index.json"
    require(
        sha(path.read_bytes())
        == p["config"]["index_sha256"]
        == read(HERE / "batch.json")["index_sha256"]
    )
    rows = read(path)["rows"]
    index = {ledger.Sample(r["dataset"], r["id"], 1): r for r in rows}
    require(len(index) == len(rows) == len({r["fingerprint"] for r in rows}) == 1000)
    require(len({r["image_sha256"] for r in rows if r.get("image_sha256")}) == 60)
    require(len({r["prompt_sha256"] for r in rows if r["item"] == "deepmath"}) == 165)
    return index


def qualifications(a, m, score):
    # Determine delivery and truncation independently of the recorded grade.
    t, k = m["trace"], m["k3"]
    finish = [v.get("finish_reason") for tag, v in a["wire"] if tag == "abra.response"]
    stop = a["receipt"]["stop_reason"]
    terminal = a["assistants"][-1].get("stopReason") if a["assistants"] else None
    complete = bool(
        stop in ("stop", "end_turn")
        and a["ready_matches"]
        and not a.get("ready_conflict")
        and terminal not in ("length", "max_tokens")
        and finish[-1:] not in (["length"], ["max_tokens"])
    )
    counts = lambda entries: Counter((e["id"], e["name"]) for e in entries)
    require(len(a["calls"]) == t.get("calls", 0))
    require(sum(bool(e.get("error")) for e in a["tools"]) == t.get("tool_errors", 0))
    paired = t["unpaired"] == 0
    if paired:
        require(counts(a["calls"]) == counts(a["tools"]))
    if k:
        end = total = 0
        for lo, hi in m["spans"]:
            require(end <= lo < hi <= k["full_tokens"])
            total += hi - lo
            end = hi
        require(
            total == k["supervision_tokens"]
            and len(m["spans"]) == k["assistant_turns"] == t["turns"]
        )
    missing = t.get("missing")
    thinking = bool(
        k
        and type(missing) is int
        and 0 <= missing < t["turns"]
        and missing
        == t.get("normal_missing", 0)
        == t.get("pi_missing", missing)
        == t.get("projection_missing", missing)
        == k["missing_thinking_turns"]
        and t["redacted"] == k["redacted"] == 0
        and not t.get("thinking_mismatch")
    )
    return {
        "full_score": score == 1,
        "complete": complete,
        "original": bool(k and score is not None),
        "thinking": thinking,
        "length": bool(k and k["full_tokens"] <= 400000),
        "tools": paired,
    }


def rescore(b, s, meta, proof, m):
    incident = b / "quarantine" / s.path / "incident.json"
    issue = None
    ambiguous = None
    try:
        if incident.exists() and (s.dataset == "workplace" or proof["stop"] == "error"):
            from core.decisions import independent

            result, detail = independent(b, s, meta, proof, m)
            issue = detail.get("issue")
        else:
            result = replay.recorded_score(b, s, meta)
    except AmbiguousGymVerdict as e:
        require(s.dataset == "nemotron_if" and not incident.exists())
        require(e.first["score"] == 1 and 0 < e.evidence["matching"] < e.evidence["draws"])
        result, ambiguous = e.first, e.evidence
    except InconclusiveVerifier as e:
        result, issue = None, e.tag
    except (JudgeExhausted, TransportExhausted) as e:
        require(read(incident)["incident"]["error"] == type(e).__name__)
        result = None
        issue = (
            "judge_exhausted"
            if isinstance(e, JudgeExhausted)
            else "judge_transport_exhausted"
        )
    grade_path = trajectories.score_path(b, s)
    if grade_path:
        first = read(grade_path)
        require(
            first["result"] == result
            and first["sample"] == vars(s)
            and first["answer_sha256"] == sha((b / s.path / "answer.json").read_bytes())
        )
    else:
        require(incident.exists() and read(incident)["sample"] == vars(s))
    require((result is None) == bool(issue))
    return result, issue, ambiguous


def sample_check(b, s, r, meta, owner, receipts, m):
    answer = read(b / s.path / "answer.json")
    proof = answer["artifacts"]
    ident = answer["identity"]
    rid = owner["answer", s]
    rec = receipts[rid]
    require(
        rid == ident["run"] == rec["run_id"]
        and answer["sample"] == vars(s)
        and proof["identity"] == ident
    )
    (cid,) = [k for k, v in rec["inputs"].items() if v["sample"] == vars(s)]
    require(
        rec["inputs"][cid]["files"] == meta["files"]
        and read(b / "runs" / rid / (cid + ".validated.json")) == proof
    )
    inputs = archive.inputs(b, s, "answer", meta["backend"])
    require(all(sha((inputs / k).read_bytes()) == v for k, v in meta["files"].items()))
    require(
        sha((archive.material(b, s) / "reference.json").read_bytes())
        == meta["reference"]
    )
    spec = read(inputs / "task_spec.json")
    raw = (archive.packet(b, s, "answer") / rid / "archive.json").read_bytes()
    require(sha(raw) == proof["archive_sha256"])
    a = json.loads(raw)
    require(
        a["source"] == proof["source"]
        and a["source"]["verified"]
        and m["source_sha256"] == sha(encoded(a["source"]))
        and a["users"] == [spec["prompt_sha256"]]
    )
    require(a["images"] == [v["sha256"] for v in spec.get("images", [])])
    if r.get("image_sha256"):
        require(
            a["images"] == [r["image_sha256"]]
            and (not m["k3"] or m["k3"]["images"] == 1)
        )
    require(proof["stop"] == a["receipt"]["stop_reason"] == answer["termination"])
    transport = [v for tag, v in a["wire"] if tag == "abra.transport"]
    require(
        transport
        and all(
            encoded(v) == encoded({k: TRANSPORT[k] for k in v})
            and v.keys() == TRANSPORT.keys()
            for v in transport
        )
    )
    result, issue, ambiguous = rescore(b, s, meta, proof, m)
    score = None if result is None else result["score"]
    if result is not None and r["item"] in BINARY:
        if result.get("origin") == "independent_replay":
            require(
                score == 0
                and result["label"] == "content_filter"
                and not a["ready_matches"]
            )
        elif result.get("incomplete"):
            require(score == 0)
        else:
            require(score == int(result["raw_score"] == 1))
    stages = qualifications(a, m, score)
    if ambiguous:
        stages["original"] = False
    return {
        **(dict(review=dict(ambiguous_paragraph=ambiguous), replay_verified=False) if ambiguous else {}),
        "sample_sha256": fingerprint(s),
        "case_sha256": sha(s.case.encode()),
        "item": r["item"],
        "identity": ident,
        "termination": proof["stop"],
        "archive_sha256": proof["archive_sha256"],
        "score": score,
        "result": result,
        "complete": stages["complete"],
        "stages": stages,
        "selected": all(stages.values()),
        "transport": transport,
        **m,
    }, issue


def check_batch(b, index, checks=CHECKS):
    rows = ledger.manifest(b, campaign.BASE, archived=True)
    receipts = controller.receipts(b)
    owner = controller.owners(b, receipts, rows)
    cfg = read(b / "config.json")
    analysis_host.configure(cfg)
    require(
        cfg["model"] == "google/gemini-4-carbon" and cfg["thinking_level"] == "high"
    )
    require(
        all(
            all(
                rec[k] == cfg[k]
                for k in ("owner", "tenant", "commit", "image", "revision")
            )
            and rec["experiment"] == b.name
            for rec in receipts.values()
        )
    )
    sources = {s: read(b / s.path / "answer.json")["artifacts"]["source"] for s in rows}
    measured = dict(training.measure(sources, checks / "counts"))

    def review(s):
        try:
            return sample_check(b, s, index[s], rows[s], owner, receipts, measured[s])
        except Exception as exc:
            print(
                b.name,
                fingerprint(s)[:12],
                type(exc).__name__,
                [
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-5:]
                ],
                flush=True,
            )
            raise

    with ThreadPoolExecutor(4) as pool:
        outcomes = dict(zip(rows, pool.map(review, rows), strict=True))
    # Load the published decisions, report and export only after independent recomputation.
    published = (b / "decisions.json").read_bytes()
    require(sha(published) == read(b / "decisions.sha256"))
    scores = read(b / "evaluation.json")
    path = archive.material(b, next(iter(rows))).parents[1] / "exports" / scores["file"]
    raw = path.read_bytes()
    require(sha(raw) == scores["sha256"] and scores["planned"] == len(rows))
    exported = [json.loads(line) for line in raw.splitlines()]
    require(
        len(exported)
        == scores["exported"]
        == sum(r["score"] is not None for r, _ in outcomes.values())
    )
    groups = read(b / "report.json")["groups"]
    j = 0
    audit = []
    for s, d in zip(rows, json.loads(published), strict=True):
        check, issue = outcomes[s]
        require(
            all(d[k] == v for k, v in check.items())
            and issue == d["review"].get("issue")
        )
        if check["score"] is not None:
            expected = {
                **vars(s),
                **{k: check["identity"][k] for k in ("run", "session", "task")},
                "score": check["score"],
                "termination": check["termination"],
                "path": sources[s]["path"],
            }
            require(all(exported[j][k] == v for k, v in expected.items()))
            j += 1
        audit.append(
            {
                k: check[k]
                for k in (
                    "sample_sha256",
                    "case_sha256",
                    "item",
                    "identity",
                    "score",
                    "termination",
                    "selected",
                    "stages",
                    "k3",
                    "trace",
                    "source_sha256",
                )
            }
        )
    for dataset in {s.dataset for s in rows}:
        g = groups[dataset]
        values = [v["score"] for s, (v, _) in outcomes.items() if s.dataset == dataset]
        require(
            g["planned"] == len(values)
            and g["scored"] == sum(v is not None for v in values)
            and g["totals"].get("score", 0) == sum(v or 0 for v in values)
        )
    freeze(
        checks / (b.name + ".json"),
        {"audit": audit, "decisions": sha(published), "export": sha(raw)},
    )
    print(
        b.name,
        "checked",
        len(audit),
        "selected",
        sum(v["selected"] for v in audit),
        flush=True,
    )
    return audit


def check_delivery(index):
    verified = {}
    for name in campaign.experiment(ROOT)["shards"]:
        audit = read(CHECKS / (name + ".json"))
        require(
            sha((ROOT / name / "decisions.json").read_bytes()) == audit["decisions"]
        )
        for row in audit["audit"]:
            key = row["sample_sha256"]
            require(key not in verified)
            verified[key] = row
    order = [fingerprint(s) for s in index]
    require(len(verified) == 1000 and set(order) == verified.keys())
    selected = [verified[k] for k in order if verified[k]["selected"]]
    info = read(ROOT / "training.json")
    path = PRIVATE / "experiments" / ROOT.name / "exports" / info["file"]
    raw = path.read_bytes()
    require(sha(raw) == info["sha256"])
    for line, expected in zip(raw.splitlines(), selected, strict=True):
        row = json.loads(line)
        require(
            all(row[k] == v for k, v in expected.items())
            and sha(encoded(row["source"])) == expected["source_sha256"]
        )
    totals = {
        "planned": len(order),
        "selected": len(selected),
        "order": sha(encoded(order)),
        "sha256": sha(raw),
        "selected_order": sha(encoded([r["sample_sha256"] for r in selected])),
        "full": sum(r["k3"]["full_tokens"] for r in selected),
        "supervision": sum(r["k3"]["supervision_tokens"] for r in selected),
    }
    freeze(CHECKS / "summary.json", totals)
    print(totals)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        index = members()
        for name in sys.argv[1:]:
            if name == "delivery":
                check_delivery(index)
            else:
                require(name in campaign.experiment(ROOT)["shards"])
                check_batch(ROOT / name, index)
    except Exception as exc:  # noqa: BLE001 - keep private payloads out of terminal errors
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)[-5:]
            ],
        )
        sys.exit(1)
