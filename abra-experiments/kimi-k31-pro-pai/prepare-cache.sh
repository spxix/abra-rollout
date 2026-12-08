#!/usr/bin/env bash
set -euo pipefail
umask 022

seed=/SPXvePFS/users/elric/run/k31-h20-inference/20261106-k31-jit-cache-r01/humming-0.1.16
root=/SPXvePFS/users/wndai/kimi-k31-pro-h20-v03
target=$root/humming-0.1.16
if [[ -f "$target/.seed-complete" ]]; then exit 0; fi
mkdir -p "$root"
stage=$(mktemp -d "$root/.prepare-humming.XXXXXX")
export stage
find "$seed" -mindepth 1 -maxdepth 1 -print0 |
  xargs -0 -r -P 24 -n 16 bash -c 'cp -aL --reflink=auto -t "$stage" -- "$@"' _
test -n "$(find "$stage" -mindepth 1 -maxdepth 1 -print -quit)"
chmod -R u+rwX "$stage"
touch "$stage/.seed-complete"
mv -T "$stage" "$target"
echo "Private Humming cache is ready at $target"
