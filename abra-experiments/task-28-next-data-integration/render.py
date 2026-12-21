"""Resolve shared-library requirements of the actual Writer/Impress release in the offline guest."""

from admit import HERE, DATA, RAW, require, digest, freeze, sha, encoded, read
import tempfile, subprocess, tarfile, json, re, os, sys, shutil
from probe import verify
from compatibility import records

CHECK = b"""import pathlib,json,subprocess,shutil,ctypes,os,platform
out=pathlib.Path("/logs/verifier/result.json")
out.parent.mkdir(exist_ok=True,parents=True)
info=json.loads(pathlib.Path("/tests/needs.json").read_bytes())
result={"tools":{k:bool(shutil.which(k)) for k in ["fc-list","libreoffice","soffice","dpkg-deb","apt","gcc","g++","git","docker","podman","apptainer","cmp","bash","tar","git-lfs","make","ldd"]},"unresolved":[]}
for lib in info:
    try:ctypes.CDLL(lib)
    except OSError:result["unresolved"].append(lib)
p=subprocess.run(["/bin/sh","-c","chmod 700 /tests/soffice.bin && /tests/soffice.bin --headless --version"],capture_output=True,timeout=15)
result.update(exit_code=p.returncode,loader_error=b"shared libraries" in p.stderr,guest=platform.machine())
out.write_text(json.dumps(result))
"""


def dependencies():
    raw = next((RAW / "office_rl").glob("LibreOffice*.tar.gz"))
    require(
        digest(raw)
        == read(HERE / "checks/office.environment.json")["archive"]["sha256"]
    )
    provided = set()
    deps = set()
    files = {}
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        from pathlib import Path

        p = Path(tmp)
        with tarfile.open(raw, "r|gz") as t:
            for f in t:
                if not f.isfile() or not f.name.endswith(".deb"):
                    continue
                deb = p / "unit.deb"
                with deb.open("wb") as file:
                    shutil.copyfileobj(t.extractfile(f), file)
                cmd = subprocess.Popen(
                    ["dpkg-deb", "--fsys-tarfile", deb],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
                with tarfile.open(fileobj=cmd.stdout, mode="r|") as package:
                    for item in package:
                        name = Path(item.name).name
                        if not name:
                            continue
                        provided.add(name)
                        if not item.isfile() or name not in (
                            "libmergedlo.so",
                            "soffice.bin",
                            "oosplash",
                            "libswlo.so",
                            "libsdlo.so",
                            "libvclplug_genlo.so",
                            "libuno_sal.so.3",
                        ):
                            continue
                        target = p / name
                        with target.open("wb") as fh:
                            shutil.copyfileobj(package.extractfile(item), fh)
                        dep = subprocess.check_output(["readelf", "-d", str(target)])
                        deps.update(
                            x.decode()
                            for x in re.findall(rb"\(NEEDED\).*?\[([^\]]+)\]", dep)
                        )
                        files[name] = digest(target)
                cmd.stdout.read()
                require(cmd.wait() == 0)
        need = sorted(deps - provided)
        require("soffice.bin" in files and need)
        data = {
            "needs.json": encoded(need),
            "soffice.bin": (p / "soffice.bin").read_bytes(),
            "runner.py": CHECK,
        }
        freeze(HERE / "checks/office.libraries.json", dict(files=files, external=need))
        return data


if __name__ == "__main__":
    os.umask(0o077)
    data = dependencies()
    if len(sys.argv) > 1:
        result = verify("office-libraries", data, timeout=300)
        freeze(HERE / "checks/office.load.json", result)
        print(result)
