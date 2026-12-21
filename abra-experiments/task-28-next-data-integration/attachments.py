"""Pinned publisher payloads referenced by the audited SWE release and AppWorld engine."""

import sources as s


def app(key):
    p = s.RAW / key / "data-0.2.0.bundle"
    return dict(
        revision="0.2.0",
        **s.get("https://s3.us-west-2.amazonaws.com/appworld.dev/data-0.2.0.bundle", p),
    )


if __name__ == "__main__":
    s.secure()
    s.run("bundle", ["appworld"], app)
    key = "swe_original"
    s.HUB[key] = "SWE-Gym/SWE-Gym"
    s.PIN[s.HUB[key]] = "bb94ed9e39bbeb96a7fcbfb533b80f25a7fd59cb"
    s.CHOOSE[key] = r"data/train-.*parquet"
    s.run("hub", [key], s.hub)
    s.run("data", [key], s.acquire)
