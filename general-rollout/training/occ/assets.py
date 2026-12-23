"""Local asset registry, separate from the immutable contents of each release."""

import fcntl
import os
from contextlib import contextmanager
from pathlib import Path

from core.files import encoded, write

from . import ROOT, check, digest, private, read, sha
from .naming import SOURCES, normalize

DEFAULT = ROOT.parent / "general-rollout-traj"
KINDS = {"dataset": "datasets", "mixture": "mixtures"}
DIRECTORIES = ("datasets", "mixtures", "legacy", "reports")


def delivery(cfg, *, create=False):
    folder = Path(cfg.get("root", DEFAULT))
    for p in [folder, *(folder / name for name in DIRECTORIES)]:
        if create:
            private(p)
        check(p.resolve() == p and p.is_dir() and p.stat().st_mode & 0o777 == 0o700)
    check(not any((folder / k).exists() for k in ("cards", "occ")))
    return folder


def fingerprint(folder):
    check(folder.is_dir() and folder.resolve() == folder)
    manifest = {}
    for file in sorted(folder.rglob("*")):
        check(not file.is_symlink())
        if file.is_dir():
            continue
        check(file.is_file())
        manifest[str(file.relative_to(folder))] = sha(file)
    return digest(encoded(manifest))


def record(cfg, version, asset, group, totals):
    name = SOURCES[group[0]["item"]]["name"]
    desc = f"{name}，{len(group):,} 条合格原轨，完成整轨审计和 OCC 校验。"
    if len(desc) > 50:
        desc = f"{name}，{len(group):,} 条原轨。"
    if version in cfg.get("history_only", []):
        desc = f"{name} 旧版，仅供历史回溯。"
    if len(desc) > 50:
        desc = f"{len(group):,} 条原轨，完成整轨审计和 OCC 校验。"
    return entry(cfg, version, asset, "dataset", desc, totals)


def entry(cfg, version, asset, kind, desc, totals):
    check(normalize(asset) == asset)
    path = Path(KINDS[kind]) / asset
    return dict(
        data_id=asset,
        type=kind,
        asset_id=None,
        oss_uri=None,
        path=str(path),
        version=version,
        raw_path=cfg["raw"],
        description=desc,
        totals=totals,
        sha256=fingerprint(Path(cfg.get("root", DEFAULT)) / path),
    )


@contextmanager
def registry(out, *, readonly):
    # Lock the directory, not an inode replaced on each atomic manifest update.
    folder = out / "reports"
    path = folder / "assets.json"
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH if readonly else fcntl.LOCK_EX)
        check(not path.is_symlink())
        if readonly:
            check(path.is_file())
        doc = read(path) if path.exists() else {"assets": {}}
        rows = doc["assets"]
        for name, row in rows.items():
            check(
                row["data_id"] == name == normalize(name)
                and row["path"] == KINDS[row["type"]] + "/" + name
                and Path(name).name == name
                and name not in ("", ".", "..")
            )
            check((row["asset_id"] is None) == (row["oss_uri"] is None))
        yield rows
        if not readonly:
            raw = encoded({"assets": dict(sorted(rows.items()))})
            if not path.exists() or path.read_bytes() != raw:
                write(path, raw, replace=True)
    finally:
        os.close(fd)


def reconcile(out, expected, versions, *, kind="dataset", verify_only=False):
    with registry(out, readonly=verify_only) as rows:
        for key, value in expected.items():
            check(value["type"] == kind)
            if key not in rows:
                check(not verify_only)
                rows[key] = value
            for field, v in value.items():
                if field not in ("asset_id", "oss_uri"):
                    check(rows[key][field] == v)
        check(
            {
                k
                for k, r in rows.items()
                if r["type"] == kind and r["version"] in versions
            }
            == expected.keys()
        )
        check(
            {p.name for p in (out / KINDS[kind]).iterdir()}
            == {k for k, v in rows.items() if v["type"] == kind}
        )
