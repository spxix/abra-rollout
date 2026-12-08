"""Resolve the authorized Sessions mount once, before the experiment is frozen."""

import argparse, json, os, shlex, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backends import analysis_host as host
from core.files import encoded, read, write
from core.ledger import locked

REMOTE = """import json,sys
from pathlib import Path
env=None
paths=[]
for line in (Path.home()/'MOUNTS.txt').read_text().splitlines():
    key,_,value=line.strip().partition(':')
    if key=='Environment':
        env=value.strip()
    if key=='Sessions' and env==sys.argv[1]:
        p=Path(value.strip())
        if p.is_absolute() and p.is_dir() and p.resolve()==p:
            paths.append(str(p))
print(json.dumps(paths))
"""


def resolve(config, environment):
    host.configure(config)
    paths = json.loads(
        host.ssh("python3 -c " + shlex.quote(REMOTE) + " " + shlex.quote(environment))
    )
    roots = {
        str(Path(p).parents[2])
        for p in paths
        if Path(p).is_absolute()
        and ".." not in Path(p).parts
        and Path(p).parts[-3:] == (config["tenant"], config["owner"], "sessions")
    }
    if len(roots) != 1:
        raise ValueError("mount identity")
    root = roots.pop()
    analysis = dict(config.get("analysis", {}))
    if analysis.get("mount", root) not in ("auto", root):
        raise ValueError("explicit mount conflict")
    analysis["mount"] = root
    result = dict(config, analysis=analysis)
    if host.sessions(result) not in paths:
        raise ValueError("mount path")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", type=Path)
    parser.add_argument("--environment", default="eval-pre")
    args = parser.parse_args()
    root = args.experiment.resolve(strict=True)
    with locked(root):
        if (root / "manifest.json").exists() or (root / "runs").exists():
            raise ValueError("already frozen")
        path = root / "config.json"
        write(path, encoded(resolve(read(path), args.environment)), replace=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception as exc:
        sys.exit(
            "mount resolution failed ("
            + type(exc).__name__
            + "). Check the environment, tenant, owner, unique Sessions path and freeze status."
        )
