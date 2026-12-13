"""One decision per archived training sample. All consumers use this record."""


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
            trace.get("turns")
            and trace.get("missing") == 0
            and trace.get("redacted") == 0
            and k3.get("missing_thinking_turns") == 0
            and not k3.get("redacted")
        ),
        tools=trace.get("unpaired") == 0,
    )
    return dict(stages=stages, selected=all(stages.values()))
