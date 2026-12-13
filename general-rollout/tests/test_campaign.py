"""Protocol boundaries, shared reservations and wire-level failure controls."""

import json, tempfile, threading, unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from backends import collect
from core import allocation, decisions, units
from core.files import encoded, read
from benchmarks._llm_judge import judge, TransportExhausted


class Protocol(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_selection(self):
        row = dict(
            trace=dict(
                turns=2,
                missing=1,
                normal_missing=1,
                redacted=0,
                thinking_mismatch=0,
                unpaired=0,
                tool_errors=1,
            ),
            k3=dict(
                assistant_turns=2,
                missing_thinking_turns=1,
                redacted=0,
                full_tokens=400000,
            ),
            complete=True,
            score=1,
            archive_verified=True,
            replay_verified=True,
        )
        self.assertTrue(all(decisions.select(row).values()))
        for field in ("unpaired", "thinking_mismatch", "redacted"):
            self.assertFalse(
                all(
                    decisions.select(
                        dict(row, trace=dict(row["trace"], **{field: 1}))
                    ).values()
                )
            )
        for key, value in (("full_tokens", 400001), ("missing_thinking_turns", 2)):
            self.assertFalse(
                all(
                    decisions.select(
                        dict(row, k3=dict(row["k3"], **{key: value}))
                    ).values()
                )
            )
        row["trace"].update(missing=2, normal_missing=2)
        row["k3"]["missing_thinking_turns"] = 2
        self.assertFalse(decisions.select(row)["thinking"])

    def test_release(self):
        root = self.root
        allocation.init(root, ["a", "b", "c", "d"], units.CAPACITY)
        allocation.grant(root, dict(a=dict(slots=127), b=dict(slots=1)))
        old = allocation.acquire(root / "a")
        allocation.grant(root, dict(a=dict(slots=77)))
        with self.assertRaises(ValueError):
            allocation.grant(root, dict(c=dict(slots=1)))

        def close(n, previous):
            return allocation.acquire(
                root / "a",
                dict(
                    reserved=dict(answer=n),
                    applied_capacity=previous,
                    judge_reserved=0,
                    tool_reserved=0,
                ),
            )

        new = close(114, old)
        self.assertEqual(allocation.acquire(root / "a"), new)

        def race(name):
            try:
                return allocation.grant(root, {name: dict(slots=13)})["slots"]
            except ValueError:
                return None

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(list(pool.map(race, ["c", "d"])), [128, None])
        close(77, new)
        self.assertEqual(
            allocation.grant(root, dict(c=dict(slots=25), d=dict(slots=25)))["slots"],
            128,
        )
        self.assertTrue(
            all(
                json.loads(line)["occupied"]["slots"] <= 128
                for line in (root / "allocations.jsonl").read_text().splitlines()
            )
        )

    def test_history_and_gaps(self):
        self.assertEqual(
            collect.http_attempts([dict(customType="abra.http", data={"status": 200})]),
            [],
        )
        meta = dict(
            call=3, attempt=1, started_ms=123, route="endpoint", secret="private"
        )
        rows = [dict(customType="abra.http.start", data=meta)]
        self.assertIsNone(collect.http_attempts(rows)[0]["status"])
        rows.append(
            dict(
                customType="abra.http.headers",
                data=dict(meta, status=401, headers_ms=124, request_id="req-1"),
            )
        )
        self.assertNotIn("private", str(collect.http_attempts(rows)))
        with self.assertRaises(ValueError):
            collect.http_attempts(rows + rows)

    def test_judge_requests(self):
        observed = []
        plan = []

        class Server(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["content-length"]))
                status, identifier, broken = plan.pop(0)
                observed.append((status, identifier))
                self.send_response(status)
                if identifier:
                    self.send_header("x-ReQuEsT-Id", identifier)
                self.send_header("X-Private", "no-leak")
                self.end_headers()
                self.wfile.write(
                    b"data: {"
                    if broken
                    else encoded(
                        dict(
                            model="mock",
                            choices=[
                                dict(finish_reason="stop", message=dict(content="A"))
                            ],
                        )
                    )
                )

        server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for name, statuses in enumerate(
            ([200], [503, 200], [503] * 3, [503, 200], [200])
        ):
            observed.clear()
            path = self.root / str(name)
            for n, status in enumerate(statuses):
                plan.append(
                    (
                        status,
                        None if name == 4 else f"req-{name}-{n}",
                        name == 3 and n == 1,
                    )
                )

            def call():
                return judge(
                    path,
                    "aa",
                    dict(template="{question}", question="q", answer="a"),
                    "x",
                    "mock",
                    dict(
                        baseUrl=f"http://127.0.0.1:{server.server_port}",
                        apiKey="no-leak",
                        stream_recovery=name == 3,
                        audit=dict(service="fixture", run="r", session="s", task="t"),
                    ),
                    lambda: False,
                    self.fail,
                )

            for i, status in enumerate(statuses):
                if status == 200 and name != 3:
                    call()
                else:
                    with self.assertRaises(
                        TransportExhausted if i == 2 else RuntimeError
                    ):
                        call()
            attempts = [read(p) for p in sorted(path.glob("*.http"))]
            self.assertEqual(len(attempts), len(statuses))
            self.assertEqual(
                [(r["status"], r["request_id"]) for r in attempts], observed
            )
            self.assertEqual(
                [(r["call"], r["attempt"]) for r in attempts],
                [(1, i + 1) for i in range(len(statuses))],
            )
            self.assertTrue(
                all(
                    r["headers_ms"] >= r["started_ms"] and r["task"] == "t"
                    for r in attempts
                )
            )
            self.assertNotIn("no-leak", str(attempts))
