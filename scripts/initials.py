#!/usr/bin/env python3
"""initials.py — the branch-name suffix for whoever runs kiro-commander: their initials, lowercase.
  initials.py            print the suffix, e.g. `jd` for Jane Doe (branches end in `-jd`)
  initials.py --json     {"initials", "source"}
Where they come from, first one that gives an answer:
  1. KC_INITIALS (an override: 2-4 letters)
  2. `initials` in ~/.kiro/kiro-commander/user.json (saved the first time, so every branch of a ticket keeps the same suffix)
  3. the name on the GitHub account `gh` is logged in to (`gh api user`): first letter of the first and last word
  4. `git config user.name`, the same way
  5. the GitHub login itself: its first two letters
The answer is saved to user.json (2), so a later change of display name doesn't rename the branches of tickets in flight.
To change it: KC_INITIALS=ab once, or edit or delete user.json. stdlib only.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_paths as reg  # noqa: E402

VALID = re.compile(r"^[a-z]{2,4}$")


def from_name(name: str | None) -> str | None:
    """Initials of a display name: first letter of the first and last word ("Jane Doe" -> "jd", "Ana María López-Díaz" -> "al")."""
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    words = re.findall(r"[A-Za-z]+", plain.split("@")[0])
    if not words:
        return None
    if len(words) == 1:
        w = words[0]
        caps = re.findall(r"[A-Z]", w[1:])  # "JDoe" -> "jd"; "dana" -> "da"
        return (w[0] + (caps[0] if caps else w[1:2])).lower() if len(w) > 1 else None
    return (words[0][0] + words[-1][0]).lower()


def _run(*cmd: str) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return p.stdout.strip() if p.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def store() -> Path:
    return reg.ROOT / "user.json"


def resolve(save: bool = True) -> tuple[str, str]:
    env = os.environ.get("KC_INITIALS", "").strip().lower()
    if env:
        if not VALID.match(env):
            raise SystemExit("initials: KC_INITIALS must be 2-4 letters, e.g. KC_INITIALS=jd")
        return env, "KC_INITIALS"
    try:
        saved = json.loads(store().read_text()).get("initials", "")
        if VALID.match(saved):
            return saved, str(store())
    except (OSError, json.JSONDecodeError, AttributeError):
        pass
    user = {}
    raw = _run("gh", "api", "user")
    try:
        user = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        user = {}
    for value, source in ((user.get("name"), "your GitHub name"), (_run("git", "config", "--global", "user.name"), "git config user.name"),
                          (user.get("login"), "your GitHub login")):
        got = from_name(value)
        if got and VALID.match(got):
            if save:
                f = store()
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps({"initials": got, "from": source, "name": value}, indent=2) + "\n")
            return got, source
    raise SystemExit("initials: could not work out your initials (no GitHub name, git user.name or login). Set KC_INITIALS=ab")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    got, source = resolve()
    print(json.dumps({"initials": got, "source": source}) if a.json else got)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
