"""Prepare one official ledger and disjoint small compatibility ledgers."""

import os
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
G = Path(os.environ.get("TASK11_RUNTIME", ROOT / "general-rollout"))
sys.path.insert(0, str(G))
from backends.abra import require
from benchmarks import adapter
from core.files import encoded, freeze, read, sha, write
from core.prepare import SOURCES


def setup(name, service=None):
    build = read(D / "calibration/fbf51ea4/build.json")
    if name == "fc":
        require(read(D / "calibration/fbf51ea4/fc/retirement.json")["readback"])
    else:
        for variant, score in zip(
            ("oracle", "nop", "broken", "oversize", "missing"), (1, 0, 0, 1, 1)
        ):
            require(
                read(D / "calibration/fbf51ea4" / ("dind-" + variant) / "result.json")[
                    "score"
                ]
                == score
            )
    cfg = read(G / "configs/config.json")
    cfg.update(commit=build["commit"], image=build["image"])
    schedule = read(G / "configs/schedule.json")
    if name == "formal":
        write(G / "configs/config.json", encoded(cfg), replace=True)
        mod, lock, _ = adapter("hle_diamond")
        image = next(
            cid
            for cid, (_, spec, _) in mod.prepare(SOURCES, lock)
            if spec.get("images")
        )
        schedule["pilot_first"] = {"hle_diamond": image}
    elif name == "fc":
        order = ["deepswe", "office", "automation"]
        cfg.update(
            slots=1,
            verification_slots=1,
            sandbox_slots=1,
            backends=dict.fromkeys(order, "fc"),
        )
        ids = {}
        for b in order:
            lock = adapter(b)[1]
            ids[b] = [next(iter(lock.get("order") or lock["cases"]))]
        schedule = {"order": order, "ids": ids}
    elif name in ("extension", "multisample", "switch"):
        cfg.update(slots=1, verification_slots=1, sandbox_slots=1)
        order = ["gpqa_diamond", "apex"] if name != "switch" else ["gpqa_diamond"]
        schedule = {
            "order": order,
            "ids": {b: ["1"] for b in order},
            "samples_per_case": 2 if name == "multisample" else 1,
            "max_tokens_by_benchmark": {b: 131072 for b in order},
        }
        if name == "switch":
            routes = {
                "kimi-k31-pro-eas": ("kimi-k3.1-pro", "kimi-k31-pro-eas"),
                "deepseek-v41-flash-1017-public": (cfg["model"], "suwen-public"),
            }
            model, quota = routes[service]
            cfg.update(service=service, model=model, quota=quota)
    else:
        raise ValueError("unknown experiment")
    root = D / ("task11-" + name)
    freeze(root / "config.json", cfg)
    freeze(root / "schedule.json", schedule)


def parse_inputs(w, paths):
    import subprocess

    code = """import {readInput} from './packages/pi/abra-core/general/sandbox.ts';
    import {json} from 'node:stream/consumers';
    for(const path of await json(process.stdin)) await readInput(path);"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", code],
        cwd=w,
        input=encoded(paths),
        capture_output=True,
        check=False,
    )
    if proc.returncode:
        import re

        raise ValueError(
            (
                proc.returncode,
                re.findall(rb"sandbox.ts:[0-9]+|EAGAIN|ENOENT|EACCES", proc.stderr)[:4],
            )
        )


def seal(name):
    """Save the exact runnable sources once and exercise the outer parser on the actual attachments."""
    import io
    import subprocess
    import zipfile

    from core import ledger
    from core.archive import material

    root = D / ("task11-" + name)
    rows = ledger.manifest(root, G)
    versions = read(root / "manifest.json")["versions"]
    key = sha(encoded(versions))
    target = D / "runtime" / (key + ".zip")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for path, digest in versions.items():
            raw = (G / path).read_bytes()
            require(sha(raw) == digest)
            z.writestr(zipfile.ZipInfo(path), raw, compress_type=zipfile.ZIP_DEFLATED)
    write(target, buf.getvalue())
    w = ROOT.parent / ".codex/worktrees" / D.name / "AbraNext"
    require(
        subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=w, text=True).strip()
        == read(root / "config.json")["commit"]
    )
    # FC template IDs become available only when dispatch creates the template.
    paths = sorted(
        {
            str(material(root, s) / "inputs")
            for s, m in rows.items()
            if m["backend"] != "fc"
        }
    )
    parse_inputs(w, paths)
    freeze(
        root / "runtime.json",
        {
            "snapshot": str(target.relative_to(D)),
            "sha256": sha(buf.getvalue()),
            "parsed_inputs": len(paths),
            "manifest": read(root / "manifest.sha256"),
        },
    )
    print(name, len(rows), len(paths), key)


def stream_result(response, started, timing):
    """Read OpenAI SSE events. Never mix reasoning deltas into the verdict."""
    import json
    import time

    last = time.monotonic()
    timing.update(headers_s=round(last - started, 3), max_gap_s=0, events=0)
    model = finish = usage = None
    text = []
    data = []
    done = False
    for line in response:
        now = time.monotonic()
        timing.setdefault("first_body_s", round(now - started, 3))
        timing["max_gap_s"] = round(max(timing["max_gap_s"], now - last), 3)
        last = now
        line = line.rstrip(b"\r\n")
        if line.startswith(b"data:"):
            data.append(line[5:].lstrip())
        if line or not data:
            continue
        payload = b"\n".join(data)
        data = []
        if payload.strip() == b"[DONE]":
            done = True
            break
        event = json.loads(payload)
        if event.get("error"):
            from core.quota import exhausted

            if exhausted(json.dumps(event["error"])):
                raise ArithmeticError("quota")
            raise ValueError("provider stream error")
        timing["events"] += 1
        timing.setdefault("first_event_s", round(now - started, 3))
        if event.get("model"):
            require(model in (None, event["model"]))
            model = event["model"]
        usage = event.get("usage") or usage
        for choice in event.get("choices", []):
            require(choice.get("index", 0) == 0)
            delta = choice.get("delta") or {}
            if delta.get("reasoning_content") or delta.get("reasoning"):
                timing.setdefault("first_reasoning_s", round(now - started, 3))
            if delta.get("content"):
                require(isinstance(delta["content"], str))
                timing.setdefault("first_content_s", round(now - started, 3))
                text.append(delta["content"])
            if choice.get("finish_reason"):
                require(finish is None)
                finish = choice["finish_reason"]
    require(done and model and finish in ("stop", "length"))
    return {
        "model": model,
        "finish": finish,
        "content": "".join(text).strip(),
        "usage": usage,
    }


def recover_judge(pilot=False, revise=False):
    """Replay only confirmed read timeouts against the same archived answer."""
    import json
    import urllib.error
    import urllib.request
    from http.client import HTTPException, HTTPSConnection

    from backends.abra import now, provider
    from benchmarks._llm_judge import judge_payload, verdict
    from core import grade, ledger
    from core.archive import material
    from core.quota import exhausted

    root = D / "task11-formal"
    rows = ledger.manifest(root, G)
    cfg = read(root / "schedule.json")["judge"]
    route = provider(cfg)
    quota = grade.quota(cfg)
    import threading
    import time

    stream = pilot
    if pilot:
        require(not any(root.glob("*/*/*/judge-stream-*.json")))
        require(
            not any(
                read(p)["stream"]
                for p in (grade.PRIVATE / "experiments" / root.name).glob(
                    "*/*/*/judge/*.transport"
                )
            )
        )
    budget = threading.BoundedSemaphore(3) if pilot else None

    def measured_opener(started, timing):
        class Connection(HTTPSConnection):
            def connect(self):
                super().connect()
                timing["connected_s"] = round(time.monotonic() - started, 3)

            def request(self, *args, **kwargs):
                super().request(*args, **kwargs)
                timing["sent_s"] = round(time.monotonic() - started, 3)

        class Handler(urllib.request.HTTPSHandler):
            def https_open(self, req):
                return self.do_open(Connection, req, context=self._context)

        return urllib.request.build_opener(urllib.request.ProxyHandler({}), Handler())

    def recover(incident):
        if revise:
            path = incident.parent
            previous = read(incident)
            if previous["result"]["label"] != "judge_failed":
                return
            require(
                previous["answer_sha256"] == sha((path / "answer.json").read_bytes())
            )
        else:
            e = read(incident)
            if e["error"] != "TimeoutError" or e["stage"] != "grade":
                return
            path = root / e["target"]
            if (path / "score.json").exists():
                return
        proof = read(path / "answer.json")["artifacts"]
        sample = ledger.Sample(**read(path / "answer.json")["sample"])
        require(sample.dataset in ("aa", "hle_diamond") and root / sample.path == path)
        a, _ = grade.original(root, sample, proof, "answer")
        ref = (material(root, sample) / "reference.json").read_bytes()
        require(sha(ref) == rows[sample]["reference"])
        body = encoded(
            judge_payload(sample.dataset, json.loads(ref), a["answer"], cfg["model"])
        )
        folder = material(root, sample) / sample.path.name / "judge"
        with ledger.locked(folder):
            if revise:
                require(
                    sample.dataset == "hle_diamond"
                    and previous["sample"] == vars(sample)
                )
                old = [read(folder / f"{i}.json") for i in range(3)]
                if not any(
                    r.get("http") == 504 or r.get("transport") == "read_timeout"
                    for r in old
                ):
                    return
                freeze(path / "score-before-transport-recovery.json", previous)
            replies = 0
            for i in range(9 if revise else 3):
                key = folder / f"{i}.request"
                result = folder / f"{i}.json"
                if key.exists():
                    require(key.read_text() == sha(body))
                    if not result.exists():
                        require(not revise)
                        require(
                            any(x[0] == "ssl.py" for x in e["locations"])
                            and key.stat().st_mtime <= incident.stat().st_mtime
                        )
                        freeze(
                            result,
                            {"transport": "read_timeout", "incident": incident.name},
                        )
                else:
                    require(not quota.paused() and i > 0)
                    if revise:
                        require(i >= 3 and replies < 3)
                    if budget and (i != 1 or not budget.acquire(blocking=False)):
                        return
                    wire = (
                        encoded(dict(json.loads(body), stream=True)) if stream else body
                    )
                    if stream:
                        require(
                            {k: v for k, v in json.loads(wire).items() if k != "stream"}
                            == json.loads(body)
                        )
                    timing = {
                        "started": now(),
                        "stream": stream,
                        "logical_sha256": sha(body),
                        "wire_sha256": sha(wire),
                    }
                    write(key, sha(body).encode())
                    freeze(folder / f"{i}.transport", timing)
                    started = time.monotonic()
                    req = urllib.request.Request(
                        route["baseUrl"].rstrip("/") + "/chat/completions",
                        wire,
                        {
                            "Authorization": "Bearer " + route["apiKey"],
                            "Content-Type": "application/json",
                        },
                    )
                    try:
                        with measured_opener(started, timing).open(
                            req, timeout=2400
                        ) as response:
                            timing["headers_s"] = round(time.monotonic() - started, 3)
                            for h in (
                                "x-envoy-upstream-service-time",
                                "openai-processing-ms",
                            ):
                                value = response.headers.get(h, "")
                                if value.isdecimal():
                                    timing[h] = int(value)
                            if stream:
                                outcome = stream_result(response, started, timing)
                            else:
                                data = json.load(response)
                                choice = data["choices"][0]
                                outcome = {
                                    "model": data.get("model"),
                                    "finish": choice["finish_reason"],
                                    "content": (
                                        choice["message"].get("content") or ""
                                    ).strip(),
                                    "usage": data.get("usage"),
                                }
                    except ArithmeticError:
                        quota.stop(proof["identity"]["run"], "judge")
                        suffix = os.urandom(8).hex()
                        key.rename(folder / f"{i}.quota-{suffix}")
                        (folder / f"{i}.transport").rename(
                            folder / f"{i}.transport-{suffix}"
                        )
                        return
                    except TimeoutError:
                        outcome = {"transport": "read_timeout", "at": now()}
                    except urllib.error.HTTPError as exc:
                        timing["headers_s"] = round(time.monotonic() - started, 3)
                        if exhausted(exc.read().decode(errors="replace")):
                            quota.stop(proof["identity"]["run"], "judge")
                            suffix = os.urandom(8).hex()
                            key.rename(folder / f"{i}.quota-{suffix}")
                            (folder / f"{i}.transport").rename(
                                folder / f"{i}.transport-{suffix}"
                            )
                            return
                        outcome = {"http": exc.code}
                    except (
                        OSError,
                        ValueError,
                        KeyError,
                        TypeError,
                        EOFError,
                        HTTPException,
                    ) as exc:
                        if not stream:
                            raise
                        outcome = {
                            "transport": "stream_error",
                            "error": type(exc).__name__,
                        }
                    timing["elapsed_s"] = round(time.monotonic() - started, 3)
                    outcome["timing"] = timing
                    freeze(result, outcome)
                    if stream:
                        freeze(
                            path / f"judge-stream-{i}.json",
                            dict(
                                **timing,
                                attempt=i + 1,
                                pilot=pilot,
                                finish=outcome.get("finish"),
                                http=outcome.get("http"),
                                error=outcome.get("transport"),
                                model_match=outcome.get("model") == cfg["model"],
                            ),
                        )
                        if outcome.get("transport") == "stream_error":
                            return
                    if (
                        not revise
                        and i < 2
                        and (
                            outcome.get("http") == 504
                            or outcome.get("transport") == "read_timeout"
                        )
                    ):
                        print("judge timeout; last attempt deferred", flush=True)
                        return
                r = read(result)
                if r.get("transport") in ("read_timeout", "stream_error") or r.get(
                    "http"
                ) in (
                    408,
                    425,
                    429,
                    500,
                    502,
                    503,
                    504,
                ):
                    continue
                require(
                    r.get("model") == cfg["model"] and r["finish"] in ("stop", "length")
                )
                replies += 1
                try:
                    score = verdict(sample.dataset, r["content"])
                except (ValueError, TypeError, KeyError, AttributeError):
                    if revise and replies == 3:
                        score = {"score": 0, "label": "judge_failed", "attempts": 3}
                        break
                    continue
                break
            else:
                if revise:
                    raise RuntimeError("transport unresolved")
                require(sample.dataset == "hle_diamond")
                score = {"score": 0, "label": "judge_failed", "attempts": 3}
            if revise:
                require(i >= 3 and read(incident) == previous)
                freeze(
                    path / "judge-revision.json",
                    {
                        "archive": proof["archive_sha256"],
                        "request": sha(body),
                        "requests": i + 1,
                        "replies": replies,
                        "previous_sha256": sha(incident.read_bytes()),
                        "result": score,
                        "outcomes": [
                            sha((folder / f"{j}.json").read_bytes())
                            for j in range(i + 1)
                        ],
                    },
                )
                print("verified revision", score["label"], i + 1, replies, flush=True)
                return
            freeze(
                path / "judge-recovery.json",
                {
                    "incident": incident.name,
                    "archive": proof["archive_sha256"],
                    "request": sha(body),
                    "attempts": i + 1,
                },
            )
            ledger.record_score(root, sample, score)
            print(sample.dataset, "judge recovered", i + 1, flush=True)

    from concurrent.futures import ThreadPoolExecutor, as_completed

    targets = (
        root.glob("hle_diamond/*/*/score.json")
        if revise
        else root.glob("incidents/*.json")
    )
    failed = 0
    with ThreadPoolExecutor(4) as pool:
        for result in as_completed([pool.submit(recover, p) for p in targets]):
            try:
                result.result()
            except BlockingIOError:
                failed += 1
                continue
            except Exception as exc:  # noqa: BLE001 - report only the error type for private requests
                failed += 1
                print("unresolved", type(exc).__name__, flush=True)
    if revise and failed:
        raise RuntimeError("unresolved revisions")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] in ("recover-judge", "stream-pilot", "recover-transport"):
        try:
            recover_judge(
                pilot=sys.argv[1] == "stream-pilot",
                revise=sys.argv[1] == "recover-transport",
            )
        except Exception as exc:  # noqa: BLE001 - report only the error type for private requests
            sys.exit(type(exc).__name__)
    elif sys.argv[1] == "seal":
        seal(sys.argv[2])
    else:
        setup(*sys.argv[1:])
