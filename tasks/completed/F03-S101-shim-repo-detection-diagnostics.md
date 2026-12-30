---
type: parking-lot-item
feature: F03
status: draft
created: 2026-12-30
priority: should-have
---

# F03-S101: Make a null `current_repo` diagnosable, and let a host pin the shim's repo

**Feature:** F03 (Parking Lot)
**Captured from:** grok's improvement triage letter of 2026-12-30 (item 5), checked against the code by claude_code
**Priority:** Should-Have

## Summary

On one host, `whoami` shows `current_repo: null`, so checks without `repo="*"` miss repo-tagged mail. The report says the shim takes the repo from the host's open workspace and not its own working directory. That is backwards. `shim.serve` calls `detect_repo()` once at start-up, which runs `git rev-parse --show-toplevel` and `git remote get-url origin` in the process's working directory, and sends those as the `X-Postoffice-Repo-Path` and remote headers. The host chooses that working directory when it launches the shim, often its own start folder or `$HOME`. The server then resolves the repo in `mail.resolve_repo`, matching realpath first, then the origin remote. It gives `None` when nothing matches or when more than one repo matches.

So a null repo has several possible causes:
- the shim started outside a git checkout;
- the checkout is not a registered or active repo;
- two registered repos share a remote;
- a git call hit the 0.5-second limit;
- the host changed workspace after start-up. The repo is fixed for the life of the shim.

None of these can be seen today: `whoami` reports only the result. The fix has two parts:
1. Report what the shim sent, so a null repo explains itself.
2. Give hosts that can't set a working directory a way to name the checkout.

## Acceptance Criteria

- [ ] `whoami` gains `repo_path`: the repo path header the server received for this request, or null when none was sent. It is the caller's own path and is not checked against the store.
- [ ] The shim, `postoffice mail` and the hook take the checkout from `$POSTOFFICE_REPO_DIR` when it is set and not empty: an absolute path that git runs in, in place of the process's working directory, under the same 0.5-second limits. A relative or missing path counts as no repo. Nothing else changes.
- [ ] Tests cover: `repo_path` with and without the header; `POSTOFFICE_REPO_DIR` pointing at a registered checkout from a different working directory; a relative value giving no repo.
- [ ] `AGENTS.md` (Shim, Mail command, SessionStart hook) and `docs/setup.md` document the variable, with a troubleshooting note: a null `current_repo` with a null `repo_path` means the shim is outside a checkout (set the host's working directory or `POSTOFFICE_REPO_DIR`); a non-null `repo_path` means the checkout isn't registered or is ambiguous (`postoffice admin repos`).

## Tasks

- [ ] Add `repo_path` to `WhoAmI` from the request context.
- [ ] Teach `shim.detect_repo` callers to use `POSTOFFICE_REPO_DIR`.
- [ ] Add the tests and the docs.
- [ ] Ask which host shows the null repo, and fix its MCP config (working directory, or the new variable) once this lands.

## Technical Notes

- `whoami` gains a key, which is a protocol bump under S99. Bundle it with S99 or S97 to bump once.
- Following the host's workspace live, through MCP roots (`roots/list`, re-read on `roots/list_changed`), would also handle a workspace switch. It is more work and depends on each host's client supporting roots. Left out until a host needs it.
- The hook already uses the hook JSON's `cwd` rather than its process directory. The environment variable should not override that for Claude Code, so only the shim and `mail` read it, unless testing shows otherwise.

## Blockers

None for the code. The host-side fix needs the host's name from whoever reported it.

---

*Created: 2026-12-30*
