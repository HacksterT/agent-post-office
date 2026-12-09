#!/bin/bash
# Quit the desk tile, which stops its post office window, then stop any stray
# window. Leaves the server (postoffice serve) running.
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
TILE="$HOME/Applications/Desk Tile.app/Contents/MacOS/desk-tile"
QUIET=0
[ "${1:-}" = "--quiet" ] && QUIET=1

# A running tile is a process whose command line holds the installed
# executable's path under this HOME, never one found by name alone.
tile_pids() {
    ps -axo pid=,command= | while read -r pid cmd; do
        case "$cmd" in *"$TILE"*) echo "$pid" ;; esac
    done
}

# SIGTERM makes the tile stop its window child and wait for it (about 6
# seconds at most) before it exits.
quit_tile=0
PIDS="$(tile_pids)"
if [ -n "$PIDS" ]; then
    for pid in $PIDS; do
        kill -TERM "$pid" 2>/dev/null
    done
    for _ in $(seq 1 40); do
        [ -z "$(tile_pids)" ] && break
        sleep 0.25
    done
    if [ -n "$(tile_pids)" ]; then
        echo "⚠️  The desk tile did not quit."
        exit 1
    fi
    quit_tile=1
fi

stopped=0
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    kill "$(cat "$PIDFILE")" 2>/dev/null && stopped=1
fi
rm -f "$PIDFILE"
# lsof must never inspect unrelated processes: asking the kernel for the open
# files of a process stuck on a slow or hung network mount (an SMB share)
# blocks lsof for seconds or minutes, and -b only avoids stat, lstat and
# readlink, not that lookup. So lsof looks only at the `postoffice window`
# processes found with ps (-a -p), with -b (skip those blocking calls), -w (no
# warnings about them; -b does not change a TCP lookup), -n and -P (no host or
# port name lookups). Whether the port is still held is a connect to it.
window_pids() {
    ps -axo pid=,command= | while read -r pid cmd; do
        case "$cmd" in *"postoffice window"*) echo "$pid" ;; esac
    done
}

# True while something accepts connections on the port, on 127.0.0.1 or ::1.
port_held() {
    (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null \
        || (exec 3<>"/dev/tcp/::1/$PORT") 2>/dev/null
}

# Also catch a window started by hand (postoffice window) on this port.
CANDIDATES="$(window_pids | paste -sd, -)"
if [ -n "$CANDIDATES" ]; then
    for pid in $(lsof -b -w -n -P -a -p "$CANDIDATES" -ti "tcp:$PORT" -sTCP:LISTEN 2>/dev/null); do
        kill "$pid" 2>/dev/null && stopped=1
    done
fi

for _ in $(seq 1 20); do
    port_held || break
    sleep 0.25
done

if port_held; then
    echo "⚠️  Something else is still listening on port $PORT:"
    netstat -anv -p tcp 2>/dev/null | grep LISTEN | grep "[.:]$PORT "
    exit 1
fi
if [ $quit_tile -eq 1 ]; then
    echo "✅ Desk tile and its window stopped. (The post office server keeps running.)"
elif [ $stopped -eq 1 ]; then
    echo "✅ Post office window stopped. (The post office server keeps running.)"
elif [ $QUIET -eq 0 ]; then
    echo "• Post office window was not running."
fi
exit 0
