#!/bin/bash
# Start the desk tile, which runs the post office window, and have it open the
# window in the browser.
#
# On demand by design: the window is the owner's view and is not needed for
# mail delivery, so the tile runs only when this is run (or the app is opened)
# and stays up until its ×, scripts/window-stop.sh or a reboot. The server
# (postoffice serve) is a separate service; this script checks it but never
# starts it.
#
# The tile owns the window and its launch key, which lives only in the tile's
# memory. This script never sees the key: it launches the installed app with
# --open-window, or sends a running tile SIGUSR1, and the tile opens the keyed
# link itself once its window is serving.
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
SERVER="${POSTOFFICE_URL:-http://127.0.0.1:7311/mcp}"
APP="$HOME/Applications/Desk Tile.app"
TILE="$APP/Contents/MacOS/desk-tile"

# A running tile is a process whose command line holds the installed
# executable's path under this HOME, never one found by name alone.
tile_pids() {
    ps -axo pid=,command= | while read -r pid cmd; do
        case "$cmd" in *"$TILE"*) echo "$pid" ;; esac
    done
}

if [ ! -f "$DATA_HOME/postoffice.db" ]; then
    echo "❌ No post office store at $DATA_HOME."
    echo "   Run postoffice serve or postoffice admin first (see docs/setup.md)."
    exit 1
fi

if [ ! -x "$TILE" ]; then
    echo "❌ Desk Tile is not installed at $APP. Run scripts/install-desk-tile.sh first."
    exit 1
fi

if curl -sf -m 3 "${SERVER%/mcp}/healthz" >/dev/null 2>&1; then
    echo "• Post office server is up at ${SERVER%/mcp}"
else
    echo "⚠️  Post office server not answering at ${SERVER%/mcp}."
    echo "   The window will show mail, but sending as troy will fail until it runs."
fi

PIDS="$(tile_pids)"
if [ -n "$PIDS" ]; then
    for pid in $PIDS; do
        kill -USR1 "$pid" 2>/dev/null
    done
    echo "✅ Desk tile is running: it opens the window in your browser."
else
    POSTOFFICE_WINDOW_PORT="$PORT" "$REPO/scripts/window-stop.sh" --quiet || exit 1
    if ! open "$APP" --args --open-window; then
        echo "❌ Could not start the desk tile at $APP."
        exit 1
    fi
    echo "✅ Desk tile started: it opens the window in your browser once it is serving."
fi
echo "   Stop it with scripts/window-stop.sh."
exit 0
