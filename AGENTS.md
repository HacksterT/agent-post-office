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
- Licensing: the project is MIT (`LICENSE`). The paths listed in `NOTICE.md`
  come from a third-party project under GPLv3 (`LICENSES/GPL-3.0.txt`). Keep
  both notices intact.

## Tasks

`tasks/` holds planned work in the prd-creator F##/S## format: feature
canvases and stories in `tasks/backlog/`, parking-lot items in `tasks/`, and
finished stories in `tasks/completed/`. Every open story has a GitHub issue
whose title starts with its id. When a change implements a story, the same PR
moves that story to `tasks/completed/` with `status: completed`.

## Software factory

`/factory run` builds every open GitHub issue labeled `factory` through
intake → spec → build → gate → review → approve, one PR per issue. State is in
`factory/jobs/` (gitignored); `factory/bin/job` is its only writer. Checks:
`factory/checks.sh`. Dashboard: `cd factory && python3 -m http.server`, then
open http://localhost:8000/dashboard.html.

Each job works in its own git worktree, a full checkout of the repo at
`.worktrees/<job-id>` (gitignored). A tool run from the repo root that doesn't
read `.gitignore` sees those copies too; exclude `.worktrees/` in its config.

Local changes to the upstream factory:

- `/factory plan <what>` runs the prd-creator skill with the user and files one
  issue per story (`factory:planned`).
- After every approver decision, the `parker` agent captures concrete
  leftovers with the parking-lot skill, at most `parking.max_per_job` per job,
  and each becomes an issue (`factory:parked`). Both labels also carry
  `factory`, so the next `/factory run` builds them.
- Story files reach `main` only through `factory/bin/tasks land`, which works
  in its own worktree (`.worktrees/tasks`) and refuses changes outside
  `tasks/`.
- The approver is tuned for an experimental repo: it escalates only failed
  criteria, possible secret or personal-data exposure, design or licensing
  changes, and deploys.
- Planning and parking need the `prd-creator` and `parking-lot` skills
  installed in `~/.claude/skills/`. Without them, `/factory run` still builds
  issues and the parker records `PARKED: 0`.
