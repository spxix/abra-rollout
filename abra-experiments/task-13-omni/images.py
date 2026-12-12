"""Record Docker ownership before pulling shared build dependencies."""

from check import D, ROOT, abra, freeze, read, sha, encoded, ledger
import os, subprocess, uuid, sys, re


def image_root(name):
    return D/'images'/'alignment'/name if name=='browsecomp' else D/'images'/name

def docker(*args):
    return subprocess.check_output(
        ["docker", *args], stderr=subprocess.DEVNULL, text=True
    ).strip()


def pull(tag):
    root = D / "images" / tag.replace(":", "-")
    with ledger.locked(root):
        p = root / "receipt.json"
        if not p.exists():
            freeze(
                p,
                dict(
                    uuid=str(uuid.uuid4()),
                    tag=tag,
                    time=abra.now(),
                    before=docker(
                        "image",
                        "ls",
                        "--no-trunc",
                        "--digests",
                        "--format",
                        "{{json .}}",
                    ).splitlines(),
                ),
            )
        result = subprocess.run(
            ["docker", "pull", "--platform", "linux/amd64", tag],
            capture_output=True,
            timeout=600,
        )
        if result.returncode:
            data = (result.stderr + result.stdout).lower()
            evidence = dict(
                code=result.returncode,
                flags=[
                    s
                    for s in (
                        "timeout",
                        "denied",
                        "forbidden",
                        "unauthorized",
                        "not found",
                        "429",
                        "too many requests",
                        "eof",
                        "connection",
                        "certificate",
                        "network",
                        "unavailable",
                        "502",
                        "403",
                        "500",
                        "no such host",
                        "deadline",
                        "tls",
                        "i/o",
                        "proxy",
                    )
                    if s.encode() in data
                ],
                digest=sha(data),
            )
        else:
            evidence = dict(
                id=docker("image", "inspect", "--format", "{{.Id}}", tag),
                digest=docker(
                    "image", "inspect", "--format", '{{join .RepoDigests ","}}', tag
                ),
                platform=docker(
                    "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", tag
                ),
            )
        freeze(root / (abra.now().replace(":", "-") + ".json"), evidence)
        print(tag, evidence, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    for tag in sys.argv[1:]:
        pull(tag)
