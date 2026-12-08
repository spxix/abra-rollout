"""Run SDK-only operations in the pinned cloud interpreter."""

import json, os, sys, contextlib, io
from pathlib import Path
from . import api, resources, recovery, verify, retire
from core.files import read, declared, sha


def run(op, root, args):
    if (root / "config.json").exists():
        api.configure(read(root / "config.json"))
    if op == "template":
        image = args["image"]
        path = root / "resources" / args["dataset"] / "templates.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        m = resources.create(path, image["repo"], args["originals"])
        return m["items"][image["tag"]]["template_id"]
    if op == "gone":
        return api.gone(args["sid"])
    if op == "retrieve":
        return recovery.retrieve(args["receipt"], args["spec"])
    if op == "finish":
        return recovery.finish(root, args["key"], args["archive"])
    if op == "verify":
        folder = root / args["sample"] / "fc-verify"
        private = Path(args["private"])
        v = read(private / "task_spec.json")["verification"]
        hashes = {k: o["sha256"] for k, o in v["files"].items()}
        if hashes.keys() & {"instruction.md", "task_spec.json"}:
            raise ValueError("reserved verification input")
        data = declared(
            private,
            hashes
            | {
                "instruction.md": sha(b"Verify the frozen patch locally."),
                "task_spec.json": sha((private / "task_spec.json").read_bytes()),
            },
        )
        del data["instruction.md"], data["task_spec.json"]
        return verify.execute(folder, private.parent / "verified", args["tid"], v, data)
    if op == "retire":
        ledgers = {p: read(p) for p in retire.ledger_paths(root)}
        if not ledgers or set(args["datasets"]) != {p.parent.name for p in ledgers}:
            raise ValueError("missing ledger")
        return retire.retire_verified(root, ledgers)
    raise ValueError("unknown operation")


if __name__ == "__main__":
    os.umask(0o077)
    op, root, args = json.load(sys.stdin)
    with contextlib.redirect_stdout(io.StringIO()):
        result = run(op, Path(root), args)
    print(json.dumps(result))
