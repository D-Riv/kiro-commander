#!/usr/bin/env python3
"""router.py — grade a kiro-commander ticket easy / medium / hard, stdlib only.

Ported in spirit from super-board's cheap model router. The orchestrator pipes a
ticket JSON (from monday.py) in on stdin, or passes it as argv[1]; this prints the
grade. The orchestrator maps grade + run flag to a subagent `model`:

                 easy        medium      hard
  default        haiku       sonnet      opus
  --low          haiku       haiku       sonnet
  --high         opus        opus        opus

Grading is heuristic and cheap on purpose — a wrong grade costs a model tier, never
correctness.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import playbooks  # noqa: E402

HARD_SIGNALS = ("migration", "auth", "payment", "billing", "schema", "security", "refactor")
EASY_SIGNALS = ("copy", "typo", "docs", "rename", "constant", "label")


def grade(card: dict) -> str:
    text = " ".join(
        str(card.get(k, "")) for k in ("name", "spec", "difficulty")
    ).lower()
    labels = " ".join(card.get("labels", [])).lower() if isinstance(card.get("labels"), list) else ""
    blob = f"{text} {labels}"

    # Explicit override wins.
    for g in ("easy", "medium", "hard"):
        if f"difficulty: {g}" in blob or f"grade:{g}" in blob:
            return g

    if any(s in blob for s in HARD_SIGNALS):
        return "hard"
    # A playbook's manifest sets its floor (a multi-repo playbook is inherently medium+: several repos, a gate).
    m = re.search(r"playbook:\s*([a-z0-9][a-z0-9-]*)", blob)
    floor = playbooks.grade(m.group(1)) if m else None
    if floor in ("medium", "hard"):
        return floor
    if any(s in blob for s in EASY_SIGNALS):
        return "easy"
    return "medium"


def main(argv: list[str]) -> None:
    raw = argv[0] if argv else sys.stdin.read()
    try:
        card = json.loads(raw)
    except json.JSONDecodeError:
        print("router.py: expected a ticket JSON on argv[1] or stdin", file=sys.stderr)
        sys.exit(2)
    if isinstance(card, list):  # list-ready returns an array; grade the first
        card = card[0] if card else {}
    print(grade(card))


if __name__ == "__main__":
    main(sys.argv[1:])
