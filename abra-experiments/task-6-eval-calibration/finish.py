"""Verify the whole batch before retiring it. Preserve originals and the corpus."""

import fcntl, sys
from release import H, P, q
from tools_image import F, Peers, REPO, t
import storage, inventory, closeout, operations, g1_sources


def snapshot(final):
    inventory.REPOS = tuple(dict.fromkeys((*inventory.REPOS, REPO.split("/")[1])))
    live = inventory.get_inventory()
    base = q.read(P / "start.json")
    assert not live["active_runs"] and not live["fc_sandboxes"]
    assert all(live["acr"][k] == v for k, v in base["acr"].items())
    assert all(
        live["fc_templates"].get(k) == v for k, v in base["fc_templates"].items()
    )
    repo = live["acr"][REPO.split("/")[1]]
    batch = q.read(F / "templates.json")
    (row,) = batch["items"]
    assert (
        repo["repository_id"] == batch["repo_id"]
        and repo["private"]
        and repo["immutable"]
    )
    assert repo["tags"]["original"] == q.read(F / "image.json")["digest"]
    if final:
        assert (
            batch["status"] == "retired"
            and live["fc_templates"] == base["fc_templates"]
        )
        assert set(repo["tags"]) == {"original"}
        client = t.ACR()
        live["deleted_tags"] = {
            row[k]: t.live_tag(client, batch["repo_id"], row[k])["code"]
            for k in ("tag", "fc_build_tag")
        }
        assert set(live["deleted_tags"].values()) == {"IMAGE_NOT_EXIST"}
    live["storage"] = storage.verify()
    live["observed_at"] = q.now()
    return live


def settle():
    batch = q.read(F / "templates.json")
    assert q.read(F / "calibration/verified.json")["termination_http"] == 404
    results = []
    for wave in sorted((F / "waves").iterdir()):
        rec = q.read(wave / "receipt.json")
        assert rec["batch_id"] == batch["batch_id"]
        status = q.abra_json("status", rec["run_id"], "--json")
        assert (
            status["status"] in ("COMPLETED", "FAILED", "TIMED_OUT")
            and status["cleanup"]["state"] == "completed"
        )
        assert (
            q.sha((wave / "results.json").read_bytes())
            == q.read(wave / "verified.json")["results_sha256"]
        )
        rows = q.read(wave / "results.json")
        assert sorted(r["id"] for r in rows) == sorted(rec["case_ids"])
        for r in rows:
            assert (
                r["run_id"] == rec["run_id"]
                and r["template_id"] == batch["items"][0]["template_id"]
            )
            assert r["termination_http"] == t.gone(r["sandbox_id"]) == 404
            assert r["score"] in (0, 1) and r["exact"] in (0, 1)
            raw = P / "verification" / wave.relative_to(H) / r["id"] / "answer.txt"
            assert q.sha(raw.read_bytes()) == r["files"]["answer.txt"]
        results.extend(rows)
    assert sorted(r["id"] for r in results) == sorted(Peers.ids["office"])
    q.save(F / "results.json", results, True)
    q.save(
        F / "verified.json",
        dict(
            passed=True,
            batch_id=batch["batch_id"],
            pending_retries=[],
            results_sha256=q.sha((F / "results.json").read_bytes()),
        ),
        True,
    )
    if batch["status"] != "retired":
        q.save(F / "before-retirement.json", snapshot(False))
        t.retire(F, Peers)
    q.save(F / "retained.json", snapshot(True))


def main():
    operations.OPS = H / "operations"
    g1_sources.PRIVATE = P
    closeout.PRIVATE = P
    closeout.LEDGER = H / "rotation"
    closeout.inventory_check = lambda: snapshot(True)
    if not (H / "rotation/receipt.json").exists():
        settle()
    closeout.rotate()
    q.save(F / "final-inventory.json", snapshot(True))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(1)
    try:
        with (P / "run.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            main()
    except Exception as e:
        import traceback

        print(
            type(e).__name__,
            [(t.name, t.lineno) for t in traceback.extract_tb(e.__traceback__)],
        )
        sys.exit(1)
