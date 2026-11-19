#!/usr/bin/env python3
"""tenants.py — which repo is which tenant's frontend, and which board a tenant's tickets go on.

  tenants.py [--root DIR]                      JSON {code: {"repo": owner/name, "board": config, "path": local dir}}
  tenants.py board <code[,code...]> [--root DIR]   the board (config name) for a ticket: that tenant's own board;
                                                   several tenants or an unknown one -> the workspace default

The mapping is what `onboard.py --architecture multi-tenant --tenant aplus=owner/repo ...` recorded in the workspace
bindings. A workspace onboarded before that falls back to the two frontends this pack was built around
(aplus -> advisorsplus-app-fe, primax -> primax-app-fe) when those repos are present. Read-only. stdlib only.
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_paths as reg  # noqa: E402

DEFAULTS = {"aplus": "advisorsplus-app-fe", "primax": "primax-app-fe"}


def resolve(root: Path) -> dict:
    import verify_detect
    b = reg.load_bindings(root) or {}
    local = dict(verify_detect.workspace_repos(root))  # owner/name -> path
    out = {}
    recorded = b.get("tenants") or {}
    for code, t in recorded.items():
        out[code] = {"repo": t["repo"], "board": t.get("board", ""), "path": str(local.get(t["repo"], ""))}
    if not recorded:
        for code, name in DEFAULTS.items():
            repo = next((r for r in local if r.endswith("/" + name)), "")
            if repo:
                board = next((n for n in b.get("configs") or [] if n == name), "")
                out[code] = {"repo": repo, "board": board, "path": str(local[repo])}
    return out


def board_for(root: Path, codes: list[str]) -> str | None:
    """The tenant's own board when the ticket is for exactly one known tenant, else the workspace default."""
    b = reg.load_bindings(root) or {}
    known = resolve(root)
    if len(codes) == 1 and known.get(codes[0], {}).get("board"):
        return known[codes[0]]["board"]
    return b.get("default")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", nargs="?", choices=("board",))
    ap.add_argument("codes", nargs="?")
    ap.add_argument("--root")
    a = ap.parse_args(argv)
    root = Path(a.root).expanduser().resolve() if a.root else (reg.find_workspace_root() or Path.cwd())
    if a.what == "board":
        board = board_for(root, [c.strip() for c in (a.codes or "").split(",") if c.strip()])
        if not board:
            print("tenants: no board found for this workspace: run onboard first", file=sys.stderr)
            return 2
        print(board)
        return 0
    print(json.dumps(resolve(root), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
