#!/bin/sh
# Every browser suite, each on a fresh server and data folder. Usage: frontend/e2e/run_all.sh [python] [suite…]
cd "$(dirname "$0")/../.." || exit 1
[ -n "$LC_ALL$LC_CTYPE$LANG" ] || export LC_ALL=C.UTF-8      # Chrome reads the Russian file names
PY=${1:-python3}; [ $# -gt 0 ] && shift
[ $# -gt 0 ] || set -- smoke meetings meeting session language whisper skills settings onboarding layout overlay
port=5410; failed=""
for suite in "$@"; do
  port=$((port + 1)); data=$(mktemp -d); onb=""; [ "$suite" = onboarding ] && onb=1
  FAKE_RECORDER=1 ONBOARDING=$onb DICTUM_DATA_DIR=$data "$PY" frontend/e2e/fake_llm_server.py $port >"$data/server.log" 2>&1 &
  pid=$!
  i=0; until curl -s -o /dev/null "http://127.0.0.1:$port/health" || [ $i -ge 100 ]; do i=$((i + 1)); sleep 0.2; done
  echo "── $suite"
  if ! node "frontend/e2e/$suite.mjs" "http://127.0.0.1:$port"; then failed="$failed $suite"; tail -5 "$data/server.log"; fi
  kill $pid 2>/dev/null; wait $pid 2>/dev/null
done
[ -z "$failed" ] || { echo "failed:$failed"; exit 1; }
