#!/usr/bin/env python3
"""discover-monday.py — list your Monday boards and their column ids.

Run this ONCE during setup to find the three ids config.json needs:
  the board id, the Status column id, and the Task Spec column id.

Usage:
  export MONDAY_API_TOKEN="…"          # avatar → Developers → My Access Tokens
  python3 scripts/discover-monday.py   # prints every board + its columns

stdlib only. The token is read from the env and never printed.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

API_URL = "https://api.monday.com/v2"
API_VERSION = "2024-10"


def main() -> None:
    tok = os.environ.get("MONDAY_API_TOKEN", "").strip()
    if not tok:
        print("discover-monday: set MONDAY_API_TOKEN first "
              "(Monday → avatar → Developers → My Access Tokens)", file=sys.stderr)
        sys.exit(2)
    query = "query { boards(limit: 50) { id name columns { id title type } } }"
    body = json.dumps({"query": query}).encode("utf-8")
    req = urllib.request.Request(API_URL, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", tok)
    req.add_header("API-Version", API_VERSION)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        print(f"discover-monday: HTTP {exc.code}: "
              f"{exc.read().decode('utf-8','replace')[:400]}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as exc:
        print(f"discover-monday: network error: {exc.reason}", file=sys.stderr)
        sys.exit(1)
    if "errors" in data:
        print(f"discover-monday: {json.dumps(data['errors'])[:400]}", file=sys.stderr)
        sys.exit(1)

    boards = (data.get("data") or {}).get("boards") or []
    if not boards:
        print("No boards visible to this token.")
        return
    for b in boards:
        print(f"\n━━ board: {b['name']}  (board_id = {b['id']})")
        print(f"   {'column id':<28} {'type':<16} title")
        for c in b.get("columns", []):
            flag = ""
            if c.get("type") in ("status", "color"):
                flag = "  ← Status column?"
            if c.get("type") in ("long_text", "text"):
                flag = "  ← Task Spec column?"
            print(f"   {c['id']:<28} {c['type']:<16} {c['title']}{flag}")
    print("\nPut the three ids into references/config.json: board_id, columns.status, columns.spec")


if __name__ == "__main__":
    main()
