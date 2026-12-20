#!/usr/bin/env bash
# systemd から呼ぶ。作業ディレクトリはリポジトリ直下、Compose は非対話の -T。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
JOB="${1:?job name required}"
LOCK_DIR="${JOB_LOCK_DIR:-$ROOT/data/locks}"
mkdir -p "$LOCK_DIR"
exec 9>"$LOCK_DIR/${JOB}.lock"
if ! flock -n 9; then
  echo "job=${JOB} skipped overlapping"
  exit 0
fi
docker compose run --rm -T crawler python -m boatrace_crawler.cli job "$JOB"
