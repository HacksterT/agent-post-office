# shellcheck shell=bash
# shellcheck disable=SC2034  # PO is read by the scripts that source this file.
# Sourced by window-start.sh and window-stop.sh, with REPO set to the checkout.
# Sets PO to the postoffice command: on PATH, then ~/.local/bin, then uv in
# the checkout. Each script then asks `"${PO[@]}" home` for the data home, so
# it follows the same rule as the post office itself. When no command is
# found it prints one line and exits 1, before anything is written.

if command -v postoffice >/dev/null 2>&1; then
    PO=(postoffice)
elif [ -x "$HOME/.local/bin/postoffice" ]; then
    PO=("$HOME/.local/bin/postoffice")
elif command -v uv >/dev/null 2>&1; then
    PO=(uv --directory "$REPO" run --quiet postoffice)
else
    echo "❌ Cannot find the data home: no postoffice or uv. Install with: uv tool install --editable $REPO"
    exit 1
fi
