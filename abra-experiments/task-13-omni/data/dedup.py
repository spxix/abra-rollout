"""Exact overlap against the complete, verified evaluation and internal blacklist."""

import json
import unicodedata

import regex

from blacklist import EXPECTED, repo_name, require, rows
from freeze import HERE, D, digest

BREAK = regex.compile(r"[\p{P}\p{Z}\s]+")
CJK = regex.compile(r"[\p{Han}\p{Hiragana}\p{Katakana}\p{Hangul}\p{Bopomofo}]")


def windows(text):
    normalized = BREAK.sub(" ", unicodedata.normalize("NFKC", text).lower()).strip()
    words = normalized.split()
    for i in range(len(words) - 12):
        yield ("w", *words[i : i + 13])
    compact = normalized.replace(" ", "")
    start = 0
    for match in CJK.finditer(compact):
        first = max(start, match.start() - 12)
        end = min(match.start() + 1, len(compact) - 12)
        for i in range(first, end):
            yield ("c", compact[i : i + 13])
        start = max(start, end)


class CompactWindows:
    """Bound the development host footprint. Hash length-delimited normalized grams."""

    def __init__(self):
        self.keys = set()

    @staticmethod
    def key(parts):
        import hashlib

        return hashlib.blake2b(repr(parts).encode(), digest_size=16).digest()

    def update(self, grams):
        self.keys.update(map(self.key, grams))

    def isdisjoint(self, grams):
        return self.keys.isdisjoint(map(self.key, grams))

    def __len__(self):
        return len(self.keys)


class Blacklist:
    def __init__(self, storage=set):
        self.documents, self.document_proof = document_windows(storage)
        self.grams = storage()
        self.repos = set()
        self.tasks = set()
        self.sources = {}
        manifest = json.loads((HERE / "blacklist.json").read_text())
        require(set(manifest) == set(EXPECTED) | {"internal"})
        from blacklist import supplements

        extras = list(supplements())
        for slug, meta in manifest.items():
            path = D / "blacklist" / f"{slug}.jsonl"
            require(
                meta.get("count") == EXPECTED.get(slug, len(extras))
                and digest(path) == meta["sha256"],
                "blacklist incomplete",
            )
            self.sources[slug] = meta["sha256"]
            count = 0
            for row in rows(path):
                if slug == "internal":
                    require(
                        (row["id"], row["prompt"], row["group"]) == extras[count],
                        "internal changed",
                    )
                if slug == "deepswe":
                    self.repos.add(repo_name(row["group"]))
                if slug == "terminal":
                    self.tasks.add(row["id"])
                self.grams.update(windows(row["prompt"]))
                count += 1
            require(count == meta["count"])
        require(len(self.repos) == 91 and len(self.tasks) == 89)

    def hits(self, text):
        return not self.grams.isdisjoint(windows(text))


def document_windows(storage=set):
    """Include the same complete, ordered documents and wording as the AA-LCR adapter."""
    import hashlib
    import sys

    from freeze import ROOT

    sys.path.insert(0, str(ROOT / "general-rollout"))
    from benchmarks.aa_lcr import rows as lcr_rows

    lock = json.loads(
        (ROOT / "general-rollout/benchmarks/aa_lcr/source.json").read_text()
    )
    groups = set()
    grams = storage()
    proof = hashlib.sha256()
    count = 0
    for _, group, _, prompt, _ in lcr_rows(lock):
        count += 1
        groups.add(group)
        proof.update(hashlib.sha256(prompt).digest())
        grams.update(windows(prompt.decode()))
    require(count == 100 and len(groups) == 30)
    return grams, dict(
        source=lock["revision"],
        groups=len(groups),
        questions=count,
        windows=len(grams),
        sha256=proof.hexdigest(),
    )
