from .._pool import prepare_pool as prepare
from .._closed import clean_answer, score_answer

dependencies = (
    "_pool.py",
    "_closed.py",
    "_validators.py",
    "validators.json",
    "validators.txt",
)


metrics = {"score": None}


def valid_metric(key, result):
    value = result[key]
    return key == "score" and type(value) in (int, float) and 0 <= value <= 1
