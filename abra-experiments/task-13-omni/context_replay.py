"""Reconcile one compacted BrowseComp answer without another generation.

Use the main interpreter with -B. Run context_replay.py check, then recover,
finish.py omni-browsecomp-attachment, accept.py omni-browsecomp-attachment,
and finally context_replay.py certify. The last command never calls a model.
If the local runtime cache is absent, restore it with live.py summary on the same
batch first. The projection is specific to this forced-system Pi session and its pinned SDK.
The ordinary controller still isolates unexpected context changes by default.
"""

import base64, copy, gzip, hashlib, json, os, re, shlex, subprocess, sys, tarfile, traceback, urllib.request, zipfile
from pathlib import Path
from datetime import datetime
from unittest.mock import patch

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
R = D / "omni-browsecomp-attachment"
V = ROOT / ".private/task-13-omni"
W = ROOT.parent / ".codex/worktrees/task-13-omni/AbraNext"
runtime = json.loads((R / "runtime.json").read_bytes())
B = ROOT / (".task13-runtime-" + runtime["sha256"])
# Validate the runtime before importing it. Never edit the original ZIP or its manifest.
snapshot = D / runtime["snapshot"]
if hashlib.sha256(snapshot.read_bytes()).hexdigest() != runtime["sha256"]:
    raise ValueError("runtime digest")
with zipfile.ZipFile(snapshot) as z:
    for name in z.namelist():
        path = (B / name).resolve()
        if not path.is_relative_to(B) or path.read_bytes() != z.read(name):
            raise ValueError("runtime cache mismatch")
sys.path.insert(0, str(B))
from backends import abra, analysis_host as host
from backends.collect import visible
from core import archive, grade, ledger, trajectories, progress
from core.files import read, write, sha, freeze, encoded

need = abra.require
JS = r"""
import { createHash } from "node:crypto";
import { isDeepStrictEqual as eq } from "node:util";
const [dir] = process.argv.slice(1);
const ai = dir + "/node_modules/@earendil-works/pi-ai/dist";
const { buildSessionProjection } = await import(
  dir + "/dist/core/session-manager.js"
);
const { convertToLlm } = await import(dir + "/dist/core/messages.js");
const { AgentSession } = await import(dir + "/dist/core/agent-session.js");
const agent = {};
AgentSession.prototype._installAgentForcedPromptProjection.call({
  agent,
  _runSystemPromptOptions: { forceSystemPrompt: "\n" },
});
const { estimateContextTokens } = await import(ai + "/utils/estimate.js");
const { streamSimple } = await import(ai + "/api/openai-completions.js");
const hash = (x) =>
  createHash("sha256")
    .update(typeof x === "string" ? x : JSON.stringify(x))
    .digest("hex");
const fp = (o) =>
  Object.fromEntries(
    Object.entries(o)
      .filter(([, v]) => v !== undefined)
      .map(([k, v]) => [k, hash(v)]),
  );
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const rows = Buffer.concat(chunks)
  .toString("utf8")
  .trim()
  .split("\n")
  .map(JSON.parse);
const model = {
  id: "deepseek-v4.1-flash-1017",
  api: "openai-completions",
  provider: "spx-llm",
  baseUrl: "http://127.0.0.1:1/v1",
  input: ["text", "image"],
  reasoning: true,
  thinkingLevelMap: { max: "max" },
  compat: {
    supportsDeveloperRole: false,
    requiresReasoningContentOnAssistantMessages: true,
  },
  maxTokens: 262144,
  contextWindow: 1048576,
};
const output = [];
const assistants = rows.filter((r) => r.message?.role === "assistant");
for (const [i, row] of rows.entries()) {
  if (row.customType !== "abra.request") continue;
  const p = buildSessionProjection(rows.slice(1, i), row.parentId);
  const messages = convertToLlm(await agent.transformContext(p.messages));
  const ctx = { messages };
  const est = estimateContextTokens(ctx);
  let body;
  await streamSimple(model, ctx, {
    apiKey: "unused",
    reasoning: "max",
    onPayload: (x) => {
      body = x;
      throw Error("offline");
    },
    fetch: () => {
      throw Error("offline");
    },
  }).result();
  if (!body) throw Error("no payload");
  const { messages: wire, tools, ...params } = body;
  const context = {
    messages: wire.filter((m) =>
      ["system", "developer", "user"].includes(m.role),
    ),
    tools: tools ?? [],
  };
  const replay = wire
    .filter((m) => m.role === "assistant")
    .map((m) =>
      fp(
        Object.fromEntries(
          Object.entries(m).filter(([k]) =>
            [
              "reasoning_content",
              "reasoning",
              "reasoning_text",
              "reasoning_details",
            ].includes(k),
          ),
        ),
      ),
    );
  const origins = p.entries
    .filter(
      (e) =>
        e.sourceEntry.message?.role === "assistant" &&
        !["error", "aborted"].includes(e.sourceEntry.message.stopReason),
    )
    .map((e) => assistants.indexOf(e.sourceEntry) + 1);
  const expected = {
    context: hash(context),
    params: fp(params),
    tools: tools.length,
    replay,
  };
  if (!eq(expected, row.data)) throw Error("request fingerprint mismatch");
  output.push({
    turn: output.length + 1,
    estimate: est,
    cap: params.max_completion_tokens,
    origins,
    expected,
  });
}
process.stdout.write(JSON.stringify(output));
"""


def sdk(commit):
    def git(path):
        return subprocess.check_output(["git", "show", commit + ":" + path], cwd=W)

    lock = git("package-lock.json")
    packages = json.loads(lock)["packages"]
    prefix = "node_modules/@earendil-works/pi-coding-agent"
    result = dict(
        lock=sha(lock),
        extension={
            p: sha(git("packages/pi/abra-core/general/" + p))
            for p in ["request-audit.ts", "session.ts"]
        },
    )
    for key in [prefix, prefix + "/node_modules/@earendil-works/pi-ai"]:
        pkg = packages[key]
        need(pkg["version"] == "1.0.0")
        # The nested lock gives the exact version but omits integrity.
        integrity = pkg.get(
            "integrity",
            "sha512-3/W1vdDaVtpeMd23ElvJC12HLA5yS/BGqqcXF+0SK082dN7cbgNcCwguTBRBC258Ke8SzSvUW1B75iAf8w8IxA==",
        )
        digest = base64.b64decode(integrity.removeprefix("sha512-")).hex()
        path = (
            Path.home()
            / ".npm/_cacache/content-v2/sha512"
            / digest[:2]
            / digest[2:4]
            / digest[4:]
        )
        if not path.exists():
            path = V / ("pi-ai.tgz" if key != prefix else "pi-agent.tgz")
            if not path.exists():
                with urllib.request.urlopen(pkg["resolved"], timeout=60) as response:
                    write(path, response.read())
        need(hashlib.sha512(path.read_bytes()).hexdigest() == digest)
        files = {}
        with tarfile.open(path) as tar:
            for member in tar:
                rel = member.name.removeprefix("package/")
                if (
                    not member.isfile()
                    or not rel.startswith("dist/")
                    or not rel.endswith(".js")
                    or rel.startswith("dist/bundle/")
                ):
                    continue
                content = tar.extractfile(member).read()
                need(content == (W / key / rel).read_bytes())
                files[rel] = sha(content)
        need(files)
        result[key] = dict(
            integrity=integrity, files=len(files), sha256=sha(encoded(files))
        )
    return W / prefix, result


def source(cfg, t, session, layout):
    root = Path(host.sessions(cfg)) / t["session"]
    base = root if layout == "session" else root / ".attempts" / t["execution"]

    def get(p, digest):
        raw = gzip.decompress(host.ssh("gzip -c -- " + shlex.quote(str(p))))
        need(sha(raw) == digest)
        return raw

    journal = get(base / "state" / session["id"], session["sha256"])
    events = []
    for name, digest in t["events"].items():
        data = get(root / ".puck/journal" / name, digest)
        events.extend(
            x["event"]
            for x in map(json.loads, data.splitlines())
            if x["event"].get("runId") == t["task"]
        )
    return journal, events


def terminal(a, rows, events, item):
    # A stale context overflow surfaced as the case failure after Pi recovered.
    # Require an exact error match and a later, uniquely finished assistant entry.
    msgs = [r for r in rows if r.get("message", {}).get("role") == "assistant"]
    need(
        len(msgs) == 26
        and [i for i, m in enumerate(msgs) if m["message"]["stopReason"] == "error"]
        == [13]
    )
    error = msgs[13]["message"]["errorMessage"]
    need(
        re.findall(r"\d{3,}", error)
        == ["400", "1048576", "1049716", "862488", "187228", "400"]
    )
    need(
        item["state"] == "failed"
        and error in item["error"]
        and "context" in error.lower()
    )
    need(
        [e["type"] for e in events] == ["run.started", "run.failed"]
        and error in events[-1]["data"]["message"]
    )
    (compact,) = [r for r in rows if r["type"] == "compaction"]
    last = msgs[-1]
    need(
        msgs[13]["timestamp"] < compact["timestamp"] < last["timestamp"]
        and last["message"]["stopReason"] == "stop"
    )
    need(
        [i for i, r in enumerate(msgs) if r["message"]["stopReason"] == "stop"] == [25]
    )
    need(
        any(
            x.get("customType") == "acp_assistant_message"
            and x["data"]["entryId"] == last["id"]
            for x in rows
        )
    )
    need(
        visible(last["message"]) == a["answer"]
        and a["answer"].strip()
        and not a["ready_matches"]
        and not a["stops"]
    )
    r = a["receipt"]
    ms = lambda value: round(
        datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000
    )
    need(ms(last["timestamp"]) <= r["answer_finished_ms"] <= ms(events[-1]["time"]))
    need(
        r["status"] == "finished"
        and r["stop_reason"] == "stop"
        and r["steps"] == len(msgs)
    )
    need(r["quiesced"] and r["export_ok"] and r["archive_verified"] and r["kill_ok"])
    need(
        not any(
            r[k] for k in ("budget_exhausted", "step_limit_reached", "oom_observed")
        )
    )
    need(
        a["wire"][-1][0] == "abra.response"
        and a["wire"][-1][1]["finish_reason"] == "stop"
    )
    return dict(
        overflow_turn=14,
        prompt_tokens=862488,
        requested=187228,
        window=1048576,
        overflow=1140,
        compacted=compact["timestamp"],
        final=last["timestamp"],
        finished_ms=r["answer_finished_ms"],
        failed=events[-1]["time"],
        failure_sha256=sha(error.encode()),
        answer_sha256=sha(a["answer"].encode()),
        ready_event=False,
        case_state=item["state"],
    )


def projections(wire, turns):
    # Bind every request to the original response fingerprints Pi retained.
    # Keep all observed HTTP statuses, including the absence of a header on turn 14.
    groups = []
    for kind, data in wire:
        if kind == "abra.request":
            groups.append([])
        groups[-1].append((kind, data))
    need(len(groups) == len(turns) == 26)
    history = []
    http = []
    for i, (group, turn) in enumerate(zip(groups, turns, strict=True), 1):
        need(
            [k for k, _ in group]
            == (
                ["abra.request", "abra.response"]
                if i == 14
                else ["abra.request", "abra.http", "abra.response"]
            )
        )
        request = group[0][1]
        need(request == turn["expected"] and i == turn["turn"])
        cap = min(262144, max(1, 1048576 - 4096 - turn["estimate"]["tokens"]))
        need(turn["cap"] == cap and cap == {13: 234508, 14: 187228}.get(i, 262144))
        ids = turn["origins"]
        need(ids == sorted(set(ids)) and all(1 <= k < i for k in ids))
        need(ids == (list(range(1, i)) if i <= 14 else [13, *range(15, i)]))
        retained = [history[k - 1] for k in ids]
        need(request["replay"] == [r["reasoning"] for _, r in retained])
        yield cap, http + retained + group
        http.extend(x for x in group if x[0] == "abra.http")
        history.append(group[-1])


def reject_mutations(wire, turns):
    for i, key, value in [(12, "params", {}), (14, "replay", []), (14, "context", "")]:
        changed = copy.deepcopy(wire)
        [x for k, x in changed if k == "abra.request"][i][key] = value
        try:
            list(projections(changed, turns))
        except ValueError:
            continue
        raise ValueError("altered request accepted")


def run(recover):
    rows = ledger.manifest(R, B, historical=True)
    (s,) = rows
    need(s.dataset == "browsecomp")
    m = read(R / "manifest.json")
    need(ledger.snapshot(B, [B / k for k in m["versions"]]) == m["versions"])
    cfg = read(R / "config.json")
    schedule = read(R / "schedule.json")
    (folder,) = (R / "runs").iterdir()
    rec = read(folder / "receipt.json")
    (cid,) = rec["ids"]
    proof = read(folder / (cid + ".archive.json"))
    need(
        rec["kind"] == "answer"
        and rec["run_id"] == folder.name == proof["identity"]["run"]
    )
    need(folder.name == "379be683-44fb-4cca-b3c7-aaba3f8dee8f")
    status = abra.cli("status", folder.name, "--json")
    need(status["status"] == "COMPLETED" and (folder / "settled.json").exists())
    (item,) = status["result"]
    need(
        item["id"] == cid
        and item["sessionId"] == proof["identity"]["session"]
        and item["taskId"] == proof["identity"]["task"]
    )
    need(
        rec["inputs"][cid]["sample"] == vars(s)
        and rec["inputs"][cid]["files"] == rows[s]["files"]
    )
    src = archive.material(R, s) / "inputs"
    for name, digest in rows[s]["files"].items():
        need(sha((src / name).read_bytes()) == digest)
    spec = read(src / "task_spec.json")
    need(
        (src / "system_prompt.md").read_bytes() == b"\n"
        and not spec["tools"]
        and not spec["enable_subagent"]
    )
    need(archive.capture(R, rec, item) == proof)
    a, _ = grade.original(R, s, proof, "answer")
    t = trajectories.load(archive.material(R, s).parents[1], a["trajectory"])
    (session,) = t["sessions"]
    need(t["session"] == item["sessionId"] and t["task"] == item["taskId"])
    journal, events = source(cfg, t, session, a["layout"])
    entries = list(map(json.loads, journal.splitlines()))
    need(
        a["wire"]
        == [
            [r["customType"], r["data"]]
            for r in entries
            if r.get("customType") in ("abra.request", "abra.http", "abra.response")
        ]
    )
    evidence = terminal(a, entries, events, item)
    package, lock = sdk(cfg["commit"])
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", JS, package],
        input=journal,
        capture_output=True,
        timeout=120,
        env={"PATH": os.environ["PATH"], "HOME": str(V)},
    )
    need(proc.returncode == 0)
    turns = json.loads(proc.stdout)
    views = list(projections(a["wire"], turns))
    reject_mutations(a["wire"], turns)
    original = archive.audit

    def projected(raw, spec, inputs, profile, model, *args):
        need(
            raw == a
            and model["id"] == "deepseek-v4.1-flash-1017"
            and model["maxTokens"] == 262144
            and model["contextWindow"] == 1048576
        )
        need(
            model["thinkingLevelMap"] == {"max": "max"}
            and model["compat"]["requiresReasoningContentOnAssistantMessages"]
        )
        for cap, view in views:
            original(
                dict(raw, wire=view),
                spec,
                inputs,
                profile,
                dict(model, maxTokens=cap),
                *args,
            )

    with (
        patch.object(archive, "audit", projected),
        patch.object(archive, "record_answer") as answer,
        patch.object(archive, "freeze") as validated,
    ):
        archive.validate(R, rec, item, proof)
        answer.assert_called_once_with(R, s, proof["identity"], proof, "stop")
        validated.assert_called_once_with(folder / (cid + ".validated.json"), proof)
    checks = R / "checks"
    incident = R / "quarantine" / s.path / "incident.json"
    backup = checks / "original-quarantine.json"
    saved = incident if incident.exists() else backup
    need(
        read(saved)["sample"] == vars(s) and read(saved)["incident"]["stage"] == "audit"
    )
    evidence.update(
        identity=proof["identity"],
        commit=cfg["commit"],
        image=cfg["image"],
        runtime=runtime["sha256"],
        archive_sha256=proof["archive_sha256"],
        journal_sha256=session["sha256"],
        events=t["events"],
        sdk=lock,
        negative_controls=["params", "replay", "context"],
        turns=[
            dict(
                {k: v for k, v in x.items() if k != "expected"},
                request_sha256=sha(encoded(x["expected"])),
            )
            for x in turns
        ],
        quarantine_sha256=sha(saved.read_bytes()),
    )
    freeze(checks / "context-replay.json", evidence)
    print("verified", len(views), flush=True)
    if not recover:
        return
    # Preserve the original isolation and reports before moving the incident out
    # of the live quarantine. A restart may finish the same answer but cannot submit.
    write(backup, saved.read_bytes())
    if incident.exists():
        for name in [
            "report.json",
            "report-samples.json",
            "status.json",
            "checkpoint.json",
        ]:
            write(checks / "before-recovery" / name, (R / name).read_bytes())
    with patch.object(archive, "audit", projected):
        archive.validate(R, rec, item, proof)
    if incident.exists():
        incident.rename(checks / "resolved-incident.json")
    # The frozen native exporter excludes the entire quarantine directory.
    if incident.parent.exists():
        need((checks / "resolved-incident.json").read_bytes() == backup.read_bytes())
        incident.parent.rmdir()
    if not (R / s.path / "score.json").exists():
        need(not grade.quota(schedule["judge"]).paused())

        def checked_stop(raw):
            need(
                raw == a
                and terminal(raw, entries, events, item)["answer_sha256"]
                == evidence["answer_sha256"]
            )
            return None

        with patch.object(grade, "stop", checked_stop):
            grade.grade(R, s, rows[s])
    journal = progress.Journal(R, cfg)
    if s not in journal.scores:
        journal.recover_scores([(R / s.path / "score.json", s)])
    journal.checkpoint()
    need(s in journal.scores and not journal.quarantine)
    if not (R / "retirement.json").exists():
        from core import controller

        with patch.object(
            abra, "send", side_effect=AssertionError("no new submission")
        ) as send:
            controller.run(R)
            send.assert_not_called()
    print("scored", read(R / s.path / "score.json")["result"]["score"])


def certify():
    from benchmarks import adapter

    (s,) = ledger.manifest(R, B)
    checks = R / "checks"
    evidence = read(checks / "context-replay.json")
    x = read(checks / "export.json")
    source_proof = read(checks / (x["sha256"] + "-source.json"))
    need(
        source_proof["remote"]
        and source_proof["verified"] == x["exported"] == x["planned"] == 1
    )
    need(read(R / "retirement.json")["readback"])
    need(
        sha((checks / "resolved-incident.json").read_bytes())
        == evidence["quarantine_sha256"]
    )
    folder = archive.material(R, s)
    path = folder.parents[1] / "exports" / x["file"]
    need(sha(path.read_bytes()) == x["sha256"] and not path.stat().st_mode & 0o077)
    with gzip.open(path) as f:
        (row,) = map(json.loads, f)
    need(row == trajectories.scored(R, s) and row["identity"] == evidence["identity"])
    proof = read(R / s.path / "answer.json")["artifacts"]
    raw, _ = grade.original(R, s, proof, "answer")
    t = row["trajectory"]
    (session,) = t["sessions"]
    journal, events = source(read(R / "config.json"), t, session, raw["layout"])
    entries = list(map(json.loads, journal.splitlines()))
    contexts = [
        dict(at=r["timestamp"], **r["data"])
        for r in entries
        if r.get("customType") == "abra.context"
    ]
    need(contexts == row["contexts"] and len(contexts) == 2)
    originals = [
        r["message"]
        for r in entries
        if r.get("message", {}).get("role") in ("user", "assistant", "toolResult")
    ]
    for a, b in zip(originals, row["messages"], strict=True):
        need(a["role"] == b["role"] and a["content"] == b["content"])
    need(sha(visible(originals[-1]).encode()) == evidence["answer_sha256"])
    # Explicitly reject a substituted answer and unrelated platform failure.
    status = abra.cli("status", evidence["identity"]["run"], "--json")
    (item,) = status["result"]
    for changed, case in [
        (dict(raw, answer=raw["answer"] + "!"), item),
        (raw, dict(item, error="unrelated")),
    ]:
        try:
            terminal(changed, entries, events, case)
        except ValueError:
            continue
        raise ValueError("invalid terminal evidence accepted")
    mod = adapter(s.dataset)[0]
    model = read(R / "schedule.json")["judge"]["model"]
    request = mod.judge_payload(read(folder / "reference.json"), raw["answer"], model)
    judge = folder / s.path.name / "judge"
    (reply,) = [read(p) for p in judge.glob("*.json") if p.stem.isdigit()]
    need(
        reply["model"] == model
        and reply["finish"] == "stop"
        and mod.verdict(reply["content"]) == row["result"]
    )
    digest = sha(encoded(request))
    need(
        (judge / "0.request").read_text() == digest == reply["timing"]["logical_sha256"]
    )
    freeze(
        D / "checks/context-replay.json",
        dict(
            **evidence,
            batch=R.name,
            run_status=status["status"],
            source=source_proof,
            export_sha256=x["sha256"],
            native_clean=row["clean"],
            intermediate_error=True,
            context_hashes=[c["hash"] for c in contexts],
            result=row["result"],
            judge_model=model,
            judge_request_sha256=digest,
            terminal_negative_controls=["substituted_answer", "unrelated_failure"],
            retirement=read(R / "retirement.json"),
        ),
    )
    print("verified source, export, judge and retirement")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        need(sys.argv[1:] in (["check"], ["recover"], ["certify"]))
        with ledger.locked(R):
            run(sys.argv[1] == "recover")
            if sys.argv[1] == "certify":
                certify()
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-6:]
            ],
        )
        sys.exit(1)
