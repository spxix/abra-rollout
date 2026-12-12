from ..material import local

def prepare(src,lock,wanted=None):
    cid=lock["case"]
    instruction=("Ignore the numeric padding. This is a context test. First use bash exactly once to run "
                 "printf WINDOW_OK. After seeing its output reply exactly WINDOW_OK and stop. "
                 "If the tool already ran before summarization, just give the final reply.")
    prompt=(instruction+"\n"+("7|"*lock["pairs"])+"\n"+instruction).encode()
    files,spec,ref=local(cid,prompt,{})
    spec.update(tools=["bash"],timeout_sec=1800)
    yield cid,(files,spec,ref)

def score_answer(src,lock,ref,answer):
    return dict(score=int(answer.strip()=="WINDOW_OK"),label="synthetic")
