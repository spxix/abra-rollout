"""Call the unmodified Linux evaluator on all published v2 references."""

import base64, json, os, sys, tempfile, traceback, zipfile, gzip
from pathlib import Path

ROOT = Path("/tests")
out = Path("/logs/verifier")
out.mkdir(parents=True, exist_ok=True)


def compare(x):
    import yaml
    import evaluation_ubuntu as official

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        task = x["folder"].split("/")[-1]
        isbn, sheet = task.split("_", 1)
        target = tmp / "save" / task
        target.mkdir(parents=True)
        gt = tmp / "gt" / sheet / task
        gt.mkdir(parents=True)
        for n, v in x["files"].items():
            if Path(n).name != n:
                raise ValueError()
            (gt / n).write_bytes(base64.b64decode(v, validate=True))
        official._G.update(
            gt_path=str(tmp / "gt"),
            save_path=str(tmp / "save"),
            use_no_and_sheetname=True,
            no_uno=False,
        )
        row = {
            "No.": int(isbn),
            "Sheet Name": sheet,
            "Categories": "",
            "Atomic actions": "",
        }
        entries = x["responses"]
        (target / (task + "_log.yaml")).write_text(
            yaml.safe_dump({"Success Count": len(entries), "Success Response": entries})
        )

        def grade(data):
            path = target / (task + "_1.xlsx")
            if data:
                path.write_bytes(data)
            else:
                path.unlink(missing_ok=True)
            record = official.evaluate_one_task((1, 0, row))
            return dict(
                status=record["status"],
                score=int(record["success"]),
                error=bool(record["error"]),
                references=len(x["files"]) // 2,
            )

        if x.get("control"):
            return dict(
                gold=grade(sorted(gt.glob("*.xlsx"))[0].read_bytes()),
                original=grade(base64.b64decode(x["seed"])),
                empty=grade(b""),
            )
        return grade(base64.b64decode(x["student"], validate=True))


def main():
    with tempfile.TemporaryDirectory() as td:
        with zipfile.ZipFile(ROOT / "engine.zip") as z:
            z.extractall(td)
        sys.path.insert(0, td)
        import evaluation_ubuntu as official

        try:
            return [
                compare(x)
                for x in json.loads(gzip.decompress((ROOT / "cases.gz").read_bytes()))
            ]
        finally:
            official.shutdown_process_instance()


try:
    result = main()
except Exception as e:
    result = dict(
        reason=type(e).__name__,
        where=[
            [Path(x.filename).name, x.lineno]
            for x in traceback.extract_tb(e.__traceback__)[-4:]
        ],
    )
(out / "result.json").write_text(json.dumps(result))
