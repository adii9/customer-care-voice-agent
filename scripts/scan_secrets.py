#!/usr/bin/env python3
"""Block secrets before they reach a commit.

Scans the lines a commit would add (git diff --cached) and the names of the files it would add. Uses gitleaks when it
is installed (the same scanner CI runs), and always runs a small built-in rule set so it works on a fresh laptop too.

    scripts/scan_secrets.py            # staged changes (pre-commit)
    scripts/scan_secrets.py <file>...  # given files (used by the agent guard and in tests)
Exit 1 and a report on stderr when something is found.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys

RULES = [
    ("Anthropic API key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
    ("OpenAI-style key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}")),
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
    ("LangSmith key", re.compile(r"\blsv2_(?:pt|sk)_[A-Za-z0-9_]{20,}")),
    ("Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("Private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY")),
    ("Hard-coded secret", re.compile(
        r"(?i)\b(?:[A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD))\s*[:=]\s*['\"]?(?!\$\{)(?!<)(?!your)(?!changeme)"
        r"(?!local-dev-token)[A-Za-z0-9_\-/+]{20,}")),
]
# Files that hold real secrets by convention. Examples and templates are fine.
FORBIDDEN_FILES = re.compile(r"(^|/)(\.env(\.[^/]*)?|[^/]*\.pem|[^/]*\.key|id_rsa[^/]*|[^/]*\.tfvars)$")
ALLOWED_FILES = re.compile(r"\.example$|\.sample$|\.template$")
ALLOW_MARKER = "secret-scan: allow"  # put on a line that is a deliberate fake (a test fixture)


def scan_text(name: str, text: str) -> list[str]:
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        if ALLOW_MARKER in line:
            continue
        for label, rx in RULES:
            if rx.search(line):
                hits.append(f"{name}:{n}: {label}")
    return hits


def staged() -> list[str]:
    hits = []
    names = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=A"],
                           capture_output=True, text=True).stdout.split()
    hits += [f"{f}: this file type holds secrets and must not be committed"
             for f in names if FORBIDDEN_FILES.search(f) and not ALLOWED_FILES.search(f)]
    diff = subprocess.run(["git", "diff", "--cached", "-U0", "--no-color"], capture_output=True, text=True).stdout
    current, added = "?", []
    for line in diff.splitlines():
        if line.startswith("+++ "):
            if added:
                hits += scan_text(current, "\n".join(added))
            current, added = line[6:] if line.startswith("+++ b/") else line[4:], []
        elif line.startswith("+") and not line.startswith("+++"):
            added.append(line[1:])
    if added:
        hits += scan_text(current, "\n".join(added))
    if shutil.which("gitleaks"):
        # gitleaks 8.19+ has `git --staged`; older versions use `protect --staged`.
        for cmd in (["gitleaks", "git", "--staged", "--no-banner", "--redact"],
                    ["gitleaks", "protect", "--staged", "--no-banner", "--redact"]):
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode in (0, 1) and "unknown command" not in r.stderr:
                if r.returncode == 1:
                    hits.append("gitleaks: " + (r.stdout + r.stderr).strip().splitlines()[-1])
                break
    return hits


def main(argv: list[str]) -> int:
    if argv:
        hits = []
        for path in argv:
            if FORBIDDEN_FILES.search(path) and not ALLOWED_FILES.search(path):
                hits.append(f"{path}: this file type holds secrets and must not be committed")
                continue
            try:
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    hits += scan_text(path, fh.read())
            except OSError:
                pass
    else:
        hits = staged()
    if hits:
        print("Secret scan blocked this commit:", *("  " + h for h in hits), sep="\n", file=sys.stderr)
        print(f"Move real values to server/.env (git-ignored). For a deliberate fake, add '{ALLOW_MARKER}' "
              "to the line.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
