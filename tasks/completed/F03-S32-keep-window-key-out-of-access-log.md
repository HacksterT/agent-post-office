---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S32: Keep the window launch key out of uvicorn's access log

**Feature:** F03 — Parking Lot
**Captured from:** factory job 028-f04-s01-window-server (#64, PR #97), round-1/review-security.md Notes
**Priority:** Should-Have

## Summary

`postoffice window` prints the launch key once on stdout, which is the copy the spec requires. `run_window` in `src/postoffice/cli.py` then calls `uvicorn.run` with access logging left at its default. Uvicorn's access logger records the path plus the query string, so every `GET /?key=<key>` writes that key to stderr. Stderr redirected to a file (launchd, a log capture) becomes a second copy of the launch secret. The window does not log the key itself; only uvicorn's access line does.

## Acceptance Criteria

- [ ] `run_window` calls `uvicorn.run` with `access_log=False`, so a `GET /?key=<launch key>` does not write that key on the uvicorn access log.
- [ ] The stdout line is unchanged: `Post office window: http://<host>:<port>/?key=<key>`, including the bracketed IPv6 form.
- [ ] `postoffice serve` still calls `uvicorn.run` with only `host` and `port`. Its tests keep expecting those kwargs.
- [ ] `bash factory/checks.sh` passes.

## Tasks

- [ ] Pass `access_log=False` on the window's `uvicorn.run` in `run_window`. Do not change `serve`.
- [ ] Update `test_window_launch_prints_a_fresh_key_and_one_audit_row`, which requires `kwargs == {"host": "127.0.0.1", "port": 7312}`, so it also asserts `access_log=False`. The key must still be absent from every audit row.

## Technical Notes

Uvicorn (installed with `mcp`) defaults `access_log` to true. `uvicorn.protocols.utils.get_path_with_query_string` appends `?` and `scope["query_string"]`, and both the h11 and httptools implementations log that string. `access_log=False` skips installing the access-log handler. A custom formatter that drops the query would also work; `access_log=False` is the smaller change, and a local read-only window does not need those lines. Do not make the launch key single-use: decision.md approved the spec assumption that it stays valid for the life of the process.

## Blockers

None.

---

*Created: 2026-12-04*
