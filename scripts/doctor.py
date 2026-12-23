#!/usr/bin/env python3
"""doctor.py — `kc doctor`: check that kiro-commander is installed and ready, and say how to fix what isn't.

  doctor.py [--root DIR]

Checks, in order: kiro-cli (3.x), the pack, the four agents (present, same as the pack's copy, valid),
git / gh login / Python, then, when this folder is an onboarded workspace: its board binding, the
tools and secrets its repos need, QA's Strapi login file and database, and the QA stack ports.
Read-only and offline: it never changes anything and never prints a secret (names only).
Exit 0 = nothing blocks a run (warnings allowed) · 1 = at least one ❌.  stdlib only.
"""
from __future__ import annotations
import argparse, os, re, shutil, socket, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACK = HERE.parent
sys.path.insert(0, str(HERE))
import config_paths as reg  # noqa: E402
import models  # noqa: E402
import preflight  # noqa: E402
import verify_detect  # noqa: E402

OK, WARN, BAD = "✅", "⚠️ ", "❌"
AGENTS = ("kiro-commander", "cmdr-build", "cmdr-qa", "cmdr-review", "cmdr-security", "cmdr-audit", "kc-qa", "cmdr-pr-apply", "cmdr-pr-review", "kc-review")
QA_PORTS = {1338: "Strapi", 8081: "BFF", 3101: "frontend", 6390: "Redis"}
Row = tuple[str, str, str, str]  # (icon, name, detail, fix)


def run(cmd: list[str], timeout: int = 20) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def check_tools() -> list[Row]:
    rows: list[Row] = []
    if not shutil.which("kiro-cli"):
        rows.append((BAD, "kiro-cli", "not found", "install kiro-cli: https://kiro.dev/cli"))
    else:
        _, v = run(["kiro-cli", "--version"])
        m = re.search(r"(\d+)\.(\d+)", v)
        if m and int(m.group(1)) >= 3:
            rows.append((OK, "kiro-cli", v, ""))
        else:
            rows.append((BAD, "kiro-cli", v or "unknown version", "update to 3.x: `kiro-cli update` (the agents need the v3 engine)"))
    rows.append((OK, "python3", sys.version.split()[0], "") if sys.version_info >= (3, 9)
                else (BAD, "python3", sys.version.split()[0], "install Python 3.9 or newer"))
    rows.append((OK, "git", "found", "") if shutil.which("git") else (BAD, "git", "not found", "install git"))
    if not shutil.which("gh"):
        rows.append((BAD, "gh", "not found", "install the GitHub CLI: https://cli.github.com"))
    elif run(["gh", "auth", "status"])[0] == 0:
        rows.append((OK, "gh login", "logged in", ""))
    else:
        rows.append((BAD, "gh login", "not logged in", "run `gh auth login` in your terminal (it is interactive)"))
    return rows


def check_pack(pack: Path) -> list[Row]:
    if not (pack / "SKILL.md").is_file():
        return [(BAD, "pack", f"no SKILL.md in {pack}", "run ./install.sh from a clone of the repo")]
    code, sha = run(["git", "-C", str(pack), "rev-parse", "--short", "HEAD"])
    return [(OK, "pack", f"{pack} ({sha if code == 0 else 'not a git checkout: `kc update` needs one'})", "")]


def check_agents(pack: Path, agents_dir: Path) -> list[Row]:
    rows: list[Row] = []
    for name in AGENTS:
        src, dst = pack / "agents" / f"{name}.json", agents_dir / f"{name}.json"
        if not dst.is_file():
            rows.append((BAD, f"agent {name}", "not installed", "run `kc update` (or ./install.sh)"))
        elif src.is_file() and src.read_bytes() != dst.read_bytes() and not models.same(src, dst):  # a `kc models` choice isn't an edit
            rows.append((WARN, f"agent {name}", "differs from the pack's copy (older, or edited)", "run `kc update` (your edit is backed up)"))
        elif shutil.which("kiro-cli") and run(["kiro-cli", "agent", "validate", "--path", str(dst)])[0] != 0:
            rows.append((BAD, f"agent {name}", "fails `kiro-cli agent validate`", "run `kc update`"))
        else:
            rows.append((OK, f"agent {name}", "installed and valid", ""))
    return rows


def check_alias(skills_dir: Path) -> list[Row]:
    f = skills_dir / "kc" / "SKILL.md"
    if f.is_file() and "kc-alias:" in f.read_text(errors="ignore"):
        return [(OK, "/kc in chat", "installed", "")]
    if f.is_file():
        return [(WARN, "/kc in chat", f"{f.parent} is a different skill", "use /kiro-commander, or remove that skill and run ./install.sh")]
    return [(WARN, "/kc in chat", "not installed", "run `kc update` (or ./install.sh): then /kc <verb> works like /kiro-commander <verb>")]


def env_names(path: Path) -> set[str]:
    """Names of non-empty KEY=value lines. Values are never kept."""
    names: set[str] = set()
    for line in path.read_text(errors="ignore").splitlines():
        m = re.match(r"\s*(?:export\s+)?([A-Z0-9_]+)\s*=\s*(\S.*)$", line)
        if m and m.group(2).strip("'\" "):
            names.add(m.group(1))
    return names


def check_workspace(root: Path) -> list[Row]:
    rows: list[Row] = []
    b = reg.load_bindings(root) or {}
    rows.append((OK, "workspace", f"{root}: {len(b.get('configs', []))} board(s) bound, default {b.get('default', '?')}", ""))
    arch = b.get("architecture")
    if not arch:
        rows.append((WARN, "architecture", "not recorded, so tickets go on the default board",
                     "run `kc onboard` and answer the workspace-type question (or `onboard.py --architecture ...`)"))
    elif arch == "multi-tenant":
        mapping = ", ".join(f"{c} -> {t['board']}" for c, t in (b.get("tenants") or {}).items())
        rows.append((OK, "architecture", f"multi-tenant ({mapping})", ""))
    else:
        rows.append((OK, "architecture", arch, ""))
    repos = [p for _, p in verify_detect.workspace_repos(root) if (p / ".git").is_dir()]
    trows, _ = preflight.tools(repos)
    for t in trows:
        if t["tool"] in ("git", "gh", "gh login"):
            continue  # already reported above
        rows.append((OK, t["tool"], "found", "") if t["ok"] else
                    (WARN if t["tool"] == "redis-server" else BAD, t["tool"], f"not found (needed for {t['why']})", t["fix"]))
    import env as kcenv
    saved = kcenv.load()
    for s in preflight.secrets(repos):
        n = s["name"]
        if n in saved:
            rows.append((OK, f"${n}", "saved by `kc env`; the agents install with it but can't see it", ""))
        elif os.environ.get(n):
            rows.append((WARN, f"${n}", "exported in your terminal, so the agents can read it (echo $" + n + ")",
                         f"run `kc env` to save it privately, then `unset {n}` and restart `kc`"))
        else:
            rows.append((BAD, f"${n}", f"not set (needed by {', '.join(s['repos'])})",
                         "run `kc env` to set it (hidden prompt, saved privately), then restart `kc`"))
    strapi = root / "strapi-be-app"
    if strapi.is_dir():
        envf = root / ".kiro" / ".env.test"
        need = {"STRAPI_LOCAL_EMAIL", "STRAPI_LOCAL_PASSWORD"}
        have = env_names(envf) if envf.is_file() else set()
        rows.append((OK, "QA Strapi login", f"{envf.name} has both names", "") if need <= have else
                    (WARN, "QA Strapi login", f"missing in {envf}: {', '.join(sorted(need - have))}",
                     "add them (QA logs into its own copy of Strapi); the file is never printed or committed"))
        for f, why in ((".env", "Strapi .env"), (".tmp/data.db", "Strapi database")):
            rows.append((OK, why, "found", "") if (strapi / f).exists() else
                        (WARN, why, f"missing: {strapi / f}", "QA copies your local Strapi database; start Strapi once to create it"))
    return rows


def check_secrets_file() -> list[Row]:
    """The file `kc env` writes: private (mode 600) and readable names only. Never reads a value."""
    f = reg.ROOT / "secrets.env"
    if not f.is_file():
        return []
    mode = f.stat().st_mode & 0o777
    if mode & 0o077:
        return [(WARN, "secrets file", f"{f} is readable by other users (mode {mode:o})", f"run: chmod 600 {f}")]
    return [(OK, "secrets file", f"{f} (mode 600)", "")]


def port_in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def check_ports() -> list[Row]:
    busy = [f"{p} ({n})" for p, n in QA_PORTS.items() if port_in_use(p)]
    if not busy:
        return [(OK, "QA ports", "1338, 8081, 3101, 6390 are free", "")]
    return [(WARN, "QA ports", "in use: " + ", ".join(busy),
             "a previous QA stack may be running: `bash ~/.kiro/skills/kiro-commander/scripts/stack.sh down --name <issue number>`")]


def render(rows: list[Row]) -> str:
    out = ["kiro-commander doctor", ""]
    for icon, name, detail, fix in rows:
        out.append(f"{icon} {name}" + (f": {detail}" if detail else ""))
        if fix and icon != OK:
            out.append(f"     fix: {fix}")
    bad, warn = sum(r[0] == BAD for r in rows), sum(r[0] == WARN for r in rows)
    out += ["", ("Ready." if not bad else f"{bad} problem(s) to fix before a run.") + (f" {warn} warning(s)." if warn else "")]
    return "\n".join(out)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", help="workspace folder (default: the current folder)")
    a = ap.parse_args(argv)
    agents_dir = Path(os.environ.get("KIRO_AGENTS_DIR") or Path.home() / ".kiro" / "agents")
    rows = check_tools() + check_pack(PACK) + check_agents(PACK, agents_dir) + check_alias(Path(os.environ.get("KIRO_SKILLS_DIR") or PACK.parent))
    root = Path(a.root).resolve() if a.root else reg.find_workspace_root()
    if root and reg.load_bindings(root):
        rows += check_workspace(root)
    else:
        rows.append((WARN, "workspace", "this folder isn't onboarded", "cd to your workspace, run `kc`, then `/kiro-commander onboard`"))
    rows += check_secrets_file()
    rows += check_ports()
    print(render(rows))
    return 1 if any(r[0] == BAD for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
