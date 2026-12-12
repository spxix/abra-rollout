"""Reconcile only the model-free controls in this directory, including failed sandbox receipts."""

from control import D, read, freeze, abra, archive, sha, need
import json, os, base64, concurrent.futures as cf


def one(path):
    rec = read(path)
    rid = rec["run_id"]
    root = path.parents[2]
    state = abra.cli("status", rid, "--json")
    need(state["runId"] == rid)
    row = dict(
        run=rid,
        experiment=root.name,
        status=state["status"],
        stage=state.get("progress", {}).get("stage"),
    )
    if state.get("result"):
        (item,) = state["result"]
        row.update(
            {k: item.get(k) for k in ("sessionId", "taskId", "executionId", "state")}
        )
        row["image_match"] = item.get("image") == rec["image"]
        if (
            item.get("sessionId")
            and item.get("taskId")
            and not (root / "result.json").exists()
        ):
            meta = rec["inputs"][item["id"]]
            s = archive.Sample(**meta["sample"])
            spec = read(archive.packet(root, s, "verify") / "inputs/task_spec.json")
            request = dict(
                root=archive.analysis_host.sessions(read(root / "config.json")),
                spec=spec,
                files=meta["files"],
                **{k: item.get(k) for k in ("sessionId", "taskId", "executionId")},
            )
            (a,) = archive.fetch([request])
            if "receipt" in a:
                r = a["receipt"]
                row["metrics"] = {
                    k: r.get(k)
                    for k in (
                        "sandbox_id",
                        "kill_ok",
                        "cleanup",
                        "archive_verified",
                        "quiesced",
                        "export_error",
                        "image_cwd",
                        "network",
                        "guest_disk_free_bytes",
                        "memory_peak_bytes",
                        "oom_observed",
                        "model_requests",
                        "command_exit",
                        "guest_command_errors",
                        "docker_transport_errors",
                        "verifier_issues",
                        "stop_reason",
                    )
                }
                row["failed_stage"] = r.get("initialization", {}).get("failed_stage")
                if "probe.json" in a.get("files", {}):
                    data = base64.b64decode(a["files"]["probe.json"])
                    need(sha(data) == r["verifier_files"]["probe.json"])
                    row["probe"] = json.loads(data)
            else:
                row["collection_error"] = a.get("collection_error")
        elif (root / "result.json").exists():
            result = read(root / "result.json")
            row["metrics"] = result["metrics"]
    return row


if __name__ == "__main__":
    os.umask(0o077)
    with cf.ThreadPoolExecutor(5) as pool:
        rows = list(
            pool.map(one, sorted((D / "controls").glob("*/runs/*/receipt.json")))
        )
    for row in rows:
        print(
            row["experiment"],
            row["status"],
            row["stage"],
            row.get("state"),
            row.get("failed_stage"),
            row.get("metrics", {}).get("kill_ok"),
            flush=True,
        )
    freeze(D / "checks" / (abra.now().replace(":", "-") + ".json"), rows)
