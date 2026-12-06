#!/bin/bash
# Send one post office alert to Telegram as a plain-text sendMessage.
#
# postoffice serve runs this as $POSTOFFICE_ALERT_COMMAND, with one JSON line
# of alert headers on stdin (event, message_id, sender, recipients, kind,
# repo, rules, count). The line never carries a letter's content, so neither
# does the message.
#
# The bot token and chat id are TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in
# this repository's .env ($POSTOFFICE_ALERT_ENV_FILE overrides the path, for
# tests). This is the only thing in the repository that reads .env, and it
# picks out just those two lines instead of sourcing the file. Both values
# stay out of every argument list and are never printed: curl gets its URL
# through --config and its body through --data-binary, each from a pipe.
# The bot is shared with Ezra, which polls it, so this sends one message and
# never polls or sets a webhook.
set -u

REPO="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${POSTOFFICE_ALERT_ENV_FILE:-$REPO/.env}"
API_BASE="${TELEGRAM_API_BASE:-https://api.telegram.org}"

fail() {
    echo "telegram-alert: $1" >&2
    exit 1
}

# The first KEY= line's value, with one pair of surrounding quotes removed.
env_value() {
    local value
    value="$(grep -m 1 "^$1=" "$ENV_FILE")" || return 0
    value="${value#*=}"
    case "$value" in
        \"*\") value="${value#\"}"; value="${value%\"}" ;;
        \'*\') value="${value#\'}"; value="${value%\'}" ;;
    esac
    printf '%s' "$value"
}

LINE="$(head -n 1)"

[ -f "$ENV_FILE" ] && [ -r "$ENV_FILE" ] || fail "cannot read the env file"
TOKEN="$(env_value TELEGRAM_BOT_TOKEN)"
CHAT_ID="$(env_value TELEGRAM_CHAT_ID)"
[ -n "$TOKEN" ] || fail "no TELEGRAM_BOT_TOKEN in the env file"
[ -n "$CHAT_ID" ] || fail "no TELEGRAM_CHAT_ID in the env file"

BODY="$(printf '%s\n' "$LINE" | TELEGRAM_CHAT_ID="$CHAT_ID" jq -c '
    def field: if . == null then "none" else tostring end;
    def list: if . == null or length == 0 then "none" else map(tostring) | join(",") end;
    ({"flagged": "flagged", "certified": "Certified", "pin_lockout": "PIN locked"}[.event]
        // error("unknown event")) as $label
    | "Post office: \($label) \(.message_id | field) from \(.sender | field)"
      + " to \(.recipients | list) kind \(.kind | field) repo \(.repo | field)"
      + " rules \(.rules | list)"
      + (if .event == "certified"
         then "\nOpen the post office window and enter your PIN to release it."
         else "" end)
      + (if (.count | type) == "number" and .count > 1
         then "\n\(.count) alerts since the last message; this is the latest."
         else "" end)
    | {chat_id: env.TELEGRAM_CHAT_ID, text: .}
' 2>/dev/null)" || fail "the alert is not a valid alert line"
[ -n "$BODY" ] || fail "the alert is not a valid alert line"

# Escape \ and " for curl's config syntax, through a pipe so the URL stays
# out of sed's arguments.
URL="$(printf '%s' "$API_BASE/bot$TOKEN/sendMessage" | sed 's/[\\"]/\\&/g')"

RESPONSE="$(curl -s --max-time 8 -w '\n%{http_code}' \
    --config <(printf 'url = "%s"\nheader = "Content-Type: application/json"\n' "$URL") \
    --data-binary @<(printf '%s' "$BODY"))" || fail "the Telegram request failed"
STATUS="${RESPONSE##*$'\n'}"
[ "$STATUS" = "200" ] || fail "the Telegram API refused the message"
printf '%s' "${RESPONSE%$'\n'*}" | jq -e '.ok == true' >/dev/null 2>&1 \
    || fail "the Telegram API refused the message"
exit 0
