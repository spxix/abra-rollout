"""Single-case, immutable text pages. The title is a dictionary key, never a path."""

import json
import re
import sys
from pathlib import Path


def answer(pages, action, args):
    if action == "search":
        terms = set(re.findall(r"\w+", args["query"].casefold()))

        def rank(item):
            title, lines = item
            tokens = set(re.findall(r"\w+", (" ".join(lines)).casefold()))
            return len(tokens & terms) + 2 * len(
                set(re.findall(r"\w+", title.casefold())) & terms
            )

        return [
            dict(title=t, lines=len(lines))
            for t, lines in sorted(pages.items(), key=rank, reverse=True)
        ]
    if action == "read_page":
        title = args["title"]
        if title not in pages:
            return {"error": "Unknown title. Use search to list available pages."}
        return [[i, line] for i, line in enumerate(pages[title])]
    raise ValueError("Unknown reader action")


if __name__ == "__main__":
    pages = json.loads(Path(__file__).with_name("pages.json").read_bytes())
    action = sys.argv[1]
    if action == "init":
        if not pages or not all(isinstance(v, list) and v for v in pages.values()):
            raise ValueError("Invalid page bundle")
    else:
        print(
            json.dumps(answer(pages, action, json.load(sys.stdin)), ensure_ascii=False)
        )
