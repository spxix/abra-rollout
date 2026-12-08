"""Rejudge one archived response per historical verdict, independent of new sampling."""

import hashlib, json, os, re, sys, traceback
from compare import D, P, read, lines, save

ROOT = D.parents[1]
sys.path[:0] = [str(ROOT / "general-eval"), str(ROOT / "examples/deepseek")]
import service
from benchmarks.knowledge import judge


def main():
    config = read(D / "config.json")
    j = read(D / "schedule.json")["judge"]
    provider = service.model_config(j["service"], j["model"], specs=D / "models.json")[
        "providers"
    ][j["service"]]
    quota = (
        P.parent
        / "evaluation-quota"
        / hashlib.sha256(config["quota"].encode()).hexdigest()
    )

    def stop(text):
        if re.search(
            "insufficient_quota|quota_exceeded|quota (?:is )?exhausted|额度已耗尽",
            text,
            re.I,
        ):
            quota.write_text(json.dumps(dict(stage="historical_judge")))

    old = D.parent / "task-5-frontier-bench"
    meta = {r["id"]: r for r in read(old / "g1/manifest.json")["rows"]}
    selected = {}
    for r in lines(D / "judge.jsonl"):
        b, cid = r["benchmark"], r["id"]
        if b == "hle_diamond" and meta[cid]["category"] != "Math":
            continue
        if b == "aa" and meta[cid]["domain"] != "Finance":
            continue
        selected.setdefault((b, r["result"]["label"]), r)
    if len(selected) != 6:
        raise ValueError("strata")
    output = []
    for (b, label), r in selected.items():
        cid = r["id"]
        answer = read(P.parent / old.name / b / "answers" / (cid + ".json"))["answer"]
        if hashlib.sha256(answer.encode()).hexdigest() != r["sha256"]:
            raise ValueError("archive")
        result = judge(
            P / "historical-judge" / cid,
            b,
            read(P / "references" / (cid + ".json")),
            answer,
            j["model"],
            provider,
            quota.exists,
            stop,
        )
        output.append(
            dict(
                id=cid,
                benchmark=b,
                previous=label,
                current=result["label"],
                match=label == result["label"],
            )
        )
        save("judge-check.json", output)
    print(len(output), sum(r["match"] for r in output))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception as exc:
        sys.exit(
            f"{type(exc).__name__} at {traceback.extract_tb(exc.__traceback__)[-1].lineno}"
        )
