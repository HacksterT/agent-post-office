# Third-party notice

The software factory in this repository is adapted from
[software-factory-claude-code-v2](https://github.com/zazencodes/zazencodes-season-3/tree/main/src/software-factory-claude-code-v2)
by [ZazenCodes](https://zazencodes.com/), copied at commit
`f5907928e6421be6957d6b82676102f0756d3ce2` (2026-12-03). It is licensed under
the GNU General Public License v3.0; the full text is in
[`LICENSES/GPL-3.0.txt`](LICENSES/GPL-3.0.txt).

These paths are covered by that license:

```
.claude/skills/factory/SKILL.md
.claude/agents/*.md
factory/bin/job
factory/bin/gate
factory/bin/route
factory/bin/tasks
factory/checks.sh
factory/config.json
factory/dashboard.html
```

Local modifications, made 2026-12-04:

- `factory/config.json`: base branch, merge method, concurrency, protected
  paths and port base set for this project; price entries added for
  `claude-fable-5-2` (without one, `factory/bin/job` exits on every sync once
  intake runs on that model) and the `claude-sonnet-5-5` cache-read price
  corrected to $0.10/MTok.
- `factory/checks.sh`: placeholder replaced with this project's checks.
- `.claude/agents/intake.md`, `.claude/agents/spec-writer.md` and
  `.claude/agents/approver.md`: tailored to this project; the approver's
  escalation rules loosened for an experimental repository.
- `.claude/skills/factory/SKILL.md`: added `/factory plan` and the park step;
  port text follows `config.json`.
- Added `.claude/agents/parker.md` and `factory/bin/tasks`, which turn story
  files in `tasks/` into GitHub issues.

Everything else in this repository is under the MIT license in
[`LICENSE`](LICENSE).
