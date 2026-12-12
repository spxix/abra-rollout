"""Summarize published terminal identity, network and verification contracts."""

from registry import D, PRIVATE, RAW, sha, save
import collections, json, os, re, tarfile, tomllib


def inspect(t, read):
    env = t["environment"]
    v = t.get("verifier", {})
    docker = read("environment/Dockerfile")
    tests = read("tests/test.sh")
    return dict(
        network=str(env.get("allow_internet", "unspecified")),
        mode=v.get("environment_mode", "default"),
        declared_artifacts=bool(v.get("artifact_paths")),
        explicit_user=bool(re.search(rb"(?im)^\s*USER\s+", docker)),
        user_override="user" in t.get("agent", {}),
        root_references=bool(re.search(rb"apt(-get)?\s|/root/|\bsudo\b", tests)),
        download_references=bool(re.search(rb"curl|wget|pip install|uvx", tests)),
        oracle=bool(read("solution/solve.sh")),
        test=bool(tests),
    )


def report():
    groups = collections.defaultdict(list)
    for p in sorted((RAW / "harborframework/terminal-bench-2.1").rglob("task.toml")):

        def read(name):
            f = p.parent / name
            return f.read_bytes() if f.is_file() else b""

        raw = p.read_bytes()
        groups["terminal"].append(
            (sha(raw), inspect(tomllib.loads(raw.decode()), read))
        )
    sources = {
        row["task_id"]: row["pool"]
        for row in map(
            json.loads, (RAW / "harness-hub/UltraTerminal/data/hard.jsonl").open()
        )
    }
    for p in sorted((PRIVATE / "data/ultra").glob("*.tar")):
        with tarfile.open(p) as a:
            names = set(a.getnames())

            def read(name):
                return a.extractfile(name).read() if name in names else b""

            raw = read("task.toml")
            groups[sources[p.stem]].append(
                (sha(raw), inspect(tomllib.loads(raw.decode()), read))
            )
    result = {
        name: dict(
            count=len(rows),
            sha256=sha(json.dumps(rows, sort_keys=True).encode()),
            **{
                k: dict(collections.Counter(str(r[k]) for _, r in rows))
                for k in rows[0][1]
            },
        )
        for name, rows in groups.items()
    }
    path = D / ("terminal-" + sha(json.dumps(result).encode())[:12] + ".json")
    if not path.exists():
        save(path, result)
    print(path.name, [(k, v["count"], v["mode"]) for k, v in result.items()])


if __name__ == "__main__":
    os.umask(0o077)
    report()


def image_users(previous=None, all_in_place=False):
    prior = (
        {x["image_sha256"]: x for x in json.loads(previous.read_text()) if "user" in x}
        if previous
        else {}
    )
    import subprocess, concurrent.futures as cf

    jobs = []
    for p in sorted((RAW / "harborframework/terminal-bench-2.1").rglob("task.toml")):
        jobs.append(
            (
                "terminal",
                "docker.io/"
                + tomllib.loads(p.read_text())["environment"]["docker_image"],
            )
        )
    selected = {
        json.loads(p.read_text())["id"]
        for p in (PRIVATE / "data/ultra_probes").glob("*.json")
    }
    for line in (RAW / "harness-hub/UltraTerminal/data/hard.jsonl").open():
        row = json.loads(line)
        if row["task_id"] in selected or (
            all_in_place
            and row.get("training_admissible") is True
            and row["pool"] not in ("mimo_code", "mimo_cyber")
        ):
            jobs.append((row["pool"], row["docker_image"]))
    jobs = list(dict.fromkeys(jobs))

    def one(pair):
        group, ref = pair
        result = dict(group=group, image_sha256=sha(ref.encode()))
        if result["image_sha256"] in prior:
            return dict(prior[result["image_sha256"]], group=group)
        try:
            p = subprocess.run(
                [
                    "skopeo",
                    "inspect",
                    "--override-arch",
                    "amd64",
                    "--override-os",
                    "linux",
                    "--config",
                    "docker://" + ref,
                ],
                capture_output=True,
                timeout=70,
            )
            if p.returncode:
                return dict(
                    result,
                    error="inspect",
                    flags=[
                        x
                        for x in (
                            "timeout",
                            "denied",
                            "unauthorized",
                            "429",
                            "403",
                            "404",
                            "tls",
                            "eof",
                            "connection",
                            "rate limit",
                        )
                        if x.encode() in p.stderr.lower()
                    ],
                )
            cfg = json.loads(p.stdout)["config"]
            return dict(
                result,
                config_sha256=sha(p.stdout),
                user=cfg.get("User") or "root",
                cwd=cfg.get("WorkingDir") or "/",
            )
        except Exception as e:
            return dict(result, error=type(e).__name__)

    with cf.ThreadPoolExecutor(5) as pool:
        rows = list(pool.map(one, jobs))
    path = D / ("image-users-" + sha(json.dumps(rows).encode())[:12] + ".json")
    if not path.exists():
        save(path, rows)
    print(path.name, collections.Counter(x.get("user", "unknown") for x in rows))


def isolation():
    """Combine source declarations and real write checks without exposing task names."""
    read = lambda p: json.loads(p.read_text())
    narrow = read(D / "registry-permissions-cfc1b7b87a9a.json")
    users = [
        x for x in read(D / "image-users-74ce597f0b8e.json") if x["group"] == "terminal"
    ]
    assert len(users) == 89 and all(x["user"] in ("", "0", "root") for x in users)
    assert len(narrow) == 7
    for x in narrow:
        dev = x["dev"]
        assert (
            dev["cwd"] == "/app"
            and not dev["permission_change"]
            and not dev["later_permission_commands"]
        )
        assert dev["permissions"] and all(
            (a["uid"], a["gid"], a["mode"]) == (0, 0, "0o755")
            for a in dev["permissions"]
        )
    probes = []
    for root in sorted((D / "controls").glob("omni-terminal-*")):
        accepted = (root / "result.json").exists()
        result = read(root / ("result.json" if accepted else "audit-failed.json"))
        probe = result["probe"]
        assert result["metrics"]["kill_ok"] and result["metrics"]["model_requests"] == 0
        assert (
            probe["uid"] == 0
            and probe["pypi"]
            and probe["unprivileged_cwd_writable"] is False
        )
        assert all(
            probe["tools"][tool]["writable"]
            and probe["tools"][tool]["can_create_sibling"]
            for tool in ("bash", "timeout", "sha256sum")
        )
        probes.append(
            dict(
                control=root.name,
                identity=result["identity"],
                archive_accepted=accepted,
                network_reachable=True,
                uid65534_workdir_writable=False,
                root_can_modify_verifier_tools=True,
            )
        )
    assert len(probes) == 3
    result = dict(
        total=len(users),
        default_root=len(users),
        without_obvious_root_install=len(narrow),
        root_owned_workdir_observed=len(narrow),
        partial_layer_inspection=sum(
            bool(x["dev"]["large_layers_skipped"]) for x in narrow
        ),
        probes=probes,
        decision="shelved",
        reason="The original root identity can modify the shell and verifier utilities before hidden injection. Restart preserves the writable filesystem. Dropping privileges changes the declared image identity and leaves the observed workspaces unwritable. No trusted separate state handoff is declared.",
        interruption_control=dict(
            applicable=False,
            reason="No in-place case passed isolation admission. An unavailable verifier state has no score and remains unresolved. No live in-place recovery is claimed.",
        ),
    )
    path = D / ("isolation-" + sha(json.dumps(result).encode())[:12] + ".json")
    if not path.exists():
        save(path, result)
    print(path.name)


def retained(users):
    """Summarize identity evidence on the exact audited UltraTerminal pool."""
    from hashlib import file_digest

    read = lambda p: json.loads(p.read_text())
    pool = PRIVATE / "pools/clean/ultraterminal.jsonl"
    audit = read(D.parent / "data/clean.json")["ultraterminal"]
    with pool.open("rb") as f:
        assert (
            audit["status"] == "accepted"
            and file_digest(f, "sha256").hexdigest() == audit["sha256"]
        )
    images = {r["image_sha256"]: r for r in read(users)}
    counts = collections.defaultdict(collections.Counter)
    handoffs = collections.Counter()
    for row in map(json.loads, pool.open()):
        with tarfile.open(PRIVATE / "data/ultra" / (row["id"] + ".tar")) as a:
            cfg = tomllib.loads(a.extractfile("task.toml").read().decode())
        assert row["split"] == "hard"
        v = cfg.get("verifier", {})
        if v.get("environment_mode") == "separate":
            handoffs[json.dumps(v.get("artifact_paths"))] += 1
            label = (
                "separate_diff"
                if v.get("artifact_paths") == ["/logs/artifacts/agent.diff"]
                else "separate_other_artifact"
            )
        elif cfg.get("agent", {}).get("user") in ("root", "0"):
            label = "in_place_declared_root"
        else:
            user = images.get(sha(cfg["environment"]["docker_image"].encode()), {}).get(
                "user"
            )
            label = (
                "in_place_image_root"
                if user in ("root", "0", "0:0")
                else "in_place_unknown"
                if user is None
                else "in_place_other_user"
            )
        counts[row["pool"]][label] += 1
    result = dict(
        pool_sha256=audit["sha256"],
        image_evidence=users.name,
        counts=counts,
        handoffs=handoffs,
    )
    path = D / ("retained-" + sha(json.dumps(result).encode())[:12] + ".json")
    if not path.exists():
        save(path, result)
    print(path.name, dict(counts))
