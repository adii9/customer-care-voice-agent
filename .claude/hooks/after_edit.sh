#!/usr/bin/env bash
# PostToolUse on Edit/Write: auto-fix lint in the file that was just changed (import order, pyupgrade, unused
# imports) with the repo's own ruff config, and report anything left. Never blocks: the edit already happened, so the
# output goes back to the model as feedback. The repo isn't ruff-formatted wholesale, so this fixes lint only and
# doesn't reformat whole files.
input="$(cat)"
file="$(python3 -c 'import json,sys; d=json.loads(sys.argv[1] or "{}"); a=d.get("tool_input") or {}; print(a.get("file_path") or a.get("path") or "")' "$input" 2>/dev/null)"
[[ -z "$file" || ! -f "$file" ]] && exit 0
case "$file" in
  *.py)
    proj="$(cd "$(dirname "$file")" && pwd)"
    while [[ "$proj" != "/" && ! -f "$proj/pyproject.toml" ]]; do proj="$(dirname "$proj")"; done
    command -v ruff >/dev/null && cfg=(ruff) || cfg=(uv run --project "$proj" --frozen ruff)
    out="$(cd "$proj" && "${cfg[@]}" check --fix --quiet "$file" 2>&1)"
    [[ -n "$out" ]] && { echo "ruff found issues it could not fix in $file:"; echo "$out"; } >&2 && exit 2
    ;;
  *.tf)
    command -v terraform >/dev/null && terraform fmt "$file" >/dev/null
    ;;
esac
exit 0
