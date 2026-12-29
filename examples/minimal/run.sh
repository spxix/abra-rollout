#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"

if (( $# > 1 )) || [[ $# == 1 && $1 != --dry-run ]]; then
  echo "usage: $0 [--dry-run]" >&2
  exit 2
fi

abra run ff27eb4d386e38758c741aa6fae94750afba7985 \
  --repo abranext \
  --cases "$HERE/cases.json" \
  --build-flag '{"disable-dag-filter":true}' \
  --concurrency 2 \
  --samples 1 "$@"
