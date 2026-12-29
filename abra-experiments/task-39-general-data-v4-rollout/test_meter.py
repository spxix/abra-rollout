"""Boundary cases use real encoders. No model inference or platform submission."""

import base64, io, shlex
from PIL import Image
from sources import HERE, save
from training import bundle, BOOT
from training.flash import original, version
from training.occ.measure import measure
from core.decisions import select
from core.files import encoded
from backends.analysis_host import ssh


def boundary():
    cases = [
        (" a", 399966),
        (" a", 399967),
        (" naïve", 160000),
        ("<<" * 100 + " a", 4100),
    ]
    legacy = ssh(
        "umask 077; python3 -B -c "
        + shlex.quote(
            BOOT.split("    for item in data")[0]
            + """
    for x,n in data['jobs']:
        ms=[dict(role="user",content="test"),dict(role="assistant",reasoning_content=x*n,content="done")]
        print(reader.encode(tok,ms,[])[3]['full_tokens'])
"""
        ),
        encoded(dict(bundle=bundle(), jobs=cases)),
    )
    evidence = []
    for i, ((x, n), old) in enumerate(zip(cases, legacy.splitlines(), strict=True)):
        ms = [
            dict(role="user", content="test"),
            dict(role="assistant", reasoning_content=x * n, content="done"),
        ]
        row = original(ms, [], dict(turns=1, missing=0, unpaired=0, redacted=0))
        size = row["flash1214"]["full_tokens"]
        row.update(
            complete=True,
            replay_verified=True,
            archive_verified=True,
            score=1,
            k3={"full_tokens": int(old)},
        )
        passed = all(select(row).values())
        assert passed == (size <= 400000)
        evidence.append(dict(legacy=int(old), flash=size, selected=passed))
    assert [r["flash"] for r in evidence[:2]] == [400000, 400001]
    assert evidence[2]["legacy"] > 400000 and evidence[2]["selected"]
    assert evidence[3]["legacy"] <= 400000 and not evidence[3]["selected"]
    buf = io.BytesIO()
    Image.new("RGB", (240, 320)).save(buf, format="PNG")
    pic = {
        "type": "image_url",
        "image_url": {
            "url": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        },
    }
    ms = [
        dict(role="user", content=[pic, dict(type="text", text="test")]),
        dict(role="assistant", reasoning_content="first", content="one"),
        dict(role="user", content="continue"),
        dict(role="assistant", reasoning_content="second", content="two"),
    ]
    full = original(ms, [], dict(turns=2, missing=0, unpaired=0, redacted=0))
    a = measure(dict(messages=ms[:2]), details=True)
    ms[1]["mask"] = True
    b = measure(dict(messages=ms), details=True)
    assert (
        a["spans"] + b["spans"] == full["spans"]
        and a["supervision_tokens"] + b["supervision_tokens"]
        == full["flash1214"]["supervision_tokens"]
    )
    assert (
        1 == a["images"] == b["images"] and a["image_tokens"] == b["image_tokens"] > 1
    )
    result = dict(
        version=version(),
        boundary=evidence,
        image=full["flash1214"],
        spans=full["spans"],
    )
    print(evidence, full["flash1214"])
    save(HERE / "meter.json", result)


if __name__ == "__main__":
    boundary()
