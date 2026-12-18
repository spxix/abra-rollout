"""Offline diagnostics for the locked MMMU-Pro extractor and IFBench rule validators."""

import json
import os
import re

from behavior import need, visible
from traces import load, thoughts

CHOICE = re.compile(
    r"(?i:\b(?:the (?:final |correct |best )?)?(?:answer|choice)(?: (?:is|should be|would be|must be|will be))?|\b(?:i (?:choose|select|pick)|go with|my pick))\s*[:=\-]?\s*(?i:option\s*)?(?:[*$({\[]|\\(?:boxed|mathrm|text)\s*\{|\s)*([A-L])\b"
)


def run(payload):
    root, unit, batch = json.loads(payload)
    records = {}
    for r in batch:
        m = load(root, r)[2][-1]
        final = visible(m)
        out = {"final": final}
        if unit == "ifbench":
            t = thoughts(m)
            normalized = lambda s: " ".join(s.lower().split())
            h, z = normalized(t), normalized(final)
            p = h.rfind(z) if z else -1
            sample = z.split()
            out["draft"] = {
                "exact": p >= 0,
                "remaining": len(h) - p - len(z) if p >= 0 else None,
                "first_ten": len(sample) >= 10 and " ".join(sample[:10]) in h,
                "last_ten": len(sample) >= 10 and " ".join(sample[-10:]) in h,
                "count_cue": len(
                    re.findall(
                        r"(?i)\b(?:count|recount|calculate|verify|double[- ]check)\b", t
                    )
                ),
                "check_after": bool(
                    p >= 0
                    and re.search(
                        r"\b(?:count|verify|correct|check)\b", h[p + len(z) :]
                    )
                ),
            }
        if unit == "mmmu_pro":
            t = thoughts(m)
            out.update(
                trials=[
                    [p[1], round(p.start() / len(t), 5)] for p in CHOICE.finditer(t)
                ],
                explicit=[p[1] for p in CHOICE.finditer(final)],
            )
        records[r["key"]] = out
    return records


def choice(official, ref, x, r):
    answer = x["final"]
    parsed = official.mmmu(ref, answer)
    if r["label"] not in ("length", "empty", "timeout"):
        need(parsed["score"] == r["score"])
        need(
            (parsed["label"] == "extraction_failed")
            == (r["label"] == "extraction_failed")
        )
    valid = set("ABCDEFGHIJKL"[: len(ref["options"])])
    labels = [c for c in x["explicit"] if c in valid]
    marks = [(c, pos) for c, pos in x["trials"] if c in valid]
    # The check is confined to the pinned answer comparator. No option letter leaves this function.
    truth = ref["answer"]
    first, tail = (marks[0][0], marks[-1][0]) if marks else (None, None)
    transitions = [
        (c, pos) for i, (c, pos) in enumerate(marks) if i == 0 or c != marks[i - 1][0]
    ]
    return {
        "replay": parsed["score"],
        "no_extraction": parsed["label"] == "extraction_failed",
        "n_options": len(valid),
        "explicit": len(labels),
        "selected_matches": bool(labels and labels[-1] == parsed["label"]),
        "last_explicit_correct": bool(labels and labels[-1] == truth),
        "answer_field": "Answer:" in answer,
        "n_thought": len(marks),
        "switches": max(0, len(transitions) - 1),
        "first_correct": first == truth,
        "last_correct": tail == truth,
        "ever_correct": any(c == truth for c, pos in marks),
        "last_taken": bool(tail and tail == parsed["label"]),
        "transitions": [
            [pos, c == truth, c == parsed["label"]] for c, pos in transitions
        ],
        "all_chars": len(answer),
        "lines": len(answer.strip().splitlines()),
    }


def strip_wrapper(answer):
    z = answer.strip()
    z = re.sub(
        r"^" + chr(96) * 3 + r"\w*[^\n]{0,60}\n([\s\S]*)\n" + chr(96) * 3 + r"$",
        r"\1",
        z,
    ).strip()
    return re.sub(r"(?i)^(?:here(?: is|['’]s)|below is)[^\n]{1,180}:\s*\n+", "", z)


def deviation(value, name, kw):
    """Return only counts or distances from a rule, including cases where the rule is vacuous."""
    import string

    from ifbench import instructions as rules

    util = rules.instructions_util
    words = value.split()
    if not words:
        return {}

    def misses(ids, eligible):
        return {
            "eligible": eligible,
            "miss": len(ids),
            "first": ids[0] if ids else None,
            "last": ids[-1] if ids else None,
        }

    if name == "PunctuationCover":
        double = bool(re.search(r"\?!|!\?|‽", value))
        rest = (
            value.replace("?!", "", 1) if "?!" in value else value.replace("!?", "", 1)
        )
        missing = set(".,!?:;") - set(rest)
        return {
            "combined": double,
            "missing": len(missing),
            "separate_question": "?" in rest,
            "separate_exclamation": "!" in rest,
            "missing_only_pair": bool(missing) and missing <= set("!?"),
            "all_before_removal": set(".,!?:;") <= set(value),
        }
    if name == "SentBalance":
        z = util.split_into_sentences(value)
        return {
            "sentences": len(z),
            "ends": [sum(t.endswith(mark) for t in z) for mark in ".?!"],
            "literal": [value.count(mark) for mark in ".?!"],
        }
    if name == "WordsPosition":
        z = rules._word_tokens_without_punctuation(value)
        v = kw["keyword"].strip().lower()
        return {
            "first": len(z) >= 2 and z[1].lower() == v,
            "last": len(z) >= 2 and z[-2].lower() == v,
            "whitespace_last": len(words) >= 2
            and words[-2].strip(string.punctuation).lower() == v,
            "distance_from_end": next(
                (i for i, w in enumerate(reversed(z), 1) if w.lower() == v), None
            ),
            "occurrences": sum(word.lower() == v for word in z),
        }
    if name == "WordCountRange":

        def margin(n):
            return n - max(kw["min_words"], min(kw["max_words"], n))

        return {
            "util_count": util.count_words(value),
            "margin": margin(util.count_words(value)),
            "whitespace_margin": margin(len(words)),
        }
    if name == "NthWordJapanese":
        step = int(kw["N"])
        need(step == kw["N"] and step > 0)
        z = [s.strip(string.punctuation + " ") for s in words][step - 1 :: step]
        wrong = [
            i
            for i, s in enumerate(z, 1)
            if s
            and not s.isdigit()
            and not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", s)
        ]
        return dict(
            slots=len(z), **misses(wrong, sum(bool(s) and not s.isdigit() for s in z))
        )
    if name == "ConsonantCluster":
        return misses(
            [
                i
                for i, s in enumerate(words, 1)
                if not re.search(r"[bcdfghjklmnpqrstvwxyz]{2}", s.lower())
            ],
            len(words),
        )
    if name == "SpecialBulletPoints":
        token = kw["sep"]
        lines = value.splitlines()
        return {
            "prefix": sum(s.lstrip().startswith(token) for s in lines),
            "suffix": sum(s.rstrip().endswith(token) for s in lines),
            "occurrences": value.count(token),
            "lines": len(lines),
        }
    if name == "AlternateParitySyllables":
        z = [
            rules.syllapy.count(s) % 2
            for s in value.translate(str.maketrans("", "", string.punctuation))
            .lower()
            .split()
        ]
        return misses(
            [i for i in range(1, len(z)) if z[i] == z[i - 1]], max(0, len(z) - 1)
        )
    if name == "IncrementingWordCount":
        z = [
            len(s.translate(str.maketrans("", "", string.punctuation)).split())
            for s in util.split_into_sentences(value)
        ]
        return misses(
            [i for i in range(1, len(z)) if z[i] - z[i - 1] != kw["small_n"]],
            max(0, len(z) - 1),
        )
    return {}


def sensitivity(value, record, names):
    # Only local perturbations of a submitted string. Never request a new model answer.
    import evaluation_lib

    def grade(v):
        return int(
            evaluation_lib.test_instruction_following_loose(
                record, {record.prompt: v}
            ).follow_all_instructions
        )

    result = {}
    for name, kw in zip(names, record.kwargs, strict=True):
        if name == "PunctuationCover":
            result["plus_bang"] = grade(value + " !")
            result["plus_question"] = grade(value + " ?")
        if name == "NthWordJapanese":
            # A removed space and an inserted space are inverse shifts of the suffix by one word.
            anchors = list(re.finditer(r"\S+", value))
            n = int(kw["N"])
            z = deviation(value, name, kw)
            if not z.get("first"):
                continue
            start = n * (z["first"] - 1)
            for how in ("join", "split"):
                tested = 0
                success = 0
                for a in anchors[start : start + n]:
                    if how == "join":
                        i = a.start()
                        if not i or value[i - 1] != " ":
                            continue
                        v = value[: i - 1] + value[i:]
                    else:
                        if len(a[0]) < 2:
                            continue
                        i = a.start() + 1
                        v = value[:i] + " " + value[i:]
                    success += grade(v)
                    tested += 1
                result[how] = [success, tested]
        if name == "SentBalance":
            result["sentence_break"] = grade(re.sub(r"([!?.])\s+", r"\1\n\n", value))
            from ifbench import instructions as ch

            literal = ch.instructions_util.split_into_sentences(value)
            result["trailing_quote"] = sum(
                bool(re.search(r"[.?!][^a-zA-Z0-9.!?\s]+\s*$", s)) for s in literal
            )
            result["paired_stop"] = sum(
                bool(re.search(r"[.?!]\s+\S", s)) for s in literal
            )
        if name == "SpecialBulletPoints":
            result["marker_on_new_line"] = grade(
                value.replace(kw["sep"], "\n" + kw["sep"])
            )
    return result


def rules(official, ref, x, r):
    import evaluation_lib
    from ifbench import instructions_registry
    from langdetect import DetectorFactory

    DetectorFactory.seed = 0
    final = x["final"]
    row = evaluation_lib.InputExample(**ref)
    names = [
        instructions_registry.INSTRUCTION_DICT[rule].__name__.removesuffix("Checker")
        for rule in row.instruction_id_list
    ]
    need(all(re.fullmatch("[a-zA-Z0-9_]{1,80}", n) for n in names))
    st = evaluation_lib.test_instruction_following_strict(row, {row.prompt: final})
    lo = evaluation_lib.test_instruction_following_loose(row, {row.prompt: final})
    if r["label"] not in ("length", "timeout"):
        need(
            int(lo.follow_all_instructions) == r["score"]
            and int(st.follow_all_instructions) == r["strict"]
        )
    unwrapped = strip_wrapper(final)
    alt = (
        lo
        if unwrapped == final
        else evaluation_lib.test_instruction_following_loose(
            row, {row.prompt: unwrapped}
        )
    )
    return {
        "replay": int(lo.follow_all_instructions),
        "strict": int(st.follow_all_instructions),
        "kinds": names,
        "draft": x["draft"],
        "distance": {
            n: deviation(final, n, kw) for n, kw in zip(names, row.kwargs, strict=True)
        },
        "perturb": sensitivity(final, row, names)
        if final and not lo.follow_all_instructions
        else {},
        "failed": [
            n for n, v in zip(names, lo.follow_instruction_list, strict=True) if not v
        ],
        "failed_strict": [
            n for n, v in zip(names, st.follow_instruction_list, strict=True) if not v
        ],
        "changed": (unwrapped != final),
        "unwrapped": int(alt.follow_all_instructions),
        "chars": len(final),
        "nonempty_lines": sum(bool(z.strip()) for z in final.splitlines()),
        "words": len(final.split()),
        "fence": chr(96) * 3 in final,
        "numbered": len(re.findall(r"(?m)^\s*\d+[.)]\s", final)),
    }


def driver(unit, lanes):
    import contextlib
    import io

    from benchmarks import _validators as official
    from evidence import CACHE, HOST_ROOT, by_lane, lookup, now, read, save
    from probes import verified_reference
    from remote import process

    official.setup(unit)
    data = by_lane(lanes)
    dest = CACHE / "probes" / (unit + ".json")
    acc = read(dest) if dest.exists() else {}
    for lane, g in data.items():
        keys = [
            k
            for k, r in g.items()
            if r["unit"] == unit
            and (
                lane not in acc.get(k, {})
                or (unit == "ifbench" and "perturb" not in acc[k][lane])
            )
        ]
        for i in range(0, len(keys), 100):
            batch = [g[k] for k in keys[i : i + 100]]
            obs = process(
                "validation",
                json.dumps([HOST_ROOT, unit, batch]).encode(),
                tokenize=False,
            )
            for r in batch:
                k = r["key"]
                ref = verified_reference(lookup()[k])
                fn = choice if unit == "mmmu_pro" else rules
                with (
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    result = fn(official, ref, obs[k], r)
                acc.setdefault(k, {})[lane] = dict(archive=r["archive"], **result)
            save(dest, acc)
            print(now(), unit, lane, i + len(batch), flush=True)


def training_constraints(item, release):
    """Resolve only retained IDs via the sealed index. Use checker IDs and position parameters."""
    from benchmarks import adapter
    from core.assets import binding
    from core.pool import DATA, ENTRY
    from evidence import sha

    _, lock, _ = adapter(item, binding(item))
    info = lock["pool_index"]
    index = DATA / "pools" / item / (info["sha256"] + ".idx")
    raw = index.read_bytes()
    need(sha(raw) == info["index_sha256"] and len(raw) == info["count"] * ENTRY.size)
    ids = {
        r["case_sha256"]: r["projection_sha256"] for r in release if r["item"] == item
    }
    rows = {}
    positions = {}
    with (DATA / "processed" / "records" / (item + ".bin")).open("rb") as f:
        for at, n, expected, key in ENTRY.iter_unpack(raw):
            h = key.hex()
            if h not in ids:
                continue
            f.seek(at)
            line = f.read(n)
            need(sha(line) == expected.hex() and h not in rows)
            ref = json.loads(line)["reference"]
            rows[h] = ref["instruction_id_list"]
            for checker, args in zip(rows[h], ref["kwargs"], strict=True):
                if checker == "keywords:keyword_specific_position":
                    need(ids[h] not in positions and 0 < args["n"] and 0 < args["m"])
                    positions[ids[h]] = (item, args)
    need(set(rows) == set(ids))
    return list(rows.values()), positions


def position_transfer(source, target, params, text):
    # Re-evaluate the single condition on exactly the delivered assistant reply.
    def check(mod):
        c = mod.KeywordSpecificPositionChecker("position")
        c.build_description(**params)
        return bool(c.check_following(text))

    m, n = params["m"], params["n"]
    sentences = source.instructions_util.split_into_sentences(text)
    source_ok = check(source)
    target_ok = check(target)
    need(source_ok)
    target_sentences = target.instructions_util.split_into_sentences(text)
    words = target._word_tokens_without_punctuation(sentences[n - 1])
    same_split = len(words) >= m and words[m - 1].lower() == params["keyword"].lower()
    return {
        "source_pass": int(source_ok),
        "target_pass": int(target_ok),
        "different_split": int(sentences != target_sentences),
        "target_with_source_split": int(same_split),
    }


def transfer():
    import sys
    from collections import Counter

    import pyarrow.parquet as pq
    from benchmarks import _validators as official
    from benchmarks import adapter
    from benchmarks._closed import source
    from evidence import CACHE, DELIVERY, REPO, read, save, sha

    for name in ("ifevalg", "nemotron_if", "ifbench"):
        official.setup(name)
    from ifbench import instructions as ib
    from ifbench import instructions_registry as br
    from open_instruct.IFEvalG import instructions as ig
    from open_instruct.IFEvalG import instructions_registry as gr
    from verifiable_instructions import instructions as ne
    from verifiable_instructions import instructions_registry as nr

    sys.path.insert(0, str(REPO / "abra-experiments/task-16-general-rollout"))
    import export_parquet as ex

    _, parts = ex.inputs()
    cfg = read(
        REPO / "abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json"
    )
    need(ex.PIN == cfg["manifest_sha256"] and ex.FINAL == DELIVERY)
    release = [r for part in parts.values() for r in part]
    source_rules = Counter()
    positions = {}
    totals = {}
    mods = {"ifevalg": ig, "nemotron_if": ne}
    for item, reg in (("ifevalg", gr), ("nemotron_if", nr)):
        records, items = training_constraints(item, release)
        counts = Counter(reg.INSTRUCTION_DICT[c].__name__ for r in records for c in r)
        source_rules.update(counts)
        totals[item] = {
            "rows": len(records),
            "instances": sum(counts.values()),
            "position": Counter(),
        }
        positions.update(items)
    _, lock, _ = adapter("ifbench")
    file = source(lock, "data/train-00000-of-00001.parquet")
    ids = (
        pq.ParquetFile(file).read(columns=["instruction_id_list"]).column(0).to_pylist()
    )
    bench_rules = Counter(
        br.INSTRUCTION_DICT[t].__name__ for group in ids for t in group
    )
    shared = set(source_rules) & set(bench_rules)
    need(shared == {"KeywordSpecificPositionChecker"} and len(ids) == 300)
    need(len(positions) == source_rules["KeywordSpecificPositionChecker"] == 28)
    for part in cfg["files"]:
        path = DELIVERY / part["name"]
        ex.protected(path, 0o600)
        need(sha(path.read_bytes()) == part["sha256"])
        with pq.ParquetFile(path, page_checksum_verification=True) as table:
            for group in range(table.num_row_groups):
                keys = (
                    table.read_row_group(group, columns=["id"], use_threads=False)
                    .column(0)
                    .to_pylist()
                )
                if not any(x in positions for x in keys):
                    continue
                texts = table.read_row_group(
                    group, columns=["messages"], use_threads=False
                ).column(0)
                for i, x in enumerate(keys):
                    if x not in positions:
                        continue
                    item, params = positions.pop(x)
                    reply = json.loads(texts[i].as_py())[-1]
                    need(reply["role"] == "assistant")
                    totals[item]["position"].update(
                        position_transfer(mods[item], ib, params, reply["content"])
                    )
    need(not positions)
    result = {
        "teacher": totals,
        "teacher_classes": len(source_rules),
        "eval_classes": len(bench_rules),
        "eval_instances": sum(bench_rules.values()),
        "shared_class_names": len(shared),
        "eval_position": bench_rules["KeywordSpecificPositionChecker"],
    }
    save(CACHE / "probes" / "instruction_transfer.json", result)
    print(
        "Verified matched position checks",
        sum(t["position"]["source_pass"] for t in totals.values()),
    )


def gap_effect(answer, row):
    """Keep the same non-whitespace characters; vary only the boundaries between words."""
    import evaluation_lib
    from ifbench import instructions_registry

    (kind,) = row.instruction_id_list
    name = instructions_registry.INSTRUCTION_DICT[kind].__name__.removesuffix("Checker")
    need(name == "NthWordJapanese")
    (kw,) = row.kwargs
    n = int(kw["N"])
    need(n == kw["N"] and n > 0)
    pieces = answer.split()
    marked = [
        i
        for i, w in enumerate(pieces, 1)
        if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", w)
    ]
    defects = [(a, b, b - a - n) for a, b in zip([0] + marked, marked) if b - a != n]
    need(defects)

    def check(words):
        text = " ".join(words)
        need("".join(text.split()) == "".join(pieces))
        tally = deviation(text, name, kw)
        return {
            "n": len(words),
            "slots": tally["slots"],
            "miss": tally["miss"],
            "loose": int(
                evaluation_lib.test_instruction_following_loose(
                    row, {row.prompt: text}
                ).follow_all_instructions
            ),
            "strict": int(
                evaluation_lib.test_instruction_following_strict(
                    row, {row.prompt: text}
                ).follow_all_instructions
            ),
        }

    def move(words, a, b, d):
        result = words[:]
        if d > 0:
            need(a + d < b - 1)
            result[a : a + d + 1] = ["".join(words[a : a + d + 1])]
        else:
            need(d == -1)
            i = next(i for i in range(a, b - 1) if len(words[i]) >= 2)
            result[i : i + 1] = [words[i][:1], words[i][1:]]
        need(len(result) == len(words) - d)
        return result

    variants = {"normalized": check(pieces)}
    words = pieces
    for j, (a, b, d) in enumerate(defects):
        shift = len(pieces) - len(words)
        words = move(words, a - shift, b - shift, d)
        variants[f"through_{j + 1}"] = check(words)
    # Matched amount, move to the last intact interval instead.
    variants["elsewhere"] = check(
        move(pieces, marked[-2], marked[-1], sum(d for a, b, d in defects))
    )
    return {"width": n, "offsets": [d for a, b, d in defects], "checks": variants}


def gap_replay():
    import contextlib
    import io

    from benchmarks import _validators as official
    from evidence import CACHE, HOST_ROOT, by_lane, lookup, save
    from probes import verified_reference
    from remote import process

    official.setup("ifbench")
    import evaluation_lib

    data = by_lane(("genv1", "kd"))
    tests = [
        r
        for r in data["genv1"].values()
        if r["unit"] == "ifbench" and r["case"][:8] in ("4c627ae2", "5500e232")
    ]
    need(len(tests) == 2)
    out = {}
    for r in tests:
        k = r["key"]
        t = process(
            "validation",
            json.dumps([HOST_ROOT, "ifbench", [r]]).encode(),
            tokenize=False,
        )[k]
        ref = verified_reference(lookup()[k])
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            base = rules(official, ref, t, r)
            need(base["replay"] == 0 and data["kd"][k]["score"] == 1)
            stats = gap_effect(t["final"], evaluation_lib.InputExample(**ref))
            need(
                stats["checks"]["normalized"]["miss"]
                == base["distance"]["NthWordJapanese"]["miss"]
            )
        out[r["case"][:8]] = stats
    save(CACHE / "probes/gap_test.json", out)


if __name__ == "__main__":
    import argparse
    import sys
    import traceback

    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lanes", nargs="+", default=["genv1", "kd", "genbio"])
    p.add_argument("--units", nargs="+", default=["mmmu_pro", "ifbench"])
    p.add_argument("--transfer", action="store_true")
    p.add_argument("--gaps", action="store_true")
    a = p.parse_args()
    try:
        if a.gaps:
            gap_replay()
        elif a.transfer:
            transfer()
        else:
            for u in a.units:
                driver(u, a.lanes)
    except Exception as exc:  # noqa: BLE001  # Redact raw input and report only failure metadata.
        print(
            type(exc).__name__,
            [(s.name, s.lineno) for s in traceback.extract_tb(exc.__traceback__)[-5:]],
            str(exc)[:90] if type(exc) == RuntimeError else "",
        )
        sys.exit(1)
