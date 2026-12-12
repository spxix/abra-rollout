from ..material import local

def prepare(src,lock,wanted=None):
    cid=lock["case"]
    if lock["pairs"]==0:
        yield cid,local(cid,b"Return only the integer 17+25.",{"expected":"42"})
        return
    instruction=("Ignore the padding. This tests context continuation. Make three separate sequential bash calls, "
                 "waiting for each result before the next. First run python3 -c 'print(\"a \"*24000,\"STAGE_ONE\")'. "
                 "Second run python3 -c 'print(\"b \"*24000,\"STAGE_TWO\")'. "
                 "Third run printf WINDOW_OK. After the third result reply exactly WINDOW_OK. "
                 "Keep this sequence and completed stage in any summary. Never repeat a completed stage.")
    if lock.get("accumulate"):
        instruction=("This tests context continuation. Ignore padding. Make exactly 13 sequential bash calls, "
            "one per reply. For each integer N from 1 through 13 run python3 -c 'print(N, chr(97)*0 + (chr(97)+chr(32))*24000, N)' "
            "substituting the current integer for both N values. Wait for each result. Preserve the latest completed "
            "number and this instruction in any summary, never repeat a completed number. After result 13 reply exactly WINDOW_OK.")
    prompt=(instruction+"\n"+("7|"*lock["pairs"])+"\n"+instruction).encode()
    files,spec,ref=local(cid,prompt,{})
    spec.update(tools=["bash"],timeout_sec=1800)
    yield cid,(files,spec,ref)

def score_answer(src,lock,ref,answer):
    return dict(score=int(answer.strip()==ref.get("expected","WINDOW_OK")),label="synthetic")
