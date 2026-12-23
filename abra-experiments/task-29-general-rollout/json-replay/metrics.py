"""Reconcile corrected published membership, stage totals and per-source statistics."""

from redeliver import *
from copy import deepcopy


def add(c, delta):
    for k, value in delta.items():
        c[k] = c.get(k, 0) + value
        require(c[k] >= 0)


def collect():
    a = summary.flash_view()
    changes = read(OUT / "corrections.json")
    views = read(OUT / "releases.json")["versions"]
    usage = read(OUT / "usage.json")
    base = deepcopy(a["sources"])
    a["flash"] = views
    old = measured()
    fresh = {
        x["original_id"]: x
        for p in (BASE / "measured").glob("*.json")
        for x in read(p)["rows"]
    }
    examples = {}
    for h, x in changes["changes"].items():
        if not x["score"]:
            continue
        k = x["dataset"]
        n = x["batch"]
        b = a["batches"][n - 1]
        before = old[h]
        row = read(BASE / "decisions" / k / (h + ".json"))
        require(
            before["batch"] == n
            and row["case_sha256"] == before["case"]
            and x["eligible"]
        )
        sup = before[S]
        kept = x.get("added", False)
        stage = "retained" if kept else "screen_excluded"
        inc = Counter(full_score=1, base_eligible=1, loss=-1, zero=-1)
        inc[stage] += 1
        if kept:
            m = fresh.pop(row[H])
            seq = m["parts"]
            inc.update(
                tracks=1, segments=len(seq), original_tokens=m["original_tokens"]
            )
            for z in seq:
                inc.update({k: z[k] for k in (F, S, "turns", "images", "thought")})
            require(inc[S] == sup)
            for flag in m["flags"]:
                require(flag in summary.FLAGS)
                inc[flag] += 1
                inc[flag + "_tokens"] += sup
            examples.setdefault(
                k,
                dict(
                    dataset=k,
                    batch=n,
                    sample=row["sample"],
                    identity=row["identity"],
                    case_sha256=row["case_sha256"],
                    sample_sha256=h,
                ),
            )
        for c in (
            a["totals"],
            b["totals"],
            b["categories"][DOMAIN[k]],
            a["sources"][k],
            a["classes"][DOMAIN[k]],
        ):
            add(c, inc)
        for target in (b["stages"], a["stages"]):
            for key, val in [
                ("rows", 1),
                ("output", row["usage"]["outputTokens"]),
                ("supervision", sup),
            ]:
                add(target, {"loss_" + key: -val, stage + "_" + key: val})
    require(not fresh)
    updates = {}
    for k, c in a["sources"].items():
        p = base[k]
        require(
            c["reserved"] == c["scored"] + c.get("pending", 0)
            and c["scored"] == c.get("loss", 0) + c["full_score"]
        )
        require(
            c["full_score"]
            == c["retained"] + c.get("base_excluded", 0) + c.get("screen_excluded", 0)
        )
        if k not in ALL:
            require(c == p)
        for field in (F, S, "segments", "turns", "images", "tracks"):
            require(c[field] == views[V2]["sources"][k].get(field, 0))
        updates[k] = {
            field: dict(before=p[field], after=c[field], delta=c[field] - p[field])
            for field in ("full_score", "retained", S)
        }
    require(
        sum([Counter(b["totals"]) for b in a["batches"]], Counter())
        == Counter(a["totals"])
    )
    for key in ("retained", "screen_excluded", "loss", "pending", "total"):
        require(
            sum(b["stages"].get(key + "_rows", 0) for b in a["batches"])
            == a["stages"][key + "_rows"]
        )
    add(a["review_usage"], usage["review"])
    add(
        a["screening_reasons"],
        {k: z for k, z in changes["review"].items() if k != "requests"},
    )
    for name in ("corrections", "usage", "releases", "audit"):
        a["evidence"]["checks/json-replay/" + name + ".json"] = file_sha(
            OUT / (name + ".json")
        )
    summary.validate(a)
    freeze(
        OUT / "collection.json",
        dict(
            denominator=changes["denominator"],
            full=a["totals"],
            categories=a["classes"],
            sources=a["sources"],
            changes=updates,
            examples=examples,
            stages=a["stages"],
            reviews=a["review_usage"],
            reasons=a["screening_reasons"],
            evidence=a["evidence"],
            batches=[
                {k: b[k] for k in ("batch", "totals", "categories", "stages")}
                for b in a["batches"]
            ],
        ),
    )
    return a, updates, examples


if __name__ == "__main__":
    try:
        setup()
        a, updates, ex = collect()
        for k in ALL:
            print(k, updates[k])
        tables = summary.tables(a)
        print(a["totals"], a["screening_reasons"])
        (summary.DOC / "summary.html").write_text(summary.html(a["flash"][V3]))
    except Exception as exc:
        failure(exc)
        sys.exit(1)
