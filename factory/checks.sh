#!/usr/bin/env bash
# The repo's checks. Exit 0 only when the branch is fit to review.
#
# The gate runs this script from the main checkout with the job's worktree as
# the working directory. Keep it fast, deterministic and non-interactive: no
# watch modes, no prompts, nothing that rewrites files.
#
# The project is a Python package managed with uv (see docs/design.md). The
# project checks run once pyproject.toml exists; until then only the factory
# is validated. Keep "Validation" in AGENTS.md in step with this file.
set -euo pipefail

# --- Factory self-checks -----------------------------------------------------
python3 -m json.tool factory/config.json > /dev/null
for script in factory/bin/job factory/bin/gate factory/bin/route factory/bin/tasks; do
  python3 -c 'import ast, sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])' "$script"
done
bash -n factory/checks.sh

# --- Project checks ----------------------------------------------------------
if [ -f pyproject.toml ]; then
  uv run --locked ruff check .
  uv run --locked ruff format --check .
  uv run --locked mypy
  uv run --locked pytest -q
fi

echo "checks.sh: all checks passed"
