"""Account-scoped pause shared by answer and judge workers across experiments."""

import fcntl, hashlib, json, os, re, time, urllib.request, uuid


EXHAUSTED = r"insufficient_quota|quota_exceeded|quota (?:is )?exhausted|额度已耗尽|insufficient balance"


class QuotaPaused(RuntimeError):
    """A paused request does not consume the grading retry budget."""


def exhausted(message):
    return bool(re.search(EXHAUSTED, message, re.I))


def payment_required(message):
    # Only an HTTP status, never an arbitrary 402 in a task or token count.
    return bool(
        re.search(
            r'(?:\bHTTP(?:/\d(?:\.\d)?)?\s*[:=]?|\bstatus(?:_?code)?["\s]*[:=]|POST api/lab/runs:)\s*402\b|\b402 payment required\b',
            message,
            re.I,
        )
    )


class Quota:
    def __init__(self, root, account, provider):
        self.provider = provider
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = root / hashlib.sha256(account.encode()).hexdigest()
        self.legacy = root / hashlib.sha256(provider["apiKey"].encode()).hexdigest()

    def auth_failure(self, identity):
        from .files import read, write, encoded

        marker = self.path.with_suffix(".auth")
        with self.path.with_suffix(".auth.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            ids = read(marker) if marker.exists() else []
            digest = hashlib.sha256(identity.encode()).hexdigest()
            if digest not in ids:
                ids.append(digest)
                write(marker, encoded(ids[-3:]), replace=True)
            if len(ids) >= 3:
                self.stop("service", "authentication")

    def paused(self):
        return self.path.exists() or self.legacy.exists()

    def stop(self, run, stage):
        with self.path.with_suffix(".lock").open("a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            if not self.path.exists():
                with self.path.open("x") as marker:
                    json.dump(dict(at=time.time(), run=run, stage=stage), marker)
                    marker.flush()
                    os.fsync(marker.fileno())

    def recover(self):
        with self.path.with_suffix(".lock").open("a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            if not self.paused():
                return
            provider = self.provider
            (model,) = provider["models"]
            body = dict(
                model=model["id"],
                messages=[
                    dict(role="user", content="Return only the integer sum of 2 and 3.")
                ],
                max_tokens=256,
            )
            from configs.service import gateway_headers

            headers = gateway_headers(provider)
            if headers:
                body.update(stream=True, thinking={"type": "disabled"})
            req = urllib.request.Request(
                provider["baseUrl"].rstrip("/") + "/chat/completions",
                json.dumps(body).encode(),
                {
                    "Authorization": "Bearer " + provider["apiKey"],
                    "Content-Type": "application/json",
                    **headers,
                },
            )
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                req, timeout=120
            ) as response:
                if headers:
                    from benchmarks._llm_judge import stream_result

                    result = stream_result(response, time.monotonic(), {})
                    actual = result["model"], result["finish"], result["content"]
                else:
                    data = json.load(response)
                    choice = data["choices"][0]
                    actual = (
                        data.get("model"),
                        choice["finish_reason"],
                        choice["message"]["content"].strip(),
                    )
            if actual != (model["id"], "stop", "5"):
                raise ValueError("quota probe failed")
            for marker in (self.path, self.legacy, self.path.with_suffix(".auth")):
                if marker.exists():
                    marker.rename(marker.with_suffix(".recovered-" + uuid.uuid4().hex))
