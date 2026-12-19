"""Check Task-20 model identities without recording credentials or provider output."""

import json, uuid, urllib.request, urllib.error
from pathlib import Path
from core import grade, ledger
from core.files import read, freeze, sha
from core.quota import exhausted
from backends import abra

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1"
GEN = read(BASE / "t20-main/config.json")
KD = read(BASE / "experiment.json")["config"]["judge"]


def check(label, c):
    d = HERE / "checks" / label
    with ledger.locked(d):
        p = abra.provider(c)
        q = grade.quota(c)
        assert not q.paused()
        model = c["model"]
        payload = json.dumps(
            dict(
                model=model,
                messages=[
                    dict(
                        role="user", content="Return only the integer sum of 17 and 25."
                    )
                ],
                reasoning_effort="max",
                max_completion_tokens=512,
                stream=True,
                stream_options={"include_usage": True},
            )
        ).encode()
        url = p["baseUrl"].rstrip("/")
        rec = dict(
            at=abra.now(),
            id=str(uuid.uuid4()),
            model=model,
            url=sha(url.encode()),
            sandbox=sha(abra.provider(c, sandbox=True)["baseUrl"].rstrip("/").encode()),
            body=sha(payload),
        )
        freeze(d / "receipt.json", rec)
        req = urllib.request.Request(
            url + "/chat/completions",
            payload,
            {
                "Content-Type": "application/json",
                "Authorization": "Bearer " + p["apiKey"],
            },
        )
        out = dict(match=True, reasoning=False, ok=False)
        s = ""
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                req, timeout=100
            ) as r:
                out["status"] = r.status
                for l in r:
                    if not l.startswith(b"data:") or b"[DONE]" in l:
                        continue
                    m = json.loads(l[5:])
                    if m.get("error") and exhausted(l.decode(errors="replace")):
                        q.stop(rec["id"], "probe")
                    out["match"] &= m.get("model") == model
                    for a in m.get("choices", []):
                        s += a["delta"].get("content") or ""
                        out["reasoning"] |= bool(a["delta"].get("reasoning_content"))
                        if a.get("finish_reason"):
                            out["stop"] = a["finish_reason"] == "stop"
                out["ok"] = s.strip() == "42"
        except urllib.error.HTTPError as e:
            out["status"] = e.code
            if exhausted(e.read().decode(errors="replace")):
                q.stop(rec["id"], "probe")
        except Exception as e:
            out["error"] = type(e).__name__
        freeze(d / "result.json", out)
        print(label, out, flush=True)


if __name__ == "__main__":
    for label, c in [("gen", GEN), ("kd", KD)]:
        check(label, c)
