#!/usr/bin/env python3
"""audit.py — what `kc audit` runs: list what can be audited, ask which one, then start the audit agent on it.
  audit.py                 numbered list of the workspace's repos (and each Strapi plugin under src/plugins), asks for a number
  audit.py <n>             skip the question and audit target <n>
  audit.py 1,3,5-7 | all   several targets (or `bulk`): audited one by one, each in its own non-interactive session (audit_bulk.py)
  audit.py --list [--json] just print the list (what you get when the output isn't a terminal)
  audit.py <n> --dry-run   print the first message the agent would get, and start nothing
  audit.py <n> --focus "user interest tracking" | --path src/modules/tracking
                           audit one feature (described in words) or one folder of the target, not all of it; asked at the prompt when you
                           pick one target in a terminal (Enter means the whole target). A bulk run applies the same focus to every target
A target is a whole repo, or one plugin of a Strapi repo (`src/plugins/<name>`). A Strapi repo's own entry covers everything except
the plugins' insides, which are separate entries. Nothing is changed here: the agent (`cmdr-audit`) works in its own worktree on its own
security branch and opens draft PRs; it never merges. stdlib only.
"""
from __future__ import annotations
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import audit_bulk  # noqa: E402
import base_branch  # noqa: E402
import verify_detect  # noqa: E402
PLUGIN_MARKERS = ("package.json", "server", "admin", "strapi-server.js", "strapi-server.ts", "strapi-admin.js", "strapi-admin.ts")
def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
def plugins(repo: Path) -> list[Path]:
    """The plugin folders of a Strapi repo: each directory of src/plugins that looks like a plugin."""
    base = repo / "src" / "plugins"
    if not base.is_dir():
        return []
    return sorted(d for d in base.iterdir() if d.is_dir() and not d.name.startswith(".") and any((d / m).exists() for m in PLUGIN_MARKERS))
def workspace_root(given: str | None = None, cwd: Path | None = None) -> Path:
    """Where to look for targets: the folder given; else an onboarded workspace around here; else the folder you are in when it is a repo or holds
    repos; else the nearest folder above with a .kiro (the board's rule). Without the third step, running from ~/Dev/acme when ~/Dev has a .kiro
    would scan ~/Dev and miss acme's repos, which are two levels below it."""
    import config_paths as reg
    import preflight
    if given:
        return Path(given).expanduser().resolve()
    here = (cwd or Path.cwd()).resolve()
    bound = reg.find_workspace_root(here)
    if bound:
        return bound
    if verify_detect.workspace_repos(here):
        return here
    return preflight.workspace_root(None)
SKIP_GROUPS = {"node_modules", "dist", "build", "vendor", "tmp"}
def repos_with_groups(root: Path) -> list[tuple[str, Path, str]]:
    """(owner/name, path, group) for every repo at `root`, one level down, and inside a folder one level down that is not itself a repo
    (a folder like ~/Dev/acme that only groups repos). `group` is that folder's name, or "" for the first two."""
    found = [(s, p, "") for s, p in verify_detect.workspace_repos(root)]
    seen = {s for s, _, _ in found}
    for d in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name not in SKIP_GROUPS):
        if (d / ".git").exists():
            continue
        for s, p in verify_detect.workspace_repos(d):
            if s not in seen and p != d:
                found.append((s, p, d.name))
                seen.add(s)
    return found
def targets(root: Path) -> list[dict]:
    out: list[dict] = []
    def add(**t):
        out.append({"n": len(out) + 1, **t})
    for repo_slug, path, group in repos_with_groups(root):
        kind = verify_detect.repo_kind(path)
        found = plugins(path) if kind.startswith("strapi") else []
        add(label=path.name, scope="repo", repo=repo_slug, repo_path=str(path), kind=kind, plugin="", plugin_path="", group=group,
            slug=slug(path.name), note="its plugins are listed below and audited on their own" if found else "")
        for d in found:
            own = (d / ".git").exists() and bool(verify_detect.github_slug(d))  # a plugin cloned into src/plugins is its own repo (gitignored by the app)
            add(label=f"{path.name} / plugin: {d.name}", scope="plugin", repo=verify_detect.github_slug(d) if own else repo_slug, group=group,
                repo_path=str(d if own else path), own_repo=own, kind="strapi plugin", plugin=d.name, plugin_path=str(d),
                slug=slug(f"{path.name}-plugin-{d.name}"), app_path=str(path), note="")
    return out
def render(items: list[dict]) -> str:
    if not items:
        return "No git repos with a GitHub origin found here (this folder, one level down, or inside a folder that groups repos). Run `kc audit` from your workspace folder."
    w = len(str(len(items)))
    lines = ["", "What do you want to audit?", ""]
    group = None
    for t in items:
        if t.get("group", "") != group:
            group = t.get("group", "")
            if group:
                lines.append(f"  {group}/")
        sub = t["scope"] == "plugin"
        label = f"└ plugin: {t['plugin']}" if sub else t["label"]
        kind = "" if sub else f"   ({t['kind']}{'; ' + t['note'] if t['note'] else ''})"
        lines.append(f"  {'  ' if group else ''}{str(t['n']).rjust(w)}.  {'   ' if sub else ''}{label}{kind}")
    return "\n".join(lines + [""])
MAX_FOCUS = 200
def check_focus(text: str) -> str:
    """A feature in words: one line, printable, short. It is passed to the agent as data, inside the JSON, never as an instruction."""
    text = " ".join((text or "").split())
    if len(text) > MAX_FOCUS:
        raise ValueError(f"the focus is {len(text)} characters; describe the feature in {MAX_FOCUS} or fewer")
    if any(not c.isprintable() for c in text):
        raise ValueError("the focus may only hold printable characters")
    return text
def check_path(t: dict, raw: str) -> str:
    """A folder or file inside the target, as a path relative to it. Nothing outside the target, no `..`."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    root = Path(t["plugin_path"] if t["scope"] == "plugin" else t["repo_path"]).resolve()
    p = (root / raw).resolve()
    if p != root and root not in p.parents:
        raise ValueError(f"{raw} is outside {root.name}")
    if not p.exists():
        raise ValueError(f"{raw} does not exist in {root.name}")
    return str(p.relative_to(root)) or "."
def message(t: dict, initials: str, today: str, mode: str = "interactive", focus: str = "", path: str = "") -> str:
    base, note = base_branch.resolve(Path(t["repo_path"]))
    data = {**{k: t[k] for k in ("n", "scope", "repo", "repo_path", "kind", "plugin", "plugin_path", "slug")},
            "own_repo": t.get("own_repo", False), "app_path": t.get("app_path", ""),
            "base": base, "base_note": note, "initials": initials, "date": today, "mode": mode, "focus": focus, "focus_path": path}
    return ("kc audit: audit this target now. Follow your skill from step 0.\n\n```json\n" + json.dumps(data, indent=2) + "\n```\n")
def initials() -> str:
    import initials as ini
    return ini.resolve(save=True)[0]
def ask(items: list[dict], input_fn=input, out=print) -> list[dict] | None:
    """The picked targets (one means an interactive audit, several mean a bulk run), or None to quit."""
    while True:
        raw = input_fn(f"Number (1-{len(items)}), several like 1,3,5-7, or all; q to quit: ").strip().lower()
        if raw in ("q", "quit", "exit", ""):
            return None
        try:
            return [items[n - 1] for n in audit_bulk.parse_selection(raw, len(items))]
        except ValueError as e:
            out(f"  ✗ {e}")
def main(argv: list[str], input_fn=input, out=print) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("args", nargs="*", help="a number, several (1,3,5-7), all, and/or the word bulk")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--root")
    ap.add_argument("--focus", help="audit one feature, described in words (e.g. \"user interest tracking\")")
    ap.add_argument("--path", help="audit one folder or file of the target, relative to it")
    a = ap.parse_args(argv)
    try:
        focus = check_focus(a.focus or "")
    except ValueError as e:
        print(f"audit: {e}", file=sys.stderr)
        return 2
    import preflight
    items = targets(workspace_root(a.root))
    if a.json:
        out(json.dumps(items, indent=2))
        return 0
    out(render(items))
    if a.list or not items:
        return 0 if items else 1
    bulk = "bulk" in a.args
    given = " ".join(x for x in a.args if x != "bulk").strip()
    if given:
        try:
            picks = [items[n - 1] for n in audit_bulk.parse_selection(given, len(items))]
        except ValueError as e:
            print(f"audit: {e}", file=sys.stderr)
            return 2
    elif sys.stdin.isatty() or input_fn is not input:
        picks = ask(items, input_fn, out)
        if not picks:
            return 0
    else:
        return 0
    asked = a.focus is None and a.path is None and len(picks) == 1 and not bulk and (sys.stdin.isatty() or input_fn is not input)
    while asked:
        raw = input_fn("Focus: a feature in words, a folder like src/modules/tracking, or Enter for the whole target: ").strip()
        try:
            looks_like_path = bool(raw) and ("/" in raw or raw.startswith(".")) and " " not in raw
            focus, a.path = ("", raw) if looks_like_path else (check_focus(raw), None)
            if a.path:
                check_path(picks[0], a.path)
            break
        except ValueError as e:
            out(f"  ✗ {e}")
    paths = {}
    for t in picks:
        try:
            paths[t["n"]] = check_path(t, a.path or "")
        except ValueError as e:
            print(f"audit: {t['label']}: {e}", file=sys.stderr)
            return 2
    who, today = initials(), datetime.date.today().strftime("%Y%m%d")
    if focus or a.path:
        out(f"Scope: {focus or ''}{' in ' if focus and a.path else ''}{a.path or ''} (only that part of each target is audited and fixed).")
    if len(picks) == 1 and not bulk:
        msg = message(picks[0], who, today, focus=focus, path=paths[picks[0]["n"]])
        if a.dry_run:
            out(msg)
            return 0
        out(f"\nAuditing {picks[0]['label']}{' (' + (focus or paths[picks[0]['n']]) + ')' if focus or a.path else ''}. The agent works on its own branch and opens draft PRs; it never merges.\n")
        try:
            os.execvp("kiro-cli", ["kiro-cli", "chat", "--v3", "--agent", "cmdr-audit", msg])
        except FileNotFoundError:
            print("kiro-cli is not on your PATH. Install it or open a new terminal.", file=sys.stderr)
            return 1
        return 0
    make = lambda t: message(t, who, today, "bulk", focus, paths[t["n"]])  # noqa: E731
    if a.dry_run:
        out("\n".join(make(t) for t in picks))
        return 0
    out(f"\nBulk audit of {len(picks)} target(s), one after another, each in its own session:")
    out("".join(f"\n  {t['n']}. {t['label']}" for t in picks))
    out("\nEach one is a deep audit and can take a long time. Fixes go on their own branches as draft PRs; nothing is merged.")
    if input_fn is input and not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("audit: a bulk run needs a terminal (it asks before it starts).", file=sys.stderr)
        return 2
    if input_fn is input and (not shutil.which("gh") or subprocess.run(["gh", "auth", "status"], capture_output=True).returncode != 0):
        print("audit: `gh` is not installed or not logged in, so no PR could be opened. Run `gh auth login` first.", file=sys.stderr)
        return 2
    if input_fn("Start? [y/N]: ").strip().lower() not in ("y", "yes"):
        return 0
    return audit_bulk.run_bulk(picks, make, out)
if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
