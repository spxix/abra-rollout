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
    tokens = k3.get("full_tokens")
    turns, missing = trace.get("turns"), trace.get("missing")
    stages = dict(
        complete=complete(row),
        full_score=row.get("score") == 1,
        original=bool(
            a.get("archive_verified")
            and row.get("replay_verified")
            and row.get("k3_consistent")
        ),
        length=type(tokens) is int and tokens <= 400000,
        thinking=bool(
            type(turns) is int
            and type(missing) is int
            and 0 <= missing < turns
            and trace.get("normal_missing", 0) == missing
            and trace.get("pi_missing", missing)
            == trace.get("projection_missing", missing)
            == missing
            and not trace.get("thinking_mismatch")
            and trace.get("redacted") == k3.get("redacted") == 0
            and k3.get("missing_thinking_turns") == missing
            and k3.get("assistant_turns", turns) == turns
        ),
        tools=trace.get("unpaired") == 0,
    )
    return dict(stages=stages, selected=all(stages.values()))
