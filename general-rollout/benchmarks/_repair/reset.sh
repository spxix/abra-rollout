# Run only inside a fresh disposable guest, before binding any model tools.
# Keep the tracked file list (including ignored-but-tracked files), never the old index.
set -euo pipefail
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
test "$(git rev-parse --show-toplevel)" = "$(pwd -P)"
test -d .git && test ! -L .git || exit 1
test "$(git rev-parse --git-common-dir)" = .git
test -z "$(find . -mindepth 2 -name .git -print -quit)"
git diff --quiet HEAD
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
git ls-files -z > "$scratch/files"
! git ls-files --stage | grep '^160000 ' > "$scratch/submodules"
test ! -s "$scratch/submodules"
rm -rf -- .git
git init -q --template= -b main
git config core.logAllRefUpdates false
git config user.name Evaluator
git config user.email evaluator@localhost
git --literal-pathspecs add -f --pathspec-from-file="$scratch/files" --pathspec-file-nul
export GIT_AUTHOR_DATE=2000-01-01T00:00:00Z GIT_COMMITTER_DATE=2000-01-01T00:00:00Z
git commit -qm baseline
test -z "$(git remote)"
test "$(git rev-list --count --all)" = 1
test ! -e .git/logs
test -z "$(git tag)"
