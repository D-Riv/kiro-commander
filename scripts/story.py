#!/usr/bin/env python3
"""story.py — the user story a ticket carries above its acceptance criteria.
  story.py check "<story>"        exit 0 when it reads "As a <role>, I want <capability> so that <benefit>"
  story.py extract [<file>|-]     print the story found in a ticket body (exit 1: the ticket has none)
New tickets must have one (intake refuses to draft without). Tickets filed before stories existed have none and keep
working: `extract` just finds nothing, and the lanes skip the story check for them. stdlib only.
"""
from __future__ import annotations
import re, sys
HEADING = "### 🙋 User story"
SHAPE = re.compile(r"^As an? (?P<role>[^,]+?),?\s+I want (?P<what>.+?),?\s+so that (?P<why>.+?)\.?$", re.I | re.S)
class StoryError(ValueError):
    pass
def validate(text: str | None) -> str:
    """The story with whitespace tidied, or StoryError saying what is missing."""
    s = " ".join((text or "").split())
    if not s:
        raise StoryError('a user story is required: "As a <role>, I want <capability> so that <benefit>"')
    if not SHAPE.match(s):
        raise StoryError(f'not a user story: {s!r}. Write it as "As a <role>, I want <capability> so that <benefit>"')
    return s
def section(text: str) -> str:
    """The body block for a validated story."""
    return f"{HEADING}\n> {validate(text)}\n\n"
def extract(body: str | None) -> str | None:
    """The story under the 'User story' heading, or None (older tickets, or a heading with no story under it)."""
    m = re.search(r"^#+[^\n]*User story[^\n]*\n+(?:>\s*)?([^\n]+)", body or "", re.I | re.M)
    if not m:
        return None
    try:
        return validate(m.group(1).strip("*_ "))
    except StoryError:
        return None
def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "check":
        try:
            print(validate(argv[1]))
            return 0
        except StoryError as e:
            print(f"✗ {e}", file=sys.stderr)
            return 1
    if argv and argv[0] == "extract":
        src = argv[1] if len(argv) > 1 else "-"
        s = extract(sys.stdin.read() if src == "-" else open(src).read())
        print(s or "", end="\n" if s else "")
        return 0 if s else 1
    print(__doc__, file=sys.stderr)
    return 2
if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
