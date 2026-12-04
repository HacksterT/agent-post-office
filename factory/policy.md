# Factory policy

This repository's own rules for the software factory's agents. The shared
factory files are replaced on every upgrade; this file never is. Keep each
section to a few lines: every agent that reads it pays for it.

## Project

Agent Post Office, an experiment. Its purpose, scope and architecture are
defined in `docs/DESIGN.md`. Accept only work that serves that design. If
`docs/DESIGN.md` doesn't exist yet, nothing can be judged to fit: answer
NEEDS-INFO.

## Approval

Experimental, low-risk repository: lean hard toward APPROVE. Approve what
works and meets the spec, even when it isn't how you would have written it.
Notes don't block; the parker turns real ones into follow-ups. Small related
extras the reviewers passed are fine.

Escalate only when an acceptance criterion isn't met or can't be confirmed, or
the change:

- could put a secret, credential or personal data into this public repository;
- changes `docs/DESIGN.md` or licensing and attribution (`LICENSE`,
  `LICENSES/`, `NOTICE.md`);
- deploys anything, or writes to a real external service when it merges.

Everything else in the default list (new dependencies, CI config, schema
changes, spec Assumptions you'd have made differently) you approve, and say
so under Why.

## Security

The repository is public: no secrets, personal data, private hostnames or
internal URLs in code, fixtures, logs or docs. Project-specific hot spots
arrive with `docs/DESIGN.md`.

## UI

None yet.

## Users

Not defined yet; `docs/DESIGN.md` will say.
