"""Check whether the pinned distribution actually includes the AppWorld engine."""

import os, re, tomllib, subprocess, sys
from admit import archive, read, SOURCE, RAW, HERE, DATA, freeze, digest, require
from sources import get


def check():
    root = RAW / "appworld"
    result = {}
    spec = read(SOURCE / "appworld/git.json")
    with archive("appworld") as t:
        for part in t:
            if not part.isfile():
                continue
            path = part.name.split("/", 1)[1]
            if path == "pyproject.toml":
                project = tomllib.loads(t.extractfile(part).read().decode())["project"]
                req = project["dependencies"]
                result["runtime_dependencies"] = len(req)
                reqfile = DATA / "appworld-requirements.txt"
                reqfile.write_text("\n".join(req))
            if not path.startswith("src/appworld/.source/") or not path.endswith(
                ".bundle"
            ):
                continue
            data = t.extractfile(part).read().decode()
            pin = re.search(r"oid sha256:(\w+)\nsize (\d+)", data)
            require(pin)
            name = path.rsplit("/", 1)[-1]
            try:
                entry = get(
                    "https://media.githubusercontent.com/media/"
                    + spec["repo"]
                    + "/"
                    + spec["revision"]
                    + "/"
                    + path,
                    root / name,
                )
                require(entry["sha256"] == pin[1] and entry["bytes"] == int(pin[2]))
                result[name] = entry
            except Exception as exc:
                result[name] = dict(
                    error=type(exc).__name__,
                    http=getattr(getattr(exc, "response", None), "status_code", None),
                    expected_sha256=pin[1],
                    expected_bytes=int(pin[2]),
                )
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "download",
            "--only-binary=:all:",
            "--disable-pip-version-check",
            "-r",
            str(reqfile),
            "-d",
            str(root / "wheels"),
        ],
        capture_output=True,
        timeout=360,
    )
    result["resolver"] = proc.returncode
    result["binary_missing"] = sorted(
        set(
            re.findall(
                r"No matching distribution found for ([a-zA-Z0-9_-]+)",
                proc.stderr.decode(errors="ignore"),
            )
        )
    )
    result["installed_assets"] = {
        p.name: digest(p) for p in sorted((root / "wheels").glob("*.whl"))
    }
    freeze(HERE / "checks/appworld.engine.json", result)
    print(result["resolver"], result["binary_missing"], len(result["installed_assets"]))


if __name__ == "__main__":
    os.umask(0o077)
    check()
