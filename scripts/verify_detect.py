#!/usr/bin/env python3
"""verify_detect.py — work out each repo's verify command (what merge_gate.sh runs in the
PR worktree before merging) by reading the repo's own files.

    detect_workspace(root, base='dev', probe=True) -> {"owner/name": {"cmd": str, "why": [str], "path": str}}

Scans `root` and its direct children for git repos with a GitHub `origin`. A repo with
nothing recognisable gets cmd "" and a reason, so onboard can tell the user.

Checks per ecosystem, joined with `&&`:
  Node (package.json; npm / pnpm / yarn / bun picked by lockfile)
    typecheck  a typecheck|type-check script, else `tsc --noEmit` when there is a tsconfig.json
               and typescript is a dependency
    tests      the test script (not npm's "no test specified" placeholder), with CI=1 so
               watch-mode runners (vitest, jest) run once and exit
    build      the build script, except for Strapi apps (the admin build takes minutes and
               GBs of RAM): when types/generated is committed, regenerate it and require no diff
  Go (go.mod)  `make schema` when the Makefile has that target; gofmt on the Go files the PR
               changes (old formatting debt doesn't block); go vet + go test on every package
               EXCEPT ones already failing on the base branch (found by probing a throwaway
               worktree of origin/<base> once, at onboard); go build ./...
  Python       pytest, when there is a pyproject.toml / setup.cfg / requirements*.txt and tests
Not included on purpose: dependency installs (the Build lane installs in the worktree, and
installs need registry tokens) and lint (style, not correctness — add it by hand).
stdlib only.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

NPM_PLACEHOLDER = "no test specified"
RUNNERS = {  # lockfile -> (run a script, exec a binary)
    "pnpm-lock.yaml": ("pnpm run", "pnpm exec"),
    "yarn.lock": ("yarn", "yarn"),
    "bun.lockb": ("bun run", "bunx"),
    "bun.lock": ("bun run", "bunx"),
    "package-lock.json": ("npm run", "npx"),
}


def _git(path: Path, *args: str) -> str:
    try:
        r = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def github_slug(path: Path) -> str:
    url = _git(path, "config", "--get", "remote.origin.url")
    m = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else ""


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


def _node(path: Path) -> tuple[list[str], list[str]]:
    pkg = json.loads((path / "package.json").read_text())
    scripts = pkg.get("scripts") or {}
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    run, exe = next((v for f, v in RUNNERS.items() if (path / f).exists()), ("npm run", "npx"))
    cmds, why = [], []
    strapi = "@strapi/strapi" in deps

    tc = next((s for s in ("typecheck", "type-check") if s in scripts), None)
    if tc:
        cmds.append(f"{run} {tc}"); why.append(f"typecheck: `{tc}` script")
    elif (path / "tsconfig.json").exists() and "typescript" in deps and not strapi:
        cmds.append(f"{exe} tsc --noEmit"); why.append("typecheck: tsconfig.json + typescript")

    test = scripts.get("test", "")
    if test and NPM_PLACEHOLDER not in test:
        cmds.append(f"CI=1 {run} test"); why.append("tests: `test` script (CI=1 so watchers exit)")

    if strapi:
        if _git(path, "ls-files", "types/generated"):
            cmds.append(f'{exe} strapi ts:generate-types && test -z "$(git status --porcelain types/)"')
            why.append("Strapi: generated types must be current (admin build skipped: too heavy)")
        else:
            why.append("Strapi: admin build skipped (too heavy); no committed types to check")
    elif "build" in scripts:
        cmds.append(f"{run} build"); why.append("build: `build` script")
    return cmds, why


def _run(cwd: Path, *cmd: str, timeout: int = 900) -> str:
    try:
        r = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return r.stdout + r.stderr
    except (OSError, subprocess.TimeoutExpired):
        return ""


def failing_go_packages(path: Path, base: str) -> list[str] | None:
    """Packages whose vet or tests already fail on origin/<base>. None = could not probe."""
    ref = f"origin/{base}"
    if not _git(path, "rev-parse", "--verify", "--quiet", ref):
        return None
    tmp = Path(tempfile.mkdtemp(prefix="kc-verify-probe-")) / "wt"
    if subprocess.run(["git", "-C", str(path), "worktree", "add", "-q", "--detach", str(tmp), ref],
                      capture_output=True).returncode != 0:
        return None
    try:
        mk = tmp / "Makefile"
        if mk.exists() and re.search(r"(?m)^schema:", mk.read_text()):
            _run(tmp, "make", "schema")
        bad = set()
        dec, out, i = json.JSONDecoder(), _run(tmp, "go", "vet", "-json", "./..."), 0
        while True:  # `go vet -json` prints a stream of {"<pkg>": {analyzer: [findings]}} objects
            j = out.find("{", i)
            if j < 0:
                break
            try:
                obj, i = dec.raw_decode(out, j)
            except json.JSONDecodeError:
                i = j + 1
                continue
            bad |= {pkg for pkg, found in obj.items() if isinstance(found, dict) and found}
        bad |= set(re.findall(r"(?m)^FAIL\t(\S+)", _run(tmp, "go", "test", "-count=1", "./...")))
        return sorted(bad)
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)
        _git(path, "worktree", "prune")


def _go(path: Path, base: str, probe: bool) -> tuple[list[str], list[str]]:
    cmds, why = [], []
    mk = path / "Makefile"
    if mk.exists() and re.search(r"(?m)^schema:", mk.read_text()):
        cmds.append("make schema"); why.append("go: `make schema` target (generated schema)")
    cmds.append(f"test -z \"$(git diff -z --name-only --diff-filter=ACMR origin/{base}...HEAD -- '*.go' | xargs -0 -r gofmt -l)\"")
    why.append(f"go: gofmt on files changed vs origin/{base}")
    bad = failing_go_packages(path, base) if probe else None
    if bad:
        keep = " ".join(f"-e '{b}'" for b in bad)
        cmds += [f'P="$(go list ./... | grep -vxF {keep})"', 'go vet $P', "go build ./...", 'go test $P']
        why.append(f"go: vet + test skip packages already failing on origin/{base}: {', '.join(bad)}")
    else:
        cmds += ["go vet ./...", "go build ./...", "go test ./..."]
        why.append("go: vet, build, test ./..." + ("" if bad == [] else " (base not probed)"))
    return cmds, why


def _python(path: Path) -> tuple[list[str], list[str]]:
    has_proj = any((path / f).exists() for f in ("pyproject.toml", "setup.cfg")) or any(path.glob("requirements*.txt"))
    has_tests = (path / "tests").is_dir() or any(path.glob("test_*.py"))
    return (["python3 -m pytest -q"], ["python: pytest"]) if has_proj and has_tests else ([], [])


def detect_repo(path: Path, base: str = "dev", probe: bool = True) -> dict:
    cmds, why = [], []
    if (path / "go.mod").exists():
        c, w = _go(path, base, probe); cmds += c; why += w
    if (path / "package.json").exists():
        try:
            c, w = _node(path); cmds += c; why += w
        except json.JSONDecodeError:
            why.append("package.json is not valid JSON")
    c, w = _python(path); cmds += c; why += w
    if not cmds:
        why.append("nothing recognisable to run — add a command by hand, or PRs here go to a person")
    return {"cmd": " && ".join(cmds), "why": why, "path": str(path)}


def workspace_repos(root: Path) -> list[tuple[str, Path]]:
    """(owner/name, path) for every git repo with a GitHub origin at `root` or one level
    below. Main checkouts (a .git directory) win over linked worktrees of the same repo."""
    root = Path(root).resolve()
    candidates = [root] + sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
    found: dict[str, Path] = {}
    for p in sorted(candidates, key=lambda p: not (p / ".git").is_dir()):
        if (p / ".git").exists():
            slug = github_slug(p)
            if slug and slug not in found:
                found[slug] = p
    return sorted(found.items())


def detect_workspace(root: Path, base: str = "dev", probe: bool = True) -> dict:
    return {slug: detect_repo(p, base, probe) for slug, p in workspace_repos(root)}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Print the verify command detected for each repo.")
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--base", default="dev")
    ap.add_argument("--no-probe", action="store_true", help="don't probe the base branch (Go)")
    a = ap.parse_args()
    print(json.dumps(detect_workspace(Path(a.root), a.base, not a.no_probe), indent=2))
