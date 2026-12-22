"""Check text and multi-diagram tasks with the same per-part and first-error criteria."""

import base64, json, os, zipfile
from pathlib import Path, PurePosixPath
from concurrent.futures import ThreadPoolExecutor
from admit import (
    DATA,
    read,
    sha,
    hf,
    guard,
    require,
    digest,
    filter_rows,
    freeze,
)
from figures import fingerprint, originals, base
from filters import reject, sensitive
from full_pool import CHECK, STORE
from judged import score, submit, link, picture
from benchmarks import phys


def additional(*, full=False):
    block = base()
    hashes = {h for group in block.values() for h, _ in group}
    bits = [b for group in block.values() for _, b in group if b is not None]
    for name in () if full else ("phys", "geometry"):
        keep = read(DATA / (name + "-figures.json"))
        for n, _, raw in originals(name):
            if sha(n.encode()) not in keep:
                continue
            h, b = fingerprint(raw)
            require(h == keep[sha(n.encode())])
            hashes.add(h)
            bits.append(b)
    with zipfile.ZipFile(next(hf("phys"))) as z:
        for n in sorted(z.namelist()):
            if not n.endswith(".json"):
                continue
            r = json.loads(z.read(n))
            imgs = r["question_image_list"]
            if (
                r["difficulty"] not in ("medium", "difficult")
                or not full
                and len(imgs) == 1
            ):
                continue
            blobs = [z.read(str(PurePosixPath(n).parent / p)) for p in imgs]
            signatures = [fingerprint(raw) for raw in blobs]
            if any(
                h in hashes or any((b ^ v).bit_count() <= 24 for v in bits)
                for h, b in signatures
            ):
                yield "duplicate_image"
                continue
            q = r["question_structure"]
            keys = ["sub_question_" + str(i + 1) for i in range(len(r["answer"]))]
            if (
                not keys
                or set(q) != {"context", *keys}
                or set(r["explanation_steps"]) != set(keys)
                or not all(isinstance(x, str) and x.strip() for x in r["answer"])
            ):
                yield "structure"
                continue
            prompt = "\n".join(
                [q["context"]] + [str(i + 1) + ". " + q[k] for i, k in enumerate(keys)]
            )
            texts = json.dumps(r, ensure_ascii=False)
            weights = [len(r["explanation_steps"][k]) for k in keys]
            if (
                not all(weights)
                or reject(prompt)
                or sensitive(texts)
                or guard.CODE.search(texts)
            ):
                yield "quality"
                continue
            for h, b in () if full else signatures:
                hashes.add(h)
                bits.append(b)
            ref = dict(
                question=prompt,
                answers=r["answer"],
                steps=[r["explanation_steps"][k] for k in keys],
                weights=weights,
            )
            yield (
                dict(
                    origin=n,
                    family=guard.normal(q["context"]),
                    stratum=r["difficulty"],
                    prompt=prompt,
                    reference=ref,
                    pictures=[
                        [base64.b64encode(raw).decode(), sha(raw)] for raw in blobs
                    ],
                ),
                [texts],
            )


def validate(row):
    ref, submitted = submit("phys", row)
    if row["pictures"]:
        ref = dict(
            ref, image_url=[link(base64.b64decode(b)) for b, _ in row["pictures"]]
        )
    uid = sha(row["id"].encode())
    result = score("phys", ref, submitted, "publisher-" + uid, shared=True)
    return dict(
        identity=uid,
        images=len(row["pictures"]),
        passed=result["score"] == 1
        and result["diagram_needed"] == bool(row["pictures"])
        and not any(result["first_error"]),
        gold=result,
    )


def run():
    match = guard.mapped()
    rows, stat = filter_rows("phys", additional(), matcher=match, defer_dedup=True)
    require(stat["raw"] == 99)
    panel = STORE / "phys-extra.json"
    freeze(panel, rows)
    print("additional", len(rows), stat["excluded"], flush=True)
    known = []
    for mode in ["text", "multi"]:
        ref = dict(
            question="Three separate squares of side 2 cm are blue. Find their total area."
            if mode == "text"
            else "The two diagrams show two separate groups of squares. Each square has side 2 cm. Find total blue area across both groups.",
            answers=["12 cm²" if mode == "text" else "24 cm²"],
            weights=[2],
            steps=[
                [
                    "Compute area per square as 4 cm².",
                    "Multiply by the total number of blue squares.",
                ]
            ],
        )
        if mode == "multi":
            ref["image_url"] = [link(picture())] * 2
        for ok in (True, False):
            value = ref["answers"][0] if ok else "2 cm²"
            response = (
                "Step 1: Area per square is 4 cm². Step 2: Total for "
                + ("3" if mode == "text" else "6")
                + " blue squares is "
                + value
                + "."
            )
            out = score("phys", ref, response, "control-" + mode + str(ok), shared=True)
            known.append(out)
            print(
                mode,
                ok,
                out["score"],
                out["first_error"],
                out["diagram_needed"],
                flush=True,
            )
            require(
                out["score"] == int(ok)
                and out["first_error"] == ([0] if ok else [2])
                and out["diagram_needed"] == (mode == "multi")
            )
    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(validate, rows))
    freeze(
        CHECK / "phys.extra.json",
        dict(
            panel=stat,
            scope=digest(panel),
            adapter=digest(Path(phys.__file__)),
            known=known,
            results=results,
        ),
    )
    print("additional", len(rows), sum(x["passed"] for x in results))


if __name__ == "__main__":
    os.umask(0o077)
    run()
