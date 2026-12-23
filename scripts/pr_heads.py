#!/usr/bin/env python3
"""pr_heads.py — has a ticket's code changed since the lane before looked at it? The pipeline's answer to "watch the PRs".
  pr_heads.py [--config-name N | --config P] check <item_id> [--expect owner/repo=<sha>]...
Compares each PR's live head (`gh pr view`) with the commit the newest handoff vouches for: Build's handoff while the ticket is
In Review, Review's approval while it is in Security, Security's approval once it is in QA or Human Review, QA's pass after that (whichever of those is newest). `--expect`
replaces the baseline for a repo, so a lane can pin what it read at the start and ask again before it writes its verdict.
Prints JSON {ok, baseline, repos: [{repo, pr, expected, actual, state, moved, conflicting, conflict_files, new_commits, changed_files}]}.
Two things make a PR not OK: its head moved (new commits, or it was closed or merged), or it CONFLICTS with its base branch
(someone merged into dev after it was built). Commits that only add QA's e2e spec (files under e2e/) are not a move: QA commits
the spec onto the frontend PR on purpose. Conflicting files are listed from the local worktree when there is one.
Exit 0 all OK · 1 a head moved, a PR is no longer open, or a PR conflicts · 2 could not read the ticket or GitHub.
Nothing here runs on a timer: the lanes and the orchestrator call it at their gates (Review's start and end, QA's dispatch, each
wait for the person), which is when a push matters. Read-only. stdlib only.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import handoff  # noqa: E402

BOARD = HERE / "board.py"
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class HeadsError(Exception):
    pass


def baseline(updates: list[dict]) -> tuple[str, list[dict]] | None:
    """(lane, repos) of the newest handoff that vouches for specific commits."""
    found = []
    for i, u in enumerate(updates):
        h = handoff.parse(u.get("body") or "")
        if not h or not h.get("repos"):
            continue
        vouches = h["from"] == "build" or (h["from"] == "review" and h.get("result") == "approved") or (h["from"] == "security" and h.get("result") == "approved") or (h["from"] == "qa" and h.get("result") == "pass")
        if vouches:
            found.append((u.get("created_at") or u.get("createdAt") or "", i, h))
    if not found:
        return None
    h = sorted(found, key=lambda x: (x[0], x[1]))[-1][2]
    return h["from"], h["repos"]


def gh(*args: str) -> str:
    p = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise HeadsError(f"gh {' '.join(args[:3])}: {(p.stderr or p.stdout).strip()}")
    return p.stdout


SPEC_DIRS = ("e2e/",)  # QA's committed Playwright spec lives here, and nothing else does
UNKNOWN_RETRIES = int(os.environ.get("KC_MERGEABLE_RETRIES", "4"))  # GitHub works out `mergeable` lazily: ask again a few times


def live(repo: str, pr: int) -> dict:
    fields = "headRefOid,state,mergeable,baseRefName"
    v = json.loads(gh("pr", "view", str(pr), "--repo", repo, "--json", fields))
    for _ in range(UNKNOWN_RETRIES):
        if v.get("mergeable") != "UNKNOWN" or v.get("state") != "OPEN":
            break
        time.sleep(float(os.environ.get("KC_MERGEABLE_WAIT", "3")))
        v = json.loads(gh("pr", "view", str(pr), "--repo", repo, "--json", fields))
    return v


def spec_only(repo: str, old: str, new: str) -> bool:
    """True when every commit from `old` to `new` touches only QA's spec files (and there is at least one)."""
    try:
        c = json.loads(gh("api", f"repos/{repo}/compare/{old}...{new}"))
    except (HeadsError, ValueError):
        return False
    files = [f.get("filename", "") for f in c.get("files", [])]
    return bool(files) and c.get("status") in ("ahead", None) and all(f.startswith(SPEC_DIRS) for f in files)


def conflict_files(worktree: str | None, base: str | None) -> list[str]:
    """Files that conflict with origin/<base>, worked out in the local worktree (git merge-tree changes nothing)."""
    if not worktree or not base or not Path(worktree, ".git").exists():
        return []
    run = lambda *a: subprocess.run(["git", "-C", worktree, *a], capture_output=True, text=True, timeout=120)  # noqa: E731
    run("fetch", "--quiet", "origin", base)
    out = run("merge-tree", "--write-tree", "--name-only", "HEAD", f"origin/{base}").stdout
    return [l.split("Merge conflict in ", 1)[1].strip() for l in out.splitlines() if "Merge conflict in " in l]


def delta(repo: str, old: str, new: str) -> dict:
    try:
        c = json.loads(gh("api", f"repos/{repo}/compare/{old}...{new}"))
    except (HeadsError, ValueError):
        return {"new_commits": [], "changed_files": None}  # a force-push can drop the old commit: moved is still moved
    return {"new_commits": [x["commit"]["message"].splitlines()[0] for x in c.get("commits", [])][:10], "changed_files": len(c.get("files", []))}


def check(updates: list[dict], expect: dict[str, str] | None = None) -> dict:
    base = baseline(updates)
    if not base:
        raise HeadsError("no handoff on this ticket names any PR heads yet (Build's handoff comes first)")
    lane, repos = base
    out = []
    for r in repos:
        want = (expect or {}).get(r["repo"]) or str(r.get("head") or "")
        pr = r.get("pr")
        if not REPO.match(str(r["repo"])) or isinstance(pr, bool) or not isinstance(pr, int):
            raise HeadsError(f"the handoff has a malformed repo entry: {r}")
        v = live(r["repo"], pr)
        moved = bool(want) and not (v["headRefOid"].startswith(want) or want.startswith(v["headRefOid"]))
        spec = moved and spec_only(r["repo"], want, v["headRefOid"])
        moved = moved and not spec
        conflicting = v.get("state") == "OPEN" and v.get("mergeable") == "CONFLICTING"
        row = {"repo": r["repo"], "pr": pr, "expected": want, "actual": v["headRefOid"], "state": v["state"], "moved": moved or v["state"] != "OPEN",
               "spec_commits": spec, "conflicting": conflicting, "base": v.get("baseRefName"),
               "conflict_files": conflict_files(r.get("worktree"), v.get("baseRefName")) if conflicting else []}
        row.update(delta(r["repo"], want, v["headRefOid"]) if moved else {"new_commits": [], "changed_files": 0})
        out.append(row)
    return {"ok": not any(x["moved"] or x["conflicting"] for x in out), "baseline": lane, "repos": out,
            "conflicts": [x["repo"] for x in out if x["conflicting"]]}


def summary(res: dict) -> str:
    if res["ok"]:
        return f"✅ every PR is still at the commit the {res['baseline']} handoff vouches for, and none conflicts with its base"
    lines = []
    for x in res["repos"]:
        if x.get("conflicting"):
            files = f": {', '.join(x['conflict_files'])}" if x["conflict_files"] else ""
            lines.append(f"⚔ {x['repo']}#{x['pr']} conflicts with {x.get('base') or 'its base'}{files}")
        if x["moved"]:
            why = f"is {x['state'].lower()}" if x["state"] != "OPEN" else f"moved {x['expected'][:9]} → {x['actual'][:9]}"
            extra = f" ({len(x['new_commits'])} new commit(s): {'; '.join(x['new_commits'][:3])})" if x["new_commits"] else ""
            lines.append(f"⚠ {x['repo']}#{x['pr']} {why}{extra}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config-name")
    ap.add_argument("--config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("item_id")
    c.add_argument("--expect", action="append", default=[], metavar="owner/repo=sha")
    a = ap.parse_args(argv)
    cfg = (["--config-name", a.config_name] if a.config_name else []) + (["--config", a.config] if a.config else [])
    try:
        expect = {}
        for e in a.expect:
            repo, _, sha = e.partition("=")
            if not REPO.match(repo) or not re.fullmatch(r"[0-9a-f]{7,40}", sha):
                raise HeadsError(f"--expect wants owner/repo=<sha>, got {e!r}")
            expect[repo] = sha
        p = subprocess.run([sys.executable, str(BOARD), *cfg, "get-card", str(a.item_id)], capture_output=True, text=True)
        if p.returncode != 0:
            raise HeadsError(p.stderr.strip() or "board.py get-card failed")
        res = check(json.loads(p.stdout or "{}").get("updates") or [], expect)
    except HeadsError as e:
        print(f"pr_heads: {e}", file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2))
    print(summary(res), file=sys.stderr)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
