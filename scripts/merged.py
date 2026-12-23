#!/usr/bin/env python3
"""merged.py — has a person merged every PR of this ticket? kiro-commander never merges; it only notices that you did.
  merged.py [--config-name N | --config P] check <item_id>
Reads the PRs from the ticket's newest handoff that names them (QA's pass, else Review's approval, else Build's), asks GitHub
for each one's state, and prints JSON {done, prs: [{repo, pr, state, merged_by, base}], waiting: ["owner/repo#n", …]}.
Exit 0 every PR is merged (the orchestrator then sets the ticket Done) · 1 one or more still open (or closed unmerged) ·
2 could not read the ticket or GitHub. Read-only. stdlib only.
"""
from __future__ import annotations
import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pr_heads  # noqa: E402

BOARD = HERE / "board.py"


def status(updates: list[dict], gh=pr_heads.gh) -> dict:
    base = pr_heads.baseline(updates)
    if not base:
        raise pr_heads.HeadsError("no handoff on this ticket names its PRs yet")
    prs = []
    for r in base[1]:
        v = json.loads(gh("pr", "view", str(r["pr"]), "--repo", r["repo"], "--json", "state,mergedBy,baseRefName"))
        prs.append({"repo": r["repo"], "pr": r["pr"], "state": v.get("state"), "merged_by": (v.get("mergedBy") or {}).get("login"),
                    "base": v.get("baseRefName")})
    waiting = [f"{p['repo']}#{p['pr']}" for p in prs if p["state"] != "MERGED"]
    return {"done": not waiting, "prs": prs, "waiting": waiting}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config-name")
    ap.add_argument("--config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("item_id")
    a = ap.parse_args(argv)
    cfg = (["--config-name", a.config_name] if a.config_name else []) + (["--config", a.config] if a.config else [])
    try:
        p = subprocess.run([sys.executable, str(BOARD), *cfg, "get-card", str(a.item_id)], capture_output=True, text=True)
        if p.returncode != 0:
            raise pr_heads.HeadsError(p.stderr.strip() or "board.py get-card failed")
        res = status(json.loads(p.stdout or "{}").get("updates") or [])
    except (pr_heads.HeadsError, ValueError) as e:
        print(f"merged: {e}", file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2))
    return 0 if res["done"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
