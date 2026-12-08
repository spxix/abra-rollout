"""Submit disjoint waves, collect immutable first answers and score locally."""

import argparse, fcntl, sys, concurrent.futures as cf
from release import H, P, D, SHA, q, live_sandboxes
from storage import mount
from tools_image import F
import office, fc_run as fc, fc_replay, g1_sources, operations
from fc_inventory import inventory
from runtime import PROTECTED

fc_replay.private_outputs[H] = P / "verification"
fc.G2 = F  # launch hashes the driver files in G2.parent
g1_sources.PRIVATE = P
operations.OPS = H / "operations"
PILOT = [1, 4]
GUIDE = """

Search the original scanned Treasury PDFs in /app/corpus (read-only, no text layer).
Files include combined_statement__historical, combined_statement__modern, combined_statement__transition and govinfo_receipts. Verify two-digit transition__appendix years on the cover. Use bash to locate documents and inspect page counts. Run pdf-page FILE PAGE OUTPUT.jpg (one-based, optional --clip LEFT TOP RIGHT BOTTOM in PDF points), then use read on the JPEG to inspect tables visually. You can also use Python and PyMuPDF. Work in /app or /tmp. Return only the answer value on one line inside <FINAL_ANSWER>...</FINAL_ANSWER>."""


def vision():
    import sys, hashlib, base64, json
    from pathlib import Path

    p = Path(json.load(sys.stdin)["attempt"])
    receipt = json.loads((p / "work/outputs/sandbox_receipt.json").read_bytes())
    turns = []
    size = 0
    images = []
    corpus = False
    used = 0
    thinking = 0
    for path in (p / "state").glob("*.jsonl"):
        with path.open() as f:
            head = json.loads(next(f, "{}"))
            if head.get("type") != "session" or head.get("parentSession"):
                continue
            for line in f:
                m = json.loads(line).get("message") or {}
                role = m.get("role")
                parts = m.get("content") or []
                if role == "assistant":
                    if images:
                        used = len(images)
                    thought = any(
                        isinstance(x, dict)
                        and x.get("type") == "thinking"
                        and x.get("thinking")
                        for x in parts
                    )
                    thinking += int(thought)
                    corpus |= any(
                        isinstance(x, dict)
                        and x.get("type") == "toolCall"
                        and "corpus" in json.dumps(x.get("arguments"))
                        for x in parts
                    )
                    turns.append(
                        dict(
                            images=used,
                            cumulative_base64_bytes=size,
                            thinking=thought,
                            input_tokens=(m.get("usage") or {}).get("input"),
                        )
                    )
                if (
                    role == "toolResult"
                    and m.get("toolName") == "read"
                    and not m.get("isError")
                ):
                    for x in parts:
                        if x.get("type") == "image":
                            b = base64.b64decode(x["data"], validate=True)
                            size += len(x["data"])
                            images.append(hashlib.sha256(b).hexdigest())
    print(
        json.dumps(
            dict(
                mount=receipt.get("oss_mount"),
                corpus_command=corpus,
                turns=turns,
                image_hashes=images,
                images_followed_by_model=used,
                thinking_turns=thinking,
            )
        )
    )


def launch(folder, ids, n):
    q.account()
    if (folder / "receipt.json").exists():
        rid = q.read(folder / "receipt.json")["run_id"]
        print(rid, q.abra_json("status", rid, "--json")["status"])
        return
    assert (
        1 <= n <= min(90, len(ids))
        and len(ids) == len(set(ids))
        and all(1 <= i <= 90 for i in ids)
    )
    assert not q.active_runs() and not live_sandboxes()
    batch = q.read(F / "templates.json")
    (item,) = batch["items"]
    tid = item["template_id"]
    check = q.read(F / "calibration/verified.json")
    assert (
        batch["status"] == "ready"
        and check["termination_http"] == 404
        and check["mount"] == mount()
        and check["template_id"] == tid
    )
    live = inventory()
    assert (
        set(live) == set(PROTECTED) | {tid}
        and not live[tid]["public"]
        and live[tid]["build_id"] == item["build_id"]
    )
    if folder.name == "pilot":
        assert ids == PILOT and n == 1
    else:
        assert q.read(F / "waves/pilot/verified.json")["multiround"]
    previous = {
        cid
        for p in (F / "waves").glob("*/receipt.json")
        if p.parent != folder
        for cid in q.read(p)["case_ids"]
    }
    rows = []
    questions = office.questions()
    for i in ids:
        cid = "office-" + str(i)
        assert cid not in previous
        opts = dict(
            artifact_mode="final_message",
            tools=["read", "bash", "edit", "write"],
            timeout_sec=5400,
            oss_mount=mount(),
        )
        rows.append(
            (
                cid,
                tid,
                (
                    opts,
                    {"instruction.md": (questions[i - 1]["question"] + GUIDE).encode()},
                ),
            )
        )
    import subprocess, json
    from pathlib import Path

    cmd = [
        str(Path.home() / ".cache/abra-rollout/pai-cli-3.5.4/bin/aliyun"),
        "eas",
        "DescribeService",
        "--region",
        "cn-wulanchabu",
        "--ClusterId",
        "cn-wulanchabu",
        "--ServiceName",
        q.SERVICE,
    ]
    service = json.loads(
        subprocess.run(cmd, capture_output=True, check=True, timeout=45).stdout
    )
    assert service["Status"] == "Running" and service["RunningInstance"] > 0
    q.save(
        folder / "preflight.json",
        dict(
            observed_at=q.now(),
            active_runs=[],
            active_sandboxes=[],
            service=q.SERVICE,
            service_uid=service["ServiceUid"],
            ready_replicas=service["RunningInstance"],
            concurrency=n,
            template_id=tid,
            build_id=item["build_id"],
            mount=mount(),
            serializer_sha256=q.sha((H / "replay.mjs").read_bytes()),
        ),
    )
    uploads, hashes, n, timeout = fc.attachments(folder, rows, n, 7200)
    print(fc.launch(folder, batch["batch_id"], uploads, hashes, n, timeout, release=D))


def collect(folder):
    rec = q.read(folder / "receipt.json")
    assert rec["commit"] == SHA
    s = q.abra_json("status", rec["run_id"], "--json")
    print(rec["run_id"], s["status"], flush=True)
    if s["status"] not in ("COMPLETED", "FAILED", "TIMED_OUT"):
        return
    fc.profile(rec)
    rows = s["result"]
    assert len(rows) == len(rec["case_ids"]) and {r["id"] for r in rows} == set(
        rec["case_ids"]
    )
    qs = office.questions()

    def one(row):
        cid = row["id"]
        result = fc.archive_locked(folder, rec, row)
        path = folder / "vision" / (cid + ".json")
        if not path.exists():
            trace = q.remote(
                q.archive_sample,
                {
                    k: row[k]
                    for k in ("sessionId", "taskId", "executionId")
                    if row.get(k)
                },
            )["trace"]
            proof = q.remote(vision, dict(attempt=trace["path"]))
            assert proof["mount"] == mount()
            if folder.name == "pilot":
                from replay import replay

                wire = replay(trace["path"])
                assert len(wire) == len(proof["turns"])
                for turn, archived in zip(wire, proof["turns"], strict=True):
                    assert (
                        turn["image_sha256"]
                        == proof["image_hashes"][: archived["images"]]
                    )
                proof["offline_serialization"] = wire
            q.save(path, proof, True)
        proof = q.read(path)
        raw = (fc_replay.restricted(folder) / cid / "answer.txt").read_bytes()
        assert (
            q.sha(raw) == result["files"]["answer.txt"]
            and result["termination_http"] == 404
        )
        truth = qs[int(cid.split("-")[1]) - 1]["answer"]
        main, exact = office.score(
            truth, raw.decode(), length=result["length"], timed_out=result["timeout"]
        )
        reason = (
            "length"
            if result["length"]
            else "timeout"
            if result["timeout"]
            else "correct"
            if main
            else "empty"
            if not raw.strip()
            else "official_zero"
        )
        counts = {x["images"] for x in proof["turns"] if x["images"]}
        return dict(
            **result,
            score=main,
            exact=exact,
            reason=reason,
            images=proof["images_followed_by_model"],
            image_base64_bytes=max(
                (x["cumulative_base64_bytes"] for x in proof["turns"]), default=0
            ),
            replay_peak_messages_bytes=max(
                (x["messages_bytes"] for x in proof.get("offline_serialization", [])),
                default=None,
            ),
            multiround=len(counts) >= 2
            and (
                folder.name != "pilot"
                or len(
                    {
                        len(x["image_sha256"])
                        for x in proof["offline_serialization"]
                        if x["image_sha256"] and x["reasoning_content_nonempty"]
                    }
                )
                >= 2
            )
            and proof["thinking_turns"] >= 2
            and proof["corpus_command"],
        )

    with cf.ThreadPoolExecutor(4) as pool:
        results = list(pool.map(one, rows))
    q.save(folder / "results.json", results, True)
    q.save(
        folder / "verified.json",
        dict(
            multiround=any(x["multiround"] for x in results),
            count=len(results),
            results_sha256=q.sha((folder / "results.json").read_bytes()),
        ),
        True,
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(1)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["launch", "collect"])
    parser.add_argument("wave")
    parser.add_argument("--ids", type=int, nargs="+", default=PILOT)
    parser.add_argument("--concurrency", type=int, default=1)
    args = parser.parse_args()
    assert args.wave.isalnum()
    folder = F / "waves" / args.wave
    try:
        with (P / "run.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args.action == "launch":
                launch(folder, args.ids, args.concurrency)
            else:
                collect(folder)
    except Exception as e:
        import traceback

        print(
            type(e).__name__,
            [(t.name, t.lineno) for t in traceback.extract_tb(e.__traceback__)],
        )
        sys.exit(1)
