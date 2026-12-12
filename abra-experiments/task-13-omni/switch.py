"""Exercise the independent generation profile on two rows of the frozen evaluation.

Run with the main interpreter, after reserving two platform slots and one judge slot.
Keep the historical quota keys. Never resend a recorded probe. The diagnostic mode is
for a failed 403/503 probe and uses the SDK family user agent. The synthetic probe tests
service availability. Verify the actual OpenRouter reasoning mapping on the wire.

    switch.py probe PROFILE [diagnostic]
    switch.py setup COMMIT PROFILE
    live.py run omni-switch-PROFILE
    finish.py omni-switch-PROFILE
    switch.py verify omni-switch-PROFILE

The assignment is a single concurrent submission wave. Record overlap of the actual
answer windows separately because guest startup can delay the first model request.
"""

from live import *
from core import trajectories
from core.quota import exhausted
import urllib.request, urllib.error, uuid

aligned = "--alignment" in sys.argv
if aligned:
    sys.argv.remove("--alignment")
baseline = D / ("alignment-eval" if aligned else "omni-evaluation")
prefix = "alignment-" if aligned else ""


def frozen():
    v = read(baseline / "runtime.json")
    raw = (D / v["snapshot"]).read_bytes()
    need(sha(raw) == v["sha256"])
    base = ROOT / (".task13-runtime-" + v["sha256"])
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        tree = {k: sha(z.read(k)) for k in sorted(z.namelist())}
    need(tree == read(baseline / "manifest.json")["versions"])
    need(tree == ledger.snapshot(base, [base / k for k in tree]))
    return v, base, tree


def teacher_config(profile):
    need(profile in ("kimi-k31-pro-infron", "kimi-k31-pro-eas"))
    v, base, _ = frozen()
    c = read(baseline / "config.json")
    model = read(base / "configs/models.json")["providers"][profile]["models"][0]
    teacher = dict(
        c,
        service=profile,
        quota=profile,
        model_profile=profile,
        model=model["id"],
        thinking_level="max",
        thinking_map=model["thinkingLevelMap"],
    )
    p = abra.provider(teacher)
    judge = abra.provider(read(baseline / "schedule.json")["judge"])
    need(p["apiKey"] != judge["apiKey"] and p["baseUrl"] != judge["baseUrl"])
    return teacher


def probe(profile, attempt="initial"):
    c = teacher_config(profile)
    p = abra.provider(c)
    q = grade.quota(c)
    out = D / "checks" / (prefix + "switch-" + profile)
    if attempt == "diagnostic":
        need(read(out / "result.json")["status"] in (403, 503))
        out = out / "diagnostic"
    body = dict(
        model=c["model"],
        messages=[dict(role="user", content="Return only the integer sum of 2 and 3.")],
        max_tokens=256,
        reasoning_effort=c["thinking_map"]["max"],
    )
    sampling = dict(p["models"][0]["samplingParams"])
    body.update(sampling.pop("extra_body", {}))
    body.update(sampling)
    with ledger.locked(out):
        need(not q.paused() and not (out / "request.json").exists())
        rid = str(uuid.uuid4())
        freeze(
            out / "request.json",
            dict(
                uuid=rid,
                at=abra.now(),
                quota=c["quota"],
                endpoint_sha256=sha(p["baseUrl"].encode()),
                params=body,
            ),
        )
        agent = {"User-Agent": "OpenAI/JS"} if attempt == "diagnostic" else {}
        req = urllib.request.Request(
            p["baseUrl"].rstrip("/") + "/chat/completions",
            encoded(body),
            {
                **agent,
                "Authorization": "Bearer " + p["apiKey"],
                "Content-Type": "application/json",
                "X-Request-ID": rid,
            },
        )
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                req, timeout=120
            ) as r:
                raw = r.read()
                status = r.status
        except urllib.error.HTTPError as e:
            raw = e.read()
            status = e.code
        except OSError as e:
            freeze(
                out / "result.json",
                dict(at=abra.now(), passed=False, transport=type(e).__name__),
            )
            raise
        if exhausted(raw.decode(errors="replace")):
            q.stop(rid, "probe")
        result = dict(at=abra.now(), status=status, paused=q.paused(), passed=False)
        if status != 200:
            message = raw.decode(errors="replace")
            result["response_sha256"] = sha(raw)
            result["categories"] = [
                k
                for k in (
                    "forbidden",
                    "access denied",
                    "permission",
                    "quota",
                    "balance",
                    "insufficient",
                    "expired",
                    "invalid",
                    "unauthorized",
                    "disabled",
                    "not found",
                    "not available",
                    "unavailable",
                    "upstream",
                    "no healthy",
                    "limit",
                    "budget",
                    "cloudflare",
                    "额度",
                    "余额",
                    "欠费",
                    "过期",
                    "拒绝",
                    "停服",
                    "无权限",
                    "不可用",
                )
                if k in message.lower()
            ]
            if re.search(
                r"insufficient (?:account )?(?:funds|credits)|(?:budget|credit|balance|quota).{0,30}(?:exceeded|exhausted|depleted)|余额不足|额度.{0,8}(?:不足|耗尽|用完)",
                message,
                re.I,
            ):
                q.stop(rid, "probe")
                result["paused"] = q.paused()
        if status == 200:
            data = json.loads(raw)
            x = data["choices"][0]
            valid = (x["message"].get("content") or "").strip() == "5"
            usage = {
                k: data.get("usage", {}).get(k)
                for k in ("prompt_tokens", "completion_tokens", "total_tokens")
            }
            result.update(
                model=data.get("model")
                if data.get("model") == c["model"]
                else "unexpected",
                finish=x["finish_reason"],
                valid=valid,
                usage=usage,
            )
            result["passed"] = (
                valid
                and x["finish_reason"] == "stop"
                and data.get("model") == c["model"]
                and bool(usage["total_tokens"])
                and not q.paused()
            )
        freeze(out / "result.json", result)
        print(result)
        need(result["passed"])


def setup(commit, profile):
    root = D / ((prefix or "omni-") + "switch-" + profile)
    schedule = read(baseline / "schedule.json")
    ids = schedule["ids"]
    schedule.update(
        order=["aa", "automation"], ids={b: ids[b][:1] for b in ("aa", "automation")}
    )
    c = read(baseline / "config.json")
    need(commit == c["commit"] and ready(commit)["image"] == c["image"])
    teacher = teacher_config(profile)
    proof = D / "checks" / (prefix + "switch-" + profile)
    if (proof / "diagnostic/result.json").exists():
        proof = proof / "diagnostic"
    need(
        read(proof / "result.json")["passed"]
        and read(proof / "request.json")["endpoint_sha256"]
        == sha(abra.provider(teacher)["baseUrl"].encode())
    )
    gate(teacher)
    need(not grade.quota(schedule["judge"]).paused())
    v, base, tree = frozen()
    freeze(root / "checks/core.json", tree)
    freeze(root / "checks/original-config.json", c)
    freeze(root / "schedule.json", schedule)
    freeze(root / "config.json", teacher)
    subprocess.run(
        [P, "-B", base / "rollout", "check", root],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    freeze(root / "runtime.json", dict(v, manifest=read(root / "manifest.sha256")))
    old = ledger.manifest(baseline, G, historical=True)
    rows = ledger.manifest(root, G, historical=True)
    need(len(rows) == 2 and all(old[s] == v for s, v in rows.items()))
    freeze(
        root / "checks/comparison.json",
        dict(
            runtime_sha256=v["sha256"],
            source_sha256=sha(encoded(tree)),
            same_inputs=len(rows),
            changed_keys=sorted(k for k in teacher if teacher[k] != c.get(k)),
            judge_unchanged=schedule["judge"]
            == read(baseline / "schedule.json")["judge"],
            platform_reserved=2,
            judge_reserved=1,
        ),
    )


def verify(name):
    root = D / name
    from backends.audit import check_params
    from datetime import datetime

    version, base, tree = frozen()
    need(read(root / "runtime.json")["sha256"] == version["sha256"])
    need(read(root / "checks/core.json") == tree)
    schedule = read(root / "schedule.json")
    old = ledger.manifest(baseline, G, historical=True)
    rows = ledger.manifest(root, G, historical=True)
    need(len(rows) == 2 and all(old[s] == v for s, v in rows.items()))
    cfg = read(root / "config.json")
    judge = read(root / "schedule.json")["judge"]
    need(judge == read(baseline / "schedule.json")["judge"])
    routes = {}
    for k, c in [("teacher", cfg), ("judge", judge)]:
        p = abra.provider(c)
        routes[k] = dict(
            model=c["model"],
            service=c["service"],
            endpoint_sha256=sha(p["baseUrl"].encode()),
        )
    need(routes["teacher"]["endpoint_sha256"] != routes["judge"]["endpoint_sha256"])
    windows = []
    evidence = []
    for s in rows:
        row = trajectories.scored(root, s)
        a = read(root / s.path / "answer.json")["artifacts"]
        raw, _ = grade.original(root, s, a, "answer")
        need(
            raw["assistants"]
            and all(m["model"] == cfg["model"] for m in raw["assistants"])
        )
        receipt = read(root / "runs" / a["identity"]["run"] / "receipt.json")
        need(
            (
                root
                / "runs"
                / a["identity"]["run"]
                / (receipt["ids"][0] + ".validated.json")
            ).exists()
        )
        (cid,) = receipt["ids"]
        meta = receipt["inputs"][cid]
        need(meta["sample"] == vars(s) and meta["files"] == rows[s]["files"])
        src = archive.inputs(root, s, "answer", meta["backend"])
        body = abra.payload(
            cfg,
            schedule,
            meta["clear"],
            s.dataset,
            meta["backend"],
            {cid: (src, meta["files"])},
        )
        need(sha(body) == receipt["payload_sha256"])
        limits = {
            k: json.loads(body)[k]
            for k in ("concurrency", "samplesPerCase", "episodeTimeoutS", "deadlineS")
        }
        requests = [x["params"] for k, x in raw["wire"] if k == "abra.request"]
        entry = abra.entry(
            cfg, schedule, s.dataset, tools=abra.agentic(read(src / "task_spec.json"))
        )
        rid = a["identity"]["run"]
        profile = archive.profile_for(rid)
        agent = profile["agentConfig"]
        need(
            profile["image"] == cfg["image"]
            and agent["model"]["baseUrl"] == abra.provider(cfg)["baseUrl"]
        )
        (installed,) = [
            m for m in agent["harnessSettings"]["models"] if m["id"] == entry["id"]
        ]
        need(all(entry[k] == v for k, v in installed.items()))
        # AbraNext fingerprints JSON in the installed profile's key order.
        entry["samplingParams"] = installed["samplingParams"]
        run = abra.cli("status", rid, "--json")
        need(requests)
        for kind, request in raw["wire"]:
            if kind == "abra.request":
                check_params(request["params"], entry, request.get("output_limit"))
        replies = [x for k, x in raw["wire"] if k == "abra.response"]
        need(
            replies
            and all(
                x["provider"] == "moonshotai" and x["service_tier"] == "standard"
                for x in replies
            )
            if cfg["service"] == "kimi-k31-pro-infron"
            else bool(replies)
        )
        start = min(w[0] for w in raw["waits_ms"])
        end = raw["receipt"]["answer_finished_ms"]
        windows.append((start, end))
        item = dict(
            dataset=s.dataset,
            identity=a["identity"],
            params_sha256=sha(encoded(requests)),
            requests=len(requests),
            tools=len(raw["calls"]),
            platform_started=run["startedAt"],
            first_request_ms=start,
            answer_finished_ms=end,
            payload_sha256=receipt["payload_sha256"],
            limits=limits,
            prepared=receipt["prepared"],
            score_sha256=row["score_sha256"],
            thinking=entry["thinkingLevelMap"],
            providers=sorted(set(x.get("provider", "") for x in replies)),
            tiers=sorted(set(x.get("service_tier", "") for x in replies)),
        )
        if s.dataset == "aa":
            folder = archive.material(root, s) / s.path.name / "judge"
            replies = [read(p) for p in folder.glob("*.json") if p.stem.isdigit()]
            need(
                any(
                    r.get("model") == judge["model"] and r.get("finish") == "stop"
                    for r in replies
                )
            )
            ref = read(archive.material(root, s) / "reference.json")
            payload = adapter("aa")[0].judge_payload(ref, raw["answer"], judge["model"])
            item["judge_requests"] = [
                p.read_text() for p in sorted(folder.glob("*.request"))
            ]
            need(set(item["judge_requests"]) == {sha(encoded(payload))})
            item["judge_receipts"] = [
                dict(
                    model=r["model"],
                    finish=r["finish"],
                    wire_sha256=r["timing"]["wire_sha256"],
                )
                for r in replies
                if r.get("finish") == "stop"
            ]
            need(all(r["model"] == judge["model"] for r in item["judge_receipts"]))
        else:
            need(raw["calls"] and len(requests) > 1)
        evidence.append(item)
    concurrent = min(x[1] for x in windows) - max(
        round(
            datetime.fromisoformat(
                e["platform_started"].replace("Z", "+00:00")
            ).timestamp()
            * 1000
        )
        for e in evidence
    )
    overlap = min(x[1] for x in windows) - max(x[0] for x in windows)
    freeze(
        root / "checks/routes.json",
        dict(
            runtime_sha256=version["sha256"],
            source_sha256=sha(encoded(tree)),
            routes=routes,
            cli=read(Path(shutil.which("abra")).resolve().parents[1] / "package.json")[
                "version"
            ],
            node=subprocess.check_output(["node", "-v"], text=True).strip(),
            platform=cfg.get("platform_url", "https://eval-pre.simplexfoundry.com"),
            owner=cfg["owner"],
            commit=cfg["commit"],
            image=cfg["image"],
            examples=evidence,
            both_runs_started_before_first_answer_end_ms=concurrent,
            answer_window_overlap_ms=max(0, overlap),
        ),
    )
    need(concurrent > 0)
    export = read(root / "checks/export.json")
    source = read(root / "checks" / (export["sha256"] + "-source.json"))
    need(export["exported"] == source["verified"] == 2 and source["remote"])
    need((root / "retirement.json").is_file())
    probes = {
        str(p.relative_to(D / "checks")): read(p)
        for p in sorted((D / "checks").glob(prefix + "switch-kimi-*/**/result.json"))
    }
    freeze(
        D / "checks" / (prefix + "switch.json"),
        dict(
            batch=name,
            probes=probes,
            comparison=read(root / "checks/comparison.json"),
            routes=read(root / "checks/routes.json"),
            export_sha256=export["sha256"],
            verified=source["verified"],
            journals_sha256=source["journals_sha256"],
            retirement_sha256=sha((root / "retirement.json").read_bytes()),
        ),
    )


def offline():
    from unittest.mock import patch
    from benchmarks._llm_judge import judge_payload

    cfg = read(G / "configs/config.json")
    schedule = read(G / "configs/schedule.json")
    judge = schedule["judge"]
    ref = dict(
        template="{question} {target} {predicted_answer}", question="sum", answer="42"
    )

    def request():
        return judge_payload("aa", ref, "42", judge["model"])

    before = request()
    original = abra.entry(cfg, schedule, "aa")
    teacher = dict(
        cfg,
        model="offline-fixture",
        service="fixture",
        quota="fixture",
        thinking_map={"max": "high"},
    )
    with patch.object(
        abra, "provider", return_value=dict(models=[dict(id=teacher["model"])])
    ):
        after = abra.entry(teacher, schedule, "aa")
    need(
        original["id"] != after["id"]
        and original["thinkingLevelMap"] != after["thinkingLevelMap"]
    )
    need(
        before == request()
        and before["reasoning_effort"] == "minimal"
        and before["max_completion_tokens"] == 32768
        and before["temperature"] == 0
    )
    need(judge == read(G / "configs/schedule.json")["judge"])
    freeze(
        D / "checks/rejudge" / ("switch-" + sha(encoded(before)) + ".json"),
        dict(
            offline=True,
            judge_request_sha256=sha(encoded(before)),
            generation_changed=True,
            judge_unchanged=True,
            online="skipped_no_designated_gemini",
            paid_requests=0,
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        {"offline": offline, "probe": probe, "setup": setup, "verify": verify}[
            sys.argv[1]
        ](*sys.argv[2:])
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-6:]
            ],
        )
        sys.exit(1)
