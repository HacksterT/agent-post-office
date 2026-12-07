#!/bin/bash
# Build the desk tile, wrap it in ~/Applications/Desk Tile.app and run it at
# login with the postoffice-desk-tile LaunchAgent. Safe to run again: it
# unloads the agent, replaces the app and the plist, and loads it once more.
#
# The tile starts its own postoffice window and keeps the launch link in
# memory; this script never runs the window and never sees a launch key.
set -euo pipefail

if [ "$(uname -s)" != Darwin ]; then
    echo "install-desk-tile: the desk tile runs only on macOS" >&2
    exit 1
fi

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PACKAGE="$REPO/apps/desk-tile"
LABEL=postoffice-desk-tile
DOMAIN="gui/$(id -u)"
APP="$HOME/Applications/Desk Tile.app"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/$LABEL.log"

xml() {
    printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'
}

swift build -c release --package-path "$PACKAGE"
BIN="$(swift build -c release --package-path "$PACKAGE" --show-bin-path)/desk-tile"
if [ ! -f "$BIN" ]; then
    echo "install-desk-tile: the build left no desk-tile binary" >&2
    exit 1
fi

launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
for _ in $(seq 1 40); do
    launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1 || break
    sleep 0.25
done
if launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
    echo "install-desk-tile: $LABEL is still loaded after 10 seconds" >&2
    exit 1
fi

mkdir -p "$HOME/Applications" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
cp "$BIN" "$APP/Contents/MacOS/desk-tile"
chmod 755 "$APP/Contents/MacOS/desk-tile"
cat > "$APP/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key>
  <string>desk-tile</string>
  <key>CFBundleIdentifier</key>
  <string>postoffice.desk-tile.app</string>
  <key>CFBundleName</key>
  <string>Desk Tile</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>LSUIElement</key>
  <true/>
</dict>
</plist>
EOF

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$(xml "$APP/Contents/MacOS/desk-tile")</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>$(xml "$LOG")</string>
  <key>StandardErrorPath</key>
  <string>$(xml "$LOG")</string>
</dict>
</plist>
EOF

if ! lint="$(plutil -lint "$APP/Contents/Info.plist" "$PLIST")"; then
    echo "$lint" >&2
    exit 1
fi
launchctl bootstrap "$DOMAIN" "$PLIST"
echo "Desk tile installed: $APP, loaded as $LABEL"
