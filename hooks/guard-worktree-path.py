#!/usr/bin/env python3
"""guard-worktree-path.py — block `git worktree add` outside the pack's worktree root.

Ported from super-board (MIT). JSON in on stdin, JSON out on stdout:
  in:  {"command": "<the shell command about to run>"}
  out: {"allow": true}  OR  {"allow": false, "reason": "..."}

kiro-cli has no built-in policy constraining destructive ops, so this hook is part of
the pack's security layer. Worktrees must live under ~/.kiro/kiro-commander/worktrees
(or the KIRO_COMMANDER_WORKTREE_ROOT env override) so a stray worktree never lands in
a user repo.
"""
import json
import os
import re
import sys

ALLOWED_ROOT = os.environ.get(
    "KIRO_COMMANDER_WORKTREE_ROOT",
    os.path.join(os.path.expanduser("~"), ".kiro", "kiro-commander", "worktrees"),
)


def decide(command: str) -> dict:
    if "git worktree add" not in command:
        return {"allow": True}
    # Extract the path argument(s); the destination is the first non-flag token
    # after `add`.
    tokens = command.split()
    try:
        idx = tokens.index("add")
    except ValueError:
        return {"allow": True}
    # The destination is the first POSITIONAL after `add`. Skip flags; -b/-B take a
    # branch-name argument, so skip the token after them too.
    takes_arg = {"-b", "-B"}
    dest = ""
    i = idx + 1
    while i < len(tokens):
        tok = tokens[i]
        if tok in takes_arg:
            i += 2  # skip the flag and its branch-name argument
            continue
        if tok.startswith("-"):
            i += 1  # a valueless flag (e.g. --detach, --force)
            continue
        if tok.startswith("$"):
            return {"allow": False, "reason": "worktree destination is a shell variable — refusing (cannot verify path)"}
        dest = tok
        break
    if not dest:
        return {"allow": False, "reason": "could not parse worktree destination — refusing"}
    abs_dest = os.path.abspath(os.path.expanduser(dest))
    if not abs_dest.startswith(os.path.abspath(ALLOWED_ROOT)):
        return {
            "allow": False,
            "reason": f"worktree destination {abs_dest} is outside {ALLOWED_ROOT}",
        }
    return {"allow": True}


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        print(json.dumps({"allow": False, "reason": "guard received non-JSON input"}))
        return
    print(json.dumps(decide(payload.get("command", ""))))


if __name__ == "__main__":
    main()
