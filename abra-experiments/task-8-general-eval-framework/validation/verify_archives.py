"""Check archived answers against the upgraded request, image and replay audit."""

import hashlib, json, os, shlex, sys
from pathlib import Path

D = Path(__file__).resolve().parents[1]
root = D.parents[1]
P = root / ".private" / D.name
sys.path.insert(0, str(root / "general-eval"))
from analysis_host import ssh


def read(p):
    return json.loads(p.read_bytes())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


worker = """
import traceback
for c in json.load(sys.stdin):
    try:
        a=collect(c)
        h=hashlib.sha256(json.dumps({k:a[k] for k in c["keys"]},sort_keys=True).encode()).hexdigest()
        require(h==c["digest"])
        v=dict(requests=a["requests"],replay_checks=a["replay_checks"],images=len(a["images"]),tools=a["tool_results"],routes=a["routes"])
    except Exception as exc:
        v=dict(error=type(exc).__name__,line=traceback.extract_tb(exc.__traceback__)[-2].lineno)
    print(json.dumps(dict(id=c["id"],**v)))
"""


def main(code, report):
    archive = (code / "archive.py").read_text()
    command = "python3 -c " + shlex.quote(archive.split("if __name__")[0] + worker)
    cfg = read(D / "config.json")
    dest = f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions"
    checked = read(report) if report.exists() else {}
    pending = []
    for path in sorted((P / "answers").glob("*.json")):
        r = read(path)["identity"]
        cid = r["id"]
        if cid in checked and "error" not in checked[cid]:
            continue
        a = read(P / "answers" / path.name)["archive"]
        folder = P / "inputs" / cid
        spec = read(folder / "task_spec.json")
        rec = read(D / "runs" / r["run_id"] / "receipt.json")
        meta = rec.get("inputs", {}).get(cid) or read(P / "manifest.json")[cid]
        pending.append(
            dict(
                root=dest,
                sessionId=r["session_id"],
                taskId=r["task_id"],
                id=cid,
                model=cfg["model"],
                entry=read(D / "models.json")["providers"]["suwen"]["models"][0],
                spec=spec,
                files=meta["files"],
                keys=list(a),
                digest=digest(a),
            )
        )
    for i in range(0, len(pending), 24):
        rows = ssh(
            command, json.dumps(pending[i : i + 24]).encode(), timeout=240
        ).splitlines()
        assert len(rows) == len(pending[i : i + 24])
        for line in rows:
            v = json.loads(line)
            checked[v.pop("id")] = v
        tmp = report.with_suffix(".tmp")
        tmp.write_text(json.dumps(checked, indent=2) + "\n")
        os.replace(tmp, report)
    print(len(checked), sum("error" in v for v in checked.values()))


if __name__ == "__main__":
    os.umask(0o077)
    main(Path(sys.argv[1]), Path(sys.argv[2]))
