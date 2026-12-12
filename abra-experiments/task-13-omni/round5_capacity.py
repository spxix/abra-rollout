"""Share round-five net capacity across frozen batch controllers; never submit runs."""

import argparse
import fcntl
import json
import os
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from live import D, encoded, freeze, read, sha
from core.files import write
from core.units import CAPACITY

KEYS = tuple(CAPACITY)
ZERO = dict.fromkeys(KEYS, 0)


def now():
    return datetime.now(timezone.utc).isoformat()


def vector(a=0, v=0, j=0, *, tools=None):
    return dict(
        slots=a,
        verification_slots=v,
        judge_workers=j,
        service_slots=a + j,
        sandbox_slots=a + v,
        tool_slots=a + v if tools is None else tools,
    )


def checked(values):
    if values.keys() != ZERO.keys() or any(
        type(n) is not int or n < 0 for n in values.values()
    ):
        raise ValueError("invalid capacity vector")
    return values


def combine(f, *vectors):
    return {k: f(v[k] for v in vectors) for k in KEYS}


def replace(path, value):
    write(path, encoded(value), replace=True)


def observation(s):
    lanes = s.get("reserved", {})
    return vector(
        lanes.get("answer", 0),
        lanes.get("verify", 0),
        s.get("judge_reserved", 0),
        tools=s.get("tool_reserved", 0),
    )


def demand(s, cap, ready):
    actual = observation(s)
    if not s or not ready:
        return ZERO.copy()
    may_dispatch = not (s["unknown"] or s.get("idle_reason") in ("paused", "inventory"))
    waiting = sum(
        u["waiting"] if u["state"] == "approved" else min(1, u["waiting"])
        for u in s["unit_status"].values()
        if not u["blocked"] and u["state"] in ("ready", "approved")
    )
    a = min(
        cap,
        actual["slots"] + (waiting if may_dispatch and not s["quota_paused"] else 0),
    )
    v = max(
        actual["verification_slots"], s.get("verify_backlog", 0) if may_dispatch else 0
    )
    j = max(actual["judge_workers"], s["judge_backlog"] if not s["judge_paused"] else 0)
    return vector(a, v, j)


def targets(batches, limits):
    # Prioritize live work (never reallocate its slots), then verification and
    # ready judges, followed by answers in the user's batch order.
    result = {b: ZERO.copy() for b in batches}
    room = limits.copy()
    for source in ("actual", "demand"):
        for lane in ("verification_slots", "judge_workers", "slots"):
            for name, batch in batches.items():
                x = result[name]
                n = max(0, batch[source][lane] - x[lane])
                dims = [lane]
                if lane in ("slots", "judge_workers"):
                    dims.append("service_slots")
                if lane in ("slots", "verification_slots"):
                    dims.extend(("sandbox_slots", "tool_slots"))
                n = min(n, *(room[k] for k in dims))
                for k in dims:
                    x[k] += n
                    room[k] -= n
    return result


def grant(goal, available):
    """Charge each service or sandbox credit to an admitted worker in this batch."""
    upper = combine(min, goal, available)
    verifiers = min(
        upper["verification_slots"], upper["sandbox_slots"], upper["tool_slots"]
    )
    judges = min(upper["judge_workers"], upper["service_slots"])
    answers = min(
        upper["slots"],
        upper["service_slots"] - judges,
        upper["sandbox_slots"] - verifiers,
        upper["tool_slots"] - verifiers,
    )
    return vector(answers, verifiers, judges)


@contextmanager
def exclusive(path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def finished(root, s):
    # The controller writes its final snapshot before exiting. A completed
    # ledger has no more work to admit after restart even if its last grant was
    # positive. Require the controller lock to be free before using this fact.
    if not (
        s
        and s["planned"]
        and s["scored"] + s["quarantined"] == s["planned"]
        and not any(observation(s).values())
        and not s["unknown"]
        and not s["holds"]
        and not any(k != "activity" and n for k, n in s["workers"].items())
    ):
        return False
    try:
        with (root / "lock").open("a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
    except BlockingIOError:
        return False


def discover(base, state):
    batches = {}
    paths = set(base.glob("round5-*/capacity.json"))
    paths.update(
        marker.with_name("capacity.json")
        for marker in base.glob("round5-*/dispatch-ready.json")
    )
    for path in sorted(paths):
        root = path.parent
        if path.resolve() != path or root.parent != base:
            raise ValueError("unsafe batch capacity path")
        if not path.exists():
            # A frozen, never-submitted ready batch can safely enroll at zero.
            # Losing a previously charged grant requires ledger reconciliation.
            marker = read(root / "dispatch-ready.json")
            digest = sha((root / "manifest.json").read_bytes())
            cfg = read(root / "config.json")
            if (
                root.name in state
                or any(root.glob("runs/*/receipt.json"))
                or not (
                    digest
                    == marker["manifest_sha256"]
                    == read(root / "runtime.json")["manifest"]
                    == read(root / "manifest.sha256")
                )
                or any(cfg.get(k) != 0 or type(cfg.get(k)) is not int for k in KEYS)
            ):
                raise ValueError("unreconciled missing capacity")
            freeze(path, ZERO)
        cap = checked(read(path))
        name = root.name
        if not (root / "runtime.json").is_file():
            if any(cap.values()) or name in state:
                raise ValueError("unbound capacity")
            continue
        manifest = read(root / "manifest.sha256")
        if read(root / "runtime.json")["manifest"] != manifest:
            raise ValueError("runtime identity changed")
        rec = state.get(name)
        if rec is None:
            if any(cap.values()):
                raise ValueError("unowned nonzero capacity")
            rec = state[name] = dict(
                manifest=manifest, target=cap, prior=cap, charged=cap, changed_at=None
            )
        if rec["manifest"] != manifest or (
            cap != rec["target"] and (not rec.get("publishing") or cap != rec["prior"])
        ):
            raise ValueError("capacity ledger mismatch")
        # A saved grant is charged before publication. Finish interrupted writes
        # at their original value instead of inventing a new transfer.
        if cap != rec["target"]:
            replace(path, rec["target"])
            cap = rec["target"]
        rec["publishing"] = False
        status_path = root / "status.json"
        s = read(status_path) if status_path.exists() else {}
        applied = s.get("applied_capacity")
        actual = observation(s)
        fresh_ack = applied == cap and (
            not rec["changed_at"]
            or datetime.fromisoformat(s["at"])
            >= datetime.fromisoformat(rec["changed_at"])
        )
        closed = finished(root, s)
        rec["charged"] = combine(
            max, cap, actual, ZERO if fresh_ack or closed else rec["charged"]
        )
        marker = root / "dispatch-ready.json"
        ready = read(marker) if marker.exists() else {}
        if ready and ready.get("manifest_sha256") != manifest:
            raise ValueError("readiness identity changed")
        priority = ready.get("priority", 128)
        max_answers = ready.get("max_answers", 128)
        if (
            type(priority) is not int
            or type(max_answers) is not int
            or not 0 <= max_answers <= 128
        ):
            raise ValueError("invalid batch priority or cap")
        if name == "round5-common-control":
            max_answers = min(1, max_answers)
        needs = demand(
            s,
            max_answers,
            ready
            and applied is not None
            and not closed
            and not (root / "pause-controller").exists(),
        )
        batches[name] = dict(
            root=root,
            priority=priority,
            actual=actual,
            demand=needs,
            status=s,
            ready=bool(ready),
            closed=closed,
        )
    if set(state) - batches.keys():
        raise ValueError("missing enrolled batch")
    return dict(sorted(batches.items(), key=lambda kv: (kv[1]["priority"], kv[0])))


def event(folder, entry):
    folder.mkdir(exist_ok=True, parents=True, mode=0o700)
    with (folder / "events.jsonl").open("a") as f:
        f.write(json.dumps(entry, separators=(",", ":")) + "\n")
        f.flush()
        os.fsync(f.fileno())


def tick(base, limits):
    folder = base / "checks/round5/capacity"
    ledger = folder / "ledger.json"
    state = read(ledger) if ledger.exists() else {}
    batches = discover(base, state)
    desired = targets(batches, limits)
    changes = []

    def publish(name, new):
        rec = state[name]
        old = rec["target"]
        if new == old:
            return
        rec.update(
            target=new,
            prior=old,
            publishing=True,
            charged=combine(max, rec["charged"], new),
            changed_at=now(),
        )
        replace(ledger, state)
        replace(batches[name]["root"] / "capacity.json", new)
        rec["publishing"] = False
        changes.append(dict(at=rec["changed_at"], batch=name, old=old, new=new))

    # A shrink releases no credits during this pass. A later snapshot must
    # report the new capacity and the released reservation independently.
    for name in batches:
        publish(name, combine(min, state[name]["target"], desired[name]))
    charges = combine(sum, *(rec["charged"] for rec in state.values()))
    room = {k: max(0, limits[k] - charges[k]) for k in KEYS}
    for name in batches:
        rec = state[name]
        before = rec["charged"]
        goal = desired[name]
        new = grant(goal, {k: before[k] + room[k] for k in KEYS})
        publish(name, new)
        for k in KEYS:
            room[k] -= rec["charged"][k] - before[k]
    replace(ledger, state)
    rows = {}
    for name, b in batches.items():
        s = b["status"]
        r = state[name]
        rows[name] = dict(
            observed_at=s.get("at"),
            capacity=r["target"],
            charged=r["charged"],
            applied=s.get("applied_capacity"),
            reserved=b["actual"],
            demand=b["demand"],
            ready=b["ready"],
            closed=b["closed"],
            trace=s.get("trace"),
            dispatchable=s.get("dispatchable"),
            quota_paused=s.get("quota_paused"),
            judge_paused=s.get("judge_paused"),
            states=s.get("states"),
            states_by_lane=s.get("states_by_lane"),
            unobserved=s.get("unobserved"),
            idle=s.get("idle_reason"),
            idle_slots=s.get("idle_slots"),
            waiting=sum(s.get("waiting", {}).values()),
            judge_backlog=s.get("judge_backlog"),
            archive_backlog=s.get("archive_backlog"),
        )
    record = dict(at=now(), net_limits=limits, room=room, changes=changes, batches=rows)
    event(folder, record)
    return record


def solve_overlap(base, batches):
    events = Counter()
    methods = Counter()
    missing = 0
    slot_seconds = 0
    for batch in batches:
        for path in (base / batch).glob("*/*/sample_*/answer.json"):
            proof = read(path)["artifacts"]
            timing = proof.get("observation", {})
            receipt = timing.get("receipt", {})
            start, end = (
                timing.get("initialization_finished_ms"),
                receipt.get("answer_finished_ms"),
            )
            method = "initialization_finished"
            if type(start) is not int:
                # Single-turn local tasks have no guest initialization. The Pi
                # record still timestamps their first actual model request.
                waits = timing.get("waits_ms") or []
                start = waits[0][0] if waits else None
                method = "first_model_request"
            if not isinstance(start, int) or not isinstance(end, int) or end < start:
                missing += 1
                continue
            methods[method] += 1
            slot_seconds += (end - start) / 1000
            events[start] += 1
            events[end] -= 1
    peak = concurrent = 0
    peak_at = None
    for stamp, count in sorted(events.items()):
        concurrent += count
        if concurrent > peak:
            peak = concurrent
            peak_at = datetime.fromtimestamp(stamp / 1000, timezone.utc).isoformat()
    return dict(
        archived_intervals=methods.total(),
        archived_with_missing_timing=missing,
        start_observations=dict(methods),
        answer_slot_seconds=slot_seconds,
        first_start=datetime.fromtimestamp(min(events) / 1000, timezone.utc).isoformat()
        if events
        else None,
        last_finish=datetime.fromtimestamp(max(events) / 1000, timezone.utc).isoformat()
        if events
        else None,
        peak=peak if methods else None,
        at=peak_at,
    )


def registration_windows(base, observations, gap_limit):
    windows = {}
    for path in sorted(
        (base / "checks/round5/capacity/registration-incidents").glob("*.json")
    ):
        incident = read(path)
        name = incident["batch"]
        marker = base / name / "dispatch-ready.json"
        if sha(marker.read_bytes()) != incident["marker_sha256"]:
            raise ValueError("registration incident identity mismatch")
        start = datetime.fromisoformat(incident["first_controller_observation"])
        end = datetime.fromisoformat(incident["first_registered_tick"])
        totals = Counter()
        for left, right in zip(observations, observations[1:]):
            first = datetime.fromisoformat(left["at"])
            last = datetime.fromisoformat(right["at"])
            dt = (min(last, end) - max(first, start)).total_seconds()
            if dt <= 0:
                continue
            batches = left["batches"]
            if name in batches:
                raise ValueError("batch present in claimed registration gap")
            if (last - first).total_seconds() > gap_limit:
                totals["unobserved_s"] += dt
                continue
            busy = sum(row["reserved"]["slots"] for row in batches.values())
            shortfall = max(0, left["net_limits"]["slots"] - busy)
            available = min(
                shortfall,
                *(
                    left["room"][k]
                    for k in ("slots", "tool_slots", "sandbox_slots", "service_slots")
                ),
            )
            totals["observed_s"] += dt
            totals["below_target_s"] += dt if shortfall else 0
            totals["reservation_shortfall_slot_s"] += dt * shortfall
            totals["net_available_slot_s"] += dt * min(
                available, incident["waiting_approved"]
            )
        windows[name] = dict(**incident, **totals)
    return windows


def final_wait(observations, gap_limit):
    """Measure the suffix when every final batch was registered and none had work waiting to dispatch."""
    if not observations:
        return None
    final_names = set(observations[-1]["batches"])
    start = len(observations)
    for index in reversed(range(start)):
        batches = observations[index]["batches"]
        if set(batches) != final_names or any(b["waiting"] for b in batches.values()):
            break
        start = index
    if start == len(observations):
        return None
    duration = unused = missing = 0.0
    for left, right in zip(observations[start:], observations[start + 1 :]):
        dt = (
            datetime.fromisoformat(right["at"]) - datetime.fromisoformat(left["at"])
        ).total_seconds()
        if dt > gap_limit or dt < 0:
            missing += max(0, dt)
            continue
        duration += dt
        busy = sum(row["reserved"]["slots"] for row in left["batches"].values())
        unused += max(0, left["net_limits"]["slots"] - busy) * dt
    return dict(
        start=observations[start]["at"],
        end=observations[-1]["at"],
        observed_s=duration,
        missing_s=missing,
        unused_answer_slot_s=unused,
    )


def report(base, observation_gap):
    folder = base / "checks/round5/capacity"
    path = folder / "events.jsonl"
    rows = [json.loads(line) for line in path.open() if line.strip()]
    obs = [r for r in rows if "batches" in r]
    # Older allocator ticks omitted the trace projection. Join the exact
    # controller snapshot the allocator read, never a later status.json.
    batch_names = {name for r in obs for name in r["batches"]}
    traces = {}
    for name in batch_names:
        log = base / name / "events.jsonl"
        if log.is_file():
            for line in log.open("rb"):
                if not line.endswith(b"\n"):
                    break
                entry = json.loads(line)
                if entry.get("kind") == "snapshot":
                    snapshot = entry["snapshot"]
                    traces[name, snapshot["at"]] = snapshot.get("trace")
    peaks = Counter()
    peak_at = {}
    gaps = []

    def observe_peak(key, n, at):
        if key not in peaks or n > peaks[key]:
            peaks[key] = n
            peak_at[key] = at if n else None

    durations = Counter()
    reasons = Counter()
    prior = None
    for r in obs:
        at = datetime.fromisoformat(r["at"])
        batches = r["batches"]
        totals = combine(sum, *(v["reserved"] for v in batches.values()))
        for k, n in totals.items():
            observe_peak(k, n, r["at"])
        if prior:
            dt = (at - datetime.fromisoformat(prior["at"])).total_seconds()
            if 0 <= dt <= observation_gap:
                prev = prior["batches"]
                durations["covered_s"] += dt
                accounted = 0
                running = 0
                queued = 0
                visible = pending = 0
                observed_trace = False
                for name, v in prev.items():
                    slots = v["capacity"]["slots"]
                    busy = v["reserved"]["slots"]
                    accounted += max(slots, busy)
                    t = v["observed_at"]
                    stale = (
                        t is None
                        or (
                            datetime.fromisoformat(prior["at"])
                            - datetime.fromisoformat(t)
                        ).total_seconds()
                        > observation_gap
                    )
                    if stale and not v["closed"]:
                        reasons["status_unobserved"] += max(slots, busy) * dt
                        continue
                    trace = v.get("trace") or traces.get((name, t))
                    if busy or v["reserved"]["verification_slots"]:
                        coverage = 0
                        if trace and trace.get("at"):
                            age = (
                                datetime.fromisoformat(prior["at"])
                                - datetime.fromisoformat(trace["at"])
                            ).total_seconds()
                            if 0 <= age <= 120:
                                coverage = min(dt, 120 - age)
                                visible += trace["visible"]
                                pending += trace["pending"]
                                observed_trace = True
                                durations[
                                    "visible_guest_or_pending_request_slot_s"
                                ] += trace["visible"] * coverage
                                durations["pending_model_response_slot_s"] += (
                                    trace["pending"] * coverage
                                )
                                durations["trace_missing_session_s"] += (
                                    trace["missing"] * coverage
                                )
                        durations["without_fresh_trace_batch_s"] += dt - coverage
                    durations["reserved_answer_slot_s"] += busy * dt
                    idle = max(0, slots - busy)
                    reasons[v["idle"] or "no_status"] += idle * dt
                    lane = (v.get("states_by_lane") or {}).get("answer")
                    if lane is not None:
                        durations["observed_running_answer_slot_s"] += (
                            lane.get("running", 0) * dt
                        )
                        durations["queued_answer_slot_s"] += lane.get("queued", 0) * dt
                        running += lane.get("running", 0)
                        queued += lane.get("queued", 0)
                if observed_trace:
                    observe_peak(
                        "visible_guest_or_pending_request", visible, prior["at"]
                    )
                    observe_peak("pending_model_response", pending, prior["at"])
                observe_peak("observed_running_answers", running, prior["at"])
                observe_peak("observed_queued_answers", queued, prior["at"])
                available = max(0, prior["net_limits"]["slots"] - accounted)
                awaiting_transfer = sum(
                    max(
                        0,
                        v["charged"]["slots"]
                        - max(v["capacity"]["slots"], v["reserved"]["slots"]),
                    )
                    for v in prev.values()
                )
                transfer = min(available, awaiting_transfer)
                reasons["transfer_pending"] += transfer * dt
                available -= transfer
                uncovered_demand = sum(
                    max(
                        0,
                        v["demand"]["slots"]
                        - max(v["capacity"]["slots"], v["reserved"]["slots"]),
                    )
                    for v in prev.values()
                )
                shared = (
                    min(available, uncovered_demand)
                    if prior["room"]["service_slots"] == 0
                    else 0
                )
                reasons["shared_service_limit"] += shared * dt
                available -= shared
                for blocked in ("inventory", "paused", "readiness"):
                    blocked_waiting = sum(
                        max(
                            0,
                            v["waiting"]
                            - max(0, v["capacity"]["slots"] - v["reserved"]["slots"]),
                        )
                        for v in prev.values()
                        if v["ready"] and v["idle"] == blocked
                    )
                    affected = min(available, blocked_waiting)
                    reasons[blocked] += affected * dt
                    available -= affected
                if not any(v["ready"] for v in prev.values()):
                    reason = "no_ready_batch"
                elif uncovered_demand > shared:
                    reason = "unassigned_net_capacity"
                else:
                    reason = "tail_or_batch_readiness"
                reasons[reason] += available * dt
            else:
                durations["missing_s"] += max(dt, 0)
                gaps.append(dict(start=prior["at"], end=r["at"], seconds=dt))
        prior = r
    summary = dict(
        first_at=obs[0]["at"] if obs else None,
        last_at=obs[-1]["at"] if obs else None,
        ticks=len(obs),
        adjustments=sum(len(r["changes"]) for r in obs),
        peaks=dict(peaks),
        peak_at=peak_at,
        archived_solve_overlap=solve_overlap(base, batch_names),
        durations_s=dict(durations),
        idle_slot_seconds=dict(reasons),
        gap_threshold_s=observation_gap,
        observation_gaps=gaps,
        final_zero_waiting=final_wait(obs, observation_gap),
        registration_incidents=registration_windows(base, obs, observation_gap),
    )
    replace(folder / "summary.json", summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["once", "run", "report"])
    for k, n in [
        ("answers", 128),
        ("judges", 16),
        ("verifiers", 16),
        ("services", 144),
    ]:
        parser.add_argument("--" + k, type=int, default=n)
    parser.add_argument("--interval", type=int, default=10)
    parser.add_argument("--gap", type=int, default=180)
    args = parser.parse_args()
    limits = vector(args.answers, args.verifiers, args.judges)
    limits["service_slots"] = args.services
    checked(limits)
    if any(limits[k] > CAPACITY[k] for k in KEYS) or args.interval < 1 or args.gap < 1:
        parser.error("invalid net limit or interval")
    folder = D / "checks/round5/capacity"
    if args.action == "report":
        print(json.dumps(report(D, args.gap)))
        return
    with exclusive(folder / "lock"):
        while True:
            try:
                r = tick(D, limits)
                print(
                    r["at"], len(r["batches"]), len(r["changes"]), r["room"], flush=True
                )
            except (ValueError, OSError, KeyError, TypeError) as exc:
                event(folder, dict(at=now(), error=type(exc).__name__))
                raise SystemExit(
                    "capacity reconciliation failed: " + type(exc).__name__
                ) from None
            if args.action == "once":
                return
            time.sleep(args.interval)


if __name__ == "__main__":
    os.umask(0o077)
    main()
