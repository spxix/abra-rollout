"""One decision per archived training sample. All consumers use this record."""

# Keep prior offline decisions immutable when the training policy changes.
POLICY = "partial-thinking"


def complete(row):
    return (
        row.get("termination") in ("stop", "end_turn")
        and row.get("ready_matches") is True
        and "incomplete" in row
        and not row["incomplete"]
    )


def selection(row):
    k3 = row.get("k3", {})
    selected = [a for a in row["attempts"] if a["run"] == row.get("archive_run")]
    a = selected[0] if len(selected) == 1 else {}
    trace = a.get("trace", {})
    from core.decisions import select

    stages = select(
        dict(
            k3=k3,
            trace=trace,
            complete=complete(row),
            score=row.get("score"),
            archive_verified=a.get("archive_verified"),
            replay_verified=row.get("replay_verified") and row.get("k3_consistent"),
        )
    )
    return dict(stages=stages, selected=all(stages.values()))
