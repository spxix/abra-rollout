"""Synthetic Pi continuation checks. These isolated snapshots never enter benchmark scores."""

from live import G, prepare, encoded, need
import sys, os

fixture = b"""from ..material import local

def prepare(src,lock,wanted=None):
    cid=lock["case"]
    if lock["pairs"]==0:
        yield cid,local(cid,b"Return only the integer 17+25.",{"expected":"42"})
        return
    instruction=("Ignore the padding. This tests context continuation. Make three separate sequential bash calls, "
                 "waiting for each result before the next. First run python3 -c 'print(\\"a \\"*24000,\\"STAGE_ONE\\")'. "
                 "Second run python3 -c 'print(\\"b \\"*24000,\\"STAGE_TWO\\")'. "
                 "Third run printf WINDOW_OK. After the third result reply exactly WINDOW_OK. "
                 "Keep this sequence and completed stage in any summary. Never repeat a completed stage.")
    if lock.get("accumulate"):
        instruction=("This tests context continuation. Ignore padding. Make exactly 13 sequential bash calls, "
            "one per reply. For each integer N from 1 through 13 run python3 -c 'print(N, chr(97)*0 + (chr(97)+chr(32))*24000, N)' "
            "substituting the current integer for both N values. Wait for each result. Preserve the latest completed "
            "number and this instruction in any summary, never repeat a completed number. After result 13 reply exactly WINDOW_OK.")
    prompt=(instruction+"\\n"+("7|"*lock["pairs"])+"\\n"+instruction).encode()
    files,spec,ref=local(cid,prompt,{})
    spec.update(tools=["bash"],timeout_sec=1800)
    yield cid,(files,spec,ref)

def score_answer(src,lock,ref,answer):
    return dict(score=int(answer.strip()==ref.get("expected","WINDOW_OK")),label="synthetic")
"""


def setup(commit, window, pairs, accumulate=False, service=None):
    need(window in (320000, 400000))
    cid = f"continuation-{window}-{pairs}" + ("-multi" if accumulate else "")
    directory = G / "benchmarks/arena"
    overrides = {
        directory / "__init__.py": fixture,
        directory / "source.json": encoded(
            dict(case=cid, pairs=pairs, synthetic=True, accumulate=accumulate)
        ),
    }
    if pairs == 0:
        need(window == 400000 and not accumulate)
    elif window == 400000:
        # A production single-turn task has no follow-up tool step. Exercise its
        # exact budget with a tool in this diagnostic snapshot only.
        backend = G / "backends/abra.py"
        branch = b"(320000, 65536) if tools else (400000, 131072)"
        need(backend.read_bytes().count(branch) == 1)
        overrides[backend] = backend.read_bytes().replace(branch, b"(400000, 131072)")
    suffix = "-" + service.split("-")[-1] if service else ""
    prepare(
        commit, "round3-" + cid + suffix, {"arena": [cid]}, overrides, service=service
    )


def python_control(commit, service):
    import json
    from live import private, read

    d = G / "benchmarks/science_python"
    with (private / "pools/round3/science_python_candidates.jsonl").open() as stream:
        tools = json.loads(next(stream))["tools"]
    lock = dict(read(d / "source.json"), synthetic=True, tools=tools)
    fixture = r"""
def prepare(src,lock,wanted=None):
    prompts={
      "state":"Call stateful_python_code_exec twice. First execute x=41 followed by x+=1 on a new line. In the second call print(x). Return result= followed by its value.",
      "isolation":"Call stateful_python_code_exec once to print(int('x' in globals())). Return result= followed by the printed integer.",
      "direct":"Do not use tools. Compute 17+25 and return result= followed by the integer."
    }
    for cid,prompt in prompts.items():
        if wanted is not None and cid not in wanted:continue
        ref=dict(input=[dict(role="user",content=prompt)],answer="0" if cid=="isolation" else "42",template_metadata=dict(output_regex=r"result=(\d+)"))
        yield cid,material(dict(prompt=prompt,tools=lock["tools"],reference=ref))
"""
    prepare(
        commit,
        "round3-python-strict",
        dict(science_python=["state", "isolation", "direct"]),
        {
            d / "__init__.py": (d / "__init__.py").read_bytes() + fixture.encode(),
            d / "source.json": encoded(lock),
        },
        service=service,
    )


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[2] == "python-control":
        python_control(sys.argv[1], sys.argv[3])
        sys.exit()
    setup(
        sys.argv[1],
        int(sys.argv[2]),
        int(sys.argv[3]),
        "--accumulate" in sys.argv,
        sys.argv[sys.argv.index("--service") + 1] if "--service" in sys.argv else None,
    )
