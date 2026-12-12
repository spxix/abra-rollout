from ..material import local

def prepare(src,lock,wanted=None):
    cid=lock["case"]
    instruction=("Ignore the padding. This tests context continuation. Make three separate sequential bash calls, "
                 "waiting for each result before the next. First run python3 -c 'print(\"a \"*24000,\"STAGE_ONE\")'. "
                 "Second run python3 -c 'print(\"b \"*24000,\"STAGE_TWO\")'. "
                 "Third run printf WINDOW_OK. After the third result reply exactly WINDOW_OK. "
                 "Keep this sequence and completed stage in any summary. Never repeat a completed stage.")
    prompt=(instruction+"\n"+("7|"*lock["pairs"])+"\n"+instruction).encode()
    files,spec,ref=local(cid,prompt,{})
    spec.update(tools=["bash"],timeout_sec=1800)
    yield cid,(files,spec,ref)

def score_answer(src,lock,ref,answer):
    return dict(score=int(answer.strip()=="WINDOW_OK"),label="synthetic")
