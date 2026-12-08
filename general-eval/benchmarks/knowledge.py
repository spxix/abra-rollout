"""Publisher inputs and independent judge prompts for AA and Diamond."""

import ast, base64, csv, io, json, re, warnings
from pathlib import Path
from math_cases import encoded, freeze, sha

LOCK = json.loads(Path(__file__).with_suffix(".json").read_bytes())


def source(folder, name):
    data = (folder / "sources" / name).read_bytes()
    if sha(data) != LOCK[name]["sha256"]:
        raise ValueError("publisher digest")
    return data


def template(folder, name, key):
    data = source(folder, name).decode()
    if name == "README.md":
        (match,) = re.findall("^" + key + r' = """(.*?)"""', data, re.S | re.M)
        return match
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(data)
    (value,) = [
        ast.literal_eval(n.value)
        for n in tree.body
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == key for t in n.targets)
    ]
    return value


def prepare(folder, b):
    if b == "aa":
        data = source(folder, "AA-Omniscience_dataset_public.csv").decode("utf-8-sig")
        items = list(csv.DictReader(io.StringIO(data, newline="")))
        system = template(folder, "README.md", "OMNISCIENCE_ANSWER_PROMPT")
        judge = template(folder, "README.md", "OMNISCIENCE_GRADER_TEMPLATE")
    elif b == "hle_diamond":
        import pyarrow.parquet as pq

        items = pq.read_table(
            io.BytesIO(source(folder, "test-00000-of-00001.parquet")),
            columns=["question", "answer", "image", "partition"],
        ).to_pylist()
        system = template(folder, "run_model_predictions.py", "SYSTEM_PROMPT")
        judge = template(folder, "run_judge_results.py", "JUDGE_PROMPT")
    else:
        raise ValueError("unknown benchmark")
    rows = {}
    images = 0
    for i, r in enumerate(items, 1):
        cid = b.replace("_", "-") + f"-{i:04}"
        prompt = r["question"].encode()
        sysmsg = (
            system.format(domain=r["domain"], subtopic=r["subtopic"])
            if b == "aa"
            else system
        ).encode()
        spec = dict(
            instance_id=cid,
            mode="solve",
            execution_env="local",
            artifact_mode="final_message",
            cwd="/workspace/work",
            tools=[],
            enable_subagent=False,
            prompt_sha256=sha(prompt),
        )
        files = {"instruction.md": prompt, "system_prompt.md": sysmsg}
        spec["system_prompt_sha256"] = sha(sysmsg)
        if r.get("image"):
            match = re.fullmatch(
                r"data:(image/(?:png|jpeg|webp|gif));base64,(.+)", r["image"], re.S
            )
            mime, data = match.groups()
            name = "figure." + mime.split("/")[1]
            files[name] = base64.b64decode(data, validate=True)
            spec["images"] = [
                dict(filename=name, mime_type=mime, sha256=sha(files[name]))
            ]
            images += 1
        files["task_spec.json"] = encoded(spec)
        for name, data in files.items():
            freeze(folder / "inputs" / cid / name, data)
        ref = encoded(
            dict(question=r["question"], answer=str(r["answer"]), template=judge)
        )
        freeze(folder / "references" / (cid + ".json"), ref)
        rows[cid] = dict(
            benchmark=b, files={k: sha(v) for k, v in files.items()}, reference=sha(ref)
        )
    if (len(rows), images) != ((300, 0) if b == "aa" else (1000, 272)):
        raise ValueError("coverage")
    freeze(folder / (b + ".json"), encoded(rows))
    return rows


def judge_payload(b, ref, answer, model):
    payload = dict(model=model, reasoning_effort="medium", temperature=0, messages=[])
    if b == "aa":
        prompt = ref["template"].format(
            question=ref["question"], target=ref["answer"], predicted_answer=answer
        )
    elif b == "hle_diamond":
        prompt = ref["template"].format(
            question=ref["question"], correct_answer=ref["answer"], response=answer
        )
        payload.update(
            max_completion_tokens=4096,
            response_format={"type": "json_object"},
        )
        payload["messages"].append(
            dict(
                role="system",
                content='Return a JSON object with string fields "extracted_final_answer" and "reasoning", a "correct" field equal to "yes" or "no", an integer "confidence" between 0 and 100, and the boolean field "strict" set to true.',
            )
        )
    else:
        raise ValueError("unknown judge")
    payload["messages"].append(dict(role="user", content=prompt))
    return payload


class JudgeExhausted(ValueError):
    """All attempts have recorded outcomes but no permitted verdict."""


def judge(folder, b, ref, answer, model, provider, paused, stop):
    """Journal attempts privately. An unconfirmed request is never sent twice."""
    import urllib.request, urllib.error
    from scoring import verdict

    folder.mkdir(parents=True, exist_ok=True)
    body = encoded(judge_payload(b, ref, answer, model))
    for i in range(3):
        key = folder / f"{i}.request"
        result = folder / f"{i}.json"
        if key.exists():
            if key.read_bytes() != sha(body).encode() or not result.exists():
                raise ValueError("judge identity or acceptance unresolved")
        else:
            if paused():
                raise RuntimeError("quota paused")
            freeze(key, sha(body).encode())
            request = urllib.request.Request(
                provider["baseUrl"].rstrip("/") + "/chat/completions",
                body,
                {
                    "Authorization": "Bearer " + provider["apiKey"],
                    "Content-Type": "application/json",
                },
            )
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                    request, timeout=420
                ) as f:
                    data = json.load(f)
                choice = data["choices"][0]
                outcome = dict(
                    model=data.get("model"),
                    finish=choice["finish_reason"],
                    content=(choice["message"].get("content") or "").strip(),
                    usage=data.get("usage"),
                )
            except urllib.error.HTTPError as exc:
                stop(exc.read().decode(errors="replace"))
                outcome = dict(http=exc.code)
            freeze(result, encoded(outcome))
        outcome = json.loads(result.read_bytes())
        if "http" in outcome:
            if outcome["http"] in (408, 425, 429, 500, 502, 503, 504):
                continue
            raise ValueError("judge service")
        if outcome["model"] != model or outcome["finish"] not in ("stop", "length"):
            raise ValueError("judge route or stop")
        try:
            return verdict(b, outcome["content"])
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    if b == "hle_diamond":
        return dict(score=0, label="judge_failed", attempts=3)
    raise JudgeExhausted("judge attempts exhausted")
