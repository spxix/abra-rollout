"""Decode an answer as JSON, allowing one complete Markdown code fence."""

import json
import re

_FENCE = re.compile(r"(?P<marker>`{3,}|~{3,})[^`\r\n]*\r?\n")


def load_answer(text):
    if isinstance(text, str):
        block = text.strip()
        start = _FENCE.match(block)
        if start:
            body, _, end = block[start.end():].rpartition("\n")
            marker = start["marker"]
            end = end.strip()
            if len(end) >= len(marker) and not end.strip(marker[0]):
                return json.loads(body)
    return json.loads(text)
