#!/usr/bin/env bash
# The same checks CI runs (.github/workflows/ci.yml), scoped to the parts of the repo that changed.
# Called by the git pre-push hook, the Claude Code / Copilot PreToolUse guard before `git push`, and the /verify skill.
#
#   scripts/check.sh            # parts changed since origin/main (or upstream), plus uncommitted changes
#   scripts/check.sh --all      # every part
#   scripts/check.sh <base-ref> # parts changed since <base-ref>
#
# A pass is remembered per commit (in .git/), so the pre-push hook and the agent guard don't run the suite twice for
# the same HEAD. Uncommitted changes always force a fresh run.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)" || exit 1

mode="${1:-}"
head_sha="$(git rev-parse HEAD 2>/dev/null || echo none)"
dirty="$(git status --porcelain --untracked-files=no)"
stamp="$(git rev-parse --git-dir)/guardrails-pass-${head_sha}"

if [[ -z "$dirty" && -f "$stamp" && "$mode" != "--all" ]]; then
  echo "checks: already passed for ${head_sha:0:7}, skipping"
  exit 0
fi

if [[ "$mode" == "--all" ]]; then
  changed="server/ enterprise/ web/ infra/"
else
  base="$mode"
  if [[ -z "$base" ]]; then
    base="$(git rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' 2>/dev/null || true)"
    [[ -z "$base" ]] && base="origin/main"
  fi
  if git rev-parse --verify -q "$base" >/dev/null; then
    changed="$( (git diff --name-only "$(git merge-base "$base" HEAD)" HEAD; git diff --name-only HEAD) | sort -u)"
  else
    changed="server/ enterprise/ web/ infra/"
  fi
fi

touches() { grep -q "^$1" <<<"$changed"; }
failed=()
run() { # run <label> <dir> <cmd...>
  local label="$1" dir="$2"; shift 2
  echo "── $label"
  if ! (cd "$dir" && "$@"); then failed+=("$label"); fi
}

# The agent imports the enterprise package in its tests, so an enterprise change re-tests the agent too.
if touches server/ || touches enterprise/; then
  run "server: ruff" server uv run --frozen ruff check .
  run "server: pytest" server uv run --frozen pytest -q
fi
if touches enterprise/; then
  run "enterprise: ruff" enterprise uv run --frozen ruff check .
  run "enterprise: pytest" enterprise uv run --frozen pytest -q
fi
if touches web/; then
  if [[ -d web/node_modules ]]; then
    run "web: type-check + build" web npm run --silent build
  else
    echo "── web: skipped (run 'npm ci' in web/ to enable); CI still builds it"
  fi
fi
if touches infra/ && command -v terraform >/dev/null; then
  run "terraform: fmt" infra/terraform terraform fmt -check -recursive
fi

if ((${#failed[@]})); then
  echo "checks FAILED: ${failed[*]}"
  exit 1
fi
[[ -z "$dirty" ]] && touch "$stamp"
echo "checks passed"
