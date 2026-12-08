#!/usr/bin/env bash
# Point git at the versioned hooks in .githooks/ (pre-commit: secret scan; pre-push: tests and lint).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
chmod +x .githooks/* scripts/check.sh scripts/scan_secrets.py .claude/hooks/*
git config core.hooksPath .githooks
echo "git hooks installed: $(ls .githooks | tr '\n' ' ')"
