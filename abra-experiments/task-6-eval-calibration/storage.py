"""Shanghai corpus only. No RAM policy attachments or business bucket mutations."""

import concurrent.futures as cf, fcntl, json, sys, uuid, urllib.parse, re
from release import H, P, D, q, live_sandboxes
from sync_and_build import aliyun_keys
import oss2
from aliyunsdkcore.client import AcsClient
from aliyunsdkcore.request import CommonRequest

ACCOUNT = "1961882798746698"
ROLE = "abra-officeqa-corpus-reader"
ARN = f"acs:ram::{ACCOUNT}:role/{ROLE}"
END = "https://oss-cn-shanghai.aliyuncs.com"
TRUST = {
    "Version": "1",
    "Statement": [
        dict(
            Effect="Allow",
            Action="sts:AssumeRole",
            Principal={"Service": ["sandbox.aliyuncs.com", "fc.aliyuncs.com"]},
        )
    ],
}
LEDGER = H / "storage.json"


def mount():
    return dict(
        bucketName=q.read(LEDGER)["bucket"],
        bucketPath="/pdfs",
        mountDir="/app/corpus",
        readOnly=True,
        endpoint="https://oss-cn-shanghai-internal.aliyuncs.com",
        roleArn=ARN,
    )


def ram(action, **args):
    c = AcsClient(*aliyun_keys(), "cn-shanghai", auto_retry=False)
    req = CommonRequest()
    req.set_domain("ram.aliyuncs.com")
    req.set_version("2015-05-01")
    req.set_action_name(action)
    req.set_protocol_type("https")
    req.set_method("POST")
    req.set_accept_format("json")
    for k, v in dict(RoleName=ROLE, **args).items():
        req.add_query_param(k, v)
    return json.loads(c.do_action_with_exception(req))


def policy(name):
    principal = [f"arn:sts::{ACCOUNT}:assumed-role/{ROLE}/*"]
    resource = "acs:oss:*:*:" + name
    return dict(
        Version="1",
        Statement=[
            dict(
                Effect="Allow",
                Principal=principal,
                Action=["oss:GetObject"],
                Resource=[resource + "/pdfs/*"],
            ),
            dict(
                Effect="Allow",
                Principal=principal,
                Action=["oss:ListObjects"],
                Resource=[resource],
                Condition={"StringLike": {"oss:Prefix": ["pdfs/*"]}},
            ),
        ],
    )


def buckets():
    service = oss2.Service(oss2.AuthV4(*aliyun_keys()), END, region="cn-shanghai")
    return {
        x.name for x in oss2.BucketIterator(service) if x.location == "oss-cn-shanghai"
    }


def bucket(name):
    return oss2.Bucket(
        oss2.AuthV4(*aliyun_keys()),
        END,
        name,
        connect_timeout=120,
        region="cn-shanghai",
    )


def check_role(m):
    role = ram("GetRole")["Role"]
    assert role["Arn"] == ARN and role["Description"] == m["batch_id"]
    trust = json.loads(urllib.parse.unquote(role["AssumeRolePolicyDocument"]))
    assert trust == TRUST
    policies = ram("ListPoliciesForRole")
    assert not policies.get("IsTruncated") and not policies["Policies"]["Policy"]
    return role["RoleId"]


def check_bucket(b):
    assert b.get_bucket_acl().acl == "private"
    assert b.get_bucket_public_access_block().block_public_access is True
    assert json.loads(b.get_bucket_policy().policy) == policy(b.bucket_name)


def manifest():
    path = P / "manifest.json"
    assert (
        q.sha(path.read_bytes()) == q.read(H / "corpus-check.json")["manifest_sha256"]
    )
    rows = q.read(path)
    assert (
        len(rows) == len(set(x[0] for x in rows)) == 1435
        and sum(x[1] for x in rows) == 13337488777
    )
    assert all(re.fullmatch(r"pdfs/[^/]+\.pdf", x[0]) for x in rows)
    return rows


def verify():
    m = q.read(LEDGER)
    assert buckets() == set(q.read(P / "oss.json")["names"]) | {m["bucket"]}
    assert check_role(m) == m["role_id"]
    b = bucket(m["bucket"])
    check_bucket(b)
    rows = manifest()
    assert {x.key: x.size for x in oss2.ObjectIterator(b)} == {k: n for k, n, h in rows}
    return dict(
        observed_at=q.now(),
        objects=len(rows),
        bytes=sum(x[1] for x in rows),
        private=True,
        block_public_access=True,
        attached_policies=0,
        retained_business_buckets=22,
    )


def provision():
    assert (
        (D / "verified.json").exists() and not q.active_runs() and not live_sandboxes()
    )
    rows = manifest()
    before = set(q.read(P / "oss.json")["names"])
    if not LEDGER.exists():
        assert len(before) == 22 and buckets() == before
        try:
            ram("GetRole")
        except Exception as e:
            if getattr(e, "error_code", None) != "EntityNotExist.Role":
                raise
        else:
            raise ValueError("pre-existing role")
        batch = str(uuid.uuid4())
        q.save(
            LEDGER,
            dict(
                batch_id=batch,
                prepared_at=q.now(),
                bucket="abra-officeqa-v2-" + batch[:12],
                role=ARN,
                trust=TRUST,
                retention="long-term",
                baseline="baseline.json",
            ),
            True,
        )
    m = q.read(LEDGER)

    def mark(**kw):
        m.update(kw)
        q.save(LEDGER, m)

    name = m["bucket"]
    b = bucket(name)
    if "bucket_requested" not in m:
        assert buckets() == before and name not in before
        mark(bucket_requested=q.now())
        result = b.create_bucket(oss2.BUCKET_ACL_PRIVATE)
        mark(bucket_request_id=result.request_id)
    assert m.get("bucket_request_id") and buckets() == before | {name}
    if "block_request_id" not in m:
        mark(block_request_id=b.put_bucket_public_access_block(True).request_id)
    assert (
        b.get_bucket_acl().acl == "private"
        and b.get_bucket_public_access_block().block_public_access is True
    )
    if "role_requested" not in m:
        mark(role_requested=q.now())
        result = ram(
            "CreateRole",
            AssumeRolePolicyDocument=json.dumps(TRUST),
            Description=m["batch_id"],
        )
        mark(role_request_id=result["RequestId"], role_id=result["Role"]["RoleId"])
    assert check_role(m) == m["role_id"]
    if "policy_request_id" not in m:
        mark(
            policy_request_id=b.put_bucket_policy(json.dumps(policy(name))).request_id,
            policy=policy(name),
        )
    check_bucket(b)
    existing = {x.key for x in oss2.ObjectIterator(b)}
    assert existing <= {x[0] for x in rows}

    def transfer_once(row, present):
        k, n, h = row
        data = (P / k).read_bytes()
        assert len(data) == n and q.sha(data) == h and data.startswith(b"%PDF-")
        if not present:
            b.put_object(
                k,
                data,
                headers={
                    "x-oss-forbid-overwrite": "true",
                    "Content-Type": "application/pdf",
                    "x-oss-meta-sha256": h,
                },
            )
        remote = b.get_object(k)
        assert remote.content_length == n and q.sha(remote.read()) == h

    def transfer(row):
        import time

        for attempt in range(3):
            try:
                present = (
                    row[0] in existing if attempt == 0 else b.object_exists(row[0])
                )
                transfer_once(row, present)
                return
            except Exception as e:
                if attempt == 2 or getattr(e, "status", 0) in (400, 401, 403):
                    raise
                time.sleep(2**attempt)

    with cf.ThreadPoolExecutor(6) as pool:
        for i, _ in enumerate(pool.map(transfer, rows), 1):
            if i % 50 == 0:
                print("verified", i, flush=True)
    mark(verified=verify(), sha256_readback=len(rows))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(1)
    try:
        with (P / "run.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if sys.argv[1] == "verify":
                print(verify())
            elif sys.argv[1] == "provision":
                provision()
            else:
                raise ValueError("action")
    except Exception as e:
        import traceback

        code = getattr(e, "error_code", getattr(e, "code", None))
        rid = getattr(e, "request_id", None)
        code = code if re.fullmatch(r"[\w.-]{1,100}", str(code)) else None
        rid = rid if re.fullmatch(r"[\w-]{10,100}", str(rid)) else None
        if rid:
            q.save(
                H / "storage-errors" / (rid + ".json"),
                dict(
                    observed_at=q.now(),
                    code=code,
                    request_id=rid,
                    http=getattr(e, "status", None),
                ),
            )
        print(
            type(e).__name__,
            code,
            rid,
            [t.lineno for t in traceback.extract_tb(e.__traceback__)],
        )
        sys.exit(1)
