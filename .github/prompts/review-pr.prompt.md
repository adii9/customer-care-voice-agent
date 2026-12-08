---
agent: security-reviewer
description: Review this branch before a pull request is opened or merged
---

Review `git diff origin/main...HEAD`. Besides security and privacy, check that any change to
`server/app/care/prompt.py`, `policy.py`, `handover.py` or `orchestration/fillers.py` keeps Lena's spoken style:
one apology at most, one or two short sentences, only facts a tool returned, "give me a moment" is not a handover, and
escalation still fires for safety, legal, a request for a person, money and high frustration.
