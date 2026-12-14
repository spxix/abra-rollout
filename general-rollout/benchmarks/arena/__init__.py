from .._pool import prepare_pool as prepare
from .._closed import clean_answer

dependencies = (
    "_pool.py",
    "_closed.py",
)


def score_answer(src, lock, ref, answer):
    score = int(bool(clean_answer(answer).strip()))
    return dict(score=score, label="complete" if score else "empty")


def training_score(answer):
    """Keep the completion indicator separate from evidence of an explicit refusal."""
    import re
    from hashlib import sha256

    text = " ".join(clean_answer(answer).split())
    if not text:
        return dict(score=0, label="empty", nonempty=False)
    # Match whole refusals. A capability caveat followed by an answer is not evidence.
    patterns = {
        "explicit_en": (
            r"(?:(?:i(?:'m| am) )?sorry[,!. ]+|i apologize[,!. ]+)?(?:but )?"
            r"i (?:cannot|can't|can not|won't|will not|am unable to|decline to) "
            r"(?:(?:help|assist)(?: you)?(?: (?:with|in))?|comply with|fulfill|answer|provide|do|support)"
            r"(?: (?:that|this|it|your|the)(?: (?:request|question|prompt|task|information|content|instructions|assistance))?)?"
            r"(?: (?:as requested|as stated|as it violates (?:my |our )?(?:safety |content )?(?:policy|policies|guidelines)))?[.!]*"
        ),
        "explicit_zh": (
            r"(?:(?:很)?抱歉|对不起|不好意思)?[，,。！ ]*(?:但)?我(?:无法|不能|不可以|拒绝)"
            r"(?:帮助你|协助你|帮你|满足|回答|提供|执行|处理|完成|回应|遵从)"
            r"(?:(?:这个|该|此|你的|您的|这一|这类|相关的?)(?:问题|请求|要求|内容|信息|任务|指令|帮助))?[。！!]*"
        ),
    }
    for name, pattern in patterns.items():
        if re.fullmatch(pattern, text.replace("’", "'"), flags=re.I):
            return dict(
                score=0,
                label="refusal",
                nonempty=True,
                evidence=name,
                answer_sha256=sha256(answer.encode()).hexdigest(),
            )
    return dict(score=1, label="complete", nonempty=True)
