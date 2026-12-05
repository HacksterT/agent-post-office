---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S47: Read a box token from a 0600 file when the Keychain can't be used

**Feature:** F03 — Parking Lot
**Captured from:** GrokBot's answer on how it should reach the post office (agent-mail thread `20261204-post-office-access`), owner request on 2026-12-04
**Priority:** Should-Have

## Summary

GrokBot runs in the cloud and reaches the Mac only through shell commands run as the owner's user. Those sessions are headless, so they can't use the login Keychain: `security` fails there with `Device not configured`. Today `token.load_token` reads `$POSTOFFICE_TOKEN` or the Keychain and nothing else, so a headless session has no token unless the token goes into its environment or command line. That would expose it in shell history, process listings and the approval cards GrokBot shows the owner.

Add a fallback: when there is no `$POSTOFFICE_TOKEN` and the Keychain gives no token, read `~/.config/postoffice/<box>.token`. The file is accepted only if it is private to the user. `postoffice admin issue-token` gains a `--token-file` destination that writes that file.

## Acceptance Criteria

- [ ] `load_token` order is: `$POSTOFFICE_TOKEN`, then the Keychain item for `box_id()`, then `~/.config/postoffice/<box>.token`. The file is read only when both earlier sources give nothing.
- [ ] The file is used only if all of these hold, otherwise the result is "no token":
  - `box_id()` passes `ids.valid_name`, so `POSTOFFICE_BOX=../x` can't name a path outside the folder.
  - The file is a regular file and not a symlink.
  - It is owned by the current user, and its mode gives nothing to group or other.
  - The `~/.config/postoffice` folder is owned by the user, and group and other can't write to it.
- [ ] The token is the file's first line without the line ending. An empty file, one that isn't UTF-8, or a failed read gives "no token". The token, the file's contents and its path never appear in an exception, log line or message.
- [ ] `load_keychain_token` is unchanged, and the window still reads `troy` only from the Keychain.
- [ ] `postoffice admin issue-token <box> --token-file` creates `~/.config/postoffice` at 0700 if missing, and writes the file at 0600 with an atomic replace. It works alone or together with `--keychain` and `--env-file`. As for the other destinations, a failed write revokes the new credential, and the token is never printed.
- [ ] Replacing a token file never revokes the old credential. The admin output tells the owner to revoke the old one with `postoffice admin tokens` and `revoke`.
- [ ] Tests use a temporary `HOME`, a stubbed Keychain that fails and made-up tokens. They cover:
  - each acceptance and refusal rule above;
  - that the Keychain still wins over the file;
  - `issue-token --token-file`, including the revoke on a failed write.
- [ ] `AGENTS.md` (Admin, Shim and SessionStart hook) and `docs/setup.md` describe the fallback and when to use it: only for a box whose agent runs headless, never for `troy`.

## Tasks

- [ ] Add the file lookup to `src/postoffice/token.py` after the Keychain read, with the ownership and mode checks.
- [ ] Add `--token-file` to `issue-token` in `src/postoffice/cli.py`.
- [ ] Add the tests and the doc updates.

## Technical Notes

The shim and the hook both go through `load_token`, so they get the fallback for free. That is wanted: a headless agent can then run the shim too. Open the file without following symlinks (`O_NOFOLLOW`), and check ownership and mode with `fstat` on the open descriptor, so the checks and the read concern the same file. The file is weaker than the Keychain: any process running as the user can read it. That is why it is a fallback only, and why setup tells the owner to create it only for headless boxes. The command-line client in F03-S48 uses the same `load_token`.

## Blockers

None.

---

*Created: 2026-12-04*
