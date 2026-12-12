"""Rebuild dispatch queues from immutable receipts and a replayable completion index."""

from collections import Counter, defaultdict, deque
from itertools import islice
import json, os, time
from .files import encoded, read, sha, write
from .ledger import Sample, isolation_limits


class Journal:
    """Only cache durable terminal transitions. Missing cache entries are rediscovered."""

    def __init__(self, root, config=None, *, readonly=False):
        self.root = root
        self.readonly = readonly
        self.window, self.threshold = isolation_limits(config or {})
        self.quarantine = set()
        self.verifier_pending = set()
        self.isolated = Counter()
        self.count = Counter()
        self.recent = defaultdict(lambda: deque(maxlen=self.window))
        self.triggers = {}
        # An incident follows exactly N logged scores. Break ties between
        # consecutive incidents without changing the score stream or checkpoint.
        self.pending = defaultdict(list)
        self.sequence = 0
        self.unordered = set()
        # A crash can fall between writing the pause and its incident copy.
        interrupted = {}
        for hold in (root / "answer-holds").glob("*"):
            row = read(hold)
            s = Sample(**row["sample"])
            if hold.name != s.dataset:
                raise ValueError("invalid hold identity")
            path = root / "quarantine" / s.path / "incident.json"
            if not path.exists():
                interrupted[path] = row
        for path in [*(root / "quarantine").glob("*/*/*/incident.json"), *interrupted]:
            record = interrupted.get(path) or read(path)
            s = Sample(**record["sample"])
            if (
                path != root / "quarantine" / s.path / "incident.json"
                or (root / s.path / "score.json").exists()
            ):
                raise ValueError("invalid quarantine membership")
            if path in interrupted and not readonly:
                write(path, encoded(record))
            if readonly and "after_scores" not in record:
                self.unordered.add(s.dataset)
                self.add_incident(record)
                continue
            self.sequence = max(self.sequence, record["sequence"])
            self.pending[record["after_scores"]].append(record)
        self.replay_incidents(0)
        self.identity = read(root / "manifest.sha256")
        self.file = root / "progress.jsonl"
        self.offset = 0
        self.scores = {}
        self.changes = 0
        cp = root / "checkpoint.json"
        if cp.exists():
            data = read(cp)
            if data["manifest"] != self.identity:
                raise ValueError("checkpoint identity")
            self.offset = data["offset"]
            for row in data["scores"]:
                self.apply(row)
        if readonly and not self.file.exists() and not self.offset:
            if self.pending:
                raise ValueError("missing settlement prefix")
            return
        with self.file.open("rb" if readonly else "a+b") as f:
            f.seek(0, os.SEEK_END)
            if f.tell() < self.offset:
                raise ValueError("short progress log")
            f.seek(self.offset)
            while raw := f.readline():
                if not raw.endswith(b"\n"):
                    if readonly:
                        break
                    f.truncate(self.offset)
                    os.fsync(f.fileno())
                    break
                self.apply(json.loads(raw))
                self.offset += len(raw)

        if self.pending:
            raise ValueError("missing settlement prefix")

    def replay_incidents(self, n):
        for row in sorted(self.pending.pop(n, ()), key=lambda r: r["sequence"]):
            self.add_incident(row)

    def add_incident(self, row):
        s = Sample(**row["sample"])
        self.quarantine.add(s)
        if row.get("incident", {}).get("verifier_failure"):
            self.verifier_pending.add(s)
        self.isolated[s.dataset] += 1
        self.recent[s.dataset].append(s)
        if "trigger" in row:
            self.triggers[s.dataset] = row["trigger"]

    def apply(self, row):
        s = Sample(**row["sample"])
        if s in self.scores:
            if self.scores[s] != row:
                raise ValueError("conflicting completion")
            return
        self.scores[s] = row
        self.count[s.dataset] += 1
        self.recent[s.dataset].append(s)
        self.replay_incidents(len(self.scores))

    def hold(self, b):
        return self.root / "answer-holds" / b

    def stats(self, b):
        def rate(n, total):
            return dict(isolated=n, settled=total, rate=n / total if total else None)

        n = self.isolated[b]
        recent = self.recent[b]
        paused = self.hold(b).exists()
        return dict(
            cumulative=rate(n, n + self.count[b]),
            recent=None
            if b in self.unordered
            else rate(sum(s in self.quarantine for s in recent), len(recent)),
            window=self.window,
            threshold=self.threshold,
            paused=paused,
            reason="isolation_threshold" if paused else None,
            last_trigger=self.triggers.get(b),
        )

    def isolate(self, s, incident):
        if s in self.quarantine:
            return
        if s in self.scores:
            raise ValueError("ambiguous completion")
        b = s.dataset
        self.sequence += 1
        row = dict(
            sample=vars(s),
            incident=incident,
            after_scores=len(self.scores),
            sequence=self.sequence,
        )
        recent = (list(self.recent[b]) + [s])[-self.window :]
        bad = [
            vars(x) for x in recent
            if x == s or (x in self.quarantine and x not in self.verifier_pending)
        ]
        if (
            not incident.get("verifier_failure")
            and len(bad) >= self.threshold
            and not self.hold(b).exists()
        ):
            trigger = dict(
                sample=vars(s),
                isolated=bad,
                settled=len(recent),
                window=self.window,
                threshold=self.threshold,
            )
            row["trigger"] = trigger
            write(self.hold(b), encoded(row))
        write(self.root / "quarantine" / s.path / "incident.json", encoded(row))
        self.add_incident(row)

    def recover_scores(self, missing):
        # Only scores written just before interruption lack a log position.
        for _, s in sorted(
            missing, key=lambda pair: (pair[0].stat().st_mtime_ns, pair[0])
        ):
            self.complete(s)

    def complete(self, s):
        if s in self.quarantine:
            raise ValueError("ambiguous completion")
        raw = (self.root / s.path / "score.json").read_bytes()
        score = json.loads(raw)
        answer = (self.root / s.path / "answer.json").read_bytes()
        if (
            score["sample"] != vars(s)
            or score["answer_sha256"] != sha(answer)
            or json.loads(answer)["sample"] != vars(s)
        ):
            raise ValueError("score provenance mismatch")
        row = dict(sample=vars(s), digest=sha(raw), result=score["result"])
        if s in self.scores or self.readonly:
            self.apply(row)
            return
        data = (json.dumps(row, separators=(",", ":")) + "\n").encode()
        with self.file.open("ab") as f:
            if f.tell() != self.offset:
                raise ValueError("progress log changed")
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            self.offset = f.tell()
        self.apply(row)
        self.changes += 1
        if self.changes >= max(1024, len(self.scores) // 4):
            self.checkpoint()

    def checkpoint(self):
        write(
            self.root / "checkpoint.json",
            encoded(
                dict(
                    manifest=self.identity,
                    offset=self.offset,
                    scores=list(self.scores.values()),
                )
            ),
            replace=True,
        )
        self.changes = 0


class Progress:
    def __init__(self, root, rows, schedule, recs, used, config=None):
        self.root = root
        self.journal = Journal(root, config)
        self.scores = self.journal.scores
        self.count = self.journal.count
        self.quarantine = self.journal.quarantine
        missing = []
        self.active = {
            rid: r
            for rid, r in recs.items()
            if not (root / "runs" / rid / "settled.json").exists()
        }
        self.waiting = {b: {} for b in schedule["order"]}
        self.attempts = Counter()
        self.unfinished = {}
        for s in self.scores.keys() | self.quarantine:
            if s not in rows or ("answer", s) not in used:
                raise ValueError("missing owner")
        if self.scores.keys() & self.quarantine:
            raise ValueError("ambiguous completion")
        for s in rows:
            if ("answer", s) in used:
                self.attempts[s.dataset] += 1
                if s not in self.scores and s not in self.quarantine:
                    score = root / s.path / "score.json"
                    if score.exists():
                        missing.append((score, s))
                    else:
                        self.unfinished[s] = None
            else:
                self.waiting[s.dataset][s] = None
        self.journal.recover_scores(missing)
        for b, cid in schedule.get("pilot_first", {}).items():
            q = self.waiting[b]
            self.waiting[b] = {s: None for s in q if s.case == cid} | q

    def take(self, b, n):
        return list(islice(self.waiting[b], n))

    def reserve(self, r, used):
        rid = r["run_id"]
        self.active[rid] = r
        for item in r["inputs"].values():
            s = Sample(**item["sample"])
            key = r["kind"], s
            if key in used:
                raise ValueError("duplicate reservation")
            used[key] = rid
            if r["kind"] == "answer":
                del self.waiting[s.dataset][s]
                self.unfinished[s] = None
                self.attempts[s.dataset] += 1

    def complete(self, s):
        self.journal.complete(s)
        self.unfinished.pop(s, None)

    def isolate(self, s, incident):
        self.journal.isolate(s, incident)
        self.unfinished.pop(s, None)


class Merge:
    def __init__(self, config):
        self.minimum = config.get("min_batch", 4)
        self.maximum = config.get("max_batch", 32)
        self.window = config.get("merge_seconds", 10)
        if (
            any(type(v) is not int or v < 1 for v in (self.minimum, self.maximum))
            or not 0 <= self.window <= 15
        ):
            raise ValueError("batch settings")
        self.since = {}

    def batches(self, key, ready, tail, initial):
        if not ready:
            return []
        now = time.monotonic()
        if (
            not initial
            and not tail
            and len(ready) < self.minimum
            and now - self.since.setdefault(key, now) < self.window
        ):
            return []
        self.since.pop(key, None)
        return [ready[i : i + self.maximum] for i in range(0, len(ready), self.maximum)]
