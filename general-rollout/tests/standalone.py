"""Isolated two-teacher exercise with a simulated platform and the actual K3 tokenizer."""

import os, json, subprocess, re, time
from unittest.mock import patch, Mock
from contextlib import ExitStack
from core import (
    allocation,
    campaign,
    controller,
    ledger,
    reconcile,
    assets,
    units,
    prepare,
)
from core.files import freeze, write, sha, read, encoded
from backends.audit import fingerprint
from benchmarks.material import local
import training
from training.reader import fingerprint as context_hash

os.umask(0o077)
base = prepare.BASE
root = base.parent / "renamed"
image = "fixture@sha256:" + "f" * 64
commit = "c" * 40
caps = {k: 2 for k in units.CAPACITY}
caps["service_slots"] = 0  # Neither teacher shares the judge's service or quota.
catalog = read(assets.CATALOG)
name = "gpqa_diamond"
index = dict(
    sources=dict(active=catalog["audit_sha256"], blacklist=catalog["blacklist_sha256"]),
    rows=[
        dict(id=str(n), item=name, dataset=name, material_sha256=sha(b"fixture"))
        for n in range(3)
    ],
)
cfg = dict(
    order=[name],
    commit=commit,
    index_sha256=sha(encoded(index)),
    training=[name],
    limits=caps,
    scoring=dict(require_complete=True),
    solve_timeout_sec=10800,
    judge=dict(service="mock", model="mock", quota="trial"),
    control="blue",
    teachers={
        t: dict(
            provider=dict(service=t, model=t, quota=t, thinking_level="max"),
            batches=[
                dict(name=t + "-first", take=1),
                dict(name=t + "-tail", pilot=t + "-first"),
            ],
        )
        for t in ("blue", "green")
    },
)
submitted = {}
q = Mock()
q.paused.return_value = False
answer = "Answer: A"
clear = dict(env={}, secretEnv={})


def data(src, lock, wanted):
    for cid in wanted:
        yield cid, local(cid, b"fixture", dict(gold="A" if cid != "0" else "B"))


def provider(c, **kwargs):
    return dict(
        apiKey="private-fixture",
        baseUrl="https://example.invalid",
        models=[
            dict(
                id=c["model"],
                maxTokens=131072,
                contextWindow=400000,
                thinkingLevelMap={"max": "max"},
            )
        ],
    )


def send(batch, r, payload, quota):
    assert r["run_id"] not in submitted
    assert read(batch / "runs" / r["run_id"] / "receipt.json") == r
    submitted[r["run_id"]] = r
    if len(submitted) == 1:
        raise TimeoutError("lost acknowledgment")
    return True


def cli(cmd, *args):
    if cmd == "list":
        return [dict(runId=k, status="COMPLETED") for k in [*submitted, "build"]]
    if cmd == "profile":
        if "--run" not in args:
            return dict(revision="rev")
        r = submitted[args[1]]
        pr = provider(read(root / r["experiment"] / "config.json"))
        return dict(image=image, agentConfig=dict(model=pr, harnessSettings=pr))
    r = submitted[args[0]]
    return dict(
        runId=args[0],
        status="COMPLETED",
        result=[
            dict(
                id=cid,
                sample=1,
                state="completed",
                image=image,
                sessionId="ses_" + r["experiment"] + "_" + cid,
                taskId="run_" + cid,
                executionId="exe_x",
            )
            for cid in r["ids"]
        ],
    )


def source(sid, task, compaction=False):
    session = base.parent / "sessions" / sid
    folder = session / ".attempts/exe_x"
    ctx = dict(messages=[dict(role="user", content="fixture")], tools=[])
    context = dict(customType="abra.context", data=dict(**ctx, hash=context_hash(ctx)))
    rows = [dict(type="session", id="journal"), context]

    def turn(text):
        return [
            dict(customType="abra.request"),
            dict(customType="abra.response", data=dict(finish_reason="stop")),
            dict(
                message=dict(
                    role="assistant",
                    stopReason="stop",
                    content=[
                        dict(type="thinking", thinking="thought"),
                        dict(type="text", text=text),
                    ],
                )
            ),
        ]

    if compaction:
        rows += turn(" word" * 120000) + [dict(type="compaction"), context]
    rows += turn(answer)

    def store(folder, rows):
        raw = b"".join(json.dumps(r).encode() + b"\n" for r in rows)
        write(folder / "fixture.jsonl", raw)
        return {"fixture.jsonl": sha(raw)}

    return dict(
        path=str(folder),
        session=sid,
        task=task,
        execution="exe_x",
        verified=True,
        sources=store(folder / "state", rows),
        events=store(
            session / ".puck/journal", [dict(event=dict(type="answer", runId=task))]
        ),
    )


def fetch(requests):
    result = []
    for req in requests:
        spec = req["spec"]
        model = req["sessionId"].split("_")[1].split("-")[0]
        params = {
            k: fingerprint(v)
            for k, v in dict(
                model=model,
                stream=True,
                max_completion_tokens=131072,
                reasoning_effort="max",
            ).items()
        }
        ref = source(req["sessionId"], req["taskId"])
        receipt = dict(
            spec,
            compaction=dict(enabled=True, reserveTokens=16384),
            uid=1001,
            active_tools=[],
            status="finished",
            stop_reason="stop",
        )
        row = dict(
            execution="exe_x",
            receipt=receipt,
            files={},
            owners={},
            inputs=None,
            journals=1,
            users=[sha(b"fixture")],
            images=[],
            ready_matches=True,
            answer_sha256=sha(answer.encode()),
            source=ref,
            assistants=[dict(model=model, thinkingLevel="max", stopReason="stop")],
            tools=[],
            http_attempts=[
                dict(
                    call=1,
                    attempt=1,
                    route="local_proxy",
                    started_ms=1,
                    headers_ms=2,
                    status=200,
                    request_id="abc",
                )
            ],
            wire=[
                ["abra.request", dict(params=params, tools=0)],
                ["abra.http", dict(status=200)],
            ],
            stops=["stop"],
            tool_events=0,
        )
        if req.get("read_answer"):
            row["answer"] = answer
        result.append(row)
    return result


def local_reader(cmd, payload, timeout):
    return subprocess.check_output(
        ["python3.11", "-B", "-c", training.BOOT], input=payload, timeout=timeout
    )


def fake_build(out, c):
    freeze(
        out / "build.json",
        dict(
            run="build",
            commit=c["commit"],
            image=image,
            answer_verified=True,
            platform="linux/amd64",
        ),
    )


def run():
    assert not (base.parent / "abra-experiments").exists()
    freeze(root / "input.json", index)
    freeze(root / "config-input.json", cfg)
    assert (
        campaign.initialize(root, root / "input.json", root / "config-input.json")[
            "rows"
        ]
        == 3
    )
    with patch(
        "core.inventory.scan", side_effect=AssertionError("unexpected account scan")
    ):
        campaign.control(root, None, None)
    assert read(root / "runtime.json")["monitor_inventory"] is False
    assert read(root / "preflight.json")["scope"] == "campaign"
    submitted_cases = 0
    negative = 0
    for shard in campaign.experiment(root)["shards"]:
        batch = root / shard
        before = len(submitted)
        count = campaign.prepare_batch(batch)["rows"]
        allocation.grant(root, {shard: {k: min(count, v) for k, v in caps.items()}})
        good = read(root / "build.json")
        for bad in (
            None,
            dict(commit="b" * 40),
            dict(image="other@sha256:" + "0" * 64),
            dict(answer_verified=False),
        ):
            if bad is None:
                (root / "build.json").unlink()
            else:
                write(root / "build.json", encoded(good | bad), replace=True)
            try:
                controller.run(batch)
            except (FileNotFoundError, ValueError):
                negative += 1
            else:
                raise AssertionError("invalid build accepted")
            assert len(submitted) == before
        write(root / "build.json", encoded(good), replace=True)
        if count > 1:
            ref = read(batch / "schedule.json")["validated_units"][name]
            path = batch / ref["path"]
            old = read(path)
            for change in (
                dict(accepted=False),
                dict(scope=[]),
                dict(teacher="wrong"),
                dict(index="0" * 64),
                dict(runtime="1" * 64),
            ):
                raw = encoded(old | change)
                write(path, raw, replace=True)
                try:
                    campaign.verify_approval(batch, name, dict(ref, sha256=sha(raw)))
                except ValueError:
                    negative += 1
                else:
                    raise AssertionError("invalid pilot")
                # Freeze the matching digest in a fresh protocol to exercise the
                # actual dispatch loop, including the otherwise valid file hash.
                files = [
                    batch / n
                    for n in ("schedule.json", "manifest.json", "manifest.sha256")
                ]
                original = [read(f) for f in files]
                sch, manifest, _ = map(read, files)
                sch["validated_units"][name]["sha256"] = sha(raw)
                manifest["schedule"] = sch
                for file, v in zip(files, [sch, manifest, sha(encoded(manifest))]):
                    write(file, encoded(v), replace=True)
                with patch("core.controller.time.sleep", side_effect=InterruptedError):
                    try:
                        controller.run(batch)
                    except InterruptedError:
                        pass
                assert (
                    read(batch / "status.json")["unit_status"][name]["state"]
                    == "invalid_evidence"
                )
                for file, v in zip(files, original):
                    write(file, encoded(v), replace=True)
                assert before == len(submitted)
            write(path, encoded(old), replace=True)
        end = time.monotonic() + 12

        def tick(seconds):
            if time.monotonic() > end:
                status = read(batch / "status.json")
                print(
                    {
                        k: status[k]
                        for k in (
                            "reserved",
                            "waiting",
                            "scored",
                            "quarantined",
                            "stalled",
                            "unit_status",
                        )
                    }
                )
                for f in list((batch / "incidents").glob("*.json"))[:2]:
                    print(read(f)["locations"])
                raise AssertionError("controller stalled")
            if len(submitted) == 1 and not (root / "restarted").exists():
                freeze(root / "restarted", True)
                raise InterruptedError()
            sleep(0.01)

        sleep = time.sleep
        with (
            patch("core.controller.time.sleep", tick),
            patch(
                "core.inventory.scan",
                return_value=[dict(runId="other", status="RUNNING")],
            ) as account_scan,
        ):
            try:
                controller.run(batch)
            except InterruptedError:
                controller.run(batch)
        assert (
            sum(
                len(r["inputs"]) for r in submitted.values() if r["experiment"] == shard
            )
            == count
        )
        account_scan.assert_not_called()
        submitted_cases += count
        campaign.certify(batch)
        metrics = {name: dict(score=(0, 1))}
        assert ledger.summary(batch, base, metrics)["scored_all"]
        reconcile.retire(batch, metrics)
    assert (root / "restarted").exists()
    assert allocation.totals(read(root / "allocation.json")) == allocation.ZERO
    stats = campaign.deliver(root)
    assert stats["rows"] == 4 and submitted_cases == 6
    screening = stats["post_rollout"]
    assert screening["eligible"] == 4 and screening["dropped"] == 0
    report = root / "post-rollout" / screening["version"] / "report.json"
    assert sha(report.read_bytes()) == screening["report_sha256"]
    assert read(report)["planned"] == 6 and read(report)["requests"] == 0
    settled = cli("list")
    outside = dict(runId="other", status="RUNNING")
    with (
        patch("backends.abra.cli", return_value=settled + [outside]),
        patch("core.reconcile.cloud") as delete,
    ):
        with patch("backends.abra.cli", side_effect=cli):
            reconcile.retire(batch, metrics)
        delete.assert_not_called()
        for i in (0, -1):
            settled[i]["status"] = "RUNNING"
            try:
                campaign.settle(root)
            except ValueError:
                pass
            else:
                raise AssertionError("settled active campaign")
            settled[i]["status"] = "COMPLETED"
        result = campaign.settle(root)
        assert read(root / "resources.json")["platform"]["outside_active"] == 1
    assert result["cloud_delete_calls"] == 0
    src = source("ses_long", "run_long", True)
    ((_, stamp),) = training.measure({"long": src}, root / "long")
    assert (
        stamp["trace"]["compactions"] == 1
        and stamp["trace"]["turns"] == 2
        and stamp["k3"]["full_tokens"] > 100000
    )
    path = root / "long.jsonl"
    write(path, encoded(dict(stamp, source=src)).replace(b"\n", b""))
    training.verify_index(path, sha(path.read_bytes()))
    print(
        json.dumps(
            dict(
                submissions=submitted_cases,
                restart=True,
                teachers=2,
                negative=negative,
                readback=stats["rows"],
                long=stamp["k3"]["full_tokens"],
                deleted=result["cloud_delete_calls"],
            )
        )
    )


if __name__ == "__main__":
    with ExitStack() as stack:
        for key, value in {
            "backends.abra.preflight": lambda c: clear,
            "core.controller.quota": lambda c: q,
            "core.grade.quota": lambda c: q,
            "backends.abra.provider": provider,
            "backends.abra.cli": cli,
            "backends.abra.send": send,
            "core.build.version": lambda *args: commit,
            "core.build.default": fake_build,
            "core.campaign.source_version": lambda: "d" * 40,
            "backends.mirror.snapshot": lambda names: dict(
                at="now", templates={}, sandboxes={}, repos={}
            ),
            "core.controller.activity": lambda *args: None,
            "core.archive.fetch": fetch,
            "backends.analysis_host.sessions": lambda c: str(base.parent / "sessions"),
            "backends.analysis_host.ssh": local_reader,
            "benchmarks.gpqa_diamond.prepare": data,
            "benchmarks.gpqa_diamond.protocol": lambda *args: (
                "",
                re.compile("Answer: ([A-D])"),
            ),
        }.items():
            stack.enter_context(patch(key, value))
        run()
