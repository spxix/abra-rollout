"""Test-only file access guard inherited by local Python workers."""

import atexit, json, os, re, sys

count = denied = 0
log = os.environ.get("ABRA_ACCESS_AUDIT")


def check(event, args):
    global count, denied
    if (
        event not in ("open", "os.listdir", "os.scandir", "os.chdir")
        or not args
        or not isinstance(args[0], (str, bytes))
    ):
        return
    count += 1
    name = os.fsdecode(args[0])
    if re.search(
        r"/(?:abra-experiments|abra-tasks|\.private)/(?:task-[1-7](?:-|/|$)|general-eval(?:/|$))",
        os.path.realpath(name),
    ):
        denied += 1
        raise PermissionError("historical path blocked")


def report():
    with open(log, "a") as f:
        f.write(json.dumps(dict(pid=os.getpid(), checked=count, denied=denied)) + "\n")


if log:
    sys.addaudithook(check)
    atexit.register(report)
