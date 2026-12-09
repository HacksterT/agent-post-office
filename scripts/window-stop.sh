#!/bin/bash
# Stop the post office window. Leaves the server (postoffice serve) running.
# --quiet prints nothing when there was nothing to stop (used by window-start.sh).
set -u

REPO="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=scripts/postoffice-home.sh
. "$REPO/scripts/postoffice-home.sh"
DATA_HOME="$("${PO[@]}" home 2>/dev/null)" || DATA_HOME=""
if [ -z "$DATA_HOME" ]; then
    echo "❌ Cannot find the data home: postoffice home failed."
    exit 1
fi
PORT="${POSTOFFICE_WINDOW_PORT:-7312}"
PIDFILE="$DATA_HOME/window.pid"
QUIET=0
[ "${1:-}" = "--quiet" ] && QUIET=1

stopped=0
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    kill "$(cat "$PIDFILE")" 2>/dev/null && stopped=1
fi
rm -f "$PIDFILE"
# Also catch a window started by hand (postoffice window) on this port.
for pid in $(lsof -ti "tcp:$PORT" -sTCP:LISTEN 2>/dev/null); do
    if ps -o command= -p "$pid" | grep -q "postoffice window"; then
        kill "$pid" 2>/dev/null && stopped=1
    fi
done

for _ in $(seq 1 20); do
    lsof -ti "tcp:$PORT" -sTCP:LISTEN >/dev/null 2>&1 || break
    sleep 0.25
done

if lsof -ti "tcp:$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "⚠️  Something else is still listening on port $PORT:"
    lsof -i "tcp:$PORT" -sTCP:LISTEN
    exit 1
fi
if [ $stopped -eq 1 ]; then
    echo "✅ Post office window stopped. (The post office server keeps running.)"
elif [ $QUIET -eq 0 ]; then
    echo "• Post office window was not running."
fi
exit 0
