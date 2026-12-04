#!/usr/bin/env bash
# The repo's checks. Exit 0 only when the branch is fit to review.
#
# The gate runs this script from the main checkout with the job's worktree as
# the working directory. Keep it fast, deterministic and non-interactive: no
# watch modes, no prompts, nothing that rewrites files.
#
# The project has no application code yet (the design doc is pending). Until
# the stack is chosen, this validates only the factory itself. When the first
# real code lands, add its dependency install, lint, typecheck, tests and build
# below the factory section, and update "Validation" in AGENTS.md to match.
set -euo pipefail

# --- Factory self-checks -----------------------------------------------------
python3 -m json.tool factory/config.json > /dev/null
for script in factory/bin/job factory/bin/gate factory/bin/route factory/bin/tasks; do
  python3 -c 'import ast, sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])' "$script"
done
bash -n factory/checks.sh

# --- Project checks ----------------------------------------------------------
# None yet. Add them here once the stack exists, e.g.:
#   uv sync --frozen
#   uv run ruff check .
#   uv run pytest -q

echo "checks.sh: all checks passed"
