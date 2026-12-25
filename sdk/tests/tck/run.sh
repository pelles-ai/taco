#!/usr/bin/env bash
# Run A2A's official test kit (github.com/a2aproject/a2a-tck) against a TACO agent.
#
#   sdk/tests/tck/run.sh [folder for the kit]
#
# Needs git, and Python 3.12 or newer with taco-agent[server] installed.
set -euo pipefail

COMMIT=5e6f37c2d38eb3d7684686243c34d365c83df49b # 2026-11-18
PORT=${PORT:-9999}
here=$(cd "$(dirname "$0")" && pwd)
kit=${1:-$(mktemp -d)}

if [ ! -f "$kit/.installed" ]; then
  [ -d "$kit/.git" ] || git init -q "$kit"
  git -C "$kit" fetch -q --depth 1 https://github.com/a2aproject/a2a-tck.git "$COMMIT"
  git -C "$kit" checkout -q FETCH_HEAD
  # Only what the kit needs: as a package it asks for a newer Python than it uses.
  python -m venv "$kit/.venv"
  "$kit/.venv/bin/pip" install -q -r "$here/requirements.txt"
  touch "$kit/.installed"
fi

if curl -s -o /dev/null "http://localhost:$PORT/"; then
  echo "Port $PORT is in use; set PORT to a free one" >&2
  exit 1
fi
python "$here/agent.py" "$PORT" &
agent=$!
trap 'kill $agent 2>/dev/null || true' EXIT
for _ in $(seq 60); do
  curl -sf -o /dev/null "http://localhost:$PORT/health" && break
  sleep 0.25
done

cd "$kit"
rm -f reports/compatibility.json
# The kit fails as a whole when any check fails; report.py decides.
.venv/bin/python run_tck.py --sut-host "http://localhost:$PORT" --transport jsonrpc || true
python "$here/report.py" reports/compatibility.json
