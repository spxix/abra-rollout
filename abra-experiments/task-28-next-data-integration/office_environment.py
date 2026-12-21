"""Lock the publisher renderer and test the feasibility of offline installation."""

from admit import RAW, DATA, HERE, sha, require, freeze
from sources import get
from structure import codefile
import os, subprocess, sys, requests, re


def audit():
    df = codefile("office_rl", "examples/office_rl/Dockerfile")
    versions = codefile("office_rl", "examples/office_rl/requirements.txt")
    version = re.search(rb"ARG LIBREOFFICE_VERSION=(\S+)", df)[1].decode()
    require(version == "26.2.4")
    result = dict(
        dockerfile=sha(df),
        requirements=sha(versions),
        version=version,
        linux_libs=len(re.findall(rb"(?m)^\s+lib[\w\d\.-]+\s", df)),
    )
    req = DATA / "office-requirements.txt"
    req.write_bytes(versions)
    path = RAW / "office_rl" / "wheels"
    path.mkdir(exist_ok=True)
    p = subprocess.run(
        [
            "python",
            "-m",
            "pip",
            "download",
            "--only-binary=:all:",
            "--index-url",
            "https://pypi.org/simple",
            "--disable-pip-version-check",
            "-r",
            str(req),
            "-d",
            str(path),
        ],
        capture_output=True,
        timeout=300,
    )
    result.update(
        resolver=p.returncode,
        wheels={
            file.name: sha(file.read_bytes()) for file in sorted(path.glob("*.whl"))
        },
    )
    for label, site, release in (
        ("release", "download.documentfoundation.org/libreoffice/stable", version),
        (
            "archive",
            "downloadarchive.documentfoundation.org/libreoffice/old",
            version + ".2",
        ),
    ):
        name = f"LibreOffice_{release}_Linux_x86-64_deb.tar.gz"
        url = f"https://{site}/{release}/deb/x86_64/{name}"
        try:
            result[label] = get(url, path.parent / name)
            break
        except Exception as exc:
            result[label] = dict(
                http=getattr(getattr(exc, "response", None), "status_code", None),
                failure=type(exc).__name__,
            )
    freeze(HERE / "checks/office.environment.json", result)
    print(result["resolver"], len(result["wheels"]), result.get("archive"))


if __name__ == "__main__":
    os.umask(0o077)
    audit()
