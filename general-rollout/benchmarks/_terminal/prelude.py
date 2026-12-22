"""Keep task-specific verifier setup without the online Ubuntu/uv bootstrap."""

import re


def prepare(script):
    start = re.search(r"(?m)^[ \t]*(?:uvx|pytest)\s", script)
    if not start:
        if "cd " in script or "mkdir " in script or "pytest" not in script:
            raise ValueError("unrecognized terminal test launcher")
        return ""
    prefix = script[: start.start()].replace("\\\n", " ")
    # Drop only network package installation and uv activation. Keep the
    # publisher's working-directory checks, generated fixtures and exports.
    lines = []
    body = []
    for line in prefix.splitlines():
        if re.match(r"^\s*(?:apt-get|apt|curl|pip3?|uv pip|python3? -m pip)\s", line):
            continue
        if re.match(r"^\s*(?:source|\.)\s+.*(?:\.local/bin/env|\.cargo/env)", line):
            continue
        body.append(line)
        if not line.strip() or line.strip().startswith("#"):
            continue
        lines.append(line)
    if [l.strip().split()[0] for l in lines] in ([], ["if", "echo", "exit", "fi"]):
        return ""
    return "\n".join(body) + "\n"
