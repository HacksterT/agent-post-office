---
type: story
feature: F06
status: completed
created: 2026-12-05
priority: high
---

# F06-S01: Postal rules and the screening call

**Feature:** F06: Postmaster (v2)
**Priority:** Must-Have

## Summary

Add the postmaster's core: load the postal rules file, build a fixed prompt with the letter as quoted data, call a local model on loopback, and turn its answer into a verdict that fails closed. Record verdicts in a new `screenings` table. Nothing calls it yet; S02 and S05 do.

## Context

Read "Postmaster (v2)" in `docs/design.md`. The rules file is `<data home>/postal-rules.md` (0600); a starter copy ships as `docs/postal-rules.example.md` with rules R1 to R6 from the design. The model is Gemma 4 26B MoE (`gemma4:26b-a4b-it-q8_0`) served by Ollama at `http://127.0.0.1:11434`, OpenAI-compatible (`POST <url>/v1/chat/completions`). The post office reads `$POSTOFFICE_POSTMASTER_URL` and `$POSTOFFICE_POSTMASTER_MODEL`, with no defaults: either unset means the postmaster is off. Measured on the Mini: about 6 s warm, 18 s cold; the model sometimes wraps its JSON in a ```json fence.

## Scope

- `src/postoffice/postmaster.py`: `screen(conn, message_id) -> Verdict` with `status` one of `clear`, `flagged`, `unscreened`, plus `rules`, `reason`, `rules_sha256`, `model`.
- The prompt is fixed in code: rules, then the letter as quoted data (sender, recipients, kind, repo, summary, text parts, file names and the first 16 KiB of each text file), then the JSON-only instruction. Temperature 0, fixed seed, `response_format` `{"type": "json_object"}`.
- After stripping one surrounding code fence, if present, the answer must be exactly `{"verdict": "clear"|"flag", "rules": [ids], "reason": str<=200}`; anything else is `flagged` with reason `unparseable verdict`. Rule ids not in the file are dropped.
- A 60-second deadline (a cold model load takes about 18 s); timeout, connection error, a non-200 or a missing rules file gives `unscreened`.
- The URL host must be `127.0.0.1`, `::1` or `localhost`, else the postmaster refuses to start, with a fixed message.
- `screenings` table and migration as in the design; `postmaster_screen` audit row with verdict, rule ids, latency and the rules hash, never content.
- `postoffice postmaster check <message_id>` admin command that screens one letter and prints the verdict, for Troy to try rules.

## Out of Scope

Calling it on send (S02, S05), alerts (S02, S03), doors and holds (S04, S05).

## Acceptance Criteria

- [ ] A stub model answering valid JSON, bare or in one ```json fence, gives that verdict and a `screenings` row with the rules hash and model id.
- [ ] Prose, extra keys, a wrong type or a `reason` over 200 characters gives `flagged` / `unparseable verdict`.
- [ ] Timeout, refused connection, 500 or a missing rules file gives `unscreened`.
- [ ] A non-loopback URL is refused before any request.
- [ ] The prompt contains the letter only inside the quoted-data block; a letter containing the block's closing marker is escaped.
- [ ] No audit row or log line contains message text.

## Test Plan

Automated, with a stub HTTP model on a random loopback port and a temporary data home. Manual on the Mac: Troy runs `postoffice postmaster check` against real Gemma on a test letter. The builder may also run one check against the real Ollama on loopback (it is local and read-only), with a throwaway data home and a made-up letter.

## Tasks

- [ ] Rules loader and hash; starter `docs/postal-rules.example.md`.
- [ ] Prompt builder with quoting.
- [ ] HTTP call, deadline, loopback check.
- [ ] Strict verdict parser.
- [ ] `screenings` migration and audit row.
- [ ] `postmaster check` command; `AGENTS.md`.

## Files Likely Touched

`src/postoffice/postmaster.py` (new), `src/postoffice/db.py`, `src/postoffice/cli.py`, `docs/postal-rules.example.md`, tests, `AGENTS.md`.

## Technical Notes

Use `httpx` (already a dependency through `mcp`) with an explicit timeout. Keep the module free of server and window imports so S02 and S05 can call it from either.

## Blockers

None.
