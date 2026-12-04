# Factory handoff (Dec 4, 2026)

State of the software factory run, for the next session. Live state is in
`factory/jobs/` (gitignored) and on GitHub; check it with `factory/bin/job queue`
before acting on anything below.

## Where things stand

Phase 1 is complete in code: store, admin CLI, MCP server with per-request
identity, stdio shim, file handoff, channel push (`/events`), SessionStart hook,
`postoffice setup claude-code`, `docs/setup.md`, `scripts/phase1-gate.md`.
Hardening merged this run: #62, #71, #76, #84, #88, #89, #90, #93.

The factory is paused. No agents are running.

## Waiting on the owner

- **PR #81** (#44, job 021): `send` only lets a box attach blobs it uploaded or
  received. Escalated because it changes box isolation. Both reviews PASS.
  Known follow-up filed as #83 (a second uploader of identical bytes can't use
  its own upload).
- **PR #87** (#50, job 023): `/mcp` request-body limit sized to fit the 5 MiB
  file cap (7056044 bytes). Escalated only because it edits one line of
  `docs/design.md`. Both reviews PASS.
- To approve either, merge it (squash); `factory/bin/job queue` then marks the
  job merged. Before a hand merge, run `factory/checks.sh` on the PR merged
  with current `origin/main` in a scratch worktree.
- **Mac mini checks** (owner only): follow `docs/setup.md`, run
  `scripts/phase1-gate.md`, confirm a live channel push in a real Claude Code
  session started with the development-channels flag.

## In progress

**Job 028** (#64, F04-S01 window server) was stopped mid build round 1. Its
worktree `.worktrees/028-f04-s01-window-server` holds uncommitted partial work
(`cli.py`, `ids.py`, new `window.py`, `window/`). Resume with
`/factory run`: it spawns a new builder told it is resuming. Builder port 6180;
reviewers code (sonnet), ux (sonnet, port 6181), ui (haiku, port 6182),
security (opus).

Open choice from the spec: the launch key stays valid for the whole run
(recommended; anyone who can read the terminal or browser history can already
read the store). The alternative is a one-time key.

## Queue after 028

F04 post office window: #65 (page; the owner has design ideas to give before it
is built), #66 (write and reply as troy).

Parked hardening, in issue order: #68 escape summary in channel content,
#69 bound `/events` queues and streams per box, #70 token hash out of
`Identity` repr, #74 hard-linked overwrite, #75 nested `.envrc`, #78 time-bound
Keychain and git lookups, #79 strip credentials from the remote header,
#83 every uploader can use a blob, #86 generic error for non-UTF-8 blob,
#92 check-then-write race, #95 refuse non-regular files.

Needs planning, not filed: refusing `save_to` into gitdirs under other names
(worktree and submodule gitdirs), from job 026's parker.

## Owner decisions recorded this run

- Keep every parked story; the parker is doing its job.
- #53: global `auth_fail` cap (20 rows per 300 s, then one `cap=` summary row).
- #60: `save_to` refuses CLAUDE.md, AGENTS.md and `.claude/` at any depth.
- #40 and #41 rejected; #37 retired (the SDK already limits bodies).
- F04 post office window planned (#64 to #66); the look in F04-S02 is a default
  until the owner's design notes arrive.

## Orchestration notes

- Concurrency 1. After every merged or needs-human job: `factory/bin/tasks open`,
  parker, then `factory/bin/tasks land "Park leftovers from <id>"`.
- Intake reads the main checkout; keep it fast-forwarded when clean
  (`git fetch -q && git merge --ff-only -q origin/main`).
- When a PR merges under a job whose worktree predates it and touches the same
  file, tell the builder to rebase onto `origin/main` first.
- Owner decisions given mid-job: post them on the issue, then pass them to the
  builder.
