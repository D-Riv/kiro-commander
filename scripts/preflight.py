#!/usr/bin/env python3
"""preflight.py — get the workspace ready and say exactly what's missing.

Runs automatically when the kiro-commander agent starts (agentSpawn hook), before
onboard writes anything, and before every `run`.

  preflight.py [--root DIR] [--base BRANCH] [--check] [--for spawn|onboard|run] [--json]

1. Tools: git and gh (installed AND logged in), plus what the workspace's repos need:
   node/npm (a package.json), go (a go.mod), redis-server (QA's test stack).
2. Secrets: every ${VAR} a repo's .npmrc references (e.g. FONTAWESOME_NPM_TOKEN) must be
   set in this environment. Names only; values are never read out.
3. Repos: each main checkout in the workspace is fetched, moved to the base branch
   (--base, else the bound config's base_branch, else dev; falls back to origin's default
   branch when a repo has no such branch) and fast-forwarded. Never destructive: a repo
   with uncommitted changes, a merge/rebase in progress, or local commits not on origin
   is LEFT ALONE and reported. Nothing is stashed, reset or forced, and the branch you
   were on still exists. --check reports what it would do and changes nothing.

Exit 0 ready (warnings allowed) · 1 blocking problem. With --for spawn it always exits 0
(the report goes to the agent, which tells you) and only changes repos in a workspace
that has been onboarded; anywhere else it just reports. A missing secret blocks only --for run.
stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_paths as reg  # noqa: E402
import verify_detect  # noqa: E402


def git(path: Path, *args: str, timeout: int = 60) -> tuple[int, str]:
    try:
        r = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        return r.returncode, (r.stdout or r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def out(path: Path, *args: str) -> str:
    code, text = git(path, *args)
    return text if code == 0 else ""


def workspace_root(given: str | None) -> Path:
    if given:
        return Path(given).expanduser().resolve()
    root = reg.find_workspace_root()
    if root:
        return root
    import onboard  # local import: onboard pulls in the provider helpers
    return onboard.project_root()


def bound_base(root: Path) -> str:
    for name in (reg.load_bindings(root) or {}).get("configs") or []:
        try:
            b = reg.load_named_config(name).get("base_branch")
        except FileNotFoundError:
            continue
        if b:
            return b
    return "dev"


# ---- repos -----------------------------------------------------------------------

def _busy(path: Path) -> str:
    gd = Path(out(path, "rev-parse", "--absolute-git-dir") or path / ".git")
    for marker, what in (("MERGE_HEAD", "a merge"), ("rebase-merge", "a rebase"), ("rebase-apply", "a rebase"),
                         ("CHERRY_PICK_HEAD", "a cherry-pick"), ("REVERT_HEAD", "a revert"), ("BISECT_LOG", "a bisect")):
        if (gd / marker).exists():
            return what
    return ""


def _counts(path: Path, local: str, remote: str) -> tuple[int, int]:
    """(commits only on local, commits only on remote)."""
    text = out(path, "rev-list", "--left-right", "--count", f"{local}...{remote}")
    try:
        a, b = text.split()
        return int(a), int(b)
    except ValueError:
        return 0, 0


def sync_repo(path: Path, base: str, check: bool) -> dict:
    cur = out(path, "branch", "--show-current") or "(detached)"
    r = {"repo": path.name, "path": str(path), "was": cur, "now": cur, "status": "ok", "detail": ""}

    def leave(why: str) -> dict:
        r.update(status="left", detail=why)
        return r

    busy = _busy(path)
    if busy:
        return leave(f"{busy} is in progress")
    code, msg = git(path, "fetch", "--prune", "--quiet", "origin", timeout=90)
    fetched = code == 0
    targets = [base]
    default = out(path, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")
    targets += [t for t in (default, "main", "master") if t and t not in targets]
    target = next((t for t in targets if out(path, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{t}")), "")
    if not target:
        return leave(f"origin has none of: {', '.join(targets)}")
    r["target"] = target
    dirty = bool(out(path, "status", "--porcelain", "--untracked-files=no"))

    if cur != target:
        if dirty:
            return leave(f"on {cur} with uncommitted changes")
        if check:
            r.update(status="would-switch", detail=f"{cur} → {target}")
        else:
            has_local = bool(out(path, "rev-parse", "--verify", "--quiet", f"refs/heads/{target}"))
            code, msg = git(path, "switch", "--quiet", target) if has_local else \
                git(path, "switch", "--quiet", "-c", target, "--track", f"origin/{target}")
            if code != 0:
                return leave(f"could not switch to {target}: {msg.splitlines()[0] if msg else '?'}")
            r.update(now=target, status="switched", detail=f"{cur} → {target} ({cur} is still there)")

    ahead, behind = _counts(path, target, f"origin/{target}")
    if behind and ahead:
        return leave(f"{target} has {ahead} local commit(s) not on origin — not pulled")
    if behind:
        if check:
            r.update(status=r["status"] if r["status"] != "ok" else "would-pull",
                     detail=(r["detail"] + "; " if r["detail"] else "") + f"would fast-forward {behind}")
        else:
            code, msg = git(path, "merge", "--ff-only", "--quiet", f"origin/{target}")
            if code != 0:
                return leave(f"fast-forward failed: {msg.splitlines()[0] if msg else '?'}")
            r.update(status="switched" if r["status"] == "switched" else "pulled",
                     detail=(r["detail"] + "; " if r["detail"] else "") + f"fast-forwarded {behind}")
    if not fetched:
        r["detail"] = (r["detail"] + "; " if r["detail"] else "") + "fetch failed — using refs from the last fetch"
    return r


# ---- tools and secrets -----------------------------------------------------------

def govulncheck_path() -> str | None:
    """govulncheck on PATH, or where `go install` puts it when GOPATH/bin is not on PATH."""
    found = shutil.which("govulncheck")
    if found:
        return found
    for gobin in (os.environ.get("GOBIN"), os.path.join(os.environ.get("GOPATH") or os.path.expanduser("~/go"), "bin")):
        cand = os.path.join(gobin, "govulncheck") if gobin else ""
        if cand and os.access(cand, os.X_OK):
            return cand
    return None
def tools(repo_paths: list[Path]) -> tuple[list[dict], list[str]]:
    need_node = any((p / "package.json").exists() for p in repo_paths)
    need_go = any((p / "go.mod").exists() for p in repo_paths)
    rows, blocking = [], []

    def add(name, ok, why, block, fix):
        rows.append({"tool": name, "ok": ok, "why": why, "fix": "" if ok else fix})
        if not ok and block:
            blocking.append(f"{name}: {fix}")

    add("git", bool(shutil.which("git")), "everything", True, "install git")
    gh = bool(shutil.which("gh"))
    authed = gh and subprocess.run(["gh", "auth", "status"], capture_output=True).returncode == 0
    add("gh", gh, "board + PRs", True, "install the GitHub CLI: https://cli.github.com")
    if gh:
        add("gh login", authed, "board + PRs", True, "run `gh auth login` in your terminal (it is interactive)")
    if need_node:
        add("node/npm", bool(shutil.which("node") and shutil.which("npm")), "Node repos", True, "install Node.js")
    if need_go:
        add("go", bool(shutil.which("go")), "Go repos", True, "install Go")
        # not blocking: only a Security audit of a go.mod/go.sum change needs it, and without it that ticket parks as Blocked
        add("govulncheck", bool(govulncheck_path()), "Security lane: dependency audit of Go changes", False,
            "install it with `brew install govulncheck` or `go install golang.org/x/vuln/cmd/govulncheck@latest` (any folder)")
    add("redis-server", bool(shutil.which("redis-server")), "QA's test stack", False, "brew install redis")
    return rows, blocking


def secrets(repo_paths: list[Path]) -> list[dict]:
    need: dict[str, list[str]] = {}
    for p in repo_paths:
        f = p / ".npmrc"
        if f.exists():
            for var in re.findall(r"\$\{([A-Z0-9_]+)\}", f.read_text()):
                need.setdefault(var, []).append(p.name)
    import env as kcenv  # secrets saved by `kc env` live in a private file, not in the environment
    saved = kcenv.load()
    return [{"name": k, "set": bool(os.environ.get(k)) or k in saved, "repos": sorted(set(v))} for k, v in sorted(need.items())]


# ---- report ----------------------------------------------------------------------

ICON = {"ok": "✓", "pulled": "↓", "switched": "↪", "would-switch": "↪", "would-pull": "↓", "left": "⚠"}


def preflight(root: Path, base: str | None, check: bool, purpose: str) -> dict:
    base = base or bound_base(root)
    main_repos = [p for _, p in verify_detect.workspace_repos(root) if (p / ".git").is_dir()]
    trows, blocking = tools(main_repos)
    sec = secrets(main_repos)
    warnings = [f"QA's test stack needs {t['tool']}: {t['fix']}" for t in trows if not t["ok"] and t["tool"] == "redis-server"]
    warnings += [f"the Security lane can't audit Go dependency changes without {t['tool']} (that ticket would park as Blocked): {t['fix']}"
                 for t in trows if not t["ok"] and t["tool"] == "govulncheck"]
    for s in sec:
        if not s["set"]:
            msg = (f"{s['name']} is not set (needed by {', '.join(s['repos'])}): quit this chat, run `kc env` in "
                   "your terminal to set it (hidden prompt, saved privately), then start `kc` again")
            (blocking if purpose == "run" else warnings).append(msg)
    repos = [sync_repo(p, base, check) for p in main_repos]
    warnings += [f"{r['repo']}: left alone — {r['detail']}" for r in repos if r["status"] == "left"]
    return {"root": str(root), "base": base, "check": check, "ok": not blocking, "blocking": blocking,
            "warnings": warnings, "tools": trows, "secrets": sec, "repos": repos}


def render(rep: dict) -> str:
    lines = [f"kiro-commander preflight — workspace {rep['root']} (base: {rep['base']}"
             + (", check only" if rep["check"] else "") + ")"]
    lines.append("  tools:   " + " · ".join(f"{'✅' if t['ok'] else '❌'} {t['tool']}" for t in rep["tools"]))
    if rep["secrets"]:
        lines.append("  secrets: " + " · ".join(f"{'✅' if s['set'] else '❌'} {s['name']}" for s in rep["secrets"]))
    if rep["repos"]:
        lines.append("  repos:")
        w = max(len(r["repo"]) for r in rep["repos"])
        for r in rep["repos"]:
            state = r["now"] if r["status"] in ("ok", "pulled", "switched", "left") else r["was"]
            note = r["detail"] or "up to date"
            lines.append(f"    {ICON.get(r['status'], '?')} {r['repo'].ljust(w)}  {state} — {note}")
    else:
        lines.append("  repos:   none found (git repos with a GitHub origin, at the root or one level down)")
    for b in rep["blocking"]:
        lines.append(f"  ❌ {b}")
    for wmsg in rep["warnings"]:
        lines.append(f"  ⚠ {wmsg}")
    lines.append("  ready." if rep["ok"] else "  not ready — fix the ❌ items above.")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Check tools/secrets and sync the workspace repos to the base branch.")
    ap.add_argument("--root")
    ap.add_argument("--base")
    ap.add_argument("--check", action="store_true", help="report only; change nothing")
    ap.add_argument("--for", dest="purpose", choices=["spawn", "onboard", "run"], default="onboard")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    root = workspace_root(a.root)
    check = a.check
    if a.purpose == "spawn" and not reg.load_bindings(root):
        check = True  # never move branches in a folder nobody onboarded (e.g. ~/Dev with every repo)
    rep = preflight(root, a.base, check, a.purpose)
    if a.purpose == "spawn" and check and not a.check:
        rep["warnings"].append("this folder isn't an onboarded workspace — nothing was changed; run onboard")
    print(json.dumps(rep, indent=2) if a.json else render(rep))
    if a.purpose == "run" and rep["ok"] and not a.check and reg.load_bindings(root):
        import run_gate  # the orchestrator's Stop hook keeps the run going until it is done (run_gate.py)
        run_gate.begin(root)
    return 0 if (rep["ok"] or a.purpose == "spawn") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
