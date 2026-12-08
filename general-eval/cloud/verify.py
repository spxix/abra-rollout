"""Run one verified patch in a fresh, network-disabled instance."""

import json, re, shlex, time, tomllib, uuid
from pathlib import Path
from . import api
from .resources import require, save

LOCK = json.loads(Path(__file__).with_name("deep.json").read_bytes())["cases"]
sha = api.sha


def checked(root, cid, name):
    data = (root / cid / name).read_bytes()
    require(sha(data) == LOCK[cid]["files"][name])
    return data


def instance(path, tid):
    if not path.exists():
        save(path, dict(id=str(uuid.uuid4()), template_id=tid, attempts=[]))
    ledger = json.loads(path.read_bytes())
    require(ledger["template_id"] == tid and "ended" not in ledger)
    opts = api.fc_options()
    while True:
        if ledger["attempts"]:
            pager = api.Sandbox.list(
                query=api.SandboxQuery(
                    state=[api.SandboxState.RUNNING, api.SandboxState.PAUSED]
                ),
                limit=100,
                **opts,
            )
            matches = []
            while pager.has_next:
                matches.extend(
                    x
                    for x in pager.next_items()
                    if (x.metadata or {}).get("verification") == ledger["id"]
                )
            if matches:
                (box,) = matches
                require(
                    api.live_sandboxes().get(box.sandbox_id) == tid
                    and box.sandbox_id == ledger.get("sandbox_id", box.sandbox_id)
                )
                ledger.update(sandbox_id=box.sandbox_id, reconnected=api.now())
                save(path, ledger)
                return api.Sandbox.connect(box.sandbox_id, **opts)
            last = ledger["attempts"][-1]
            require(
                last.get("http") in (429, 503)
                and len(ledger["attempts"]) < 3
                and "sandbox_id" not in ledger
            )
            time.sleep(2 ** len(ledger["attempts"]))
        item = dict(start=api.now())
        ledger["attempts"].append(item)
        save(path, ledger)
        start = time.monotonic()
        try:
            box = api.Sandbox.create(
                tid,
                timeout=2400,
                allow_internet_access=False,
                metadata={"verification": ledger["id"]},
                **opts,
            )
        except Exception as exc:
            item.update(
                error=type(exc).__name__,
                http=getattr(exc, "status_code", None),
                seconds=time.monotonic() - start,
            )
            save(path, ledger)
            continue
        item.update(seconds=time.monotonic() - start, created=True)
        ledger["sandbox_id"] = box.sandbox_id
        save(path, ledger)
        return box


def close(path):
    ledger = json.loads(path.read_bytes())
    sid = ledger["sandbox_id"]
    for delay in (0, 2, 4):
        time.sleep(delay)
        try:
            detail = api.fc("GET", "/sandboxes/" + sid)
            require(
                detail["sandboxID"] == sid
                and detail.get("metadata", {}).get("verification") == ledger["id"]
                and api.live_sandboxes().get(sid) == ledger["template_id"]
            )
            require(api.fc("DELETE", "/sandboxes/" + sid) in (200, 204))
            break
        except RuntimeError as exc:
            if str(exc) == "FC GET HTTP 404":
                break
            if delay == 4:
                raise
    ledger.update(termination_http=api.gone(sid), ended=api.now())
    save(path, ledger)


def pull(box, path):
    return bytes(box.files.read(path, user="root", format="bytes", request_timeout=120))


def put(box, path, data):
    box.files.write(path, data, user="root", request_timeout=120)


def environment(box):
    return dict(
        v.split("=", 1)
        for v in pull(box, "/var/lib/harbor/image-env").decode().split("\0")
        if v
    )


def run(box, cmd, env, timeout=90, user="root"):
    if "PATH" in env:
        cmd = "export PATH=" + shlex.quote(env["PATH"]) + "; " + cmd
    return box.commands.run(
        cmd,
        cwd="/app",
        user=user,
        envs=env,
        timeout=timeout,
        request_timeout=timeout + 30,
    ).stdout.strip()


def grade(root, cid, reward):
    cfg = json.loads(checked(root, cid, "tests/config.json"))
    summary = {
        k: reward[k]
        for k in (
            "reward",
            "partial",
            "f2p_total",
            "f2p_passed",
            "p2p_total",
            "p2p_passed",
        )
    }
    ok = True
    for key in ("f2p", "p2p"):
        n, p = summary[key + "_total"], summary[key + "_passed"]
        if n != len(cfg[key + "_node_ids"]) or not 0 <= p <= n:
            raise ValueError("Invalid verifier totals")
        ok &= n == p
    failed = bool(reward.get("apply_failed"))
    if summary["reward"] != int(ok and not failed) or not 0 <= summary["partial"] <= 1:
        raise ValueError("Invalid verifier result")
    return dict(**summary, apply_failed=failed)


def restore_path(box, env):
    # The Python command transport may reset PATH before invoking the login
    # shell. Set the pinned OCI value in both the shell and nested login shells.
    hook = "export PATH=" + shlex.quote(env["PATH"]) + "\n"
    # Bash reads the first existing user profile after /etc/profile. Preserve
    # that selection and append the image value only inside this clean verifier.
    run(
        box,
        "for p in ~/.bash_profile ~/.bash_login ~/.profile; do "
        'if test -f "$p"; then break; fi; done; '
        'printf "\\n%s\\n" ' + shlex.quote(hook) + ' >> "$p"',
        env,
    )
    if (
        run(box, 'printf %s "$PATH"', env) != env["PATH"]
        or run(box, "bash -lc 'printf %s \"$PATH\"'", env) != env["PATH"]
    ):
        raise RuntimeError("Original image PATH not restored")
    return sha(env["PATH"].encode())


def verify(folder, private, root, cid, tid, patch, base):
    spec = dict(
        id=cid, template=tid, patch=sha(patch), base=base, image=LOCK[cid]["image"]
    )
    path = folder / "sandbox.json"
    result = folder / "result.json"
    if (folder / "input.json").exists():
        require(json.loads((folder / "input.json").read_bytes()) == spec)
    else:
        save(folder / "input.json", spec)
    if result.exists():
        record = json.loads(result.read_bytes())
        for name, h in record["files"].items():
            require(sha((private / name).read_bytes()) == h)
        if not json.loads(path.read_bytes()).get("ended"):
            close(path)
        return record
    box = instance(path, tid)
    env = environment(box)
    if not (folder / "testing.json").exists():
        digest = restore_path(box, env)
        expected = tomllib.loads(checked(root, cid, "task.toml").decode())["metadata"][
            "base_commit_hash"
        ]
        require(
            re.fullmatch("[a-f0-9]{40}", base)
            and base.startswith(expected)
            and run(box, "git rev-parse HEAD", env) == base
        )
        run(
            box,
            "test ! -e /tests && test ! -e /solution && git diff --cached --quiet HEAD",
            env,
        )
        require(
            run(
                box,
                'set -o pipefail; git diff --binary HEAD | sha256sum | cut -d" " -f1',
                env,
            )
            == LOCK[cid]["diff"]
        )
        run(box, "mkdir -p /tests /logs/artifacts /logs/verifier", env)
        for name in ("test.sh", "test.patch", "grader.py", "config.json"):
            put(box, "/tests/" + name, checked(root, cid, "tests/" + name))
        put(box, "/logs/artifacts/model.patch", patch)
        require(sha(pull(box, "/logs/artifacts/model.patch")) == spec["patch"])
        save(folder / "testing.json", dict(start=api.now(), path_sha256=digest))
        run(
            box,
            'setsid --wait timeout --kill-after=5 1800 bash /tests/test.sh </dev/null >/logs/verifier/test-stdout.txt 2>&1; rc=$?; echo "$rc" >/logs/verifier/.exit-code && mv /logs/verifier/.exit-code /logs/verifier/exit-code',
            env,
            1840,
        )
    code = int(run(box, "cat /logs/verifier/exit-code", env))
    hashes = {}
    private.mkdir(parents=True, exist_ok=True)
    for name in (
        "reward.json",
        "reward.txt",
        "ctrf.json",
        "run.log",
        "test-stdout.txt",
    ):
        remote = "/logs/verifier/" + name
        if run(box, "if test -f " + remote + "; then echo yes; fi", env) == "yes":
            data = pull(box, remote)
            (private / name).write_bytes(data)
            hashes[name] = sha(data)
            require(sha((private / name).read_bytes()) == hashes[name])
    scores = evaluate_files(root, cid, private, code, hashes)
    record = dict(
        **spec,
        **scores,
        files=hashes,
        exit=code,
        sandbox_id=box.sandbox_id,
        at=api.now(),
    )
    save(result, record)
    close(path)
    return record


def evaluate_files(root, cid, private, code, hashes):
    if code == 124:
        scores = dict(reward=0, reason="tests_timeout")
    else:
        require(code == 0 and "reward.json" in hashes)
        scores = grade(root, cid, json.loads((private / "reward.json").read_bytes()))
        require(
            scores["apply_failed"]
            or {"ctrf.json", "run.log", "test-stdout.txt"} <= hashes.keys()
        )
    return scores
