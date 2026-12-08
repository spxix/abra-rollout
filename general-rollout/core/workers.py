"""Separate queues so slow submissions and grading cannot hold up retrieval."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager


@contextmanager
def pools(config):
    with ExitStack() as stack:
        yield {
            name: stack.enter_context(
                ThreadPoolExecutor(max_workers=count, thread_name_prefix=name)
            )
            for name, count in dict(
                submit=4,
                archive=config.get("archive_workers", 16),
                fast_grade=config.get("grading_workers", 16),
                judge=config.get("judge_workers", 8),
                fc_verify=config.get("verification_slots", 16),
            ).items()
        }
