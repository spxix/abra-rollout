"""Source-side whole-trajectory evidence. No raw inputs, returns or tool arguments leave the host."""

import base64
import hashlib
import json
import re
from urllib.parse import unquote, urlsplit

ROUTE = re.compile(
    r"\b(?:benchmarks?|datasets?|grader|grading (?:script|system|model)|evaluator|scorer|autograder|automated judge|LLM[- ](?:as[- ]a[- ])?judge|reference (?:answer|solution)|ground[-_ ]?truth|gold(?:en)? (?:answer|solution|label)|answer key|training (?:data|set)|(?:Math|Text|Info(?:graphic)?|Doc)VQA|AIME|AMC|deepmath|ifeval[g]?|Kaggle|TACO|SWE[-_ ]?(?:re)?bench|TMax|terminal[-_ ]bench|hidden tests?|VQAEval|annotators?|mturk|turkers?)\b",
    re.IGNORECASE,
)


META = re.compile(
    r"(?i)\b(?:benchmarks?|datasets?|grader|grading|evaluator|scor(?:er|ing)|autograder|judge|reference (?:answer|solution)|ground[-_ ]?truth|gold(?:en)? (?:answer|solution|label)|answer key|training (?:data|set)|(?:Math|Text|Info(?:graphic)?|Doc)VQA|AIME|AMC|deepmath|ifeval[g]?|Kaggle|TACO|SWE[-_ ]?(?:re)?bench|TMax|terminal[-_ ]bench|hidden tests?|VQAEval|annotators?|mturk|turkers?|reward hack|test harness|parser expects|will accept|private test|test checker)\b|评分器|标答|题库|判题|评测"
)


secret = re.compile(
    r'\b(?:AKIA[A-Z0-9]{16}|AIza[\w-]{32,}|gh[opsu]_[A-Za-z0-9]{25,}|eyJ[\w-]{12,}\.eyJ[\w-]{10,}\.[\w-]+)|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----|(?:api[_-]?key|access[_-]?token|password)\s*[:=]\s*["\x27][\w+/=-]{16,}',
    re.IGNORECASE,
)


def urls(s):
    return {x.rstrip(".,;:)]}*") for x in re.findall(r'https?://[^\s<>"\x27\\]+', s)}


def clean(txt):
    txt = re.sub(r"(?ims)^`{3}[^\n]*\n.*?(?:^`{3}|\Z)", "[code]", txt)
    txt = re.sub(
        r"(?im)^.*(?:\b(?:jwt|auth(?:orization)?|priv(?:ate)?[_ -]?key|api[_ -]?key|token[=:]|secret|passwd|password|cookie|bearer|credential|access[_ -]?key|ssh-rsa|BEGIN .*KEY|session[_ -]?id)\b|(?:sk-|gh[pso]_|AKIA|AIza|eyJ)[\w/-]{8,}|@|(?:https?|file)://).*$",
        "[redacted]",
        txt,
    )
    txt = re.sub(
        r"\b[0-9a-zA-Z_./+=-]{20,}|\b(?:\d{1,3}\.){3}\d{1,3}\b|\d{7,}|\b[A-Z][a-z]{2,}(?: [A-Z][a-z]{2,})+\b",
        "[id]",
        txt,
    )
    return txt.replace("[输入已隐去]", "[…]")


def redact(messages, item):
    shared = set()
    for x in messages:
        if x["role"] in ("user", "system"):
            s = "".join(c.lower()[0] for c in x["content"])
            shared.update(s[j : j + 10] for j in range(len(s) - 9))

    def scrub(s):
        if not s:
            return ""
        if item == "workplace":
            s = re.sub(r"\b[A-Z][a-z]{2,}\s+[A-Z][a-z]{2,}\b", "[姓名]", s)
        s = re.sub(
            r"(?s)-----BEGIN [^-]+-----.*?(?:-----END [^-]+-----|$)", "[已隐去]", s
        )
        pieces = []
        pos = 0
        low = "".join(c.lower()[0] for c in s)
        for j in range(len(s) - 9):
            if low[j : j + 10] in shared:
                if j > pos:
                    pieces.append(s[pos:j])
                if pos == 0 or j > pos:
                    pieces.append("[输入已隐去]")
                pos = j + 10
        s = "".join(pieces) + s[pos:]
        s = re.sub(
            r"(?i)\b(?:https?|ftp|file)://\S+|\b[\w.+-]+@[\w.-]+\.\w+|(?:\+?\d[ -.()]*){9,}|\b[A-Za-z0-9_./+=-]{32,}|(?:/[A-Za-z0-9._-]+){2,}",
            "[标识]",
            s,
        )
        s = re.sub(
            r"(?im)^.*(?:password|authorization|credential|private key|api[_ -]?key|secret|access[_ -]?token|bearer |gold patch|reference answer|answer key|hidden test content|BEGIN .*KEY).*$",
            "[敏感行]",
            s,
        )
        return TOKEN.sub("[隐去]", secret.sub("[隐去]", s))

    return "\n".join(
        clean(scrub(x["reasoning_content"]))
        for x in messages
        if x["role"] == "assistant"
    )


TOKEN = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{20,}|Bearer\s+[A-Za-z0-9._\-]{20,}|ghp_[A-Za-z0-9]{20,})\b"
)
PEM = re.compile(
    r"-----BEGIN ([A-Z ]*PRIVATE KEY)-----\s*([A-Za-z0-9+/=\s]{48,})\s*-----END \1-----"
)
ASSIGN = re.compile(
    r"""(?im)(?:(?:api[_-]?key|access[_-]?token|password|secret[_-]?access[_-]?key)\s*["']?\s*[:=]\s*["']|^\s*(?:export\s+)?[\w-]*(?:api[_-]?key|access[_-]?token|password|secret[_-]?access[_-]?key)\s*=)([\w+/=-]{16,})"""
)
FIXTURE = re.compile(
    r"(?i)^(?:test|dummy|mock|example|placeholder|sample|your|insert|replace|fake|change.?me)[_-]|^x{8,}$"
)


def placeholder(v, context):
    # Exact public example from https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-files.html
    if len(v) == 40 and hashlib.sha256(v.encode()).hexdigest() == (
        "78314b11be2e581549ac1c4f616563fad3fdf0c3b71678f6e2299182080e0598"
    ):
        return True
    if re.fullmatch(r"[A-Z]+(?:_[A-Z]+){2,}", v) and re.search(
        r"(?i)example|placeholder|template", context
    ):
        return True
    if FIXTURE.match(v) or v == "AKIAIOSFODNN7EXAMPLE":
        return True
    if re.fullmatch(r"AKIA[A-Z0-9]{16}", v):
        return "SECRET" in v and "12345" in v
    # Plain-language test fixtures. A file name containing 'test' alone is insufficient.
    if (
        re.fullmatch(r"[a-z_-]+\d{0,3}", v)
        and "access" in v
        and "_" in v
        and len(set(v)) <= 12
    ):
        return True
    return bool(
        re.search(r"(?i)mock|dummy|fixture|fake", context)
        and "password" in v.lower()
        and re.fullmatch(r"[a-zA-Z]+", v)
        and re.search(r"[A-Z][a-z]+[A-Z][a-z]+", v)
    )


def text(content):
    if isinstance(content, str):
        return content
    return "\n".join(
        p if isinstance(p, str) else p["text"]
        for p in content or []
        if isinstance(p, str) or p.get("type") in ("text", "input_text", "output_text")
    )


def credential(s):
    for m in PEM.finditer(s):
        try:
            if len(base64.b64decode(re.sub(r"\s", "", m[2]), validate=True)) > 64:
                return "private_key"
        except ValueError:
            continue
    for m in secret.finditer(s):
        value = m.group()
        if value.startswith("eyJ"):
            return "signed_token"
        if value.startswith(("AIza", "gho_", "ghp_", "ghs_", "ghu_")):
            return "provider_token"
    for m in TOKEN.finditer(s):
        if not m[0].startswith(
            ("sk-ecdsa-", "sk-ssh-", "sk-ed25519")
        ) and not FIXTURE.match(m[0].split()[-1].removeprefix("sk-")):
            return "provider_token"
    for m in ASSIGN.finditer(s):
        v = m[1]
        if not placeholder(v, s[max(0, m.start() - 1000) : m.end() + 1000]):
            return "opaque_assignment"
    return None


def links(s):
    found = set()
    for v in urls(s):
        try:
            url = urlsplit(v)
            if url.hostname:
                found.add(
                    (
                        url.hostname.removeprefix("www."),
                        unquote(url.path).rstrip("/").lower(),
                    )
                )
        except ValueError:
            continue
    return found


def blind_rounds(messages):
    known = set()
    results = {}
    for m in messages:
        if m["role"] in ("system", "user"):
            known.update(links(text(m["content"])))
        elif m["role"] == "tool":
            results[m["tool_call_id"]] = text(m["content"])
    rounds = []
    for t, m in enumerate((m for m in messages if m["role"] == "assistant"), 1):
        calls = m.get("tool_calls", [])
        new = set()
        failed = 0
        for c in calls:
            body = results[c["id"]]
            new.update(links(body))
            fn = c["function"]
            if fn["name"] != "webterminal":
                continue
            try:
                ret = json.loads(body)
            except ValueError:
                continue
            asked = links(fn["arguments"].get("command", ""))
            if (
                isinstance(ret, dict)
                and asked
                and not asked & known
                and (ret.get("success") is False or ret.get("exit_code"))
                and re.search(r"\b404\b", str(ret.get("stderr") or ""))
            ):
                failed += 1
        if calls and len(calls) == failed:
            rounds.append([t, failed])
        known.update(new)
    return rounds


def excerpts(stream):
    views = {"a": [], "b": [], "focus": []}
    for i in range(12):
        block = stream[i * len(stream) // 12 : (i + 1) * len(stream) // 12]
        for mode, frac in (("a", 0.2), ("b", 0.8)):
            start = int(max(0, len(block) - 850) * frac)
            views[mode].append(block[start : start + 850])
        marks = [m.start() for m in META.finditer(block)]
        start = (
            max(0, min(len(block) - 1200, marks[len(marks) // 2] - 600)) if marks else 0
        )
        views["focus"].append(block[start : start + 1200] if marks else "")
    return views


def scan(messages, item):
    user = "\n".join(
        text(m["content"]) for m in messages if m["role"] == "user"
    ).lower()
    count = 0
    leak = None
    for m in messages:
        thought = m.get("reasoning_content", "")
        if m["role"] == "assistant":
            count += sum(hit[0].lower() not in user for hit in ROUTE.finditer(thought))
        parts = [text(m["content"]), thought]
        parts.extend(
            json.dumps(c["function"]["arguments"], ensure_ascii=False)
            for c in m.get("tool_calls", [])
        )
        for part in parts:
            leak = leak or credential(part)
    rounds = blind_rounds(messages) if item == "dr_tulu2_web" else []
    result = {"meta": count, "credential": leak, "all_unseen_404": rounds}
    if not leak and not blind(rounds) and count >= 15:
        result["views"] = excerpts(
            redact([dict(m, content=text(m["content"])) for m in messages], item)
        )
    return result


def blind(rounds):
    return len(rounds) >= 3 and sum(n for _, n in rounds) >= 12


def inspect(reader, row):
    reader.check(
        row["source_sha256"]
        == reader.digest(
            (
                json.dumps(row["source"], indent=2, ensure_ascii=False, allow_nan=False)
                + "\n"
            ).encode()
        )
    )
    records, _ = reader.source_rows(row["source"])
    messages, tools, trace = reader.project(records)
    reader.check(
        row["projection_sha256"] == reader.fingerprint([messages, tools])
        and not any(trace[k] for k in ("unpaired", "redacted", "thinking_mismatch"))
    )
    return dict(projection=row["projection_sha256"], **scan(messages, row["item"]))
