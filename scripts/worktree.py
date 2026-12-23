#!/usr/bin/env python3
"""worktree.py — make (or find) a lane's git worktree in the one place the pack manages, so it is cleaned up after the merge.
  worktree.py add  --repo <repo dir> --branch <name> --id <ticket id> [--base <ref>] [--suffix e2e]
      A worktree for <name> under the managed root, cut from the repo's base branch (origin/<base>) when the branch is new.
      Safe to run again: a branch that already has a worktree gives that worktree back ("reused"); a branch that exists
      without one gets a worktree on it; nothing is overwritten.
  worktree.py find --id <ticket id>
      Every managed worktree of this ticket: path, repo, branch, head, whether it is clean. Use it to resume after a stop.
Root: $KIRO_COMMANDER_WORKTREE_ROOT, else ~/.kiro/kiro-commander/worktrees (the same root hooks/cleanup-wt.py --managed-only
and guard-worktree-path.py use). Lane agents are denied a bare `git worktree add`, so this is the way in.
Branch names use hyphens only (no `/`) and the initials suffix (scripts/initials.py) is the caller's job. stdlib only.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import base_branch  # noqa: E402

ROOT = Path(os.environ.get("KIRO_COMMANDER_WORKTREE_ROOT") or Path.home() / ".kiro" / "kiro-commander" / "worktrees")
BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class WorktreeError(Exception):
    pass


def git(repo: Path, *args: str) -> tuple[int, str]:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return p.returncode, (p.stdout if p.returncode == 0 else p.stderr or p.stdout).strip()


def listing(repo: Path) -> list[dict]:
    """`git worktree list --porcelain` as [{path, branch, head}]."""
    code, out = git(repo, "worktree", "list", "--porcelain")
    if code != 0:
        raise WorktreeError(f"{repo} is not a git repository: {out}")
    rows, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line:
            if cur:
                rows.append(cur)
            cur = {}
        elif line.startswith("worktree "):
            cur["path"] = line[9:]
        elif line.startswith("HEAD "):
            cur["head"] = line[5:]
        elif line.startswith("branch "):
            cur["branch"] = line[7:].removeprefix("refs/heads/")
    return rows


def add(repo: Path, branch: str, ticket: str, base: str | None = None, suffix: str | None = None) -> dict:
    if not BRANCH.match(branch):
        raise WorktreeError(f"branch {branch!r}: use letters, digits, . _ - only (hyphens, never `/`)")
    if not ID.match(ticket) or (suffix and not re.match(r"^[A-Za-z][A-Za-z0-9._-]*$", suffix)):
        raise WorktreeError("--id may hold letters, digits, . _ - and --suffix must start with a letter")
    repo = repo.expanduser().resolve()
    if not (repo / ".git").exists():
        raise WorktreeError(f"{repo} is not a git repository")
    for row in listing(repo):
        if row.get("branch") == branch:
            return {"path": row["path"], "branch": branch, "reused": True, "base": base or ""}
    git(repo, "fetch", "--quiet", "--prune", "origin")
    base = base or base_branch.resolve(repo)[0]
    path = ROOT / (f"{repo.name}-{ticket}" + (f"-{suffix}" if suffix else ""))
    if path.exists():
        raise WorktreeError(f"{path} already exists but is not a worktree of {branch}; remove it or pick another --suffix")
    path.parent.mkdir(parents=True, exist_ok=True)
    exists = git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")[0] == 0
    args = ["worktree", "add", str(path), branch] if exists else ["worktree", "add", "-b", branch, str(path), f"origin/{base}"]
    code, out = git(repo, *args)
    if code != 0:
        raise WorktreeError(f"git worktree add failed: {out}")
    return {"path": str(path), "branch": branch, "reused": False, "base": base, "from_existing_branch": exists}


def find(ticket: str) -> list[dict]:
    if not ID.match(ticket):
        raise WorktreeError("--id may only hold letters, digits, . _ -")
    out = []
    mine = re.compile(rf"^.+-{re.escape(ticket)}(-[A-Za-z][A-Za-z0-9._-]*)?$")  # a suffix starts with a letter, so ids can't collide
    for d in sorted(ROOT.iterdir()) if ROOT.is_dir() else []:
        if not mine.match(d.name) or not (d / ".git").exists():
            continue
        common = git(d, "rev-parse", "--path-format=absolute", "--git-common-dir")[1]
        branch = git(d, "branch", "--show-current")[1]
        out.append({"path": str(d), "repo": Path(common).parent.name if common else "", "branch": branch,
                    "head": git(d, "rev-parse", "HEAD")[1], "clean": not git(d, "status", "--porcelain")[1]})
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a_ = sub.add_parser("add")
    a_.add_argument("--repo", required=True)
    a_.add_argument("--branch", required=True)
    a_.add_argument("--id", required=True)
    a_.add_argument("--base")
    a_.add_argument("--suffix")
    f_ = sub.add_parser("find")
    f_.add_argument("--id", required=True)
    a = ap.parse_args(argv)
    try:
        out = add(Path(a.repo), a.branch, a.id, a.base, a.suffix) if a.cmd == "add" else find(a.id)
    except WorktreeError as e:
        print(f"worktree: {e}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
