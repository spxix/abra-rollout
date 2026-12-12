"""Inspect only the WORKDIR layer and installation requirements of the remaining Terminal images."""

from registry import D, PRIVATE, RAW, sha, save
import concurrent.futures as cf, io, json, os, re, tarfile, tomllib, requests, time


def candidates():
    for p in sorted((RAW / "harborframework/terminal-bench-2.1").rglob("task.toml")):
        test = (p.parent / "tests/test.sh").read_text()
        if re.search(r"apt(-get)?\s|/root/|\bsudo\b", test):
            continue
        docker = (p.parent / "environment/Dockerfile").read_text()
        env = tomllib.loads(p.read_text())["environment"]
        yield (
            ("terminal", env["docker_image"]),
            dict(
                test_sha256=sha(test.encode()),
                dockerfile_sha256=sha(docker.encode()),
                permission_change=bool(
                    re.search(r"chmod|chown|useradd|adduser|^USER\s", docker, re.M)
                ),
                install=[x for x in ("curl", "uvx", "pip install") if x in test],
            ),
        )


def inspect(pair):
    (_, ref), out = pair
    out = dict(out, source_sha256=sha(("docker.io/" + ref).encode()))
    repo, tag = ref.rsplit(":", 1)
    url = "https://registry-1.docker.io/v2/" + repo
    headers = {
        "Accept": "application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json",
        "Accept-Encoding": "identity",
    }
    try:
        auth = requests.get(
            "https://auth.docker.io/token",
            params=dict(
                service="registry.docker.io", scope="repository:" + repo + ":pull"
            ),
            timeout=30,
        )
        headers["Authorization"] = "Bearer " + auth.json()["token"]

        def get(path):
            for attempt in range(3):
                try:
                    r = requests.get(url + "/" + path, headers=headers, timeout=60)
                    r.raise_for_status()
                    return r.content
                except Exception:
                    if attempt == 2:
                        raise
                    time.sleep(1)

        raw = get("manifests/" + tag)
        manifest = json.loads(raw)
        if "manifests" in manifest:
            (selected,) = [
                x
                for x in manifest["manifests"]
                if x.get("platform", {}).get("os") == "linux"
                and x.get("platform", {}).get("architecture") == "amd64"
            ]
            raw = get("manifests/" + selected["digest"])
            manifest = json.loads(raw)
        out["manifest"] = dict(sha256=sha(raw))

        def blob(x):
            data = get("blobs/" + x["digest"])
            if "sha256:" + sha(data) != x["digest"]:
                raise ValueError("digest")
            return data

        config = blob(manifest["config"])
        cfg = json.loads(config)
        out.update(
            config=dict(sha256=sha(config)),
            user=cfg["config"].get("User") or "root",
            cwd=cfg["config"]["WorkingDir"],
            platform=cfg["os"] + "/" + cfg["architecture"],
            compressed_bytes=sum(x["size"] for x in manifest["layers"]),
        )
        history = [x["created_by"] for x in cfg["history"] if not x.get("empty_layer")]
        if len(history) != len(manifest["layers"]):
            raise ValueError("history")
        out["permissions"] = []
        start = max(
            (i for i, x in enumerate(history) if "WORKDIR /app" in x), default=0
        )
        out["large_layers_skipped"] = 0
        out["later_permission_commands"] = sum(
            bool(re.search(r"\b(chmod|chown|install -d)\b", x)) for x in history[start:]
        )
        for x in manifest["layers"][start:]:
            if x["size"] > 4 * 1024**2:
                out["large_layers_skipped"] += 1
                continue
            with tarfile.open(fileobj=io.BytesIO(blob(x))) as tar:
                for member in tar:
                    if member.name.strip("./") == "app":
                        out["permissions"].append(
                            dict(
                                uid=member.uid,
                                gid=member.gid,
                                mode=oct(member.mode),
                                layer=x["digest"],
                            )
                        )
    except Exception as e:
        out["error"] = type(e).__name__
    return dict(
        group="terminal",
        dev=out,
        source_sha256=out["source_sha256"],
        registry="docker.io",
    )


if __name__ == "__main__":
    os.umask(0o077)
    jobs = list(candidates())
    with cf.ThreadPoolExecutor(5) as pool:
        rows = list(pool.map(inspect, jobs))
    stamp = "permissions-" + sha(json.dumps(rows).encode())[:12]
    save(PRIVATE / "runtime" / (stamp + ".json"), [j[0] for j in jobs])
    save(D / ("registry-" + stamp + ".json"), rows)
    print(
        stamp,
        [(x["dev"].get("error"), len(x["dev"].get("permissions", []))) for x in rows],
    )
