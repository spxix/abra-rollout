"""Locate feedback, test and submission decisions without exporting messages or file names."""

import io
import json
import re
from collections import Counter, defaultdict
from functools import partial
from statistics import median

from behavior import callspec, digest, need, visible
from execution import FAIL, GIT, PASS, TESTFILE, commit_flag
from traces import load, paired, thoughts

CAP = 400_000
LANES = ("genv1", "kd", "genbio")
SOURCE = re.compile(
    r"(?i)\.(?:pyi?|[cm]?[jt]sx?|go|rs|c|h|cc|hh|[hc]pp|cs|java|kt|kts|scala|"
    r"rb|swift|php|vue|svelte|exs?|sh|dart|m|mm|lua|hs|ml|sql|tsx?|r)$"
)
PATH = re.compile(r"[\w./+-]+\.\w{1,8}\b")
NEG = re.compile(
    r"(?i)could not find the exact text|found \d+ occurrences|not unique|"
    r"command exited with code [1-9]|invalid (?:tool )?arguments|must match exactly"
)


def basename_hash(path):
    return digest(path.rsplit("/", 1)[-1].encode())


def steps_profile(steps, submitted=()):
    """A shallow command recognizer. Do not claim that an attempt changed the file."""
    marks = defaultdict(set)
    per_turn = defaultdict(Counter)
    rows = []
    commands = {}
    tallies = []
    for index, (t, name, args, reply, error) in enumerate(steps, 1):
        tags = set(callspec(name, args))
        cmd = str(args.get("command", ""))
        direct = "edit" in tags
        writing = direct or "rewrite" in tags
        where = str(args.get("path", ""))
        kinds = set()
        if writing:
            kinds.add("write")
            if error is False:
                kinds.add("no_error")
            if not NEG.search(reply):
                kinds.add("no_failure_text")
            paths = [where] if direct else PATH.findall(cmd)
            for path in paths:
                if not path:
                    continue
                if TESTFILE.search(path):
                    kinds.add("test_edit")
                elif SOURCE.search(path) and not path.startswith(
                    ("/tmp/", "/var/tmp/")
                ):
                    kinds.add("impl")
                    if direct:
                        kinds.add("direct_impl")
                    if error is False and basename_hash(path) in submitted:
                        kinds.add("in_patch")
            if error:
                kinds.add("write_error")
        if "test" in tags:
            kinds.add("test")
            if FAIL.search(reply):
                kinds.add("red")
            elif PASS.search(reply) and not re.search(r"(?i)\b0 passed\b", reply):
                kinds.add("green")
            # A nonzero test tally is narrower than encountering the word "failed".
            # Keep only a trajectory-local equality class, never the command.
            if re.search(r"(?i)\b[1-9]\d* failed\b", reply):
                status = "failed"
            elif re.search(r"(?i)\b[1-9]\d* errors?\b", reply):
                status = "error"
            elif "red" not in kinds and re.search(r"(?i)\b[1-9]\d* passed\b", reply):
                status = "passed"
            else:
                status = None
            if cmd and status:
                ident = commands.setdefault(cmd, len(commands))
                tallies.append((t, ident, status, bool(re.search(r"\bpytest\b", cmd))))
        if "read" in tags:
            kinds.add("read")
        if GIT.search(cmd):
            kinds.add("commit")
        for kind in sorted(kinds):
            marks[kind].add(t)
        per_turn[t].update(["calls", *sorted(kinds)])
        rows.append((t, sorted(kinds)))
    # A green test here is local evidence only. Parallel writes and failures are ambiguous.
    first = min(marks["write"], default=None)
    if first:
        green = sorted(
            t for t in marks["green"] - marks["write"] - marks["red"] if t > first
        )
        if green:
            marks["local_green"].add(green[0])
    return {
        "marks": {k: sorted(v) for k, v in marks.items() if v},
        "counts": dict(per_turn),
        "events": rows,
        "tallies": tallies,
    }


def teacher_record(row):
    from delivery import inspected, rendered

    steps = inspected(row, calls_only=True)
    messages = json.loads(row["messages"])
    seq, spans, _charges, errors, outside = rendered(messages, json.loads(row["tools"]))
    need(not errors and not outside)
    return dict(spans=spans, full=len(seq), **steps_profile(steps))


def run(payload):
    cfg, raw = payload.split(b"\n", 1)
    cfg = json.loads(cfg)
    if cfg["source"] == "training":
        import pyarrow.parquet as pq

        need(digest(raw) == cfg["hash"])
        out = {}
        with pq.ParquetFile(io.BytesIO(raw), page_checksum_verification=True) as src:
            for batch in src.iter_batches(batch_size=8, use_threads=False):
                for row in batch.to_pylist():
                    if row["dataset"] == "SWE-rebench":
                        need(row["id"] not in out)
                        out[row["id"]] = teacher_record(row)
        return out
    if cfg["source"] == "selection":
        return [prescreen(row) for row in json.loads(raw)]
    need(cfg["source"] == "evaluation")
    return evaluate(*json.loads(raw))


def teacher_driver():
    import sys

    from evidence import CACHE, DELIVERY, REPO, now, read, save
    from remote import process

    source = REPO / "abra-experiments/task-16-general-rollout"
    sys.path.insert(0, str(source))
    import export_parquet as ex

    _, parts = ex.inputs()
    release = read(source / "checks/2026-12-16-v1.json")
    need(ex.FINAL == DELIVERY and release["manifest_sha256"] == ex.PIN)
    ex.protected(DELIVERY, 0o700)
    out = {}
    for n, item in enumerate(release["files"], 1):
        name = item["name"]
        path = DELIVERY / name
        ex.protected(path, 0o600)
        blob = path.read_bytes()
        need(digest(blob) == item["sha256"] and len(blob) == item["bytes"])
        cfg = {"source": "training", "hash": item["sha256"]}
        group = process("phases", json.dumps(cfg).encode() + b"\n" + blob)
        ref = {
            r["projection_sha256"]: r
            for r in parts[name]
            if ex.NAMES[r["item"]] == "SWE-rebench"
        }
        need(group.keys() == ref.keys() and not (group.keys() & out.keys()))
        for k, r in group.items():
            r["k3"] = [hi - lo for lo, hi in ref[k]["spans"]]
            need(sum(r["k3"]) == ref[k]["k3"]["supervision_tokens"])
        out.update(group)
        print(now(), "SWE", n, len(out), flush=True)
    need(len(out) == 344)
    save(CACHE / "probes/phases_train.json", out)


def compression(events, assistants, steps):
    """Trace visibility after each cut, including replayed assistant content and tools."""
    idx = {ev["id"]: i for i, ev in enumerate(events) if ev.get("id")}
    commits = [
        t for t, name, args, *_ in steps if GIT.search(str(args.get("command", "")))
    ]
    mention = [
        i
        for i, a in enumerate(assistants, 1)
        if commit_flag(thoughts(a) + " " + visible(a))
    ]
    out = []
    n = 0
    for j, e in enumerate(events):
        if e.get("message", {}).get("role") == "assistant":
            n += 1
        if e["type"] != "compaction":
            continue
        low = idx[e["firstKeptEntryId"]]
        context = next(
            (
                ev["data"]
                for ev in events[j + 1 :]
                if ev.get("customType") == "abra.context"
            ),
            None,
        )
        request = next(
            (
                ev["data"]
                for ev in events[j + 1 :]
                if ev.get("customType") == "abra.request"
            ),
            None,
        )
        if not request:
            # A cut may follow the last answer, or produce a local zero-token
            # length stop before another provider request can be made.
            need(
                n == len(assistants)
                or (
                    n + 1 == len(assistants)
                    and not thoughts(assistants[-1])
                    and not visible(assistants[-1])
                    and not (assistants[-1].get("usage") or {}).get("output")
                )
            )
            continue
        need(context and context["hash"] == request["context"])
        raw = [ev["message"] for ev in events[low:j] if ev.get("message")]
        replay = [m for m in raw if m["role"] == "assistant"]
        need(len(replay) == len(request["replay"]))
        for m, marker in zip(replay, request["replay"], strict=True):
            need(marker.get("reasoning_content") == digest(thoughts(m).encode()))
        cues = [visible(m) for m in context["messages"]]
        summary = e["summary"]
        obligation = r"(?i)\bcommit\s+when\s+done\b"
        hit = lambda vals: any(commit_flag(t) for t in vals)
        args = [
            json.dumps(c.get("arguments", {}), ensure_ascii=False)
            for m in replay
            for c in m.get("content", [])
            if c.get("type") == "toolCall"
        ]
        hist = [thoughts(m) + " " + visible(m) for m in replay]
        tool = [visible(m) for m in raw if m["role"] == "toolResult"]
        out.append(
            {
                "at": n,
                "first": n + 1 - len(replay),
                "before": any(t <= n for t in mention),
                "already": any(t <= n for t in commits),
                "remaining": len(assistants) - n,
                "post_mention": next((t for t in mention if t > n), None),
                "post_commit": next((t for t in commits if t > n), None),
                "context": hit(cues),
                "summary": commit_flag(summary),
                "context_exact": any(re.search(obligation, s) for s in cues),
                "summary_exact": bool(re.search(obligation, summary)),
                "assistant": hit(hist),
                "tools": hit(tool),
                "arguments": hit(args),
                "in_context": hit(cues + hist + tool + args),
                "summary_length": len(summary),
            }
        )
    return out


def evaluate(root, obj):
    out = {}
    for k, pair in obj.items():
        out[k] = {}
        for l, [r, submitted] in pair.items():
            e, ms, a = load(root, r)
            steps = paired(ms)
            need(len(steps) == r["calls"] and r["unit"] == "deepswe")
            out[k][l] = dict(
                archive=r["archive"],
                cuts=compression(e, a, steps),
                **steps_profile(steps, submitted),
            )
    return out


def patch_summary(data):
    """Partition the archived commit, including new files; count changed lines without diff headers."""
    from rubrics import patch_size

    summary = Counter()
    names = set()
    for part in re.split(rb"(?m)^diff --git ", data)[1:]:
        h, *body = part.splitlines()
        path = h.split(b" b/")[-1].decode(errors="ignore")
        test = TESTFILE.search(path) is not None
        name = "test" if test else "src"
        if not test and SOURCE.search(path):
            names.add(basename_hash(path))
        new = any(line.startswith(b"new file mode ") for line in body)
        label = ("new_" if new else "old_") + name
        summary[label + "_files"] += 1
        for line in body:
            if line.startswith(b"+") and not line.startswith(b"+++"):
                summary[label + "_plus"] += 1
            if line.startswith(b"-") and not line.startswith(b"---"):
                summary[label + "_minus"] += 1
    for key, val in patch_size(data).items():
        if key != "test_removed_check":
            need(val == summary["new_" + key] + summary["old_" + key])
    return sorted(names), summary


def eval_driver():
    from evidence import (
        CACHE,
        HOST_ROOT,
        archive,
        by_lane,
        folder,
        now,
        read,
        sample_key,
        samples,
        save,
    )
    from remote import process

    data = by_lane(LANES)
    roots = {l: folder(l) for l in LANES}
    patches = {}
    pool = {}
    for s in samples():
        if s.dataset != "deepswe":
            continue
        k = sample_key(s)
        patches[k] = {}
        pool[k] = {}
        for l in LANES:
            row = data[l][k]
            root = roots[l][s]
            proof = read(root / s.path / "answer.json")
            need(
                proof["identity"] == row["identity"]
                and row["archive"] == proof["artifacts"]["archive_sha256"]
            )
            path = (
                archive.packet(root, s, "answer")
                / row["identity"]["run"]
                / "files/model.patch"
            )
            if path.is_file():
                raw = path.read_bytes()
                need(digest(raw) == proof["artifacts"]["files"]["model.patch"])
                names, patches[k][l] = patch_summary(raw)
            else:
                need(row["label"] in ("length", "timeout", "empty_patch"))
                names = []
                patches[k][l] = {}
            pool[k][l] = [row, names]
    out = {}
    for start in range(0, len(pool), 20):
        batch = {k: pool[k] for k in list(pool)[start : start + 20]}
        payload = b'{"source":"evaluation"}\n' + json.dumps([HOST_ROOT, batch]).encode()
        result = process("phases", payload, tokenize=False)
        need(batch.keys() == result.keys())
        for k, pair in result.items():
            for l, sub in pair.items():
                sub["patch"] = patches[k][l]
        out.update(result)
        print(now(), "DeepSWE", len(out), flush=True)
    need(len(out) == 113)
    save(CACHE / "probes/phases_eval.json", out)


def split_metric(turns, at):
    """An agent first observes external feedback *after* producing turn at."""
    need(1 <= at <= len(turns) and all(v >= 0 for v in turns))
    segments = [turns[: at - 1], turns[at - 1 : at], turns[at:]]
    return list(map(sum, segments))


def mid(seq):
    rows = list(seq)
    return median(rows) if rows else None


def weights(row, cap=CAP):
    spans = row["spans"]

    def through(start, end):
        return max(0, min(end, cap) - start)

    values = defaultdict(list)
    for i, (lo, mi, hi) in enumerate(spans):
        need(0 <= lo <= mi <= hi - 2)
        values["target"].append(through(lo, hi))
        values["thought"].append(through(lo, mi))
        values["tool"].append(through(mi + 1, hi - 1) if i < len(spans) - 1 else 0)
        values["answer"].append(through(mi + 1, hi - 1) if i == len(spans) - 1 else 0)
        values["boundary"].append(through(mi, mi + 1) + through(hi - 1, hi))
        need(
            values["target"][-1]
            == sum(values[k][-1] for k in ("thought", "tool", "answer", "boundary"))
        )
    return dict(values, k3=row["k3"])


def check_anchors(obj, ref):
    anchors = obj["marks"]
    for name, key in (("first_change", "write"), ("local_pass", "local_green")):
        anchor = ref[name]
        first = (anchors.get(key) or [None])[0]
        need((anchor["turn"] if anchor else None) == first)
    need(ref["n"] == len(obj["events"]))


def train_summary(data, corpus, reference):
    source = {r["key"]: r for r in corpus if r["dataset"] == "SWE-rebench"}
    need(source.keys() == data.keys() == reference.keys() and len(source) == 344)
    exceeding = [r for r in corpus if r["full"] > CAP]
    need(len(exceeding) == 1 and exceeding[0]["key"] in source)
    loss_only = exceeding[0]
    for k, m in data.items():
        r = source[k]
        check_anchors(m, reference[k])
        need(
            digest(json.dumps(m["spans"], separators=(",", ":")).encode())
            == r["spans_sha256"]
        )
        need(len(m["spans"]) == len(m["k3"]) == r["turns"])
        need(m["full"] == r["full"] == m["spans"][-1][-1])
        m["values"] = weights(m)
        old = weights(m, m["full"])
        for field, key in (
            ("target", "loss"),
            ("thought", "reasoning"),
            ("k3", "k3_loss"),
            ("answer", "final_text"),
        ):
            need(sum(old[field]) == r[key])
        if r["full"] > CAP:
            lost = {key: sum(old[key]) - sum(v) for key, v in m["values"].items()}
            need(lost["target"] == r["cuts"][str(CAP)][0])
            tail = {
                "dataset": r["dataset"],
                "k3": r["k3_len"],
                "full": r["full"],
                "lost": lost,
                "turns": r["turns"],
                "last_two": m["spans"][-2:],
                "kept_endpoints": sum(hi <= CAP for lo, mi, hi in m["spans"]),
                "initial": sum(x["loss"] for x in corpus),
                "retained": sum(x["loss"] for x in corpus) - lost["target"],
            }
    need(tail["full"] == loss_only["full"])
    result = {"truncation": tail}
    for anchor in ("write", "direct_impl", "impl", "no_failure_text", "local_green"):
        chosen = [m for m in data.values() if m["marks"].get(anchor)]
        group = {"n": len(chosen)}
        for name in ("thought", "target", "k3", "tool", "answer", "boundary"):
            parts = [
                split_metric(m["values"][name], m["marks"][anchor][0]) for m in chosen
            ]
            mass = [sum(a) for a in zip(*parts, strict=True)]
            group[name] = {
                "mass": mass,
                "median": [median(a) for a in zip(*parts, strict=True)],
                "median_share": [
                    mid(p[j] / sum(p) for p in parts if sum(p)) for j in range(3)
                ],
                "majority_before": sum(p[0] > sum(p) / 2 for p in parts),
                "majority_after": sum(p[2] > sum(p) / 2 for p in parts),
            }
        result[anchor] = group
    return result


def prescreen(row):
    """Recover exposure before filtering on exactly the teacher's archived attempts."""
    import reader
    from behavior import tokenize
    from traces import boxed

    src = row["source"]
    records, _ = reader.source_rows(src)
    msgs, tools, tr = reader.project(records)
    need(reader.fingerprint([msgs, tools]) == row["projection"])
    steps = paired(
        [
            e["message"]
            for e in records
            if e.get("message", {}).get("role") in ("assistant", "toolResult")
        ]
    )
    ans = [m for m in msgs if m["role"] == "assistant"]
    need(len(ans) == len(row["k3"]) and tr["turns"] == len(ans))
    original = row["k3"]
    result = {k: row[k] for k in ("item", "stage", "end", "projection")}
    result.update(k3=sum(original), turns=len(ans), calls=len(steps))
    if row["item"] == "swe_rebench":
        labels = steps_profile(steps)["marks"]
        for anchor in ("write", "impl", "local_green"):
            if labels.get(anchor):
                t = labels[anchor][0]
                result[anchor] = {
                    "at": t,
                    "mass": split_metric(original, t),
                    "calls": sum(s[0] > t for s in steps),
                }
    else:
        need(not steps and len(ans) == 1)
        s = ans[0]["reasoning_content"]
        t = ans[0]["content"]
        result.update(
            thought=len(tokenize(s)),
            answer=bool(t.strip()),
            box=any(v[v.index("{") + 1 : -1].strip(" .…\n") for pos, v in boxed(s)),
            final_box=any(
                v[v.index("{") + 1 : -1].strip(" .…\n") for pos, v in boxed(t)
            ),
        )
    return result


def prescreen_batches(*, smoke=False):
    import sys

    from evidence import HOST_ROOT, REPO, encoded, read
    from selection import SEAL

    sys.path.insert(0, str(REPO / "abra-experiments/task-16-general-rollout"))
    import retention as rt

    batches = rt.batches
    last = batches.root_for(5)
    mapping = batches.accepted(5)
    mapping[last.name] = batches.series.contribution(last)
    raw = (last / "checks/retention.json").read_bytes()
    need(digest(raw) == SEAL)
    seal = json.loads(raw)
    for n, p in enumerate(
        batches.HISTORY + [batches.root_for(i) for i in range(1, 6)], 1
    ):
        info = mapping[p.name]
        path = p / "post-rollout" / info["screen"] / "decisions.json"
        checks = (
            p.parent / "checks/whole-v1"
            if p.parent == batches.series.OLD
            else p / "checks"
        )
        delivery = (checks / "delivery.json").read_bytes()
        need(digest(delivery) == info["delivery"])
        raw = path.read_bytes()
        need(digest(raw) == json.loads(delivery)["screen"]["decisions_sha256"])
        votes = {v["sample_sha256"]: v for v in json.loads(raw)}
        observed = []
        selection = []
        for batch, s, r in rt.ordered_rows(p, info):
            label = rt.observation(r, votes.pop(r["sample_sha256"], None))
            observed.append(label)
            if r["item"] not in ("swe_rebench", "deepmath", "science_open"):
                continue
            if smoke and any(
                o["item"] == r["item"] and o["stage"] == label[2] for o in selection
            ):
                continue
            a = read(batch / s.path / "answer.json")
            src = a["artifacts"]["source"]
            need(a["identity"] == r["identity"] and r["archive_verified"])
            need(
                r["teacher"]["model"] == "google/gemini-4-carbon"
                and digest(encoded(src)) == r["source_sha256"]
            )
            need(src["path"].startswith(HOST_ROOT + "/") and ".." not in src["path"])
            spans = [hi - lo for lo, hi in r["spans"]]
            need(sum(spans) == r["k3"]["supervision_tokens"])
            selection.append(
                {
                    "item": r["item"],
                    "stage": label[2],
                    "projection": r["projection_sha256"],
                    "k3": spans,
                    "end": r["termination"],
                    "platform_output": (r.get("usage") or {}).get("outputTokens"),
                    "source": src,
                }
            )
        need(not votes and seal["batches"][p.name] == rt.summarize(observed))
        yield n, selection


def prescreen_driver(*, smoke=False):
    from evidence import CACHE, now, save
    from remote import process

    results = []
    for n, selection in prescreen_batches(smoke=smoke):
        data = process(
            "phases", b'{"source":"selection"}\n' + json.dumps(selection).encode()
        )
        need([v["projection"] for v in data] == [v["projection"] for v in selection])
        results.extend(data)
        print(now(), "selection", n, len(results), flush=True)
        if smoke:
            return
    need(len(results) == 3321)
    save(CACHE / "probes/phases_prescreen.json", results)


def teacher_examples():
    """Distinguish a return to implementation from passing after only test changes."""
    import pyarrow.parquet as pq
    from delivery import inspected
    from evidence import CACHE, DELIVERY, REPO, read, save

    train = read(CACHE / "probes/phases_train.json")
    reference = read(CACHE / "probes/teacher_swe.json")
    selection = {k for k, r in reference.items() if r["pytest_switches"]}
    need(
        len(selection) == 4
        and all(reference[k]["pytest_switches"] == 1 for k in selection)
    )
    output = {}
    files = read(
        REPO / "abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json"
    )["files"]
    need(DELIVERY.stat().st_mode & 0o777 == 0o700)
    for item in files:
        name = item["name"]
        ids = [
            r["key"]
            for r in read(CACHE / "delivery" / (name + ".json"))["rows"]
            if r["key"] in selection
        ]
        if not ids:
            continue
        path = DELIVERY / name
        need(
            path.stat().st_mode & 0o777 == 0o600
            and digest(path.read_bytes()) == item["sha256"]
        )
        with pq.ParquetFile(path, page_checksum_verification=True) as src:
            for batch in src.iter_batches(
                batch_size=12, columns=["id", "messages", "tools"], use_threads=False
            ):
                for row in batch.to_pylist():
                    k = row["id"]
                    if k not in ids:
                        continue
                    rec = train[k]
                    steps = inspected(row, calls_only=True)
                    need(len(steps) == len(rec["events"]))
                    runs = []
                    commands = {}
                    for turn, _, args, text, _ in steps:
                        command = args.get("command", "")
                        if not re.search(r"\bpytest\b", command):
                            continue
                        ci = commands.setdefault(command, len(commands))
                        outcomes = [
                            [int(num), typ]
                            for num, typ in re.findall(
                                r"\b(\d{1,6}) (passed|failed|errors?)\b", text
                            )
                        ]
                        runs.append([turn, ci, outcomes])
                    observations = weights(rec)
                    at = rec["marks"]["write"][0]
                    output[k[:8]] = {
                        "id": k,
                        "shard": name,
                        "rounds": len(rec["spans"]),
                        "checks": runs,
                        "writes": [
                            [
                                i,
                                observations["thought"][i - 1],
                                observations["tool"][i - 1],
                            ]
                            for i in rec["marks"]["write"]
                        ],
                        "implementation": rec["marks"]["direct_impl"],
                        "tests": rec["marks"]["test_edit"],
                        "thought": split_metric(observations["thought"], at),
                        "target": split_metric(observations["target"], at),
                    }
    need(len(output) == len(selection))
    save(CACHE / "probes/phases_examples.json", output)


def thought_comparison(rows, anchor, maximum):
    per_lane = {}
    pairs = []
    for l in LANES[:2]:
        totals, counts = [], []
        for row in rows:
            item = row[l]
            turn = item["marks"][anchor][0]
            thoughts_ = item["thought"]
            totals.append(split_metric(thoughts_, turn))
            counts.append(split_metric([1] * len(thoughts_), turn))
        sums = list(map(sum, zip(*totals, strict=True)))
        sizes = list(map(sum, zip(*counts, strict=True)))
        per_lane[l] = {
            "thought": sums,
            "turns": sizes,
            "median_thought": list(map(median, zip(*totals, strict=True))),
            "median_turns": list(map(median, zip(*counts, strict=True))),
            "average_by_turn": [s / n for s, n in zip(sums, sizes, strict=True)],
            "beyond": sum(t[2] > maximum for t in totals) if maximum else None,
        }
        pairs.append(totals)
    diffs = [
        [a - b for a, b in zip(g, k, strict=True)] for g, k in zip(*pairs, strict=True)
    ]
    net = list(map(sum, zip(*diffs, strict=True)))
    sensitivity = []
    n_long = Counter()
    if anchor == "write":
        for l in LANES[:2]:
            for p in rows:
                m = p[l]
                t = m["marks"]["write"][0]
                n_long[l] += sum(i > t for i, _ in m["events"]) > 139
    for p in rows:
        m = p["genv1"]
        no_reads = []
        for i, w in enumerate(m["thought"], 1):
            flags = m["counts"].get(str(i), {})
            no_reads.append(
                0 if flags.get("read") and flags["read"] == flags["calls"] else w
            )
        sensitivity.append(split_metric(no_reads, m["marks"][anchor][0]))
    remaining = [
        [a - b for a, b in zip(g, k, strict=True)]
        for g, k in zip(sensitivity, pairs[1], strict=True)
    ]
    return dict(
        n=len(rows),
        **per_lane,
        more=[sum(v > 0 for v in col) for col in zip(*diffs, strict=True)],
        both_more=sum(t[0] > 0 and t[2] > 0 for t in diffs),
        net=net,
        calls_above_unfiltered_max=n_long,
        without_genv1_reads={
            "more": [sum(v > 0 for v in col) for col in zip(*remaining, strict=True)],
            "net": list(map(sum, zip(*remaining, strict=True))),
        },
    )


def feedback(rows, train=False):
    """All states refer to distinct rounds. Read-only and failed calls are not deduplicated."""

    def after(m, a, event):
        return any(i > a for i in m["marks"].get(event, []))

    def fraction(m, a):
        return sum(i > a for i, _ in m["events"])

    def narrow(m):
        if train:
            return m["values"]["thought"]
        return m["thought"]

    out = {}
    for what in ("write", "impl", "local_green"):
        selected = [(m, m["marks"][what][0]) for m in rows if m["marks"].get(what)]
        mass = [split_metric(narrow(m), a) for m, a in selected]
        tails = [v[2] for v in mass]
        out[what] = {
            "n": len(selected),
            "after": {
                k: sum(after(m, a, k) for m, a in selected)
                for k in ("test", "red", "write", "impl", "test_edit")
            },
            "calls": median(fraction(m, a) for m, a in selected),
            "mass": list(map(sum, zip(*mass, strict=True))),
            "median": list(map(median, zip(*mass, strict=True))),
            "maximum": max(tails),
        }
    return out


def failed_test_window(m, *, anchor="write", criterion="failed"):
    """Find the first nonconcurrent red test strictly after the first edit attempt."""
    need(criterion in ("broad", "pytest", "failed"))
    marks = m["marks"]
    written = set(marks.get("write", []))
    if not marks.get(anchor):
        return None
    start = marks[anchor][0]
    if criterion == "broad":
        reds = {t for t in marks.get("red", []) if t not in written and t > start}
    else:
        reds = {
            t
            for t, _, signal, is_pytest in m["tallies"]
            if t > start
            and t not in written
            and signal == "failed"
            and (criterion != "pytest" or is_pytest)
        }
    if not reds:
        return None
    t = min(reds)
    red_ids = {
        c
        for i, c, status, is_pytest in m["tallies"]
        if i == t and status == "failed" and (criterion != "pytest" or is_pytest)
    }

    def later(key):
        return [i for i in marks.get(key, []) if i > t]

    src = later("impl")
    test = later("test_edit")
    again = [i for i in later("test") if i not in written and src and i > src[0]]
    pure = [i for i in again if not any(t < j < i for j in test)]
    same = [
        i
        for i, cmd, status, _ in m["tallies"]
        if i in again
        and cmd in red_ids
        and status == "passed"
        and i not in later("red")
    ]
    thought = m["values"]["thought"] if "values" in m else m["thought"]
    need(t <= len(thought))
    return {
        "after_target": sum(m["values"]["target"][t:]) if "values" in m else None,
        "after_thought": sum(thought[t:]),
        "calls": sum(i > t for i, _ in m["events"]),
        "src": bool(src),
        "direct": bool(later("direct_impl")),
        "only_test": bool(test and not src),
        "tested": bool(again),
        "before_test_edit": bool(pure),
        "same_green": bool(same),
        "verified_without_test_edit": bool(set(same) & set(pure)),
        "until_test_target": sum(m["values"]["target"][t : again[0]])
        if "values" in m and again
        else 0,
        "until_test": sum(thought[t : again[0]]) if again else 0,
    }


def red_summary(train, ev):
    def summarize(rows):
        windows = [u for u in rows if u]
        return {
            "n": len(rows),
            "signal": len(windows),
            "calls": mid(r["calls"] for r in windows),
            **{
                key: sum(r[key] for r in windows)
                for key in (
                    "src",
                    "direct",
                    "only_test",
                    "tested",
                    "before_test_edit",
                    "same_green",
                    "verified_without_test_edit",
                    "after_thought",
                    "until_test",
                )
            },
        }

    result = {}
    for label, anchor, criterion in (
        ("explicit", "write", "failed"),
        ("impl", "impl", "failed"),
        ("pytest", "write", "pytest"),
        ("broad", "write", "broad"),
    ):
        window = partial(failed_test_window, anchor=anchor, criterion=criterion)

        demos = [window(m) for m in train.values()]
        t = summarize(demos)
        t.update(
            {
                key: sum(r[key] for r in demos if r)
                for key in ("after_target", "until_test_target")
            }
        )
        profiles = [{l: window(p[l]) for l in LANES} for p in ev.values()]
        selected = [
            i for i, row in enumerate(profiles) if all(row[l] for l in LANES[:2])
        ]
        result[label] = {
            "teacher": t,
            **{l: summarize([p[l] for p in profiles]) for l in LANES},
            "matched": {
                l: dict(
                    summarize([profiles[i][l] for i in selected]),
                    passed=sum(
                        p[l]["success"]
                        for i, p in enumerate(ev.values())
                        if i in selected
                    ),
                )
                for l in LANES[:2]
            },
        }
    paired = [
        (p, {l: failed_test_window(p[l]) for l in LANES[:2]}) for p in ev.values()
    ]
    explicit = result["explicit"]
    explicit["matched"]["more_genv1"] = sum(
        row["genv1"]["calls"] > row["kd"]["calls"]
        for _, row in paired
        if all(row.values())
    )
    explicit["outcome"] = {
        key: dict(
            Counter(
                p["genv1"]["label"]
                for p, row in paired
                if row["genv1"] and row["genv1"][key]
            )
        )
        for key in ("tested", "same_green", "verified_without_test_edit")
    }
    return result


def changes(rows):
    """Use final submitted diffs, a tool-independent alternative to the edit-call counts."""
    group = {"n": len(rows)}
    for lane in LANES[:2]:
        sets = [r[lane]["patch"] for r in rows]

        def field(key, patches=sets):
            parts = [p.get(key, 0) for p in patches]
            return {
                "any": sum(bool(i) for i in parts),
                "sum": sum(parts),
                "median": mid(parts),
            }

        result = {
            name: field(name)
            for name in (
                "old_test_plus",
                "old_test_minus",
                "new_test_plus",
                "old_src_plus",
                "new_src_plus",
            )
        }
        result.update(
            test_plus=field("test", [m[lane] for m in rows]),
            src_plus=field("source", [m[lane] for m in rows]),
            f2p_miss=sum(m[lane]["miss"][0] for m in rows),
            p2p_miss=sum(m[lane]["miss"][1] for m in rows),
            both_miss=sum(all(m[lane]["miss"]) for m in rows),
            lost_checks=sum(m[lane]["check"] for m in rows),
        )
        group[lane] = result
    group.update(
        {
            name + "_more": sum(m["genv1"][name] > m["kd"][name] for m in rows)
            for name in ("source", "test")
        }
    )
    return group


def reminder_summary(evals, orig, profiles):
    result = {}
    for l in LANES:
        picked = [
            (m[l]["cuts"][-1], orig[l][k]) for k, m in evals.items() if m[l]["cuts"]
        ]
        verified = sum(len(m[l]["cuts"]) for m in evals.values())
        total = sum(r["compactions"] for r in orig[l].values())
        need(verified <= total and all(profiles[k][l]["user_masks"][0] for k in evals))
        groups = {}
        for group, criterion in [
            ("all", lambda c, r: True),
            ("not_yet_submitted", lambda c, r: not c["already"] and c["before"]),
            (
                "stop",
                lambda c, r: not c["already"] and c["before"] and r["finish"] == "stop",
            ),
        ]:
            sample = [(c, r) for c, r in picked if criterion(c, r)]

            def measure(part):
                return {
                    "n": len(part),
                    "terminal": Counter(r["label"] for c, r in part),
                    "post_commit": sum(bool(c["post_commit"]) for c, r in part),
                    "post_mention": sum(bool(c["post_mention"]) for c, r in part),
                    "in_tool_history": sum(
                        c["tools"] or c["arguments"] for c, r in part
                    ),
                }

            groups[group] = {}
            for key, fn in (
                ("absent", lambda c: not c["context"] and not c["assistant"]),
                ("present", lambda c: c["context"] or c["assistant"]),
                ("absent_with_tool_check", lambda c: not c["in_context"]),
            ):
                groups[group][key] = measure([(c, r) for c, r in sample if fn(c)])
        result[l] = {
            "generated": total,
            "subsequent_request": verified,
            "last": len(picked),
            "groups": groups,
        }
    return result


def swe_summary(data, corpus):
    from evidence import CACHE, read
    from paired import feature

    train = read(CACHE / "probes/phases_train.json")
    result = train_summary(train, corpus, read(CACHE / "probes/teacher_swe.json"))
    ev = read(CACHE / "probes/phases_eval.json")
    profiles = read(CACHE / "probes/deepswe_actions.json")
    diffs = read(CACHE / "probes/deepswe.json")
    need(ev.keys() == profiles.keys() == diffs.keys() == data["genv1"].keys())
    for k, pair in ev.items():
        for l, m in pair.items():
            r = data[l][k]
            need(r["archive"] == m["archive"] == profiles[k][l]["archive"])
            check_anchors(m, profiles[k][l]["follow"])
            trace = feature(r, l)
            m["thought"] = [v[0] for v in trace["turn_sizes"]]
            need(sum(m["thought"]) == trace["thought"]["tokens"])
            m["success"] = bool(r["score"])
            m["label"] = r["label"]
            if r["label"] not in ("correct", "tests_failed"):
                continue
            patch = diffs[k][l]["patch"]
            m["source"] = patch.get("src_plus", 0)
            m["test"] = patch.get("test_plus", 0)
            m["check"] = bool(patch.get("test_removed_check", 0))
            m["miss"] = [r["patch"][t][0] < r["patch"][t][1] for t in ("f2p", "p2p")]
            need(m["success"] == (not any(m["miss"])))
    result["reminders"] = reminder_summary(ev, data, profiles)
    result["failed_tests"] = red_summary(train, ev)
    result["feedback"] = {
        "teacher": feedback(list(train.values()), True),
        **{l: feedback([p[l] for p in ev.values()]) for l in LANES},
    }
    paired = [
        p for p in ev.values() if all(p[l]["marks"].get("write") for l in LANES[:2])
    ]
    valid = [p for p in ev.values() if all("miss" in p[l] for l in LANES[:2])]
    groups = {
        "tested": valid,
        "both_pass": [p for p in valid if all(p[l]["success"] for l in LANES[:2])],
        "loss": [p for p in valid if not p["genv1"]["success"] and p["kd"]["success"]],
        "gain": [p for p in valid if p["genv1"]["success"] and not p["kd"]["success"]],
    }
    need(len(paired) == 106 and len(valid) == 85)
    no_cut = [p for p in paired if not any(p[l]["cuts"] for l in LANES[:2])]
    before_cut = [
        p
        for p in paired
        if all(
            not p[l]["cuts"] or p[l]["cuts"][0]["at"] >= p[l]["marks"]["write"][0]
            for l in LANES[:2]
        )
    ]
    result["patch"] = {name: changes(rows) for name, rows in groups.items()}
    result["pairs"] = {}
    for name, anchor, rows in [
        ("paired", "write", paired),
        ("never_compacted", "write", no_cut),
        ("first_write_not_compacted", "write", before_cut),
        ("error_free", "no_error", paired),
        ("implementation", "impl", paired),
        ("after_green", "local_green", paired),
        *((name, "write", group) for name, group in groups.items()),
        *((name + "_in_patch", "in_patch", group) for name, group in groups.items()),
    ]:
        sample = [p for p in rows if all(p[l]["marks"].get(anchor) for l in LANES[:2])]
        maximum = result["feedback"]["teacher"].get(anchor, {}).get("maximum")
        result["pairs"][name] = thought_comparison(sample, anchor, maximum)
    triple = [p for p in ev.values() if all("miss" in p[l] for l in LANES)]
    result["triple"] = {
        l: {
            "n": len(triple),
            "correct": sum(p[l]["success"] for p in triple),
            "test_median": mid(p[l]["test"] for p in triple),
            "more_than_kd": sum(p[l]["test"] > p["kd"]["test"] for p in triple),
        }
        for l in LANES
    }
    return result


def prescreen_summary(corpus, original):
    chosen = {r["key"]: r for r in corpus}
    counts = {"swe_rebench": 459, "deepmath": 1143, "science_open": 1719}
    result = {}
    for item, n in counts.items():
        group = [m for m in original if m["item"] == item]
        need(len(group) == n and len({m["projection"] for m in group}) == n)
        accepted = [m for m in group if m["stage"] == "retained"]
        need(
            {m["projection"] for m in accepted}
            == {r["key"] for r in corpus if r["item"] == item}
        )
        need(all(m["k3"] == chosen[m["projection"]]["k3_loss"] for m in accepted))
        if item != "swe_rebench":
            need(
                all(
                    m["thought"] == chosen[m["projection"]]["reasoning"]
                    for m in accepted
                )
            )

        def summarize(group, item=item):
            info = {
                "n": len(group),
                "k3": mid(m["k3"] for m in group),
                "stages": Counter(m["stage"] for m in group),
            }
            if item == "swe_rebench":
                info.update(
                    any_cutoff=sum(m["end"] == "length" for m in group),
                    calls=mid(m["calls"] for m in group),
                    above_delivered_max=sum(m["calls"] > 139 for m in group),
                )
                for key in ("write", "impl", "local_green"):
                    seq = [m[key] for m in group if key in m]
                    after = [m["calls"] for m in seq]
                    info[key] = {
                        "n": len(seq),
                        "mass": list(
                            map(sum, zip(*(m["mass"] for m in seq), strict=True))
                        ),
                        "median_after": mid(after),
                        "max_after": max(after, default=None),
                        "above_70": sum(x > 70 for x in after),
                    }
            else:
                info.update(
                    longest=max((m["thought"] for m in group), default=None),
                    median=mid(m["thought"] for m in group),
                    answer=sum(m["answer"] for m in group),
                    box=sum(m["box"] for m in group),
                    final_box=sum(m["final_box"] for m in group),
                    terminal=Counter(m["end"] for m in group),
                )
            return info

        part = {"all": summarize(group), "kept": summarize(accepted)}
        if item == "swe_rebench":
            part.update(
                {
                    stage: summarize([m for m in group if m["stage"] == stage])
                    for stage in (
                        "zero",
                        "screen_exclusion",
                        "base_exclusion",
                        "pending",
                    )
                }
            )
        else:
            part.update(
                {
                    str(n): summarize([m for m in group if m["thought"] > n])
                    for n in (8192, 16384, 32768, 65536, 98304, 122986)
                }
            )
        result[item] = part
    return result


def channels_summary(view):
    from paired import feature, probe

    entries = probe("channels")
    all_rows = {
        l: [r for group in view.values() for r in group[l].values()] for l in LANES
    }
    need(len(entries) == sum(len(v) for v in all_rows.values()) == 8037)
    summary = {}
    for lane, rows in all_rows.items():

        def counterpart(r, lane=lane):
            a = entries[r["identity"]["session"]]
            need(r["turns"] == a["turns"] and a["archive"] == r["archive"])
            return a

        def summarize(group):
            agg = Counter()
            tails = []
            for x in group:
                agg.update(x["hits"])
                if x["tail"]:
                    tails.append(x["tail"])
            return {
                "n": len(group),
                "turns": sum(x["turns"] for x in group),
                "with_tools": sum(x["called"] for x in group),
                "counts": agg,
                "sessions": {
                    k: sum(bool(i["hits"].get(k)) for i in group) for k in sorted(agg)
                },
                "suffix": {
                    k: sum(bool(x[k]) for x in tails)
                    for k in (
                        "stop",
                        "earlier_tool_has_dsml",
                        "previous_tool_error",
                        "earlier_tool",
                        "gap_after_cut",
                        "commit",
                        "open_variants",
                    )
                },
                "cut_gaps": sorted(
                    x["gap_after_cut"] for x in tails if x["gap_after_cut"] is not None
                ),
            }

        summary[lane] = {
            "all": summarize([counterpart(r) for r in rows]),
            "tool_tasks": summarize(
                [counterpart(r) for r in rows if r["request_tools"]]
            ),
            "deep": summarize([counterpart(r) for r in rows if r["unit"] == "deepswe"]),
            "closed": summarize(
                [counterpart(r) for r in rows if not r["request_tools"]]
            ),
        }
        deep = [r for r in rows if r["unit"] == "deepswe" and r["compactions"]]
        summary[lane]["deep"]["turns_after_first_cut"] = sum(
            r["turns"] - feature(r, lane)["compact_at"][0] for r in deep
        )
    return summary


def summarize(view, corpus):
    from evidence import CACHE, read

    result = swe_summary(view["deepswe"], corpus)
    result["selection"] = prescreen_summary(
        corpus, read(CACHE / "probes/phases_prescreen.json")
    )
    need(
        result["selection"]["swe_rebench"]["kept"]["write"]["mass"]
        == result["write"]["k3"]["mass"]
    )
    need(result["selection"]["swe_rebench"]["all"]["write"]["max_after"] == 139)
    result["channels"] = channels_summary(view)
    result["teacher_examples"] = read(CACHE / "probes/phases_examples.json")
    return result


if __name__ == "__main__":
    import os

    os.umask(0o077)
    teacher_driver()
    teacher_examples()
    eval_driver()
    prescreen_driver()
