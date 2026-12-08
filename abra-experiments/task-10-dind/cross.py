"""Replay divergent DeepSWE patches on FC without changing either formal score."""

import collections, base64, concurrent.futures, fcntl, json, os, subprocess, sys, traceback
from batch import D, OLD, P, api, cases, read, require, save, verify
from compare import checked, recompute
from cloud import resources, retire
from dispatch import TERMINAL

formal = D / "task10-regression"
out = D / "cross"
private = api.PRIVATE / formal.name
dest = api.PRIVATE / D.name / "cross"
fields = (
    "reward",
    "apply_failed",
    "f2p_total",
    "f2p_passed",
    "p2p_total",
    "p2p_passed",
)


def active():
    rows = json.loads(
        subprocess.check_output(
            ["abra", "list", "--all"], stderr=subprocess.DEVNULL, timeout=120
        )
    )
    ids = [r["runId"] for r in rows if r["status"] not in TERMINAL]
    for rid in ids:
        r = read(formal / "runs" / rid / "receipt.json")
        require(
            r["run_id"] == rid
            and all(m["backend"] == "dind" for m in r["inputs"].values())
        )
    return ids


def baseline():
    active()
    out.mkdir(exist_ok=True)

    def one(cid):
        folder = out / "deep" / cid
        m = resources.create(
            folder / "templates.json",
            "spx-sandbox/deep-swe-v1.1",
            {cid: verify.LOCK[cid]["image"]},
        )
        tid = m["items"][cid]["template_id"]
        path = folder / "baseline/sandbox.json"
        proof = folder / "baseline/check.json"
        if proof.exists():
            require(read(path)["termination_http"] == 404)
            return
        box = verify.instance(path, tid)
        try:
            env = verify.environment(box)
            verify.restore_path(box, env)

            def cmd(s):
                return verify.run(box, s, env)

            base = cmd("git rev-parse HEAD")

            def h(opts):
                return cmd(
                    "set -o pipefail; git "
                    + opts
                    + " diff --binary HEAD | sha256sum | cut -d' ' -f1"
                )

            digest = h("")
            require(
                digest == verify.LOCK[cid]["diff"]
                and base == read(OLD / "deep" / cid / "formal/result.json")["base"]
            )
            raw = cmd("git diff --raw --no-abbrev HEAD")
            modes = collections.Counter(
                " ".join(line.split()[:2]) for line in raw.splitlines()
            )
            proof_data = dict(
                base=base,
                image=verify.LOCK[cid]["image"],
                fc_diff=digest,
                ignore_mode=h("-c core.filemode=false"),
                modes=modes,
                stat=cmd("git diff --shortstat HEAD"),
                raw_sha256=api.sha(raw.encode()),
            )
            save(proof, proof_data)
        finally:
            verify.close(path)

    with (out / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            list(
                pool.map(
                    one,
                    [
                        cid
                        for cid, r in verify.LOCK.items()
                        if r["diff"] != api.sha(b"")
                    ],
                )
            )


def links():
    import shlex

    active()
    code = """import json,subprocess,os,hashlib
def git(*args):return subprocess.check_output(['git',*args])
rows=[]
for path in git('diff','--name-only','-z','HEAD').decode().split(chr(0))[:-1]:
 assert os.path.islink(path)
 old=git('show','HEAD:'+path).decode()
 new=os.readlink(path)
 a,b=[os.path.join(os.path.dirname(path),v) for v in (old,new)]
 rows.append(dict(path=path,original=old,fc=new,same_normalized=os.path.normpath(a)==os.path.normpath(b),same_resolved=os.path.realpath(a)==os.path.realpath(b),exists=[os.path.exists(a),os.path.exists(b)]))
print(json.dumps(rows))"""
    with (out / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for p in sorted(out.glob("deep/*/baseline/check.json")):
            folder = p.parent
            if read(p)["modes"].keys() != {":120000 120000"}:
                continue
            path = folder / "sandbox.json"
            if read(path).get("ended"):
                path = folder / "links/sandbox.json"
            proof = folder / "links.json"
            if proof.exists():
                if not read(path).get("ended"):
                    verify.close(path)
                continue
            cid = folder.parent.name
            tid = read(folder.parent / "templates.json")["items"][cid]["template_id"]
            box = verify.instance(path, tid)
            try:
                data = json.loads(
                    verify.run(
                        box, "python3 -c " + shlex.quote(code), verify.environment(box)
                    )
                )
                require(len(data) == read(p)["modes"][":120000 120000"])
                save(proof, data)
            finally:
                verify.close(path)


def browser_diagnostic():
    from unittest.mock import patch

    cid = "quill-shared-toolbar-focus"
    folder = out / "deep" / cid
    check = folder / "browser-reports"
    check.mkdir(exist_ok=True)
    with (check / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        active()
        ledger = read(folder / "templates.json")
        require(ledger["state"] == "ready")
        tid = ledger["items"][cid]["template_id"]
        score, a = checked(formal, private, cid)
        data = base64.b64decode(a["artifact"], validate=True)
        require(api.sha(data) == read(folder / "result.json")["patch"])
        target = dest / cid / "browser-reports"
        close = verify.close

        def capture(path):
            try:
                box = verify.instance(path, tid)
                env = verify.environment(box)
                hashes = {}
                for n in (
                    "base.xml",
                    "new.xml",
                    "base_run.log",
                    "new_run.log",
                    "base_ctrf_convert.log",
                    "new_ctrf_convert.log",
                ):
                    remote = "/logs/verifier/reports/" + n
                    if (
                        verify.run(box, "test ! -f " + remote + " || echo yes", env)
                        == "yes"
                    ):
                        raw = verify.pull(box, remote)
                        cases.freeze(target / n, raw)
                        hashes[n] = api.sha(raw)
                import shlex

                cmd = "cd /app/packages/quill && node -e " + shlex.quote(
                    "const {chromium}=require('playwright'); chromium.launch({headless:true}).then(async b=>{console.log('launched');await b.close()}).catch(e=>console.log(String(e)))"
                )
                diagnostic = verify.run(box, cmd + " 2>&1 || true", env).encode()
                cases.freeze(target / "launch.txt", diagnostic)
                hashes["launch.txt"] = api.sha(diagnostic)
                save(check / "extra.json", hashes)
            finally:
                close(path)

        with patch.object(verify, "close", capture):
            verify.verify(
                check,
                target,
                P / "sources/deep",
                cid,
                tid,
                data,
                a["receipt"]["base_sha"],
            )
        require(read(check / "sandbox.json")["termination_http"] == 404)


def browser_environment(wrapped=False):
    name = "browser-xvfb" if wrapped else "browser-environment"
    import shlex

    active()
    cid = "quill-shared-toolbar-focus"
    folder = out / "deep" / cid
    check = folder / name
    check.mkdir(exist_ok=True)
    with (check / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ledger = read(folder / "templates.json")
        require(ledger["state"] == "ready")
        tid = ledger["items"][cid]["template_id"]
        path = check / "sandbox.json"
        if (check / "observed.json").exists():
            if not read(path).get("ended"):
                verify.close(path)
            return
        box = verify.instance(path, tid)
        target = dest / cid / name
        try:
            env = verify.environment(box)
            verify.restore_path(box, env)
            code = """import socket,json
r={}
for host,f in [('127.0.0.1',socket.AF_INET),('::1',socket.AF_INET6)]:
 try:
  with socket.socket(f) as s:s.bind((host,0))
  r[host]=True
 except OSError as e:r[host]=e.errno
print(json.dumps(r))"""
            data = json.loads(verify.run(box, "python3 -c " + shlex.quote(code), env))
            commands = [
                (
                    "dns",
                    "node -e \"require('dns').lookup('localhost',{all:true},(e,r)=>console.log(JSON.stringify(r)))\"",
                ),
                (
                    "vitest",
                    "cd /app/packages/quill && timeout 100 npm run test:unit -- --run test/unit/modules/toolbar.spec.ts --reporter=verbose",
                ),
            ]
            if wrapped:
                script = next((P / "sources/deep" / cid).rglob("test.sh")).read_text()
                wrapper = (
                    "run_tests() {"
                    + script.split("run_tests() {", 1)[1].split("\n}", 1)[0]
                    + "\n}\n"
                )
                test = "npm run test:unit -w quill -- --run test/unit/modules/toolbar.spec.ts --reporter=verbose"
                commands = [
                    (
                        "display",
                        "which xvfb-run xauth Xvfb; ls -ld /tmp /tmp/.X11-unix; df -h /dev/shm",
                    ),
                    ("wrapped", "cd /app; " + wrapper + "run_tests timeout 95 " + test),
                    ("headless", "cd /app; timeout 95 " + test + " --browser.headless"),
                ]
            for label, cmd in commands:
                rc = int(
                    verify.run(box, "(" + cmd + ") >/tmp/diag 2>&1; echo $?", env, 125)
                )
                raw = verify.pull(box, "/tmp/diag")
                cases.freeze(target / label, raw)
                data[label] = dict(exit=rc, sha256=api.sha(raw))
            save(check / "observed.json", data)
        finally:
            verify.close(path)


def selection():
    chosen = {}
    for cid in verify.LOCK:
        old, _ = checked(OLD, P, cid)
        new, a = checked(formal, private, cid)
        recompute(formal, private, cid, new, a)
        if (
            old["score"] != new["score"]
            or verify.LOCK[cid]["diff"] != api.sha(b"")
            or new["reason"] in ("apply_failed", "tests_timeout")
            or a["receipt"].get("oom_observed")
            or cid in read(formal / "schedule.json").get("verification_replays", {})
        ) and not a["length"]:
            chosen[cid] = dict(
                old=old["score"],
                new=new["score"],
                archive=new["sha256"],
                patch=a["receipt"]["patch_sha256"],
                image=verify.LOCK[cid]["image"],
            )
    return chosen


def logs(folder, r):
    result = {}
    for name, h in r["files"].items():
        data = (folder / name).read_bytes()
        require(api.sha(data) == h)
        if name in ("test-stdout.txt", "run.log", "ctrf.json"):
            lines = data.splitlines()
            result[name] = dict(
                bytes=len(data),
                sha256=h,
                last_line=api.sha(lines[-1]) if lines else None,
            )
            if name == "ctrf.json":
                tests = json.loads(data)["results"]["tests"]
                pairs = sorted((t["name"], t["status"]) for t in tests)
                result[name].update(
                    test_count=len(pairs), outcomes=api.sha(cases.encoded(pairs))
                )
    return result


def run(cid, meta, closing):
    folder = out / "deep" / cid
    ledger = folder / "templates.json"
    score, a = checked(formal, private, cid)
    patch = base64.b64decode(a["artifact"], validate=True)
    require(api.sha(patch) == meta["patch"] and score["sha256"] == meta["archive"])
    src = {cid: meta["image"]}
    m = (
        read(ledger)
        if closing
        else resources.create(ledger, "spx-sandbox/deep-swe-v1.1", src)
    )
    require(m["originals"] == src)
    tid = m["items"][cid]["template_id"]
    if closing:
        require(
            (folder / "result.json").exists()
            and read(folder / "sandbox.json")["termination_http"] == 404
        )
    fc = verify.verify(
        folder,
        dest / cid,
        P / "sources/deep",
        cid,
        tid,
        patch,
        a["receipt"]["base_sha"],
    )
    require(read(folder / "sandbox.json")["termination_http"] == 404)
    current = read(formal / "deep" / cid / "formal/result.json")
    old = read(OLD / "deep" / cid / "formal/result.json")
    require(
        fc["patch"] == current["patch"]
        and fc["base"] == current["base"] == old["base"]
        and fc["image"] == old["image"] == meta["image"]
    )
    evidence = dict(
        fc=logs(dest / cid, fc),
        dind=logs(private / "verify-results" / score["verification_run"], current),
        historical=logs(P / "deep" / cid / "formal", old),
    )
    outcomes = [
        evidence[b].get("ctrf.json", {}).get("outcomes") for b in ("fc", "dind")
    ]
    match = fc["exit"] == current["exit_code"] and all(
        fc.get(k) == current.get(k) for k in fields
    )
    proof = dict(
        **meta,
        fc_replay=fc["reward"],
        fc_exit=fc["exit"],
        dind_exit=current["exit_code"],
        historical_exit=old["exit"],
        same_patch_as_historical=old["patch"] == fc["patch"],
        same_grade=match,
        same_tests=outcomes[0] == outcomes[1] if any(outcomes) else None,
        logs=evidence,
    )
    save(folder / "comparison.json", proof)
    return proof


def main(closing):
    out.mkdir(exist_ok=True)
    with (out / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        peers = active()
        chosen = selection()
        cases.freeze(out / "selection.json", cases.encoded(chosen))
        results = {}
        errors = {}
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            jobs = {pool.submit(run, c, m, closing): c for c, m in chosen.items()}
            for job in concurrent.futures.as_completed(jobs):
                cid = jobs[job]
                try:
                    results[cid] = job.result()
                except Exception as exc:
                    errors[cid] = dict(
                        error=type(exc).__name__,
                        frames=[
                            (os.path.basename(f.filename), f.lineno)
                            for f in traceback.extract_tb(exc.__traceback__)[-5:]
                        ],
                    )
        review = [
            c
            for c, r in results.items()
            if not r["same_grade"]
            or r["same_tests"] is False
            or r["same_patch_as_historical"]
        ]
        save(
            out / "summary.json",
            dict(
                at=api.now(),
                selected=len(chosen),
                finished=len(results),
                errors=errors,
                review=review,
                peer_runs=peers,
            ),
        )
        require(not errors and set(results) == set(chosen))
        if closing:
            for cid in review:
                resolution = read(out / "deep" / cid / "resolution.json")
                require(
                    resolution["no_pending_replay"] is True and resolution["evidence"]
                )
            ledgers = {p: read(p) for p in retire.ledger_paths(out)}
            require(
                set(ledgers)
                == {out / "deep" / cid / "templates.json" for cid in chosen}
            )
            require(
                all(
                    read(p)["termination_http"] == 404
                    for p in out.rglob("sandbox.json")
                )
            )
            save(out / "retirement-runs.json", dict(at=api.now(), peer_runs=active()))
            retire.retire_verified(out, ledgers)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1:] in (["environment"], ["wrapped"]):
            browser_environment(sys.argv[1] == "wrapped")
            sys.exit(0)
        if sys.argv[1:] == ["browser"]:
            browser_diagnostic()
            sys.exit(0)
        if sys.argv[1:] == ["links"]:
            links()
            sys.exit(0)
        if sys.argv[1:] == ["baseline"]:
            baseline()
            sys.exit(0)
        require(sys.argv[1:] in (["run"], ["retire"]))
        main(sys.argv[1] == "retire")
    except Exception as e:
        sys.exit(
            str(
                (
                    type(e).__name__,
                    [
                        (os.path.basename(f.filename), f.lineno)
                        for f in traceback.extract_tb(e.__traceback__)[-4:]
                    ],
                )
            )
        )
