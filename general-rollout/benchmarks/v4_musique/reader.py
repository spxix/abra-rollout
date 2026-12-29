"""Bounded ranking results. Every title and paragraph comes from this case only."""

import json, re, sys
from pathlib import Path


def answer(pages, action, args):
    if action == "search":
        terms = set(re.findall(r"\w+", args["query"].casefold()))

        def rank(page):
            title = set(re.findall(r"\w+", page["title"].casefold()))
            text = set(re.findall(r"\w+", page["text"].casefold()))
            return 3 * len(terms & title) + len(terms & text)

        offset = args.get("offset", 0)
        if type(offset) != int or offset < 0:
            return {"error": "Invalid offset"}
        ranked = sorted(pages, key=rank, reverse=True)
        return {
            "results": [
                {"id": z["id"], "title": z["title"]}
                for z in ranked[offset : offset + 5]
            ],
            "total": len(pages),
        }
    if action == "read_page":
        for page in pages:
            if page["id"] == args["id"] and type(args["id"]) == int:
                return page
    return {"error": "Unknown page. Search the collection first."}


if __name__ == "__main__":
    pages = json.loads(Path(__file__).with_name("pages.json").read_bytes())
    if sys.argv[1] == "init":
        if not pages or len({p["id"] for p in pages}) != len(pages):
            raise ValueError("inventory")
    else:
        print(
            json.dumps(
                answer(pages, sys.argv[1], json.load(sys.stdin)), ensure_ascii=False
            )
        )
