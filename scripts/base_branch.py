#!/usr/bin/env python3
"""base_branch.py — which branch PRs from a repo should target: your preferred one, else the repo's own default.

  base_branch.py <repo-dir> [--preferred dev] [--fetch]      prints the branch; says why on stderr when it fell back
  base_branch.py --workspace <root> [--preferred dev]         JSON {owner/name: {"base": ..., "note": ...}} for every repo

`dev` is the default preference. A repo with no `origin/dev` falls back to origin's default branch (`main`,
else `master`) instead of pointing PRs at a branch that doesn't exist, and says so. The lanes call this per repo
rather than assuming `dev`. Read-only; --fetch runs `git fetch origin` first. stdlib only.
"""
from __future__ import annotations
import argparse, json, subprocess, sys
from pathlib import Path


def _git(path: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def _has(path: Path, branch: str) -> bool:
    return bool(_git(path, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}"))


def resolve(path: Path, preferred: str = "dev", fetch: bool = False) -> tuple[str, str]:
    """(branch, note). `note` is empty when the preferred branch exists."""
    if fetch:
        subprocess.run(["git", "-C", str(path), "fetch", "--quiet", "--prune", "origin"], capture_output=True)
    if _has(path, preferred):
        return preferred, ""
    default = _git(path, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")
    for cand in (default, "main", "master"):
        if cand and cand != preferred and _has(path, cand):
            return cand, f"{path.name} has no `{preferred}` branch, so PRs target `{cand}`"
    return preferred, f"{path.name}: origin has neither `{preferred}` nor main/master (is it fetched?)"


def workspace(root: Path, preferred: str = "dev") -> dict:
    import verify_detect
    return {slug: dict(zip(("base", "note"), resolve(p, preferred))) for slug, p in verify_detect.workspace_repos(root)}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("repo_dir", nargs="?")
    ap.add_argument("--preferred", default="dev")
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--workspace")
    a = ap.parse_args(argv)
    if a.workspace:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        print(json.dumps(workspace(Path(a.workspace).expanduser().resolve(), a.preferred), indent=2))
        return 0
    if not a.repo_dir:
        ap.error("give a repo dir or --workspace")
    branch, note = resolve(Path(a.repo_dir).expanduser().resolve(), a.preferred, a.fetch)
    print(branch)
    if note:
        print(f"base_branch: {note}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
