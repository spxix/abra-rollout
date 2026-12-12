"""Independent judge controls with immutable private request and verdict records."""

from check import D, ROOT, G, abra, grade, read, freeze
from benchmarks import adapter
from benchmarks._templates import template
from benchmarks._llm_judge import judge, configured
from core.prepare import SOURCES
import concurrent.futures, os, json, sys


def control(pair):
    name, positive = pair
    if name == "dr_tulu2" and not adapter(name)[0].enabled("science"):
        raise ValueError("use dr_web and dr_finance controls")
    b = "dr_tulu2" if name in ("dr_finance", "dr_web") else name
    cfg = read(G / "configs/schedule.json")["judge"]
    q = grade.quota(cfg)
    _, lock, _ = adapter(b)
    args = (
        ("README.md", "OMNISCIENCE_GRADER_TEMPLATE")
        if b == "aa"
        else ("run_judge_results.py", "JUDGE_PROMPT")
    )
    ref = dict(question="What is 17 plus 25?", answer="42")
    if b == "aa_lcr":
        _, ref["system"], ref["user"] = adapter(b)[0].templates(lock)
    elif b in ("aa", "hle_diamond"):
        ref["template"] = template(SOURCES, lock, *args)
    elif b == "finevision":
        import io, base64
        from PIL import Image

        raw = io.BytesIO()
        Image.new("RGB", (300, 300), "red").save(raw, format="PNG")
        ref = dict(
            question="What color is the square?",
            answer="red",
            image_url="data:image/png;base64,"
            + base64.b64encode(raw.getvalue()).decode(),
        )
    candidate = (
        ("red" if positive else "blue")
        if b == "finevision"
        else "Final answer: " + ("42" if positive else "61") + ". Confidence: 100%"
    )
    if b in ("science_open", "science_python"):
        ref.update(
            input=[dict(role="user", content=ref["question"])],
            template_metadata=dict(output_regex=r"result=(\d+)"),
        )
        candidate = "result=" + ("42" if positive else "61")
    if name in ("dr_finance", "dr_web"):
        ref["split"] = name[3:]
    if name == "dr_tulu2":
        ref["rubrics"] = [
            dict(text="The answer explicitly gives the sum 42.", weight=2),
            dict(text="The answer states that 17 plus 25 equals 42.", weight=1),
            dict(text="The answer incorrectly claims the sum is 61.", weight=-1),
        ]
        candidate = "17 plus 25 equals 42." if positive else "17 plus 25 equals 61."
    from core.files import sha, encoded
    key = sha(encoded([cfg, configured({})]))
    dest = ROOT / ".private/task-13-omni/controls" / key / name / str(positive)
    expect = 1 if positive else (-1 if b == "aa" else 0)
    if name == "dr_tulu2" and not positive:
        expect = -1 / 3
    for _ in range(3):
        try:
            result = judge(
                dest,
                b,
                ref,
                candidate,
                cfg["model"],
                dict(
                    abra.provider(cfg),
                    stream_recovery=True,
                    auth_failure=q.auth_failure,
                ),
                q.paused,
                lambda: q.stop("task13-control", "judge"),
            )
            return dict(
                dataset=name,
                expected=expect,
                config=configured(cfg),
                actual=result,
                passed=result["score"] == expect
                and result.get("label") not in ("judge_failed", "extraction_failed"),
            )
        except Exception as e:
            error = type(e).__name__
            if q.paused() or error != "RuntimeError":
                break
    return dict(
        dataset=name,
        expected=expect,
        passed=False,
        error=error,
        paused=q.paused(),
        status=[
            {k: v for k, v in read(p).items() if k in ("transport", "http", "finish")}
            for p in dest.glob("*.json")
        ],
    )


if __name__ == "__main__":
    os.umask(0o077)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        results = list(
            pool.map(
                control,
                [
                    (b, v)
                    for b in (sys.argv[1:] or ("aa", "hle_diamond"))
                    for v in (True, False)
                ],
            )
        )
    freeze(
        D / "checks" / ("judge-" + abra.now()[:19].replace(":", "") + ".json"), results
    )
    print(json.dumps(results))
