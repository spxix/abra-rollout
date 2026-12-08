"""Install the pinned lightweight math environment on the analysis host."""

import os, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backends.analysis_host import ssh
from benchmarks._matharena import load
from core.files import read


def install():
    src = Path.home() / ".cache/abra-leaderboard-official/sources"
    load(src)
    pins = read(Path(__file__).resolve().parents[1] / "benchmarks/matharena.json")
    site = Path(sys.prefix) / "lib/python3.12/site-packages"
    packages = ["antlr4", "loguru", "mpmath", "regex", "sympy"] + [
        p.name
        for name in ("antlr4_python3_runtime", "loguru", "mpmath", "regex", "sympy")
        for p in site.glob(name + "-*.dist-info")
    ]
    data = subprocess.check_output(
        [
            "tar",
            "czf",
            "-",
            "--exclude=__pycache__",
            "--exclude=site-packages",
            "--exclude=tests",
            "--exclude=test",
            "-C",
            sys.base_prefix,
            "bin/python3.12",
            "lib/python3.12",
            "-C",
            site,
            *packages,
            "-C",
            src,
            *pins,
        ]
    )
    ssh(
        """set -e; umask 077; mkdir -p ~/.private/general-rollout; cd ~/.private/general-rollout; mkdir math; cd math; tar xzf -; bin/python3.12 -B -c 'from sympy.parsing.latex import parse_latex;assert str(parse_latex("x+1"))=="x + 1"'""",
        data,
    )


if __name__ == "__main__":
    os.umask(0o077)
    install()
