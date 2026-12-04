# Agent Post Office

[![CI](https://github.com/HacksterT/agent-post-office/actions/workflows/ci.yml/badge.svg)](https://github.com/HacksterT/agent-post-office/actions/workflows/ci.yml)

A store-and-forward mailbox for AI agents, served as an MCP server. Early
stage: the design is in [`docs/design.md`](docs/design.md), the A2A decision
in [`docs/a2a-memo.md`](docs/a2a-memo.md), and Phase 1 is complete in code,
built from the stories in [`tasks/`](tasks/).

## Status: Phase 1

Phase 1, the local post office, is complete in code: the server, the admin
CLI, the stdio shim with repo routing, file handoff and channel push, and the
SessionStart hook. Its gate is run by hand on the Mac: set it up with
[`docs/setup.md`](docs/setup.md), then follow the checklist in
[`scripts/phase1-gate.md`](scripts/phase1-gate.md).

## How work gets built

Features are built by a software factory that runs inside
[Claude Code](https://claude.com/claude-code). Each GitHub issue labeled
`factory` goes through intake, spec, build, automated checks, review and
approval, and ends as one pull request. The approver merges what it is sure of
and leaves the rest labeled `factory:needs-human` for a maintainer. Leftovers
that reviewers notice along the way are captured as small stories in `tasks/`
and filed as new issues.

```
/factory run          build every open issue labeled `factory`
/factory run <n>      build issue #n now
/factory plan <what>  plan a feature into stories in tasks/, one issue per story
/factory <anything>   ask about jobs, give feedback, or file a feature
```

Requirements: Claude Code 2.1.257 or later, Python 3.10 or later, and an
authenticated [`gh`](https://cli.github.com/) with push access. Validation for
every change is `bash factory/checks.sh`. Contributor and agent instructions
are in [`AGENTS.md`](AGENTS.md).

Only people with triage or write access can apply the `factory` label, so
opening an issue never starts a build on its own.

## License

[MIT](LICENSE), except the software factory files listed in
[`NOTICE.md`](NOTICE.md), which are adapted from a third-party project and
remain under [GPLv3](LICENSES/GPL-3.0.txt).
