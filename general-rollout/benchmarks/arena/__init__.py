from .._pool import prepare_pool as prepare
from .._closed import clean_answer

dependencies = (
    "_pool.py",
    "_closed.py",
)


def score_answer(src, lock, ref, answer):
    score = int(bool(clean_answer(answer).strip()))
    return dict(score=score, label="complete" if score else "empty")
