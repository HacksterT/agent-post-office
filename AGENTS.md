# AGENTS.md

Instructions for every coding agent working in this repository, including the
software factory's agents. `CLAUDE.md` imports this file.

## Project

Agent Post Office. Its purpose, scope and architecture are defined in
`docs/design.md`. Read it before changing anything outside `factory/` or
`.claude/`. The repository is public: never commit secrets, personal data,
private hostnames or internal URLs.

Tokens: the code reads them from the macOS Keychain (service `postoffice`,
account `<box>`). `.env` at the repository root is the owner's record of
them (gitignored, mode 600; `.env.example` lists the keys). Agents never
read, print, copy or edit it, and `.claude/settings.json` denies file access
to it. Code and tests never load it: tests use temporary data homes, made-up
tokens and a stubbed Keychain.

## Setup

The project is the `postoffice` Python package (`src/postoffice/`), managed
with uv (Python >=3.12). Install it and its dev tools into `.venv` with:

```bash
uv sync
```

No env files are needed yet.

## Data home

The store lives in the data home: `$POSTOFFICE_HOME` if set, otherwise
`~/PostOffice`. It holds `postoffice.db` (later also `blobs/`). Tests must
always use a temporary home, never the real one: the autouse fixture in
`tests/conftest.py` points `POSTOFFICE_HOME` at each test's `tmp_path`.
`db.connect` makes the data home 0700 and `postoffice.db` with its `-wal` and
`-shm` files 0600 on every open, and tightens looser modes.

## Dev server

None yet. When one exists, document the command that starts it on a given
port here, for example `<command> --port <port>`. Factory agents run it on the
port they are assigned and stop only the process listening on that port.

## Validation

```bash
bash factory/checks.sh
```

This is the full validation suite and the factory's gate. It runs the
factory's self-checks, then `uv run --locked ruff check .`,
`uv run --locked ruff format --check .`, `uv run --locked mypy` (strict on
`src/` and `tests/`; test functions may omit annotations) and
`uv run --locked pytest -q`. Every project check added later goes into
`factory/checks.sh` and is listed here. GitHub Actions
(`.github/workflows/ci.yml`) runs the same script on every push to `main` and
every pull request.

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
intake → spec → build → gate → review → approve → park, one PR per issue.
`/factory plan <what>` turns a feature into prd-creator stories in `tasks/`,
one issue each. State is in `factory/jobs/` (gitignored); `factory/bin/job` is
its only writer. Checks: `factory/checks.sh`. Project rules for the agents:
`factory/policy.md`. Dashboard: `cd factory && python3 -m http.server`, then
open http://localhost:8000/dashboard.html.

The factory's shared files come from HacksterT/software-factory and are
replaced on upgrade; `factory/VERSION` lists them. Don't edit them here.

Each job works in its own git worktree at `.worktrees/<job-id>`
(gitignored). A tool run from the repo root that doesn't read `.gitignore`
sees those copies too; exclude `.worktrees/` in its config.
