"""OCC asset pipeline. Only review and deliver can contact the configured Judge."""

import argparse
import fcntl
import os
import sys
import traceback
from pathlib import Path

from . import private


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "deliver",
            "capture",
            "review",
            "ingest",
            "measure",
            "release",
            "mix",
            "verify",
            "extract-recipe",
            "upload",
            "card",
            "send-card",
        ],
    )
    parser.add_argument("root", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--judge-workers", type=int, default=128)
    parser.add_argument(
        "--offline", action="store_true", help="Only reuse existing Judge evidence"
    )
    parser.add_argument(
        "--experiment", type=Path, help="Frozen experiment.json for historical import"
    )
    parser.add_argument("--recipe", type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--data-id", help="Single data ID from reports/assets.json")
    parser.add_argument(
        "--receipt",
        type=Path,
        help="Record an existing archive receipt without uploading",
    )
    parser.add_argument("--chat-id", help="Feishu chat for explicit send-card only")
    parser.add_argument(
        "--output",
        type=Path,
        help="Extract recipe and statistics outside the OCC directory",
    )
    args = parser.parse_args()
    if args.action == "extract-recipe":
        if args.output is None:
            parser.error("--output is required")
        from .recipe import extract

        extract(args.root, args.output)
        return
    if args.output is not None:
        parser.error("--output is for extract-recipe only")
    if args.action in ("upload", "card", "send-card"):
        if not args.data_id:
            parser.error("--data-id is required")
        if (args.action == "send-card") != bool(args.chat_id):
            parser.error("only send-card requires --chat-id")
        if args.receipt and args.action != "upload":
            parser.error("--receipt requires upload")
        if args.offline and (
            args.action == "send-card" or args.action == "upload" and not args.receipt
        ):
            parser.error("external actions are disabled offline")
        from . import compact
        from .publish import run

        print(
            compact(
                run(
                    args.root.absolute(),
                    args.action,
                    args.data_id,
                    chat_id=args.chat_id,
                    receipt=args.receipt,
                )
            )
        )
        return
    if args.data_id or args.receipt or args.chat_id:
        parser.error("unexpected asset options")
    if args.action in ("deliver", "capture") and not args.config:
        parser.error("--config is required")
    if args.action == "mix" and not args.recipe:
        parser.error("--recipe is required")
    root = private(args.root.absolute())
    actions = (
        ["capture", "ingest", "review", "measure", "release"]
        if args.action == "deliver"
        else [args.action]
    )
    for action in actions:
        with (root / ("." + action + ".lock")).open("a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if action == "capture":
                from .capture import run

                run(root, args.config, args.workers)
            elif action == "review":
                from .capture import prepare_review

                prepare_review(root, args.experiment, args.judge_workers, args.offline)
            elif action == "ingest":
                from .ingest import run

                run(root, args.workers)
            elif action == "measure":
                from .measure import run

                run(root, args.workers)
            elif action == "mix":
                from .mix import run

                run(root, args.recipe)
            else:
                from .release import run

                run(root, action, args.workers)
                if action == "verify" and args.recipe:
                    from .mix import run as verify_mix

                    verify_mix(root, args.recipe, verify_only=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)
            ],
        )
        if str(exc) == "reconcile OCC source errors":
            print(
                "Check release.pending.json against source evidence before approving release.json"
            )
        sys.exit(1)
