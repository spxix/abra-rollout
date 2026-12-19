"""Match the same five actions on either side of a cut to one historical reference set."""


def windows(root, r):
    events, ms, ans = load(root, r)
    steps = paired(ms)
    report = []
    for kind in ["read", "bash"]:
        obs = []
        for i, (t, n, args, v, err) in enumerate(steps):
            if kind != n:
                continue
            name = args.get("path" if n == "read" else "command")
            arg = digest(
                json.dumps(
                    args, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                ).encode()
            )
            obs.append(
                [t, i, arg, digest(v.encode()) if name and v else "", len(v), err]
            )
        for ix, c in enumerate(r["cuts"]):
            low = r["cuts"][ix - 1]["at"] if ix else 0
            high = r["cuts"][ix + 1]["at"] if ix + 1 < len(r["cuts"]) else len(ans)
            a = [s for s in obs if low < s[0] <= c["at"]][-5:]
            b = [s for s in obs if c["at"] < s[0] <= high][:5]
            if kind == "read":
                exact = 0
                for t, i, k, h, _, err in b:
                    previous = next(
                        (s for s in reversed(obs) if s[1] < i and s[2] == k), None
                    )
                    exact += int(
                        bool(
                            previous
                            and previous[0] < c["first"]
                            and previous[3] == h
                            and h
                        )
                    )
                need(exact == c["first5_exact"])
            if len(a) < 5 or len(b) < 5:
                continue
            # Freeze the reference before BOTH windows. Exclude even earlier calls
            # in the same assistant turn, and any messages retained at the cut.
            ref = {}
            for t, i, k, h, length, err in obs:
                if t >= min(a[0][0], c["first"]):
                    break
                ref[k] = h

            def flags(series):
                return [
                    int(len(h) == 64 and length >= 200 and h == ref.get(k))
                    for t, i, k, h, length, err in series
                ]

            first, second = flags(a), flags(b)
            report.append(
                dict(
                    seq=ix + 1,
                    kind=kind,
                    left=first,
                    right=second,
                    prior=len(ref),
                    span=[a[0][0], b[-1][0]],
                )
            )
    return report


def main():
    import os
    from pathlib import Path
    from concurrent.futures import ThreadPoolExecutor
    from history import HERE, ARMS, cases, remote
    from core.files import read, freeze

    os.umask(0o077)
    code = (
        Path(__file__).read_text().split("def main():")[0]
        + """
root,rows=json.load(sys.stdin)
sys.stdout.buffer.write(gzip.compress(json.dumps([windows(root,r) for r in rows]).encode()))
"""
    )

    def unit(arm):
        path = HERE / "windows" / (arm + ".json")
        if path.exists():
            return
        ref = {
            r["key"]: r for p in (HERE / "audit" / arm).glob("*.json") for r in read(p)
        }
        rows = [
            dict(
                r,
                cuts=[
                    {k: v for k, v in c.items() if k in ("at", "first", "first5_exact")}
                    for c in ref[r["key"]]["cuts"]
                ],
            )
            for r in cases(arm)
            if r["compact"]
        ]
        out = {}
        for i in range(0, len(rows), 12):
            pack = rows[i : i + 12]
            data = remote(code, pack)
            out.update({r["key"]: v for r, v in zip(pack, data, strict=True)})
        freeze(path, out)
        print(arm, len(out), sum(map(len, out.values())), flush=True)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(unit, ARMS))


if __name__ == "__main__":
    main()
