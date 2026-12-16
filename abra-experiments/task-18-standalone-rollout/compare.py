"""Compare the two synthetic standalone test workspaces, including ordered export membership."""

import sys
import hashlib, json
from pathlib import Path

a, b = map(Path, sys.argv[1:])


def read(f):
    return json.loads(f.read_bytes())


def digest(d):
    return hashlib.sha256(
        json.dumps(
            d, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def norm(w):
    r = w / "renamed"
    result = {"plan": read(r / "config-input.json"), "shards": {}, "members": []}
    if "expected_image" in result["plan"]:
        assert result["plan"].pop("expected_image") == read(r / "build.json")["image"]
    for name in read(r / "experiment.json")["shards"]:
        path = r / name
        m = read(path / "manifest.json")
        for ref in m["schedule"].get("validated_units", {}).values():
            assert hashlib.sha256(
                (path / ref["path"]).read_bytes()
            ).hexdigest() == ref.pop("sha256")
        c = m["config"]
        assert (
            c.pop("campaign")
            == hashlib.sha256((r / "experiment.json").read_bytes()).hexdigest()
        )
        for k in (
            "owner",
            "tenant",
            "email",
            "analysis",
            "cloud",
            "platform_url",
            "source_commit",
            "models_sha256",
        ):
            c.pop(k, None)
        decisions = read(path / "decisions.json")
        fields = [
            "sample_sha256",
            "result",
            "recorded_score",
            "score",
            "termination",
            "stages",
            "selected",
            "teacher",
            "archive_verified",
            "replay_verified",
            "k3",
            "token_sha256",
            "version",
        ]
        result["shards"][name] = dict(
            cases=m["cases"],
            schedule=m["schedule"],
            config=c,
            decisions=[{k: d[k] for k in fields} for d in decisions],
            denominator=read(path / "evaluation.json")["planned"],
        )
    data = read(r / "training.json")
    file = (
        w / ".data/processed/general-rollout/experiments/renamed/exports" / data["file"]
    )
    assert hashlib.sha256(file.read_bytes()).hexdigest() == data["sha256"]
    for line in file.read_text().splitlines():
        row = json.loads(line)
        result["members"].append(
            [row["teacher"], row["sample_sha256"], row["score"], row["token_sha256"]]
        )
    return result


x, y = map(norm, [a, b])
assert x == y
print(
    json.dumps(
        dict(
            protocol_results_sha256=digest(x),
            members_sha256=digest(x["members"]),
            matches=True,
            shards=len(x["shards"]),
            rows=sum(i["denominator"] for i in x["shards"].values()),
            kept=len(x["members"]),
        )
    )
)
