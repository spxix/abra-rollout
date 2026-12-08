"""Prepare hash-bound calibration inputs and compare verifier results with frozen FC evidence."""

import base64, json, os, sys, traceback
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
sys.path.insert(0, str(ROOT / "general-eval"))
from cloud import cases, dind, api
from cloud.resources import require

OLD = D.parent / "task-8-general-eval-framework"
P = api.PRIVATE / OLD.name
PILOT = D.parent / "task-5-frontier-bench/g2/formal/pilot"
LARGE = "goreleaser-retry-publish-auditing"


def read(p):
    return json.loads(p.read_bytes())


def material(private, kind):
    private.mkdir(parents=True, exist_ok=True)
    if not (private / "sources").exists():
        (private / "sources").symlink_to(P / "sources", target_is_directory=True)
    if kind in ("quill-nop", "quill-current"):
        from compare import checked

        cid = "quill-shared-toolbar-focus"
        formal = D / "task10-regression"
        score, a = checked(formal, api.PRIVATE / formal.name, cid)
        patch = base64.b64decode(a["artifact"], validate=True)
        require(api.sha(patch) == a["receipt"]["patch_sha256"])
        h = score["sha256"]
        if kind == "quill-nop":
            patch = b""
            h = api.sha(
                cases.encoded(
                    dict(
                        control=kind,
                        patch=api.sha(patch),
                        base=a["receipt"]["base_sha"],
                    )
                )
            )
        return {
            cid: dict(
                dind.build(private, cid, patch, a["receipt"]["base_sha"], h),
                control=kind,
            )
        }
    if kind == "pilot":
        formal = D / "task10-regression"
        (cid,) = [
            p.stem
            for p in (formal / "scores").glob("*.json")
            if read(p)["benchmark"] == "deepswe"
        ]
        src = api.PRIVATE / formal.name / "answers" / (cid + ".json")
        score = read(formal / "scores" / src.name)
        require(
            api.sha(src.read_bytes())
            == score["sha256"]
            == src.with_suffix(".sha256").read_text()
        )
        a = read(src)["archive"]
        patch = base64.b64decode(a["artifact"], validate=True)
        require(api.sha(patch) == a["receipt"]["patch_sha256"])
        meta = dind.build(
            private, cid, patch, a["receipt"]["base_sha"], score["sha256"]
        )
        return {cid: dict(meta, control=kind)}
    if kind in ("oracle", "nop", "broken"):
        cid = read(PILOT / "templates.json")["items"][0]["instance_id"]
        proof = read(PILOT / "controls/oracle.json")
        patch = (
            api.PRIVATE
            / "task-5-frontier-bench/verification/g2/formal/pilot/controls/after.patch"
        ).read_bytes()
        require(api.sha(patch) == proof["after"])
        if kind == "nop":
            patch = b""
        if kind == "broken":
            patch = b"diff --git a/missing b/missing\ninvalid patch\n"
        meta = dind.build(
            private, cid, patch, proof["base_sha"], api.sha(cases.encoded(proof))
        )
        meta["control"] = kind
    else:
        if kind == "quill":
            cid = "quill-shared-toolbar-focus"
        elif kind == "largest":
            cid = LARGE
        elif kind == "race":
            cid = "pwntools-tube-multiplexing"
        else:
            expected = int(kind == "pass")
            for path in sorted(OLD.glob("deep/*/formal/result.json")):
                r = read(path)
                if (
                    r["exit"] == 0
                    and r["reward"] == expected
                    and not r["apply_failed"]
                    and r["id"] not in (LARGE, "pwntools-tube-multiplexing")
                    and r["patch"] != api.sha(b"")
                ):
                    cid = r["id"]
                    break
            else:
                raise ValueError("stratum")
        path = P / "answers" / (cid + ".json")
        h = api.sha(path.read_bytes())
        require(h == path.with_suffix(".sha256").read_text())
        a = read(path)["archive"]
        patch = base64.b64decode(a["artifact"], validate=True)
        old = read(OLD / "deep" / cid / "formal/result.json")
        require(
            api.sha(patch) == old["patch"]
            and old["image"] == cases.lock("deep")["cases"][cid]["image"]
        )
        meta = dind.build(private, cid, patch, old["base"], h)
        meta["control"] = kind
    return {cid: meta}


def compare(out, private, rid):
    rec = read(out / "runs" / rid / "receipt.json")
    (cid,) = rec["ids"]
    kind = rec["inputs"][cid]["control"]
    result = dind.result(out, cid, rid, private)
    if kind in ("quill-nop", "quill-current"):
        require(
            result["exit_code"] == 0
            and not result["apply_failed"]
            and result["reward"] == int(kind == "quill-current")
        )
        return result
    if kind == "pilot":
        old = read(D / "task10-regression/deep" / cid / "formal/result.json")
        require(
            all(
                old.get(k) == result.get(k)
                for k in (
                    "patch",
                    "base",
                    "image",
                    "archive_sha256",
                    "exit_code",
                    "reward",
                    "apply_failed",
                    "f2p_total",
                    "f2p_passed",
                    "p2p_total",
                    "p2p_passed",
                )
            )
        )
        return result
    if kind in ("oracle", "nop", "broken"):
        require(
            result["reward"] == int(kind == "oracle")
            and result["apply_failed"] == (kind == "broken")
        )
    else:
        old = read(OLD / "deep" / cid / "formal/result.json")
        if kind == "quill":
            require(result["patch"] == old["patch"] and result["exit_code"] == 0)
            return result
        if kind == "race" and 124 in (old["exit"], result["exit_code"]):
            require(result["exit_code"] in (0, 124))
        else:
            require(
                old["exit"] == result["exit_code"]
                and all(
                    old.get(k) == result.get(k)
                    for k in (
                        "reward",
                        "apply_failed",
                        "f2p_total",
                        "f2p_passed",
                        "p2p_total",
                        "p2p_passed",
                    )
                )
            )
    return result


def fc(retiring):
    import fcntl, subprocess
    from cloud import resources, verify, retire
    from dispatch import TERMINAL

    out = D / "calibration/fc"
    out.mkdir(parents=True, exist_ok=True)
    lock = (out / "lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX)
    ledger = out / "templates.json"
    root = api.PRIVATE / D.name / "probes"
    kinds = ("oracle", "nop", "broken")
    source = read(PILOT / "templates.json")["items"][0]["instance_id"]
    originals = {source: verify.LOCK[source]["image"]}
    runs = json.loads(
        subprocess.check_output(
            ["abra", "list", "--all"], stderr=subprocess.DEVNULL, timeout=120
        )
    )
    active = {r["runId"] for r in runs if r["status"] not in TERMINAL}
    require(
        active <= {p.parent.name for p in (D / "probes").glob("*/runs/*/receipt.json")}
    )
    if retiring:
        require(not active)
        m = read(ledger)
    else:
        m = resources.create(ledger, "spx-sandbox/deep-swe-v1.1", originals)
    require(m["originals"] == originals)
    tid = m["items"][source]["template_id"]
    for kind in kinds:
        path = D / "probes" / kind
        private = root / kind
        meta = material(private, kind)[source]
        patch = (private / "verify" / source / "model.patch").read_bytes()
        require(api.sha(patch) == meta["patch_sha256"])
        folder = out / kind
        if retiring:
            require(
                (folder / "result.json").exists()
                and read(folder / "sandbox.json")["termination_http"] == 404
            )
        r = verify.verify(
            folder,
            api.PRIVATE / D.name / "fc" / kind,
            P / "sources/deep",
            source,
            tid,
            patch,
            meta["base"],
        )
        require(
            r["reward"] == int(kind == "oracle")
            and r["apply_failed"] == (kind == "broken")
            and read(folder / "sandbox.json")["termination_http"] == 404
        )
        if retiring:
            (file,) = path.glob("runs/*/settled.json")
            other = read(file)["result"]
            require(
                other["exit_code"] == r["exit"]
                and all(
                    other.get(k) == r.get(k)
                    for k in (
                        "base",
                        "patch",
                        "reward",
                        "apply_failed",
                        "f2p_total",
                        "f2p_passed",
                        "p2p_total",
                        "p2p_passed",
                    )
                )
            )
    if retiring:
        require(
            list(out.glob("*/sandbox.json"))
            and len(list(out.rglob("sandbox.json"))) == len(kinds)
        )
        resources.save(
            out / "comparison.json", dict(at=api.now(), matched=list(kinds), active=0)
        )
        retire.retire_verified(out, {ledger: m})


def calibration():
    from cloud.resources import save

    out = D / "calibration"
    summary = {}
    for b, n, score, exact in (("office", 133, 95, 79), ("automation", 600, 341, None)):
        r = read(out / (b + ".json"))
        require(
            r["n"] == len(r["rows"]) == n
            and r["points"] == score
            and r["exact"] == exact
            and not r["differences"]
        )
        summary[b] = {k: v for k, v in r.items() if k != "rows"}
    for kind in ("oracle", "nop", "broken", "pass", "fail", "largest-verifier", "race"):
        (p,) = (D / "probes" / kind).glob("runs/*/settled.json")
        proof = read(p)
        r = proof["result"]
        receipt = read(p.parent / "receipt.json")
        obs = read(p.parent / "observed.json")["cases"][0]
        (cid,) = receipt["ids"]
        require(
            proof["model_requests"] == 0
            and r["patch"] == receipt["inputs"][cid]["patch_sha256"]
        )
        rec = dict(
            id=cid,
            sample=1,
            session=obs["sessionId"],
            task=obs["taskId"],
            **{
                k: r[k]
                for k in (
                    "run_id",
                    "reward",
                    "exit_code",
                    "apply_failed",
                    "f2p_total",
                    "f2p_passed",
                    "p2p_total",
                    "p2p_passed",
                )
                if k in r
            },
        )
        if kind == "race":
            box = read(p.parent / "sandbox.json")
            rec["elapsed_s"] = (box["answer_finished_ms"] - box["started_ms"]) / 1000
            prior = read(OLD / "deep" / cid / "formal/result.json")
            require(r["patch"] == prior["patch"])
            rec["fc_exit"] = prior["exit"]
            folder = (
                api.PRIVATE
                / D.name
                / "probes"
                / kind
                / "verify-results"
                / p.parent.name
            )
            log = folder / "test-stdout.txt"
            require(api.sha(log.read_bytes()) == r["files"][log.name])
            rec["log_bytes"] = log.stat().st_size
            rec["files"] = sorted(r["files"])
            if r["exit_code"] == 124:
                require(
                    rec["elapsed_s"] >= 1800
                    and r["reason"] == "tests_timeout"
                    and not r["reward"]
                    and "f2p_total" not in r
                )
            else:
                require(r["exit_code"] == 0 and "f2p_total" in r)
        summary[kind] = rec
    (steps,) = (D / "probes/steps").glob("runs/*/sandbox.json")
    work = read(steps)
    require(
        work["patch_bytes"] == 0
        and work["worktree_bytes"] > 0
        and work["patch_sha256"] == api.sha(b"")
    )
    fc(True)
    require(read(out / "fc/retirement.json")["readback"])
    save(out / "summary.json", summary)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1:] == ["calibration"]:
            calibration()
            sys.exit(0)
        if sys.argv[1:] in (["fc"], ["retire-fc"]):
            fc(sys.argv[1] == "retire-fc")
            sys.exit(0)
        action, out, private, arg = sys.argv[1:]
        value = (
            material(Path(private), arg)
            if action == "input"
            else compare(Path(out), Path(private), arg)
        )
        print(json.dumps(value))
    except Exception as e:
        sys.exit(
            str(
                (
                    type(e).__name__,
                    [
                        (Path(f.filename).name, f.lineno)
                        for f in traceback.extract_tb(e.__traceback__)[-4:]
                    ],
                )
            )
        )
