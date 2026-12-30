"""Explicit per-asset archive and publication commands. Never part of delivery."""

import http.client
import json
import os
import re
import subprocess
import time
import uuid

from . import check, compact, read, upstream
from .assets import delivery, fingerprint, registry


def archive(row, receipt):
    """Only bind an immutable address for this data ID. Never overwrite a binding."""
    item = receipt.get("data", receipt)
    name = row["data_id"]
    asset = item["asset_id"]
    uri = item["oss_uri"]
    check(
        item.get("data_id", name) == name and re.fullmatch(r"occ_[A-Za-z0-9_-]+", asset)
    )
    check(
        re.fullmatch(
            r"oss://[A-Za-z0-9.-]+/(?:[A-Za-z0-9_-]+/)*"
            + re.escape(name)
            + r"/[A-Za-z0-9_-]+/?",
            uri,
        )
    )
    check((row["asset_id"], row["oss_uri"]) in [(None, None), (asset, uri)])
    row.update(asset_id=asset, oss_uri=uri)


def spx(*args):
    cmd = [os.environ.get("OCC_SPX", "spx"), "asset", "occ", *map(str, args)]
    result = subprocess.run(cmd, check=True, capture_output=True)
    return json.loads(result.stdout)


def inspect_archive(folder, row):
    local = spx("push", folder, "--dry-run")
    check(local["dry_run"] and local["data_id"] == row["data_id"] == folder.name)
    paths = {str(f.relative_to(folder)) for f in folder.rglob("*") if f.is_file()}
    check(
        paths == {f["path"] for f in local["files"]}
        and len(paths) == local["file_count"]
    )
    return local


def verify_archive(local, receipt):
    remote = spx("get", receipt["asset_id"])
    remote = remote.get("record", remote)
    for k in ("asset_id", "oss_uri"):
        check(remote[k] == receipt[k])
    for k in ("data_id", "content_md5", "file_count", "total_bytes"):
        check(remote[k] == local[k])

    def files(d):
        return sorted((x["path"], x["size"], x["md5"]) for x in d["files"])

    check(files(remote) == files(local))
    return {
        k: remote[k]
        for k in (
            "asset_id",
            "oss_uri",
            "data_id",
            "content_md5",
            "file_count",
            "total_bytes",
        )
    }


def existing(row, local):
    previous = spx("ls", "--data-id", row["data_id"])
    check(previous["count"] == len(previous["items"]))
    prior = [
        v
        for v in previous["items"]
        if v["data_id"] == row["data_id"] and v["content_md5"] == local["content_md5"]
    ]
    check(len(prior) <= 1)
    return prior[0] if prior else None


def push(folder, row):
    local = inspect_archive(folder, row)
    receipt = existing(row, local)
    if receipt is None:
        try:
            receipt = spx(
                "push",
                folder,
                "--raw-path",
                row["raw_path"],
                "--description",
                row["description"],
            )
        except subprocess.CalledProcessError as exc:
            # Large image sets can finish committing after the gateway timed out.
            if exc.returncode != 4 and b"504" not in (exc.stderr or b""):
                raise
            for delay in (5, 10, 20, 30, 60, 90, 120):
                time.sleep(delay)
                receipt = existing(row, local)
                if receipt is not None:
                    break
            if receipt is None:
                raise
    return verify_archive(local, receipt)


def card(row):
    check(row["asset_id"] and row["oss_uri"])
    archive(dict(row), row)
    name = row["data_id"]
    description = row.get("card_description", row["description"])
    check(isinstance(description, str) and 0 < len(description) <= 50)
    title = f"[Data Card] {name}"
    body = [
        f"数据id：{name}",
        f"原始数据路径：{row['raw_path']}",
        f"occ数据路径：{row['oss_uri']}",
        f"介绍：{description}",
    ]
    check(
        all(len(x.splitlines()) == 1 and "\n" not in x and "\r" not in x for x in body)
    )
    check(re.fullmatch(r"[^:\r\n]+: /.+", row["raw_path"]))
    return {
        "zh_cn": {
            "title": title,
            "content": [[{"tag": "text", "text": line}] for line in body],
        }
    }


def send(payload, chat_id, identity):
    data = dict(
        receive_id=chat_id, msg_type="post", content=compact(payload), uuid=identity
    )
    headers = {
        "Authorization": "Bearer " + os.environ["FEISHU_TENANT_ACCESS_TOKEN"],
        "Content-Type": "application/json; charset=utf-8",
    }
    conn = http.client.HTTPSConnection("open.feishu.cn", timeout=60)
    try:
        conn.request(
            "POST",
            "/open-apis/im/v1/messages?receive_id_type=chat_id",
            body=compact(data).encode(),
            headers=headers,
        )
        response = conn.getresponse()
        check(response.status == 200)
        answer = json.load(response)
        check(answer["code"] == 0 and answer["data"]["message_id"])
        return answer["data"]["message_id"]
    finally:
        conn.close()


def run(root, action, name, *, chat_id=None, receipt=None):
    check(action in ("upload", "card", "send-card"))
    check((action == "send-card") == bool(chat_id))
    check(action == "upload" or receipt is None)
    cfg = read(root / "release.json")
    out = delivery(cfg)
    with registry(out, readonly=action == "card") as rows:
        row = rows[name]
        folder = out / row["path"]
        check(row["sha256"] == fingerprint(folder))
        check(upstream()[3].check_release_dir(folder)["ok"])
        if row["type"] == "mixture":
            from .recipe import contents

            contents(folder)
        if action == "upload":
            if receipt:
                archive(row, read(receipt))
            elif not row["asset_id"]:
                archive(row, push(folder, row))
            return row["asset_id"]
        payload = card(row)
        if action == "card":
            return payload
        check(re.fullmatch(r"oc_[a-zA-Z0-9]+", chat_id))
        if row.get("message_id"):
            check(row["chat_id"] == chat_id)
            return row["message_id"]
        identity = str(
            uuid.uuid5(uuid.NAMESPACE_URL, compact([chat_id, name, row["oss_uri"]]))
        )
        message = send(payload, chat_id, identity)
        row.update(chat_id=chat_id, message_id=message)
        return message
