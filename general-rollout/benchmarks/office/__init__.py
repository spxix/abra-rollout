import csv, io, importlib.util


def office(reward, truth, answer, length):
    if length or not answer.strip():
        return dict(score=0, exact=0)
    return {
        key: int(reward.score_answer(truth, answer, tolerance=t))
        for key, t in (("score", 0.01), ("exact", 0.0))
    }


from ..material import checked
from core.files import encoded, sha

metrics = {"score": (0, 1), "exact": (0, 1)}


def prepare(src, lock, wanted=None):
    table = checked(src / "office/table.csv", lock["files"]["officeqa_pro.csv"])
    checked(src / "office/reward.py", lock["grader_sha256"])
    for i, r in enumerate(
        csv.DictReader(io.StringIO(table.decode("utf-8-sig"), newline=None)), 1
    ):
        cid = f"office-{i}"
        if wanted is not None and cid not in wanted:
            continue
        prompt = (
            r["question"]
            + "\n\nSearch the read-only Treasury bulletins in /app/corpus/*.txt. Return the answer value alone on one line inside <FINAL_ANSWER>...</FINAL_ANSWER>."
        )
        ref = encoded(dict(id=cid, uid=r["uid"], prompt=prompt, truth=r["answer"]))
        if sha(ref) != lock["tasks"][cid]:
            raise ValueError("office identity")
        check = """test "$(id -u)" != 0 && test ! -w /app/corpus && test "$(find /app/corpus -maxdepth 1 -type f -name '*.txt' ! -writable | wc -l)" = 697"""
        yield (
            cid,
            (
                {"instruction.md": prompt.encode()},
                dict(
                    artifact_mode="final_message", timeout_sec=3600, precondition=check
                ),
                ref,
            ),
        )


def load(src, lock):
    path = src / "office/reward.py"
    checked(path, lock["grader_sha256"])
    spec = importlib.util.spec_from_file_location("reward", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def grade(ref, archive, files, *, src, lock):
    result = office(load(src, lock), ref["truth"], archive["answer"], False)
    return dict(**result, label="correct" if result["score"] else "incorrect")


backend = "dind"
