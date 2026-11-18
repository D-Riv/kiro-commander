#!/usr/bin/env python3
"""guard-protected-push.py — block direct or force pushes to protected branches.

Ported from super-board (MIT). JSON in / JSON out. Protected branches default to
main/master/dev (override with KIRO_COMMANDER_PROTECTED, comma-separated). A worker
pushes feature branches only; the Review lane merges through the gate. Force pushes
to any protected branch are always refused.
"""
import json
import os
import re
import sys

PROTECTED = [
    b.strip()
    for b in os.environ.get("KIRO_COMMANDER_PROTECTED", "main,master,dev").split(",")
    if b.strip()
]


def decide(command: str) -> dict:
    if "git push" not in command:
        return {"allow": True}
    forced = bool(re.search(r"(--force\b|--force-with-lease\b|\s-f\b)", command))
    mirror = bool(re.search(r"(--mirror\b|--all\b)", command))
    if mirror:
        return {"allow": False, "reason": "git push --mirror/--all is refused"}
    for br in PROTECTED:
        # push origin <branch>  OR  push origin HEAD:<branch>  OR  refspec :<branch>
        if re.search(rf"\borigin\s+(HEAD:)?{re.escape(br)}\b", command) or re.search(
            rf":{re.escape(br)}\b", command
        ):
            return {"allow": False, "reason": f"push targets protected branch '{br}'"}
    if forced:
        # A force push with no explicit protected target: still refuse a bare
        # `git push -f` (ambiguous target could be the current protected branch).
        if re.search(r"git push\s+(-f|--force)", command) and "origin" not in command:
            return {"allow": False, "reason": "bare force push with no explicit feature branch"}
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
