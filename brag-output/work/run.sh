#!/bin/sh
# usage: brag-output/work/run.sh frames|stills [times] — seeds a throwaway data folder, serves the real app, renders
cd /Users/Ruslan_Kipchakbayev/Documents/GitHub/gigaam-transcriber
W=brag-output/work
data=$(mktemp -d)
ID=$(DICTUM_DATA_DIR=$data .venv/bin/python $W/seed.py | python3 -c "import sys,json;print(json.load(sys.stdin)['meeting'])")
FAKE_RECORDER=1 DICTUM_DATA_DIR=$data .venv/bin/python frontend/e2e/fake_llm_server.py 5498 > $W/server.log 2>&1 &
pid=$!; i=0; until curl -s -o /dev/null http://127.0.0.1:5498/health || [ $i -ge 100 ]; do i=$((i+1)); python3 -c "import time;time.sleep(0.2)"; done
out=$W/$1; rm -rf $out; mkdir -p $out
$HOME/.nvm/versions/node/v24.20.0/bin/node $W/render.mjs http://127.0.0.1:5498 $ID $out "$1" "$2"; rc=$?
kill $pid; wait $pid 2>/dev/null; rm -rf "$data"; exit $rc
