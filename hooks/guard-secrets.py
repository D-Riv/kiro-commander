#!/usr/bin/env python3
"""guard-secrets.py — block reading or piping secret files.

Ported from super-board (MIT). JSON in / JSON out (see guard-worktree-path.py).
Blocks a command that reads dotenv files, SSH private keys, cloud credential files,
or the Monday token — so a worker can never cat a secret into its context or a log.
Matching is on the command string. kiro-cli has no built-in credential-file policy,
so this hook is part of the pack's security layer.
"""
import json
import re
import sys

# Readers that would surface file contents.
READERS = r"(cat|less|more|head|tail|bat|xxd|od|strings|cp|scp|base64|grep|rg)"
SECRET_PATHS = [
    r"\.env(\.[\w.]+)?\b",
    r"\.ssh/id_[\w]+",
    r"\.aws/credentials",
    r"\.aws/config",
    r"\.kube/config",
    r"credentials\.json",
    r"\.pem\b",
    r"\.p12\b",
    r"id_rsa",
    r"MONDAY_API_TOKEN",
    r"\.npmrc",
    r"\.netrc",
]


def decide(command: str) -> dict:
    # Allow the pack's own .env.test convention name only for the documented QA
    # credential read, but still refuse piping it to the network.
    for pat in SECRET_PATHS:
        if re.search(pat, command):
            if re.search(READERS, command) or ">" in command or "|" in command:
                return {
                    "allow": False,
                    "reason": f"command touches a secret file (matched /{pat}/) — refusing",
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
