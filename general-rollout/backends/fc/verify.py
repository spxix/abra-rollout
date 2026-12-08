"""Execute the same trusted, pinned verification declaration in a clean FC guest."""

import re, shlex
from core.files import freeze, read, sha, write
from .guest import instance, close, environment, restore_path, run, put, pull, require


def valid(path, cwd="/app"):
    require(
        path.startswith(("/tests/", "/logs/", cwd + "/"))
        and all(
            re.fullmatch(r"[A-Za-z0-9_][-A-Za-z0-9_.]*", s) for s in path.split("/")[2:]
        )
    )
    return shlex.quote(path)


def execute(folder, private, tid, v, data):
    freeze(folder / "declaration.json", v)
    path = folder / "sandbox.json"
    done = folder / "outputs.json"
    if done.exists():
        if not read(path).get("ended"):
            close(path)
        return read(done)
    require(
        set(data) == set(v["files"])
        and all(sha(raw) == v["files"][name]["sha256"] for name, raw in data.items())
    )
    box = instance(path, tid)
    env = environment(box)
    started = folder / "testing.json"
    if not started.exists():
        digest = restore_path(box, env)
        require(run(box, "git rev-parse HEAD", env) == v["base"])
        diff = run(
            box,
            "set -eo pipefail; test ! -e /tests && test ! -e /solution && git diff --cached --quiet HEAD && git diff --binary HEAD | sha256sum",
            env,
        )
        for obj in [*v["files"].values(), *v["outputs"].values()]:
            p = valid(obj["path"])
            run(
                box,
                f'test "$(realpath -m {p})" = {p} && test ! -e {p} && mkdir -p "$(dirname {p})"',
                env,
            )
        for name, raw in data.items():
            p = valid(v["files"][name]["path"])
            put(box, p, raw)
            require(run(box, "sha256sum " + p, env).split()[0] == sha(raw))
        freeze(started, dict(path_sha256=digest, initial_diff=diff.split()[0]))
        run(box, v["command"], env, 1840)
    hashes = {}
    issues = {}
    for name, o in v["outputs"].items():
        require(re.fullmatch(r"[A-Za-z0-9_][-A-Za-z0-9_.]*", name))
        p = valid(o["path"])
        try:
            size = run(
                box,
                f'if test ! -e {p}; then echo missing; else test "$(realpath {p})" = {p} && test -f {p} && stat -c %s {p}; fi',
                env,
            )
            if size == "missing":
                issues[name] = "missing"
            elif int(size) > (64 if o.get("log") else 32) * 1024**2:
                issues[name] = "oversize"
            else:
                raw = pull(box, p)
                require(
                    len(raw) == int(size)
                    and sha(raw) == run(box, "sha256sum " + p, env).split()[0]
                )
                write(private / name, raw)
                hashes[name] = sha(raw)
        except Exception:
            issues[name] = "transfer_failed"
    require(
        all(not o["required"] or name in hashes for name, o in v["outputs"].items())
    )
    freeze(done, dict(hashes=hashes, issues=issues))
    close(path)
    return read(done)
