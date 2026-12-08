import json, shlex, time, uuid
from . import api
from .resources import require, save

sha = api.sha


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
