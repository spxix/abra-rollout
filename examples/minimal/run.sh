#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"

abra run ff27eb4d386e38758c741aa6fae94750afba7985 \
  --sandbox v2 \
  --cases "$HERE/cases.json" \
  --build-flag '{"disable-dag-filter":true}' \
  --concurrency 2 \
  --samples 1
