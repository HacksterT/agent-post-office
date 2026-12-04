# AGENTS.md

Instructions for every coding agent working in this repository, including the
software factory's agents. `CLAUDE.md` imports this file.

## Project

Agent Post Office. Its purpose, scope and architecture are defined in
`docs/DESIGN.md`. Read it before changing anything outside `factory/` or
`.claude/`. The repository is public: never commit secrets, personal data,
private hostnames or internal URLs.

## Setup

A fresh checkout needs no setup yet: there is no application code and no
dependencies. Update this section when the stack is chosen (dependency
install, env files to copy from their `.example` templates).

## Dev server

None yet. When one exists, document the command that starts it on a given
port here, for example `<command> --port <port>`. Factory agents run it on the
port they are assigned and stop only the process listening on that port.

## Validation

```bash
bash factory/checks.sh
```

This is the full validation suite and the factory's gate. Today it checks only
the factory's own files. Every project check added later (lint, typecheck,
tests, build) goes into `factory/checks.sh` and is listed here.

## Conventions

- Commits: short one-line messages, imperative mood.
- Stage explicit paths; never `git add -A`.
- Files under `LICENSES/` and the paths listed in `NOTICE.md` come from a
  third-party project under GPLv3. Keep their notices intact.

## Software factory

`/factory run` builds every open GitHub issue labeled `factory` through
intake → spec → build → gate → review → approve, one PR per issue. State is in
`factory/jobs/` (gitignored); `factory/bin/job` is its only writer. Checks:
`factory/checks.sh`. Dashboard: `cd factory && python3 -m http.server`, then
open http://localhost:8000/dashboard.html.

Each job works in its own git worktree, a full checkout of the repo at
`.worktrees/<job-id>` (gitignored). A tool run from the repo root that doesn't
read `.gitignore` sees those copies too; exclude `.worktrees/` in its config.
