#!/usr/bin/env python3
"""PreToolUse guardrail shared by Claude Code (.claude/settings.json) and VS Code Copilot (.github/hooks/).

Reads the tool call as JSON on stdin and either lets it through (exit 0) or blocks it (exit 2, reason on stderr, which
both harnesses hand back to the model so it can fix the problem and retry). It accepts both payload shapes:
Claude Code / Claude-compatible  {"tool_name": "Bash", "tool_input": {"command": "..."}}
Copilot                          {"toolName": "...", "toolArgs": {...} or "<json string>"}
and decides from the arguments, not the tool name, because tool names differ between harnesses and VS Code ignores
matchers.

What it enforces:
1. `git push`        runs scripts/check.sh (lint + tests for the changed parts) and blocks the push if it fails.
                     Pushing straight to main, and force-pushing, are blocked: changes go through a pull request.
2. `git commit`      runs scripts/scan_secrets.py on the staged changes and blocks the commit on a hit.
3. Human-only steps  merging a PR, terraform apply/destroy, and deleting the repo's history are blocked. A person does
                     those, after reviewing.
4. Secret files      reading or editing .env / *.pem / *.key is blocked, so keys never enter the model's context.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

ROOT = os.environ.get("CLAUDE_PROJECT_DIR") or subprocess.run(
    ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip() or os.getcwd()

SECRET_FILE = re.compile(r"(^|/)(\.env(\.(?!example\b)[^/\s]*)?|[^/\s]*\.pem|[^/\s]*\.key)$")
HUMAN_ONLY = [
    (re.compile(r"\bgh\s+pr\s+merge\b|/pulls/\d+/(merge|ccr/auto_merge)\b"),
     "Merging is a human approval point. Ask the person to review and merge the pull request."),
    (re.compile(r"\bterraform\s+(apply|destroy)\b"),
     "terraform apply/destroy changes real cloud infrastructure. A person runs it after reviewing the plan."),
    (re.compile(r"\bgit\s+(filter-branch|filter-repo)\b|\brm\s+-rf?\s+\.git\b"),
     "Rewriting or deleting history needs a person's go-ahead."),
]


def block(reason: str) -> None:
    print(reason, file=sys.stderr)
    sys.exit(2)


def payload() -> tuple[str, dict]:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return "", {}
    name = data.get("tool_name") or data.get("toolName") or ""
    args = data.get("tool_input") or data.get("toolArgs") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            args = {"command": args}
    return name, args if isinstance(args, dict) else {}


def check_command(cmd: str) -> None:
    for rx, reason in HUMAN_ONLY:
        if rx.search(cmd):
            block(reason)

    if re.search(r"\bgit\s+push\b", cmd):
        if re.search(r"\s(-f|--force|--force-with-lease)(\s|=|$)", cmd):
            block("Force-push is blocked. Push new commits instead, or ask the person.")
        if re.search(r"\bgit\s+push\b.*\s(main|master)(\s|$)|:(main|master)\b", cmd) or current_branch() in ("main", "master"):
            block("Pushing to main is blocked. Push a feature branch and open a pull request for review.")
        r = subprocess.run([f"{ROOT}/scripts/check.sh"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-40:])
            block(f"Push blocked: the checks failed. Fix them, commit, and push again.\n{tail}")

    if re.search(r"\bgit\s+commit\b", cmd):
        # `git commit -a` stages tracked changes as it commits, so scan those too.
        if re.search(r"\s-[a-zA-Z]*a\b|--all\b", cmd):
            subprocess.run(["git", "add", "-u"], cwd=ROOT)
        r = subprocess.run([sys.executable, f"{ROOT}/scripts/scan_secrets.py"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            block(r.stderr.strip())


def current_branch() -> str:
    return subprocess.run(["git", "branch", "--show-current"], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def main() -> None:
    _, args = payload()
    cmd = args.get("command") or args.get("cmd") or ""
    if isinstance(cmd, list):
        cmd = " ".join(map(str, cmd))
    if cmd:
        check_command(cmd)
        if re.search(r"(^|[\s'\"=/])\.env(\s|$|['\"])", cmd) and not re.search(r"\.env\.example", cmd):
            block("Commands that read or write .env are blocked: it holds real keys. Use server/.env.example.")
    for key in ("file_path", "filePath", "path", "notebook_path"):
        path = args.get(key)
        if isinstance(path, str) and SECRET_FILE.search(path):
            block(f"{path} holds secrets and is off limits to the agent. Use the matching .example file.")
    sys.exit(0)


if __name__ == "__main__":
    main()
