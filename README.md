# Agent Post Office

Early stage. The design document is being written and will live at
[`docs/DESIGN.md`](docs/DESIGN.md); this README will describe the project once
it lands.

## How work gets built

Features are built by a software factory that runs inside
[Claude Code](https://claude.com/claude-code). Each GitHub issue labeled
`factory` goes through intake, spec, build, automated checks, review and
approval, and ends as one pull request. The approver merges what it is sure of
and leaves the rest labeled `factory:needs-human` for a maintainer.

```
/factory run          build every open issue labeled `factory`
/factory run <n>      build issue #n now
/factory <anything>   ask about jobs, give feedback, or file a feature
```

Requirements: Claude Code 2.1.257 or later, Python 3.10 or later, and an
authenticated [`gh`](https://cli.github.com/) with push access. Validation for
every change is `bash factory/checks.sh`. Contributor and agent instructions
are in [`AGENTS.md`](AGENTS.md).

Only people with triage or write access can apply the `factory` label, so
opening an issue never starts a build on its own.

## License

See [`NOTICE.md`](NOTICE.md) for the third-party software factory, which is
licensed under GPLv3.
