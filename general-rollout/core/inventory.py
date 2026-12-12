"""Account scans are periodic observations, never a substitute for UUID ownership."""

import time
from backends import abra
from .dispatch import TERMINAL, external_runs
from .errors import RolloutError
from .files import encoded, write


def isolation_mode(config):
    mode = config.get("isolation_mode", config.get("mode", "strict"))
    if config.get("mode", mode) != mode:
        raise RolloutError("invalid_config", "preflight", field="isolation_mode")
    if mode not in ("strict", "sample"):
        raise RolloutError("invalid_config", "preflight", field="isolation_mode")
    return mode


def strict(config):
    return isolation_mode(config) == "strict"


def scan():
    rows = abra.cli("list", "--all")
    if not isinstance(rows, list) or len({r["runId"] for r in rows}) != len(rows):
        raise ValueError("incomplete inventory")
    return [r for r in rows if r["status"] not in TERMINAL]


class Inventory:
    def __init__(self, root, config, executor):
        self.root, self.config, self.executor = root, config, executor
        self.enabled = strict(config) or config.get("monitor_inventory", False)
        self.future = None
        self.active = None
        self.failures = 0
        self.last_success = None
        if self.enabled:
            self.observe(scan)

    def observe(self, read):
        try:
            self.active = read()
            self.last_success = abra.now()
            self.failures = 0
        except Exception:
            self.failures += 1
        self.next_scan = time.monotonic() + 90
        write(
            self.root / "inventory.json",
            encoded(
                dict(
                    at=abra.now(),
                    last_success=self.last_success,
                    failures=self.failures,
                    active=None
                    if self.active is None
                    else [r["runId"] for r in self.active],
                )
            ),
            replace=True,
        )

        with (self.root / "inventory.jsonl").open("ab") as f:
            import json

            f.write(
                json.dumps(
                    json.loads((self.root / "inventory.json").read_bytes())
                ).encode()
                + b"\n"
            )

    def blockers(self, own):
        if not self.enabled:
            return []
        if self.future is not None and self.future.done():
            self.observe(self.future.result)
            self.future = None
        if self.future is None and time.monotonic() >= self.next_scan:
            self.future = self.executor.submit(scan)
        if self.active is None or self.failures >= 3:
            return ["inventory_unavailable"]
        return external_runs(self.root, self.config, own, self.active)[1]
