"""Offline test of the signed provider state and native tool loop. All responses are synthetic."""

import os
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

from backends.abra import require
from core.files import freeze, sha

from experiment import GEN, HERE, KD, A


class Fixture:
    def __init__(self):
        self.turns = 0
        self.names = []

    def exchange(self, body):
        self.turns += 1
        self.names = sorted(t["function"]["name"] for t in body["tools"])
        require(
            "run_command" in self.names
            and body["reasoning_effort"] == "max"
            and body["max_completion_tokens"] == 65536
        )
        msg = dict(role="assistant", reasoning_content="private thought", content="")
        if self.turns == 1:
            self.last = "tool_calls"
            msg.update(
                content="Checking the output.",
                tool_calls=[
                    dict(
                        type="function",
                        id="call_1",
                        function=dict(
                            name="run_command",
                            arguments='{"CommandLine":"printf fixture_ok","WaitMsBeforeAsync":1000,"toolSummary":"Test controlled output"}',
                        ),
                    )
                ],
            )
        else:
            require(
                self.turns == 2
                and body["messages"][-2]["reasoning_content"] == "private thought"
            )
            require(
                "fixture_ok" in body["messages"][-1]["content"]
                and "exited with code 0" in body["messages"][-1]["content"]
            )
            self.last = "stop"
            msg.update(content="42")
        return (
            msg,
            dict(prompt_tokens=500, completion_tokens=20, total_tokens=520),
            self.last,
        )


def test(cli, script):
    module = runpy.run_path(str(script))
    version = subprocess.check_output([cli, "--version"], text=True).strip()
    require(version == "1.6.1")
    report = dict(
        version=version,
        binary=sha(cli.read_bytes()),
        adapter=sha(script.read_bytes()),
        models=[],
    )
    for c in (GEN, KD):
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / "agy").symlink_to(cli.resolve())
            with subprocess.Popen(
                [sys.executable, "-I", "-u", "-c", module["INSIDE"], home],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=home,
                env=dict(PATH="/usr/bin:/bin"),
            ) as p:
                try:
                    fixture = Fixture()
                    ok = module["conduit"](
                        p,
                        fixture,
                        dict(model=c["model"], text="Return just 42."),
                        ["command(printf fixture_ok)"],
                    )
                    require(ok == "completed" and fixture.turns == 2)
                    report["models"].append(
                        dict(
                            model=c["model"],
                            turns=fixture.turns,
                            tools=fixture.names,
                            tool_result=True,
                            reasoning_replayed=True,
                        )
                    )
                finally:
                    p.terminate()
    freeze(HERE / "checks/agy-fixture.json", report)
    print("AGY", version, "round trip verified for two models")


if __name__ == "__main__":
    os.umask(0o077)
    test(
        Path(sys.argv[1]),
        Path(sys.argv[2])
        if len(sys.argv) > 2
        else A / "packages/pi/abra-core/general/agy.py",
    )
