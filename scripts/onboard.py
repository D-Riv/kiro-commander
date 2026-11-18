#!/usr/bin/env python3
"""onboard.py — kiro-commander setup. Agent-driven by default, a terminal wizard by hand.

AGENT FLOW (what the kiro-commander agent runs; it asks you the questions in chat):
  onboard.py --discover                         JSON: workspace root, repos + branches,
                                                gh login, existing boards, preflight plan
  onboard.py --root R --provider github --repo owner/name            dry run: the plan
  onboard.py --root R --provider github --repo owner/name --write    do it: sync repos to
                                                the base branch, create labels, write the
                                                config, bind the workspace, detect verify
  (--no-sync skips the branch sync; --make-default makes this board the default)

Without flags and with a terminal, it runs the interactive wizard below. Without a
terminal (an agent's shell) and without flags it refuses instead of hanging.

Original notes:

The port of super-board's `/super-board onboard`, as a real script (Kiro has no
slash commands, so the orchestrator runs this when you say "kiro-commander onboard").

Two modes:
  python3 scripts/onboard.py --provider monday [--board <name|id>] [--write]
  python3 scripts/onboard.py --provider github --repo owner/name [--write]

Default is a DRY RUN: it discovers everything, auto-detects the Status + Task Spec
columns (Monday) or confirms labels/repo (GitHub), prints the config it WOULD write,
and stops. Add --write to actually write references/config.json (backing up any
existing one). The agent driving onboard shows you the plan and asks before --write.

Monday needs MONDAY_API_TOKEN in the env. GitHub needs `gh auth`.
stdlib only. The token is never printed.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_paths as reg  # noqa: E402
import verify_detect
import base_branch  # noqa: E402
import preflight  # noqa: E402

API_URL = "https://api.monday.com/v2"


def project_root(start: Path | None = None) -> Path:
    """Workspace root for binding: nearest ancestor with a .kiro/ dir that is
    NOT the pack's own, else nearest .git, else cwd. onboard records this
    explicitly into bindings.json so later resolution never re-guesses it."""
    d = (start or Path.cwd()).resolve()
    pack_kiro = Path(__file__).resolve().parent.parent.parent  # …/.kiro (the pack's)
    home = Path.home().resolve()
    for cand in (d, *d.parents):
        kiro = cand / ".kiro"
        # ~/.kiro is Kiro's global config, not a workspace marker.
        if cand != home and kiro.is_dir() and kiro.resolve() != pack_kiro.resolve():
            return cand
    for cand in (d, *d.parents):
        if (cand / ".git").exists():
            return cand
    return d
API_VERSION = "2024-10"

DEFAULT_LABELS_MONDAY = {
    "queue": "Backlog", "in_progress": "In Progress", "qa": "QA",
    "in_review": "In Review", "human_review": "Human Review", "done": "Done", "blocked": "Blocked",
}
DEFAULT_LABELS_GITHUB = {
    "queue": "status:backlog", "in_progress": "status:in-progress", "qa": "status:qa",
    "in_review": "status:in-review", "human_review": "status:human-review", "done": "status:done",
    "blocked": "status:blocked",
}
BASE = {
    "approval_reply": "approved",
    "base_branch": "dev",
    "merge_policy": {"auto_max_lines": 400,
                     "human_keywords": ["money", "auth", "schema", "migration", "payment", "billing"]},
}


def _die(msg, code=1):
    print(f"onboard: {msg}", file=sys.stderr)
    sys.exit(code)


def _monday_gql(query):
    tok = os.environ.get("MONDAY_API_TOKEN", "").strip()
    if not tok:
        _die("set MONDAY_API_TOKEN first (Monday → avatar → Developers → My Access Tokens)", 2)
    req = urllib.request.Request(API_URL, data=json.dumps({"query": query}).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", tok)
    req.add_header("API-Version", API_VERSION)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        _die(f"HTTP {exc.code}: {exc.read().decode('utf-8','replace')[:300]}")
    except urllib.error.URLError as exc:
        _die(f"network error: {exc.reason}")
    if "errors" in data:
        _die(json.dumps(data["errors"])[:300])
    return data.get("data", {})


def _fetch_boards():
    """All non-subitem boards visible to the token, paged."""
    boards, page = [], 1
    while True:
        data = _monday_gql(
            f"query {{ boards(limit: 100, page: {page}) {{ id name board_kind columns {{ id title type }} }} }}")
        batch = data.get("boards") or []
        boards.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    boards = [b for b in boards if b.get("board_kind") != "subitems"
              and not b["name"].startswith("Subitems of ")]
    if not boards:
        _die("no boards visible to this token")
    return boards


def _cfg_from_board(board):
    """Build the monday config + detection info/warnings for one board."""
    cols = board.get("columns", [])
    status = next((c for c in cols if c["type"] in ("status", "color")), None)
    spec = next((c for c in cols if c["type"] == "long_text"), None) \
        or next((c for c in cols if c["type"] == "text"), None)
    warn = []
    if not status:
        warn.append("no status/color column found — set columns.status by hand")
    else:
        warn.append("make sure the Status column has these labels: Backlog, "
                    "In Progress, QA, In Review, Human Review, Done, Blocked (Monday labels are "
                    "board-managed; add any that are missing)")
    if not spec:
        warn.append("no long_text/text column found — add a Task Spec column, then rerun")
    cfg = dict(BASE)
    cfg.update({
        "provider": "monday",
        "board_id": str(board["id"]),
        "columns": {"status": status["id"] if status else "TODO", "spec": spec["id"] if spec else "TODO"},
        "labels": DEFAULT_LABELS_MONDAY,
    })
    info = {"board": board["name"],
            "status_col": (status or {}).get("title"),
            "spec_col": (spec or {}).get("title")}
    return cfg, warn, info


def pick_monday_board():
    """Interactive: search → numbered pick → detect columns. Returns (cfg, info)."""
    tok = os.environ.get("MONDAY_API_TOKEN", "").strip()
    if not tok:
        _die("set MONDAY_API_TOKEN first (Monday → avatar → Developers → My Access Tokens)", 2)
    print("Fetching your Monday boards…")
    boards = _fetch_boards()
    print(f"({len(boards)} boards visible)\n")
    board = None
    while board is None:
        term = input("Search board name (blank to list all, 'q' to quit): ").strip()
        if term.lower() == "q":
            sys.exit(0)
        hits = [b for b in boards if term.lower() in b["name"].lower()] if term else boards
        # Push archived boards to the bottom so the live one is easy to spot.
        hits.sort(key=lambda b: "archived" in b["name"].lower())
        if not hits:
            print("  no match — try again.\n")
            continue
        print()
        for i, b in enumerate(hits[:25], 1):
            tag = "  [archived]" if "archived" in b["name"].lower() else ""
            print(f"  {i}) {b['name']}{tag}")
        if len(hits) > 25:
            print(f"  … {len(hits) - 25} more — narrow your search")
        pick = input("\nPick a number (or Enter to search again): ").strip()
        if not pick:
            print()
            continue
        if pick.isdigit() and 1 <= int(pick) <= min(len(hits), 25):
            board = hits[int(pick) - 1]
        else:
            print("  not a valid number — try again.\n")

    cfg, warn, info = _cfg_from_board(board)
    print(f"\n── {board['name']} ──")
    print(f"  Status column:    {info['status_col'] or '⚠ not found'}")
    print(f"  Task Spec column: {info['spec_col'] or '⚠ not found'}")
    for w in warn:
        print(f"  ⚠ {w}")
    return cfg, info


def _config_name_monday(cfg: dict, info: dict) -> str:
    board = _slugify_name(info.get("board") or cfg.get("board_id") or "monday")
    return f"{board}-monday"


def _config_name_github(cfg: dict) -> str:
    repo = cfg.get("repo", "repo")
    return _slugify_name(repo.split("/")[-1]) or "github"


def _slugify_name(text: str) -> str:
    import re
    return re.sub(r"[^a-zA-Z0-9._-]", "-", str(text)).strip("-")


def _write_named_config(cfg: dict, name: str) -> str:
    """Write a reusable named config to the library. Returns the name."""
    reg.CONFIGS_DIR.mkdir(parents=True, exist_ok=True)
    dest = reg.config_path(name)
    cfg = {"_name": name, **cfg}
    dest.write_text(json.dumps(cfg, indent=2) + "\n")
    print(f"✅ wrote config '{name}' → {dest}")
    return name


ARCH_KEYS = ("architecture", "tenants")
ARCHITECTURES = ("multi-tenant", "single", "shared-board")


def repo_kind(path: Path) -> str:
    """A hint for the onboarding questions: what a repo in the workspace looks like (never used to decide anything)."""
    try:
        pkg = json.loads((path / "package.json").read_text()) if (path / "package.json").exists() else {}
    except json.JSONDecodeError:
        pkg = {}
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    if "@strapi/strapi" in deps:
        return "strapi (CMS)"
    if (path / "go.mod").exists():
        return "go service"
    if (path / ".storybook").is_dir():
        return "storybook (component library)"
    if "next" in deps:
        return "nextjs frontend"
    return "node app" if pkg else "other"


def set_architecture(root: Path, arch: str, tenant_args: list[str], default: str | None, write: bool) -> None:
    """Record how this workspace is laid out, so cards land on the right board and the playbook knows which repo is
    which tenant's frontend. Boards must already be bound (onboard each board repo first)."""
    b = reg.load_bindings(root)
    if not b or not b.get("configs"):
        _die("no boards are bound to this workspace yet: onboard the board repos first (--provider github --repo ...)", 2)
    by_repo = {}
    for name in b["configs"]:
        try:
            by_repo[reg.load_named_config(name).get("repo", "")] = name
        except FileNotFoundError:
            continue
    out: dict = {"architecture": arch}
    if arch == "multi-tenant":
        if not tenant_args:
            _die("multi-tenant needs at least one --tenant CODE=owner/repo (the tenant's frontend repo)", 2)
        tenants = {}
        for t in tenant_args:
            code, _, repo = t.partition("=")
            if not code or not repo or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", code):
                _die(f"--tenant must look like aplus=owner/repo, got {t!r}", 2)
            repo = repo if "/" in repo else next((r for r in by_repo if r.endswith("/" + repo)), repo)
            if repo not in by_repo:
                _die(f"tenant '{code}': {repo} is not a bound board. Bound: {', '.join(sorted(r for r in by_repo if r))}. Onboard it first.", 2)
            tenants[code] = {"repo": repo, "board": by_repo[repo]}
        out["tenants"] = tenants
        default = default or next(iter(tenants.values()))["board"]
    elif tenant_args:
        _die(f"--tenant only applies to --architecture multi-tenant, not {arch}", 2)
    elif not default:
        _die(f"{arch} needs --default <board>: the board (repo) cards are filed on", 2)
    if arch == "multi-tenant" and default in out.get("tenants", {}):
        default = out["tenants"][default]["board"]  # a tenant code is accepted too: it means that tenant's board
    if default not in b["configs"]:
        _die(f"--default must be a board, i.e. a config name, not a tenant code: one of {', '.join(b['configs'])}", 2)
    print(f"architecture: {arch}")
    for code, t in (out.get("tenants") or {}).items():
        print(f"  tenant {code}: frontend {t['repo']}, cards are filed on board '{t['board']}'")
    print(f"  default board: {default}")
    if not write:
        print("(dry run: rerun with --write to save)")
        return
    reg.bindings_path(root).write_text(json.dumps({**b, **out, "default": default}, indent=2) + "\n")
    print("✅ saved to the workspace bindings")


def _bind_to_workspace(root: Path, names: list[str], default: str | None) -> None:
    """Record which named configs this workspace uses (explicit root, no guessing)."""
    bp = reg.bindings_path(root)
    bp.parent.mkdir(parents=True, exist_ok=True)
    existing = {}
    if bp.exists():
        try:
            existing = json.loads(bp.read_text())
        except json.JSONDecodeError:
            existing = {}
    bound = list(dict.fromkeys([*existing.get("configs", []), *names]))
    bindings = {
        **{k: v for k, v in existing.items() if k in ARCH_KEYS},  # `architecture` and `tenants` survive a re-bind
        "workspace_root": str(root.resolve()),
        "configs": bound,
        "default": default or existing.get("default") or (bound[0] if bound else None),
    }
    bp.write_text(json.dumps(bindings, indent=2) + "\n")
    print(f"✅ bound {len(bound)} config(s) to workspace {root}")
    print(f"   configs: {', '.join(bound)}   default: {bindings['default']}")
    _verify_commands(root, names, write=True)
    print("next: python3 scripts/board.py list-ready")


def _verify_commands(root: Path, names: list[str], write: bool) -> None:
    """Scan the workspace's repos and add a verify command for each one the named configs
    don't cover yet. Never overwrites a command already in a config (yours win)."""
    print("\nverify commands (merge_gate.sh runs these in the PR worktree before merging):")
    cache: dict[str, dict] = {}
    targets = names or [None]
    for name in targets:
        cfg = reg.load_named_config(name) if name else {}
        base = cfg.get("base_branch") or BASE["base_branch"]
        if base not in cache:
            cache[base] = verify_detect.detect_workspace(root, base)
        have = dict(cfg.get("verify_commands") or {})
        added = 0
        for repo, d in sorted(cache[base].items()):
            if repo in have:
                print(f"  = {repo}: kept the command already in '{name}'")
            elif d["cmd"]:
                have[repo] = d["cmd"]; added += 1
                print(f"  + {repo}: {d['cmd']}\n      ({'; '.join(d['why'])})")
            else:
                print(f"  ! {repo}: {d['why'][-1]}")
        if not cache[base]:
            print(f"  ! no GitHub repos found under {root}")
        if name and write and added:
            cfg["verify_commands"] = have
            reg.config_path(name).write_text(json.dumps(cfg, indent=2) + "\n")
            print(f"  ✅ added {added} to config '{name}'")
    if not write:
        print("  (dry run — written with --write)")


def _write_config(cfg, root: Path | None = None, make_default: bool = False):
    """Flag-mode path: name the config, write it to the library, bind it to the workspace.
    The first board becomes the default; later ones only with --make-default."""
    provider = cfg.get("provider", "monday")
    name = _config_name_github(cfg) if provider == "github" else _config_name_monday(cfg, {})
    _write_named_config(cfg, name)
    _bind_to_workspace(root or project_root(), [name], name if make_default else None)


def onboard_monday(board_sel, search=None):
    boards = _fetch_boards()
    # --search: print only matching boards (name + id), then stop. Lets the user
    # find the id in a long list without scrolling the whole dump.
    if search:
        q = search.lower()
        hits = [b for b in boards if q in b["name"].lower()]
        if not hits:
            _die(f"no board name contains '{search}' ({len(boards)} boards searched)", 2)
        print(f"{len(hits)} match(es) for '{search}':")
        for b in hits:
            print(f"  - {b['name']} (id {b['id']})")
        print("\nrerun with: --board <id>")
        sys.exit(0)
    # Pick the board: by id, by name substring, or the only one.
    board = None
    if board_sel:
        for b in boards:
            if str(b["id"]) == str(board_sel) or board_sel.lower() in b["name"].lower():
                board = b
                break
        if not board:
            _die(f"no board matching '{board_sel}' — try --search <text> to find it", 2)
    elif len(boards) == 1:
        board = boards[0]
    else:
        names = "\n".join(f"  - {b['name']} (id {b['id']})" for b in boards)
        _die(f"{len(boards)} boards — narrow with --search <text>, then pass --board <id>:\n{names}", 2)

    return _cfg_from_board(board)


def _gh_auth_ok() -> bool:
    """True when `gh` is installed and authenticated. Dies with a clear remedy
    when gh is missing; returns False (so the caller can warn) when not logged in."""
    try:
        out = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        _die("gh not found — install the GitHub CLI (https://cli.github.com), then run `gh auth login`")
    return out.returncode == 0


def _ensure_github_labels(repo: str, labels: dict) -> list[str]:
    """Create the pipeline status labels in `repo` if missing (idempotent).
    Returns a short per-label report. `gh label create` fails loudly only on real
    errors; an already-existing label is reported as 'exists', not an error."""
    colors = {"queue": "ededed", "in_progress": "fbca04", "qa": "c5def5", "in_review": "0e8a16",
              "human_review": "5319e7", "done": "1d76db", "blocked": "d73a4a"}
    report = []
    for key in ("queue", "in_progress", "qa", "in_review", "human_review", "done", "blocked"):
        name = labels.get(key)
        if not name:
            continue
        res = subprocess.run(
            ["gh", "label", "create", name, "--repo", repo, "--color", colors[key], "--force"],
            capture_output=True, text=True, timeout=30)
        report.append(f"{name}: {'ok' if res.returncode == 0 else 'FAILED — ' + res.stderr.strip()[:120]}")
    return report


def onboard_github(repo, ensure_labels=False, root=None, base="dev"):
    auth_ok = _gh_auth_ok()
    if not repo:
        # infer from the current repo
        out = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
                             capture_output=True, text=True, timeout=30)
        repo = out.stdout.strip() if out.returncode == 0 else ""
        if not repo:
            _die("could not infer repo from the current directory — pass --repo owner/name")
    cfg = dict(BASE)
    cfg.update({
        "provider": "github",
        "repo": repo,
        "labels": DEFAULT_LABELS_GITHUB,
        "spec_marker": "<!-- spec -->",
    })
    warn = []
    if not auth_ok:
        warn.append("gh is not authenticated — run `gh auth login` before the first run")
    info = {"repo": repo}
    # The base branch is what you asked for (default dev), unless THIS repo has no such branch: then PRs target its
    # default branch instead of a branch that doesn't exist, and the config says so.
    local = dict(verify_detect.workspace_repos(root or project_root())).get(repo)
    cfg["base_branch"] = base
    if local:
        cfg["base_branch"], note = base_branch.resolve(local, base)
        if note:
            cfg["base_note"] = note
            warn.append(note)
    info["base_branch"] = cfg["base_branch"]
    # On write (or interactive confirm), actually create the labels so the user
    # never has to run the four gh commands by hand.
    if ensure_labels and auth_ok:
        info["labels_created"] = _ensure_github_labels(repo, DEFAULT_LABELS_GITHUB)
    elif not ensure_labels:
        warn.append(f"the status:* labels (backlog, in-progress, qa, in-review, human-review, done, blocked) will be created in {repo} when you confirm (--write)")
    return cfg, warn, info


def _choose_default(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    print("\nWhich config is the DEFAULT (used when a card doesn't name one)?")
    for i, n in enumerate(names, 1):
        print(f"  {i}) {n}")
    while True:
        pick = input(f"Pick 1-{len(names)} (default 1): ").strip() or "1"
        if pick.isdigit() and 1 <= int(pick) <= len(names):
            return names[int(pick) - 1]
        print("  not a valid number.")


def _add_one_board() -> str | None:
    """Add a single board config to the library, return its name (or None to stop)."""
    library = reg.list_configs()
    print("\nAdd a board:")
    print("  [1] New Monday board")
    print("  [2] New GitHub Issues repo")
    if library:
        print("  [3] Reuse an existing config (shared board)")
    print("  [Enter] done adding boards")
    choice = input("Pick: ").strip().lower()

    if choice == "":
        return None
    if choice in ("1", "monday"):
        cfg, info = pick_monday_board()
        name = _config_name_monday(cfg, info)
        if input(f"\nName this config '{name}'? [Y/n or type a name]: ").strip():
            pass
        return _write_named_config(cfg, name)
    if choice in ("2", "github"):
        repo = input("GitHub repo (owner/name, blank to infer from cwd): ").strip() or None
        # Interactive = committing to this board now, so create the labels too.
        cfg, warn, info = onboard_github(repo, ensure_labels=True)
        print(f"\n── github: {info['repo']} ──")
        if info.get("labels_created"):
            print("  status labels:")
            for line in info["labels_created"]:
                print(f"    - {line}")
        for w in warn:
            print(f"  ⚠ {w}")
        name = _config_name_github(cfg)
        return _write_named_config(cfg, name)
    if choice in ("3", "reuse") and library:
        print("\nExisting configs:")
        for i, c in enumerate(library, 1):
            print(f"  {i}) {c['name']}  ({c['provider']}: {c['target']})")
        pick = input(f"Reuse which 1-{len(library)}: ").strip()
        if pick.isdigit() and 1 <= int(pick) <= len(library):
            return library[int(pick) - 1]["name"]
        print("  not a valid number — skipped.")
        return _add_one_board()
    print("  pick a listed option.")
    return _add_one_board()


def wizard():
    """Workspace-level onboarding: confirm root → add 1+ boards (new or reused)
    → bind them to the workspace with a default. Supports a multi-repo workspace
    (one GitHub config per repo) and a Monday board shared across workspaces."""
    if not sys.stdin.isatty():
        _die("the wizard needs a terminal. From an agent: run `onboard.py --discover`, ask the user, "
             "then `onboard.py --root <root> --provider github --repo <owner/name> --write` "
             "(see SKILL.md → onboard).", 2)
    print("kiro-commander onboard\n")
    root = project_root()
    print(f"Workspace root: {root}")
    if input("Use this as the workspace root? [Y/n]: ").strip().lower() not in ("", "y", "yes"):
        typed = input("Enter the workspace root path: ").strip()
        if typed:
            root = Path(typed).expanduser().resolve()
    plan = preflight.preflight(root, None, check=True, purpose="onboard")
    print("\n" + preflight.render(plan))
    if not plan["ok"]:
        _die("fix the ❌ items above, then rerun onboard", 2)
    if any(r["status"].startswith("would") for r in plan["repos"]):
        if input("\nSwitch/update those repos as shown? [Y/n]: ").strip().lower() in ("", "y", "yes"):
            print(preflight.render(preflight.preflight(root, None, check=False, purpose="onboard")))
    existing = reg.load_bindings(root)
    if existing and existing.get("configs"):
        print(f"\nThis workspace already binds: {', '.join(existing['configs'])}")
        print("Adding more boards (existing bindings are kept).")

    names: list[str] = []
    while True:
        name = _add_one_board()
        if name is None:
            break
        if name not in names:
            names.append(name)
        print(f"\nBound so far: {', '.join(names) or '(none)'}")

    if not names and not (existing and existing.get("configs")):
        print("\ncancelled — no boards added, nothing written.")
        return
    default = _choose_default(names) if names else (existing or {}).get("default")
    _bind_to_workspace(root, names, default)


def main(argv):
    import argparse
    p = argparse.ArgumentParser(description="kiro-commander setup. Run with no args for the interactive wizard.")
    p.add_argument("--provider", choices=["monday", "github"],
                   help="skip the wizard and run non-interactively for this provider")
    p.add_argument("--board", help="Monday board name or id (non-interactive)")
    p.add_argument("--search", help="list Monday boards whose name contains this text, then exit")
    p.add_argument("--repo", help="GitHub owner/name (non-interactive)")
    p.add_argument("--write", action="store_true", help="write config (default: dry run)")
    p.add_argument("--root", help="workspace root (default: detected from the current directory)")
    p.add_argument("--discover", action="store_true",
                   help="print what onboard needs to ask about, as JSON, and change nothing")
    p.add_argument("--base", default="dev",
                   help="the branch PRs target (default dev). A repo without it falls back to its default branch, with a note")
    p.add_argument("--no-sync", action="store_true", help="don't move the workspace repos to the base branch")
    p.add_argument("--make-default", action="store_true", help="make this board the workspace default")
    p.add_argument("--architecture", choices=ARCHITECTURES,
                   help="record how the workspace is laid out (after the boards are onboarded): multi-tenant (needs --tenant), "
                        "single (one app) or shared-board (several repos, one board); then cards go on the right board")
    p.add_argument("--tenant", action="append", default=[], metavar="CODE=owner/repo",
                   help="with --architecture multi-tenant: a tenant's code and its frontend repo, e.g. aplus=acme/advisorsplus-app-fe (repeatable)")
    p.add_argument("--default", help="with --architecture: the board (config name) used when a card doesn't name one")
    p.add_argument("--detect-verify", action="store_true",
                   help="only (re)scan this workspace's repos and add missing verify_commands to its bound configs")
    args = p.parse_args(argv)

    if args.discover:
        root = Path(args.root).expanduser().resolve() if args.root else project_root()
        bindings = reg.load_bindings(root) or {}
        print(json.dumps({
            "workspace_root": str(root),
            "bound_configs": bindings.get("configs") or [],
            "default": bindings.get("default"),
            "library": reg.list_configs(),
            "architecture": bindings.get("architecture"),
            "tenants": bindings.get("tenants") or {},
            "repos": [{"slug": slug, "path": str(path), "kind": repo_kind(path),
                       "branch": preflight.out(path, "branch", "--show-current")}
                      for slug, path in verify_detect.workspace_repos(root)],
            "bases": base_branch.workspace(root, "dev"),  # per repo: the branch PRs would target, with a note when it isn't dev
            "preflight": preflight.preflight(root, None, check=True, purpose="onboard"),
        }, indent=2))
        return

    if args.architecture:
        root = Path(args.root).expanduser().resolve() if args.root else (reg.find_workspace_root() or project_root())
        set_architecture(root, args.architecture, args.tenant, args.default, args.write)
        return
    if args.detect_verify:
        root = Path(args.root).expanduser().resolve() if args.root else (reg.find_workspace_root() or project_root())
        names = (reg.load_bindings(root) or {}).get("configs") or []
        if not names:
            _die(f"no configs bound to {root} — run onboard first", 2)
        _verify_commands(root, names, write=args.write)
        return

    # No provider flag → interactive workspace wizard (the streamlined default).
    if not args.provider:
        wizard()
        return

    # Non-interactive (flags) path — kept for CI / scripted use. On GitHub, labels
    # are created only when --write is passed (a dry run just reports the intent).
    root = Path(args.root).expanduser().resolve() if args.root else project_root()
    if args.write and not args.search:
        pf = preflight.preflight(root, None, check=args.no_sync, purpose="onboard")
        print(preflight.render(pf) + "\n")
        if not pf["ok"]:
            _die("not onboarding: fix the ❌ items above first", 2)
    if args.provider == "monday":
        cfg, warn, info = onboard_monday(args.board, args.search)
    else:
        cfg, warn, info = onboard_github(args.repo, ensure_labels=args.write, root=root, base=args.base)

    print("── onboard plan ──")
    for k, v in info.items():
        print(f"  {k}: {v}")
    print("\nconfig.json to write:")
    print(json.dumps(cfg, indent=2))
    if warn:
        print("\n⚠ follow up:")
        for w in warn:
            print(f"  - {w}")

    if not args.write:
        print("\n" + preflight.render(preflight.preflight(root, None, check=True, purpose="onboard")))
        _verify_commands(root, [], write=False)
        print("\n(dry run — rerun with --write to save, or the agent will after you confirm)")
        return
    _write_config(cfg, root, args.make_default)


if __name__ == "__main__":
    main(sys.argv[1:])
