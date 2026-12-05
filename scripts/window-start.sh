#!/bin/bash
# Start (or restart) the post office window and open it in the browser.
#
# On demand by design: the window is the owner's view and is not needed for
# mail delivery, so it runs only when this is run and stays up until
# scripts/window-stop.sh or a reboot. The server (postoffice serve) is a
# separate service; this script checks it but never starts it.
#
# Every start makes a new launch key that lives only in the window's memory.
# The script reads the launch link from the window's stdout through a private
# temporary file, deletes the file, and opens the link, so the key is never
# left on disk or printed. Restarting ends any open browser session.
set -u

REPO="$(cd "$(dirname "$0")/.." && pwd)"
DATA_HOME="${POSTOFFICE_HOME:-$HOME/PostOffice}"
PORT="${POSTOFFICE_WINDOW_PORT:-7312}"
SERVER="${POSTOFFICE_URL:-http://127.0.0.1:7311/mcp}"
LOG="$DATA_HOME/window.log"
PIDFILE="$DATA_HOME/window.pid"

if [ ! -f "$DATA_HOME/postoffice.db" ]; then
    echo "❌ No post office store at $DATA_HOME."
    echo "   Run postoffice serve or postoffice admin first (see docs/setup.md)."
    exit 1
fi

if command -v postoffice >/dev/null 2>&1; then
    PO=(postoffice)
elif [ -x "$HOME/.local/bin/postoffice" ]; then
    PO=("$HOME/.local/bin/postoffice")
elif command -v uv >/dev/null 2>&1; then
    PO=(uv --directory "$REPO" run --quiet postoffice)
else
    echo "❌ Cannot find postoffice or uv. Install with: uv tool install --editable $REPO"
    exit 1
fi

POSTOFFICE_WINDOW_PORT="$PORT" "$REPO/scripts/window-stop.sh" --quiet || exit 1

if curl -sf -m 3 "${SERVER%/mcp}/healthz" >/dev/null 2>&1; then
    echo "• Post office server is up at ${SERVER%/mcp}"
else
    echo "⚠️  Post office server not answering at ${SERVER%/mcp}."
    echo "   The window will show mail, but sending as troy will fail until it runs."
fi

umask 077
LINKFILE="$(mktemp -t postoffice-window)" || exit 1
nohup "${PO[@]}" window --port "$PORT" > "$LINKFILE" 2>> "$LOG" &
PID=$!
echo "$PID" > "$PIDFILE"

echo -n "• Waiting for the window"
LINK=""
for _ in $(seq 1 60); do
    LINK="$(sed -n 's/^Post office window: //p' "$LINKFILE" 2>/dev/null | head -1)"
    [ -n "$LINK" ] && break
    kill -0 "$PID" 2>/dev/null || break
    echo -n "."; sleep 0.25
done
rm -f "$LINKFILE"
echo

if [ -z "$LINK" ]; then
    echo "❌ The window did not start on port $PORT. Log: $LOG"
    tail -5 "$LOG" 2>/dev/null
    kill "$PID" 2>/dev/null
    rm -f "$PIDFILE"
    exit 1
fi

for _ in $(seq 1 40); do
    curl -s -o /dev/null -m 2 "http://127.0.0.1:$PORT/" 2>/dev/null && break
    sleep 0.25
done

if open "$LINK" 2>/dev/null; then
    echo "✅ Post office window is UP at http://127.0.0.1:$PORT (opened in your browser)."
else
    echo "✅ Post office window is UP. Open this link to sign in: $LINK"
fi
echo "   Stop it with scripts/window-stop.sh. Restarting needs the new link."
exit 0
