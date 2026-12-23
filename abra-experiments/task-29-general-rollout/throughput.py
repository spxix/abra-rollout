"""Use paired live/archived usage to test larger grants within one teacher campaign."""

import json, os, time
from collections import Counter
from backends import abra
from core.files import read
from core import allocation, scheduler

# Activity is sampled once per minute in the framework.
INTERVAL = 60


def expand(c):
    c["limits"].update(
        slots=256, verification_slots=32, judge_workers=32, sandbox_slots=288
    )
    c["judge"]["shared_workers"] = 32
    for spec in c["scheduler"]["grants"].values():
        for k in ("verification_slots", "judge_workers"):
            spec[k] *= 2
    c["scheduler"]["steps"] += [192, 256]
    return c


class Probe:
    def __init__(self, root, steps):
        self.root = root
        self.steps = steps
        self.log = root / "checks/throughput.jsonl"
        self.ceiling = steps[-1]
        self.known = set()
        self.sessions = {}
        self.start = None
        self.previous = None
        self.weak = False
        self.last = None
        self.controllers = {}
        if self.log.exists():
            record = json.loads(self.log.read_text().splitlines()[-1])
            self.ceiling = record["ceiling"]

    def start_images(self):
        """Ready cases share the original shard allocation, lock and controller."""
        import subprocess, sys
        from pathlib import Path
        from image_dispatch import Admission

        for tag in ("gym", "feature", "smith"):
            batch = self.root / (self.root.name + "-" + tag)
            if tag in self.controllers or (batch / "report.json").exists():
                continue
            if batch.name not in scheduler.campaign.experiment(self.root)["shards"]:
                self.controllers[tag] = None
                continue
            if (batch / "config.json").exists() and not (batch / "checks/image-admission/plan.json").exists():
                self.controllers[tag] = None
                continue
            n = int(self.root.name[-2:])
            gate = Admission(n, tag)
            if scheduler.bound(gate.folder, gate.jobs.values()) and not (batch / "checks/image-admission/plan.json").exists():
                # Every image was already available before calibration ended.
                self.controllers[tag] = None
                continue
            try:
                gate.pin()
            except FileNotFoundError:
                continue
            self.controllers[tag] = subprocess.Popen([
                sys.executable, "-Bu", Path(__file__).with_name("image_dispatch.py"),
                str(n), tag, "run",
            ])

    def counters(self):
        state = Counter()
        t = time.time()
        for path in self.root.glob("t29-*/status.json"):
            s = read(path)
            state.update(s["reserved"])
            state.update(
                judge=s["judge_reserved"],
                tool=s["tool_reserved"],
                queued=s["states_by_lane"].get("answer", {}).get("queued", 0),
                unknown=len(s["unknown"]),
                held=len(s["holds"]),
                paused=int(s["quota_paused"]),
                quarantined=s["quarantined"],
                ready=sum(
                    v["waiting"]
                    for v in s["unit_status"].values()
                    if not v["blocked"] and v["state"] in ("approved", "ready")
                ),
            )
            a = path.with_name("activity.json")
            if not a.exists():
                continue
            trace = read(a)
            if (
                s["reserved"].get("answer")
                and t - trace["observed_epoch"] <= 2 * INTERVAL
            ):
                state.update(
                    visible=trace["visible"],
                    pending=trace["pending"],
                    missing=trace["missing"],
                )
            for sid, x in trace["sessions"].items():
                self.merge(
                    sid,
                    x.get("tokens"),
                    x.get("requests"),
                    x.get("http_errors"),
                    x.get("limited"),
                )
                if x.get("payment_required") or x.get("quota"):
                    state["paused"] += 1
        for f in self.root.glob("t29-*/*/*/*/answer.json"):
            if f in self.known:
                continue
            a = read(f)["artifacts"]
            u = a.get("usage") or {}
            self.merge(
                a["identity"]["session"],
                (u.get("inputTokens") or 0) + (u.get("outputTokens") or 0),
                u.get("calls"),
                u.get("errors"),
                0,
            )
            self.known.add(f)
        state["answers"] = len(self.known)
        for v in self.sessions.values():
            state.update(dict(zip(["tokens", "requests", "errors", "limits"], v)))
        state["allocated"] = allocation.totals(read(self.root / "allocation.json"))[
            "slots"
        ]
        return state

    def merge(self, sid, *counts):
        self.sessions[sid] = tuple(
            max(old, int(n or 0))
            for old, n in zip(self.sessions.get(sid, (0,) * 4), counts, strict=True)
        )

    def evaluate(self, cap, now, s):
        metrics = {}
        supply = s["ready"] + s["answer"]
        next_step = self.steps[min(self.steps.index(cap) + 1, len(self.steps) - 1)]
        low = self.steps[max(0, self.steps.index(cap) - 1)]
        previous = self.last
        self.last = s
        if s["paused"] or cap == 0:
            return cap, "paused", metrics
        if previous is not None and s["limits"] > previous["limits"]:
            self.ceiling = low
            return low, "rate_limit", metrics
        if cap > self.ceiling:
            return self.ceiling, "retain_limit", metrics
        if s["unknown"] or s["held"]:
            return cap, "reconcile", metrics
        if not s["requests"] or s["answer"] < 0.75 * cap:
            self.start = None
            return cap, "warming_or_draining", metrics
        if cap < 128:
            return (next_step if cap < self.ceiling else cap), "ramp", metrics
        if self.start is None:
            self.start = now, s
            return cap, "observe", metrics
        t, base = self.start
        dt = now - t
        if dt < INTERVAL:
            return cap, "observe", metrics
        self.start = now, s
        delta = {k: s[k] - base[k] for k in ("tokens", "requests", "errors", "answers")}
        metrics = dict(
            seconds=round(dt, 2),
            changes=delta,
            tokens_s=round(delta["tokens"] / dt, 2),
            requests_s=round(delta["requests"] / dt, 3),
            answers_s=round(delta["answers"] / dt, 3),
        )
        if not delta["requests"] or not delta["tokens"]:
            return cap, "await_usage", metrics
        if self.previous and cap > self.previous["slots"]:
            old = self.previous["changes"]
            worse = (
                delta["errors"] > 1
                and delta["errors"] * old["requests"]
                > old["errors"] * delta["requests"]
            )
            declining = (
                metrics["tokens_s"] <= self.previous["tokens_s"]
                and metrics["answers_s"] <= self.previous["answers_s"]
            )
            if worse or (declining and self.weak):
                self.ceiling = low
                return low, "error_increase" if worse else "throughput_drop", metrics
            self.weak = declining
            if declining:
                return cap, "repeat_window", metrics
        if cap >= self.ceiling or supply < next_step:
            return cap, "hold", metrics
        # Queued platform states overlap active model sessions. Require fresh evidence
        # of actual execution before raising the target above the previous setting.
        if s["visible"] < 0.5 * cap:
            return cap, "await_live_capacity", metrics
        self.previous = dict(metrics, slots=cap)
        self.weak = False
        return next_step, "probe", metrics

    def tick(self, cap):
        s = self.counters()
        target, reason, metrics = self.evaluate(cap, time.monotonic(), s)
        if target != cap:
            scheduler.scale(self.root, target)
            self.start = None
        row = dict(
            at=abra.now(),
            slots=cap,
            target=target,
            reason=reason,
            ceiling=self.ceiling,
            counts=s,
            window=metrics,
        )
        with self.log.open("a") as f:
            print(json.dumps(row), file=f, flush=True)
            os.fsync(f.fileno())
        return row
