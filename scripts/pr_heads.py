#!/usr/bin/env python3
"""pr_heads.py — has a ticket's code changed since the lane before looked at it? The pipeline's answer to "watch the PRs".
  pr_heads.py [--config-name N | --config P] check <item_id> [--expect owner/repo=<sha>]...
Compares each PR's live head (`gh pr view`) with the commit the newest handoff vouches for: Build's handoff while the ticket is
In Review, Review's approval once it is in QA or Human Review, QA's pass after that (whichever of those is newest). `--expect`
replaces the baseline for a repo, so a lane can pin what it read at the start and ask again before it writes its verdict.
Prints JSON {ok, baseline, repos: [{repo, pr, expected, actual, state, moved, new_commits: [titles], changed_files}]}.
Exit 0 nothing moved · 1 a head moved or a PR is no longer open · 2 could not read the ticket or GitHub.
Nothing here runs on a timer: the lanes and the orchestrator call it at their gates (Review's start and end, QA's dispatch, each
wait for the person), which is when a push matters. Read-only. stdlib only.
"""
from __future__ import annotations
import argparse
import json
import re
import subprocess
import sys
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
        vouches = h["from"] == "build" or (h["from"] == "review" and h.get("result") == "approved") or (h["from"] == "qa" and h.get("result") == "pass")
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


def live(repo: str, pr: int) -> dict:
    return json.loads(gh("pr", "view", str(pr), "--repo", repo, "--json", "headRefOid,state"))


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
        row = {"repo": r["repo"], "pr": pr, "expected": want, "actual": v["headRefOid"], "state": v["state"], "moved": moved or v["state"] != "OPEN"}
        row.update(delta(r["repo"], want, v["headRefOid"]) if moved else {"new_commits": [], "changed_files": 0})
        out.append(row)
    return {"ok": not any(x["moved"] for x in out), "baseline": lane, "repos": out}


def summary(res: dict) -> str:
    if res["ok"]:
        return f"✅ every PR is still at the commit the {res['baseline']} handoff vouches for"
    lines = []
    for x in res["repos"]:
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
