import csv, io, re, unicodedata, zipfile
from .._closed import clean_answer, payload, source, verdict
from ..material import local

dependencies = ("_closed.py", "_llm_judge.py")


def templates(lock):
    text = source(lock, "README.md").read_text()
    prompt = re.search(r'prompt = """(.*?)"""', text, re.S)[1]
    system, user = re.findall(
        r"```\n(.*?)\n```",
        text.split("## Scoring Approach", 1)[1].split("<details>", 1)[0],
        re.S,
    )
    return prompt, system, user


def rows(lock):
    prompt, system, user = templates(lock)
    with (
        source(lock, "AA-LCR_Dataset.csv").open(encoding="utf-8-sig", newline="") as f,
        zipfile.ZipFile(source(lock, "extracted_text/AA-LCR_extracted-text.zip")) as z,
    ):
        names = {}
        for info in z.infolist():
            if info.is_dir():
                continue
            name = (
                info.filename
                if info.flag_bits & 0x800
                else info.filename.encode("cp437").decode()
            )
            key = unicodedata.normalize("NFC", name)
            if key in names:
                raise ValueError("ambiguous document name")
            names[key] = info
        for i, r in enumerate(csv.DictReader(f), 1):
            group = "lcr/" + r["document_category"] + "/" + r["document_set_id"] + "/"
            docs = []
            for filename in r["data_source_filenames"].split(";"):
                with z.open(
                    names[unicodedata.normalize("NFC", group + filename)]
                ) as stream:
                    docs.append(io.TextIOWrapper(stream, encoding="utf-8").read())
            if not all(docs) or not r["answer"]:
                raise ValueError("incomplete LCR evidence")
            text = "\n\n".join(
                f"BEGIN DOCUMENT {j}:\n{doc}\nEND DOCUMENT {j}"
                for j, doc in enumerate(docs, 1)
            )
            ref = dict(
                system=system,
                user=user,
                question=r["question"],
                answer=r["answer"],
                question_id=r["question_id"],
            )
            yield (
                f"lcr-{i:03}",
                group,
                len(docs),
                prompt.format(documents_text=text, question=r["question"]).encode(),
                ref,
            )


def prepare(src, lock, wanted=None):
    for cid, _, _, prompt, ref in rows(lock):
        if wanted is None or cid in wanted:
            yield cid, local(cid, prompt, ref)


def judge_payload(ref, answer, model):
    answer = clean_answer(answer)
    if not answer.strip():
        raise ValueError("missing final answer")
    user = ref["user"].format(
        question=ref["question"], official_answer=ref["answer"], candidate_answer=answer
    )
    return payload(model, ref["system"], user)
