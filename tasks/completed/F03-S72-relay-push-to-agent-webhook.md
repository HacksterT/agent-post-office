---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: must-have
---

# F03-S72: Relay new mail to an agent's webhook (push for GrokBot and Hermes)

**Feature:** F03 - Parking Lot (Phase 3 push, design.md "Push for local agents")
**Captured from:** Troy, 2026-12-06: "you and grokbot figure out to get a push recognized...i know that is possible"
**Priority:** Must-Have

## Summary

GrokBot and Hermes can't receive the post office's push. They have no MCP channel, and nothing wakes them when mail arrives. Each can be woken by a webhook:

- **GrokBot:** a Grok Bot routine webhook. The mail-watcher in `~/Projects/grok-tools/mail-watcher` already POSTs to one, with `Authorization: Bearer <key>`.
- **Hermes:** its gateway's webhook platform. It takes `POST /webhooks/<route>` on port 8644 and authenticates with HMAC-SHA256 headers.

Add a relay command. It consumes the server's existing `/events` stream as one box and POSTs one header-only event per new letter to that box's webhook. The agent wakes and reads the letter itself.

## Scope

- New command: `postoffice relay [--server URL] --secret-file PATH`. It is long-running and meant for a LaunchAgent.
  - The box and token resolve exactly as for the shim: `$POSTOFFICE_TOKEN`, else the Keychain item for `$POSTOFFICE_BOX`, else that box's token file, via `token.load_token`.
  - The server URL follows the `postoffice mail` rules. The host must be `127.0.0.1`, `::1` or `localhost`; userinfo is dropped; `--server` is accepted only when it names the configured URL.
  - `/events` is resolved against the `/mcp` URL, as in the shim.
- **Refusals before any connection:** `POSTOFFICE_BOX=troy` is refused with a fixed line, as `postoffice mail` refuses it. The relay never relays troy's mail.
- **Secret file:** JSON `{"url": ..., "key": ..., "auth": "bearer" | "hmac-v2"}`.
  - It is read only when it is a regular file owned by the user, opened without following a symlink, with no group or other bits, at most 4096 bytes, strict UTF-8. These are the same checks as the token file.
  - Anything else exits 2 with a fixed line and makes no connection.
  - The url, key and file path never appear in any output, log or error.
- **Webhook URL:** `https://` to any host, or `http://` only to `127.0.0.1`, `::1` or `localhost`. Any other URL is refused at start.
- **Payload,** one JSON object per new `message_id`, with exactly these keys:
  `{"event": "postoffice_mail", "box": "<box>", "message_id", "sender_box", "kind", "repo_id", "response_expected", "at": "<ISO 8601 UTC>", "count": <int>}`.
  It never carries the summary, parts, files or the token.
- **Auth:**
  - `bearer`: `Authorization: Bearer <key>`.
  - `hmac-v2`: `X-Webhook-Timestamp: <unix seconds>` and `X-Webhook-Signature-V2: <hex HMAC-SHA256 of "<timestamp>.<body>" keyed by key>`.
  - Both send `Content-Type: application/json`, use a 10-second timeout, ignore proxy variables and send no cookies.
- **Collapse:**
  - The first event with no window open is POSTed at once with `count` 1, and opens a 60-second window.
  - Events inside an open window are held. When the window ends, the latest held event is POSTed with `count` equal to the number held, and a new window opens.
  - Dedup by `message_id` for the life of the process, as the shim does.
- **Failures:**
  - A non-2xx answer, timeout or transport error is retried at most twice, with 5 and 20 seconds of backoff, then dropped. The letter stays in the box.
  - Nothing is retried after that. Nothing logs the url, key or body.
  - A dropped `/events` stream reconnects with the shim's backoff (1 s doubling to 60 s, with jitter).
- **Output:** one fixed line on stderr per state change (connected, stream lost, webhook failed with status code), never content.
- **Docs:**
  - AGENTS.md gets a "Relay" section.
  - `docs/setup.md` gets a "Push to GrokBot and Hermes" section. It covers the LaunchAgent plist with `POSTOFFICE_BOX` and `--secret-file`, writing the secret file at 0600, and the Hermes gateway steps:
    - enable the webhook platform bound to `127.0.0.1` and restart the gateway;
    - add a `postoffice` route with a delivery target, so its output reaches Troy's channel.
  - `docs/design.md`: one line in Phase 3 saying webhook relay push is live for these two agents.

## Out of Scope

- Changes to `/events`, the server, or how `notified_at` is set.
- Delivering the letter's content to the webhook.
- Configuring the Grok Bot routine or the Hermes gateway. Those are owner and agent steps, documented in setup.md.
- Ezra.

## Acceptance Criteria

- [ ] Against a local fake webhook and a test server with a temporary home: a send to the relay's box produces exactly one POST with the exact key set above and `count` 1, and no summary or body text appears anywhere in the request.
- [ ] `bearer` sends the Authorization header. `hmac-v2` sends a timestamp and signature that verify against the key with the formula above, and sends no Authorization header.
- [ ] Three sends within 60 seconds produce one immediate POST and one POST at the window's end with `count` 2 (fake clock).
- [ ] A 500 from the webhook is retried twice and then dropped. The mail stays un-acked in the box.
- [ ] A secret file that is a symlink, group- or world-readable, over 4096 bytes, not JSON, missing a key, with an unknown `auth`, or naming a non-https, non-loopback URL exits 2 with a fixed line and no connection.
- [ ] `POSTOFFICE_BOX=troy` exits 2 before any token is read.
- [ ] A non-loopback server URL is refused before any token is read.
- [ ] The url, key and secret file path never appear on stdout or stderr in any test.
- [ ] Revoking the box's token ends the stream. The relay keeps retrying with backoff and does not exit hot.
- [ ] AGENTS.md, setup.md and design.md say what Scope says.

## Test Plan

- Unit and integration tests under `tests/` with a temporary home, a temporary `HOME`, made-up tokens, a stubbed Keychain and an in-process fake webhook on an assigned port.
- Mac-only, for Troy or the orchestrator after merge: a LaunchAgent for `grok` against the real routine webhook, and one for `hermes` against its gateway route, each producing one wake per letter.

## Files Likely Touched

- `src/postoffice/relay.py` (new)
- `src/postoffice/cli.py`
- reuse of the SSE client in `src/postoffice/shim.py` or `client.py`
- `tests/test_relay.py`
- `AGENTS.md`
- `docs/setup.md`
- `docs/design.md`

## Technical Notes

- Reuse the shim's `/events` consumer and backoff rather than writing a second SSE client. Keep the alerter's collapse logic (`alerts.Alerter`) in mind as the pattern for the window.
- Use `httpx` with `trust_env=False`, as the postmaster does.

## Blockers

None.

---

*Created: 2026-12-06*
