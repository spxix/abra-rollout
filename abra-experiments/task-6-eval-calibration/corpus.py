"""Fetch pinned publisher bytes into the restricted cache and verify every page."""

import concurrent.futures as cf, hashlib, json, os, re, time
from pathlib import Path
import requests

os.umask(0o077)
HERE = Path(__file__).resolve().parent
P = HERE.parents[1] / ".private" / HERE.name
REV = "65a2b315780417bc50d7bfe6e5bdb904e63fda65"
BASE = "https://huggingface.co/datasets/databricks/officeqa-pro-v2/resolve/" + REV + "/"


def get(url):
    assert url.startswith("https://huggingface.co/")
    r = requests.get(
        url,
        headers={
            "Authorization": "Bearer " + (P.parent / "hf_token.key").read_text().strip()
        },
        timeout=(20, 120),
    )
    r.raise_for_status()
    return r


def fetch(item):
    name, size, h = item
    p = P / name
    for i in range(4):
        try:
            data = p.read_bytes() if p.exists() else get(BASE + name).content
            assert len(data) == size and hashlib.sha256(data).hexdigest() == h
            if not p.exists():
                tmp = p.with_suffix(".part")
                tmp.write_bytes(data)
                tmp.replace(p)
            return
        except Exception as e:
            if i == 3:
                raise RuntimeError(
                    (
                        type(e).__name__,
                        getattr(getattr(e, "response", None), "status_code", None),
                    )
                ) from None
            time.sleep(2**i)


def pages(item):
    import pymupdf

    pymupdf.TOOLS.mupdf_display_errors(False)
    with pymupdf.open(P / item[0]) as doc:
        assert len(doc) > 0
        for page in doc:
            assert not page.get_text().strip()
        return len(doc)


def run():
    (P / "pdfs").mkdir(exist_ok=True)
    fetch(
        (
            "officeqa_pro_v2.csv",
            224826,
            "7e253ed35c2ad80f365140beacb4549f21733c9072938bf35cea41879b76182b",
        )
    )
    url = (
        "https://huggingface.co/api/datasets/databricks/officeqa-pro-v2/tree/"
        + REV
        + "/pdfs?limit=1000"
    )
    rows = []
    while url:
        r = get(url)
        for x in r.json():
            assert (
                re.fullmatch(r"pdfs/[^/]+\.pdf", x["path"])
                and x["size"] == x["lfs"]["size"]
            )
            rows.append((x["path"], x["size"], x["lfs"]["oid"]))
        url = r.links.get("next", {}).get("url")
    rows.sort()
    assert (
        len(rows) == len(set(x[0] for x in rows)) == 1435
        and sum(x[1] for x in rows) == 13337488777
    )
    (P / "manifest.json").write_text(json.dumps(rows))
    with cf.ThreadPoolExecutor(6) as pool:
        for i, _ in enumerate(pool.map(fetch, rows)):
            if i % 50 == 0:
                print("verified", i + 1, flush=True)
    with cf.ProcessPoolExecutor(2) as pool:
        n = sum(pool.map(pages, rows))
    (HERE / "corpus-check.json").write_text(
        json.dumps(
            dict(
                revision=REV,
                pdfs=len(rows),
                pages=n,
                text_pages=0,
                bytes=sum(x[1] for x in rows),
                manifest_sha256=hashlib.sha256(
                    (P / "manifest.json").read_bytes()
                ).hexdigest(),
            ),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(1)
    try:
        run()
    except Exception as e:
        print(
            type(e).__name__,
            e.args
            if type(e) is RuntimeError
            else getattr(getattr(e, "response", None), "status_code", None),
        )
        raise SystemExit(1)
