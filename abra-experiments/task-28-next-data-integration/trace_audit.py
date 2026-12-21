"""Read verified archives, output only behavior counts and digests. Never export messages."""

from collections import Counter
from core import grade, ledger, archive
from gateway import HERE, read, require, sha, encoded, freeze, ROUTE
import json, os


def inspect(path, row):
    [answer] = path.glob("*/*/*/answer.json")
    rec = read(answer)
    s = ledger.Sample(**rec["sample"])
    require(rec["identity"] == row["identity"])
    data, files = grade.original(path, s, rec["artifacts"], "answer")
    req = [v for k, v in data["wire"] if k == "abra.request"]
    resp = [v for k, v in data["wire"] if k == "abra.response"]
    attempts = data["http_attempts"]
    ids = {x["digest_session_sha256"] for x in attempts}
    require(len(ids) == 1 and len(req) == len(resp) == row["trace"]["requests"])
    require(all(t["model"] == ROUTE["model"] for t in data["assistants"]))
    require(
        all(
            q["replay"]
            == [v["reasoning"] or {"reasoning_content": sha(b"")} for v in resp[:i]]
            for i, q in enumerate(req)
        )
    )
    require(
        Counter((c["id"], c["name"]) for c in data["calls"])
        == Counter((c["id"], c["name"]) for c in data["tools"])
    )
    stats = Counter(c["name"] for c in data["calls"])
    indicators = {}
    if s.dataset == "scienceworld":
        events = [
            x for batch in json.loads(files["actions.json"])["history"] for x in batch
        ]
        indicators = dict(
            transitions=sum("score" in x for x in events),
            score_increases=sum(x.get("reward", 0) > 0 for x in events),
            action_errors=sum("error" in x for x in events),
        )
    if s.dataset == "appworld":
        result = json.loads(files["reward.json"])
        indicators = dict(
            assertions=result["tests"],
            passed=result["passed"],
            actions=len(result["actions"]),
        )
    if s.dataset in ("phys", "geometry"):
        require(row["k3"]["images"] == 1)
        indicators = dict(image_tokens=row["k3"]["image_tokens"])
    if s.dataset == "openthoughts":
        indicators = dict(captured_bytes=row["result"]["captured"])
    judge = []
    for j in sorted((archive.material(path, s) / s.path.name / "judge").glob("*.json")):
        r = read(j)
        if "timing" in r:
            t = r["timing"]
            require(t["stream"] and t["http"]["status"] == 200)
            judge.append(sha(t["digest_session_id"].encode()))
    return dict(
        sample=row["sample_sha256"],
        session=ids.pop(),
        requests=len(req),
        history_checked=sum(len(q["replay"]) for q in req),
        http=dict(Counter(str(x["status"]) for x in attempts)),
        tools=dict(stats),
        errors=sum(x["error"] for x in data["tools"]),
        indicators=indicators,
        judges=judge,
    )


if __name__ == "__main__":
    os.umask(0o077)
    allsessions = []
    for path in sorted((HERE / "checks").glob("*.outcomes.json")):
        name = path.name.split(".")[0]
        root = HERE / "pilots" / ("t28-" + name.replace("_", "-"))
        if name in ("openthoughts", "multi_if", "sequor"):
            root = root.with_name(root.name + "-recovery")
        proof = HERE / "checks" / (name + ".trace.json")
        result = read(path)
        rows = [inspect(root / x["batch"], x) for x in result["samples"]]
        for r in rows:
            allsessions.extend([r["session"], *r["judges"]])
        freeze(proof, dict(outcomes=sha(path.read_bytes()), rows=rows))
        print(
            name,
            len(rows),
            sum(x["requests"] for x in rows),
            sum(x["history_checked"] for x in rows),
            sum(x["errors"] for x in rows),
            flush=True,
        )
    require(len(set(allsessions)) == len(allsessions))
    print("unique answer and judge sessions", len(allsessions))
