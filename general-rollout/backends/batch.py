"""Combine concurrent callers for one bounded remote operation."""

import threading, time
from concurrent.futures import Future


class Batch:
    def __init__(self, limit, delay=0.08):
        self.limit = limit
        self.delay = delay
        self.lock = threading.Lock()
        self.pending = []

    def call(self, item, send):
        result = Future()
        with self.lock:
            group = self.pending
            group.append((item, result))
            if len(group) >= self.limit:
                self.pending = []
        if group[0][1] is result:
            time.sleep(self.delay)
            with self.lock:
                if self.pending is group:
                    self.pending = []
            try:
                replies = send([v for v, _ in group])
                if len(replies) != len(group):
                    raise ValueError("remote batch size")
            except Exception as exc:
                for _, f in group:
                    f.set_exception(exc)
            else:
                for (_, f), reply in zip(group, replies):
                    if isinstance(reply, Exception):
                        f.set_exception(reply)
                    else:
                        f.set_result(reply)
        return result.result()
