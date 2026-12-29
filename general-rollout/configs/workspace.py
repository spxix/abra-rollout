"""Resolve private stores only for a pinned worktree nested in its own repository."""

from pathlib import Path


def store(name):
    root = Path(__file__).resolve().parents[2]
    path = root / name
    if root.parent.name == ".local" and path.is_symlink() and (root / ".git").is_file():
        parent = root.parent.parent
        target = parent / name
        git = (root / ".git").read_text().strip().removeprefix("gitdir: ")
        if (
            Path(git).resolve().parent == parent / ".git/worktrees"
            and (Path(git) / "gitdir").read_text().strip() == str(root / ".git")
            and path.resolve() == target
            and target.stat().st_mode & 0o777 == 0o700
            and target.stat().st_uid == root.stat().st_uid
        ):
            return target
        raise ValueError("invalid linked worktree store")
    return path
