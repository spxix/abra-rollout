"""Small deterministic fixtures only. Model outputs run exclusively on eval-pre."""

import json, subprocess
from check import D, G, read, freeze, sha

root = D / "images/deepcoder"
runner = (G / "benchmarks/deepcoder/runner.py").read_bytes()
image = read(root / "built.json")["id"]
probe = r"""
import json
def check(source,tests,code,want,fn_name=None):
    import os
    pid=os.fork()
    if pid:
        assert os.waitpid(pid,0)[1]==0
        return
    value=run("\x60"*3+"python\n"+code+"\n"+"\x60"*3,dict(source=source,tests=tests,fn_name=fn_name))
    print("CHECK="+json.dumps(value),flush=True)
    os._exit(int(value["score"]!=want))
for good in (1,0):
    checks=dict(inputs=[str(i) for i in range(16)],outputs=[str(i) for i in range(16)])
    if not good:checks["outputs"][-1]="17"
    check("taco",checks,"print(input())",good)
    check("primeintellect",[dict(input=[2],output=[[[2,3],[3,4]]])],"def f(x): return [[x,x+1],[x+1,x+2]]" if good else "def f(x): return []",good,"f")
    check("lcbv5",[dict(input="2",output="[2,3]",testtype="functional",metadata=dict(func_name="f"))],"class Solution:\n def f(self,x): return [x,x+1]" if good else "class Solution:\n def f(self,x): return []",good,"f")
"""
if __name__ == "__main__":
    p = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network=none",
            "-i",
            image,
            "python3",
            "-c",
            "import sys; exec(sys.stdin.read(),{'__name__':'control'})",
        ],
        input=runner + probe.encode(),
        capture_output=True,
        timeout=120,
    )
    rows = [
        json.loads(line[6:])
        for line in p.stdout.splitlines()
        if line.startswith(b"CHECK=")
    ]
    if p.returncode or len(rows) != 6:
        print(rows, p.stderr.decode()[-900:])
        raise SystemExit(1)
    freeze(
        root / "checked.json",
        dict(
            image=image,
            runner=sha(runner),
            synthetic=rows,
            environment="local trusted fixtures only",
        ),
    )
