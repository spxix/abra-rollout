"""Exercise the existing image judgment path on a synthetic, non-benchmark diagram."""

import base64, struct, zlib, os, json
from gateway import (
    HERE,
    PRIVATE,
    CHECK,
    JUDGE,
    grade,
    ledger,
    freeze,
    read,
    require,
    replay,
    sha,
)


def picture():
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data))
        )

    def rgb(x, y):
        return (
            b"\x11\x33\xff"
            if 40 <= y < 88 and any(k <= x < k + 48 for k in (14, 80, 146))
            else b"\xff" * 3
        )

    pix = b"".join(b"\0" + b"".join(rgb(x, y) for x in range(208)) for y in range(128))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 208, 128, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(pix))
        + chunk(b"IEND", b"")
    )


def main():
    root = PRIVATE / "diagram"
    freeze(root / "schedule.json", dict(judge=JUDGE))
    s = ledger.Sample("finevision", "synthetic", 1)
    image = picture()
    ref = dict(
        question="How many separate blue squares appear in this diagram?",
        answer="the exact number of blue squares in the attached image",
        image_url="data:image/png;base64," + base64.b64encode(image).decode(),
    )
    records = []
    for a in ("3", "4"):
        dest = root / a
        proof = dict(
            identity=dict.fromkeys(["run", "session", "task"], "synthetic_visual")
        )
        try:
            r = grade.routed_judge(dest, s, ref, a, JUDGE, proof, CHECK / "judge-slots")
            require(r == replay.recorded_judge(root, s, ref, a, folder=dest))
            records.append(dict(expected=int(a == "3"), score=r["score"], replay=True))
        except Exception as exc:
            records.append(
                dict(
                    error=type(exc).__name__,
                    http=[read(p).get("status") for p in dest.glob("*.http")],
                )
            )
            break
    freeze(HERE / "checks/visual.json", dict(image_sha256=sha(image), results=records))
    print(records)


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(CHECK):
        main()
