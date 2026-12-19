"""Paired summaries and masked adjudication. Private derivations stay under .data."""

import json, os, sys, time, uuid, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.files import read, sha, encoded, freeze
from core import grade, ledger
from core.quota import exhausted
from backends import abra
from history import HERE, STORE, recover
from probe import GEN, KD

MODELS = {"gen": GEN, "kd": KD}


def invoke(group, slot, c, body):
    folder = HERE / "calls" / group / slot
    dest = STORE / group / (slot + ".json")
    with ledger.locked(folder):
        if (folder / "result.json").exists():
            r = read(folder / "result.json")
            assert r["body"] == sha(encoded(body))
            if r.get("valid"):
                saved = read(dest)
                assert sha(saved["text"].encode()) == r["hash"]
                return saved["text"], r
            return None, r
        q = grade.quota(c)
        assert not q.paused()
        endpoint = abra.provider(c)
        url = endpoint["baseUrl"].rstrip("/")
        ident = str(uuid.uuid4())
        rec = dict(
            id=ident,
            at=abra.now(),
            body=sha(encoded(body)),
            model=c["model"],
            messages=sha(encoded(body["messages"])),
            url=sha(url.encode()),
            effort=body["reasoning_effort"],
            limit=body["max_completion_tokens"],
        )
        freeze(folder / "receipt.json", rec)
        req = urllib.request.Request(
            url + "/chat/completions",
            json.dumps(body, ensure_ascii=False).encode(),
            {
                "Authorization": "Bearer " + endpoint["apiKey"],
                "Content-Type": "application/json",
            },
        )
        out = dict(**rec, valid=False, match=True, thinking=0, stop=None)
        text = ""
        start = time.monotonic()
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                req, timeout=900
            ) as stream:
                out["status"] = stream.status
                for line in stream:
                    if not line.startswith(b"data:"):
                        continue
                    if line[5:].strip() == b"[DONE]":
                        break
                    data = json.loads(line[5:])
                    if data.get("error"):
                        if exhausted(line.decode(errors="replace")):
                            q.stop(ident, group)
                        raise RuntimeError("model")
                    out["match"] &= data.get("model") == c["model"]
                    if data.get("usage"):
                        out.update(
                            input=data["usage"]["prompt_tokens"],
                            output=data["usage"]["completion_tokens"],
                        )
                    for a in data.get("choices", []):
                        text += a["delta"].get("content") or ""
                        out["thinking"] += len(
                            a["delta"].get("reasoning_content") or ""
                        )
                        if a.get("finish_reason") in (
                            "stop",
                            "length",
                            "content_filter",
                            "tool_calls",
                        ):
                            out["stop"] = a["finish_reason"]
            out["valid"] = bool(out["match"] and out["stop"] and "input" in out)
        except urllib.error.HTTPError as e:
            out["status"] = e.code
            if exhausted(e.read().decode(errors="replace")):
                q.stop(ident, group)
        except Exception as e:
            out["error"] = type(e).__name__
        out.update(
            chars=len(text.strip()),
            seconds=round(time.monotonic() - start, 2),
            hash=sha(text.encode()),
        )
        if out["valid"]:
            freeze(dest, dict(text=text))
        freeze(folder / "result.json", out)
        print(
            abra.now(),
            group,
            slot,
            {
                k: out.get(k)
                for k in (
                    "status",
                    "match",
                    "stop",
                    "input",
                    "output",
                    "chars",
                    "seconds",
                    "error",
                )
            },
            flush=True,
        )
        return text if out["valid"] else None, out


def one(i, row):
    d = recover(row)
    info = dict(
        index=i,
        arm=row["arm"],
        key=row["key"],
        cut=row["cut"],
        before=d["before"],
        input=d["input"],
        split=d["split"],
        observed=len(d["observed"].strip()),
    )
    with ThreadPoolExecutor(2) as pool:
        calls = {
            a: pool.submit(
                invoke, "pairs", f"{i:02}-{a}", c, dict(d["request"], model=c["model"])
            )
            for a, c in MODELS.items()
        }
    results = {a: f.result()[1] for a, f in calls.items()}
    if not all(x["valid"] for x in results.values()):
        return
    assert len({x["messages"] for x in results.values()}) == 1
    assert all(x["input"] == d["input"] for x in results.values())
    freeze(HERE / "pairs" / f"{i:02}.json", dict(info, results=results))


def main(fn, start, end, workers):
    os.umask(0o077)
    STORE.mkdir(exist_ok=True, mode=0o700)
    assert all(
        (p.stat().st_mode & 0o777) == 0o700
        for p in (STORE, STORE.parent, STORE.parent.parent)
    )
    rows = read(HERE / "states.json")
    with ThreadPoolExecutor(workers) as pool:
        work = {pool.submit(fn, i, rows[i]): i for i in range(start, end)}
        for t in as_completed(work):
            try:
                t.result()
            except Exception as e:
                import traceback

                print(
                    "check",
                    work[t],
                    type(e).__name__,
                    [
                        (f.name, f.lineno)
                        for f in traceback.extract_tb(e.__traceback__)[-4:]
                    ],
                    flush=True,
                )


if __name__ == "__main__":
    main(one, *map(int, sys.argv[1:]))
