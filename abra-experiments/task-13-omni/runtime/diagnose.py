"""Derive bounded diagnostic flags from verified private logs without publishing their contents."""

from control import read, freeze, grade, ledger, sha
import os
from pathlib import Path


def inspect(root):
    (path,) = root.glob("runs/*/receipt.json")
    rec = read(path)
    (name,) = rec["ids"]
    s = ledger.Sample(**rec["inputs"][name]["sample"])
    proof = read(path.parent / (name + ".archive.json"))
    a, files = grade.original(root, s, proof, "verify")
    r = a["receipt"]
    flags = {}
    terms = (
        "MongoMemoryServer",
        "DownloadError",
        "No such file",
        "permission denied",
        "not found",
        "network is unreachable",
        "could not resolve",
        "connection refused",
        "out of memory",
        "killed",
        "timed out",
        "No tests",
        "failed to download",
        "BUILD FAILURE",
        "BUILD SUCCESS",
        "Unable to access",
        "offline mode",
        "ModuleNotFoundError",
        "compilation failed",
        "failed to load",
        "test result:",
        "Tests run:",
        "fatal:",
        "error:",
    )
    for key, raw in files.items():
        if key.endswith(".log"):
            flags[key] = dict(
                sha256=sha(raw),
                bytes=len(raw),
                signals={
                    term: raw.lower().count(term.lower().encode())
                    for term in terms
                    if term.lower().encode() in raw.lower()
                },
            )
    result = dict(
        identity=proof["identity"],
        metrics={
            k: r.get(k)
            for k in (
                "kill_ok",
                "archive_verified",
                "quiesced",
                "network",
                "model_requests",
                "oom_observed",
                "command_exit",
                "verifier_issues",
                "export_error",
                "guest_disk_free_bytes",
                "memory_peak_bytes",
            )
        },
        logs=flags,
    )
    freeze(root / "diagnostic.json", result)
    print(root.name, flags)


if __name__ == "__main__":
    import sys

    os.umask(0o077)
    for arg in sys.argv[1:]:
        try:
            inspect(Path(arg))
        except Exception as e:
            print("unresolved", type(e).__name__)
