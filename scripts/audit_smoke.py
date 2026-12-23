#!/usr/bin/env python3
"""audit_smoke.py — prove a security-audit fix did not break Strapi or its plugins, using the Playwright runner you already have.
  audit_smoke.py run     --stack <name> --out <dir> [--plugin-dir <dir>]... [--spec <file>]... [--root DIR] [--timeout S]
  audit_smoke.py compare <before smoke.json> <after smoke.json>
  audit_smoke.py runner  [--root DIR]            which repo's Playwright runner would be used
  audit_smoke.py plugin-id <plugin dir>          the id the plugin has in /admin/plugins/<id>
`run` drives the Strapi-only stack that `stack.sh up --strapi-only --name <name>` started: it copies the generic spec (login works, every admin
page reachable from the menus loads) and any `--spec` you give (the plugin-flow spec the agent wrote) next to a generated Playwright config,
runs them with the Playwright installed in one of your workspace repos (its node_modules is linked in; nothing is written to that repo),
and writes <out>/smoke.json: {status, checks[], pages[], plugin_ids}. Credentials come from <workspace>/.kiro/.env.test (or STRAPI_LOCAL_EMAIL / STRAPI_LOCAL_PASSWORD in the environment) and are never printed.
Exit: 0 every check passed · 1 a check failed · 3 could not verify (no runner, no credentials, no stack, the run crashed).
`compare` tells a regression (passed before, fails now) from a failure that was already there: exit 1 on any regression. stdlib only.
"""
from __future__ import annotations
import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
PACK = HERE.parent
sys.path.insert(0, str(HERE))
import stack_launch  # noqa: E402
import verify_detect  # noqa: E402
E2E = PACK / "playbooks" / "security-audit" / "e2e"
GENERIC = ("strapi-helpers.ts", "strapi-smoke.spec.ts", "global-setup.ts")
CONFIG = """import { defineConfig } from '@playwright/test';
export default defineConfig({
  globalSetup: './specs/global-setup.ts',
  testDir: './specs', testMatch: /.*\\.spec\\.ts/, fullyParallel: false, workers: 1, retries: 0, timeout: 180000,
  reporter: [['json', { outputFile: 'results.json' }]], outputDir: 'artifacts',
  use: { headless: true, viewport: { width: 1440, height: 900 }, trace: 'off', storageState: '__OUT__/auth.json' },
});
"""
def stacks_dir() -> Path:
    return Path(os.environ.get("KIRO_COMMANDER_HOME") or Path.home() / ".kiro" / "kiro-commander") / "stacks"
def workspace(root: str | None) -> Path:
    import audit
    return audit.workspace_root(root)
def find_runner(root: Path) -> Path | None:
    """A workspace repo with Playwright installed (the one QA uses), preferring one that has a playwright config."""
    found = [p for _, p in verify_detect.workspace_repos(root) if (p / "node_modules" / "@playwright" / "test").is_dir()
             and (p / "node_modules" / ".bin" / "playwright").exists()]
    return next((p for p in found if any(p.glob("playwright.config.*"))), found[0] if found else None)
def plugin_id(plugin_dir: Path) -> str:
    try:
        pkg = json.loads((plugin_dir / "package.json").read_text())
    except (OSError, json.JSONDecodeError):
        pkg = {}
    return (pkg.get("strapi") or {}).get("name") or plugin_dir.name
def collect(node: dict, file: str = "") -> list[dict]:
    """The checks in a Playwright JSON report: [{id, result: pass|fail|skip, error}]."""
    out = []
    file = node.get("file") or file
    for spec in node.get("specs") or []:
        res = [r for t in spec.get("tests") or [] for r in t.get("results") or []]
        status = [r.get("status") for r in res]
        result = "skip" if not status or all(s == "skipped" for s in status) else "pass" if all(s == "passed" for s in status) else "fail"
        err = next((((r.get("error") or {}).get("message") or "")[:600] for r in res if r.get("status") not in ("passed", "skipped")), "")
        out.append({"id": f"{Path(spec.get('file') or file).name}: {spec.get('title')}", "result": result, "error": err})
    for sub in node.get("suites") or []:
        out += collect(sub, file)
    return out
def finish(out: Path, status: str, **extra) -> dict:
    res = {"status": status, "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "checks": [], "pages": [], **extra}
    (out / "smoke.json").write_text(json.dumps(res, indent=2))
    return res
def creds_for(root: Path) -> dict:
    """STRAPI_LOCAL_EMAIL / STRAPI_LOCAL_PASSWORD from <workspace>/.kiro/.env.test, read literally (a shell `source` would mangle a password with $ or !),
    with the environment as the fallback."""
    f = root / ".kiro" / ".env.test"
    found = stack_launch.load(str(f)) if f.is_file() else {}
    return {**{k: os.environ[k] for k in ("STRAPI_LOCAL_EMAIL", "STRAPI_LOCAL_PASSWORD") if os.environ.get(k)}, **found}
def run(name: str, out: Path, plugin_dirs: list[Path], specs: list[Path], root: Path, timeout: int, suite: Path | None = None, update_baselines: bool = False) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    stack_env_file = stacks_dir() / name / "stack.env"
    if not stack_env_file.is_file():
        return finish(out, "error", note=f"no running stack '{name}': start it with stack.sh up --strapi-only")
    stack_env = stack_launch.load(str(stack_env_file))
    runner = find_runner(root)
    if not runner:
        return finish(out, "no-runner", note="no workspace repo has Playwright installed (@playwright/test with its browsers), so nothing can be proven in a browser")
    creds, cred_file = creds_for(root), root / ".kiro" / ".env.test"
    if not (creds.get("STRAPI_LOCAL_EMAIL") and creds.get("STRAPI_LOCAL_PASSWORD")):
        return finish(out, "no-credentials", note=f"STRAPI_LOCAL_EMAIL and STRAPI_LOCAL_PASSWORD are not set in {cred_file}")
    shutil.rmtree(out / "specs", ignore_errors=True)
    (out / "specs").mkdir()
    for f in GENERIC:
        shutil.copy(E2E / f, out / "specs" / f)
    for s in specs:
        shutil.copy(s, out / "specs" / s.name)
    if suite and suite.is_dir():  # a plugin's committed suite (e2e/kc): generated/ and flows/ go next to the harness's helper; baselines stay where they are
        for child in suite.iterdir():
            if child.name == "baselines" or child.name.startswith("."):
                continue
            (shutil.copytree(child, out / "specs" / child.name, dirs_exist_ok=True) if child.is_dir() else shutil.copy(child, out / "specs" / child.name))
    (out / "playwright.config.ts").write_text(CONFIG.replace("__OUT__", str(out)))
    link = out / "node_modules"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(runner / "node_modules")
    for stale in ("results.json", "pages.json"):
        (out / stale).unlink(missing_ok=True)
    ids = [plugin_id(d) for d in plugin_dirs]
    env = {**os.environ, **stack_env, **creds, "KC_SMOKE_OUT": str(out), "KC_PLUGIN_IDS": ",".join(ids)}
    if suite:
        env["KC_QA_BASELINES"] = str(suite / "baselines")
        if update_baselines:
            env["KC_UPDATE_BASELINES"] = "1"
        else:
            env.pop("KC_UPDATE_BASELINES", None)
    try:
        proc = subprocess.run([str(runner / "node_modules" / ".bin" / "playwright"), "test", "--config", str(out / "playwright.config.ts")],
                              cwd=out, env=env, capture_output=True, text=True, timeout=timeout)
        (out / "run.log").write_text((proc.stdout + "\n" + proc.stderr).replace(creds["STRAPI_LOCAL_PASSWORD"], "***"))
    except subprocess.TimeoutExpired:
        return finish(out, "error", note=f"the smoke run did not finish in {timeout}s", plugin_ids=ids)
    secret = creds["STRAPI_LOCAL_PASSWORD"]
    for f in ("results.json", "pages.json"):  # a failure message can echo what was typed: scrub the files too
        if (out / f).is_file():
            (out / f).write_text((out / f).read_text().replace(secret, "***"))
    try:
        checks = collect(json.loads((out / "results.json").read_text()))
    except (OSError, json.JSONDecodeError):
        return finish(out, "error", note=f"Playwright produced no report (exit {proc.returncode}); see {out / 'run.log'}", plugin_ids=ids)
    pages = json.loads((out / "pages.json").read_text()) if (out / "pages.json").is_file() else []
    # a skipped test (a known problem marked fixme) is not a failure, but a run that proved nothing is not a pass
    status = "fail" if any(c["result"] == "fail" for c in checks) else "pass" if any(c["result"] == "pass" for c in checks) else "error"
    caps: dict[str, str] = {}
    for c in checks:  # a capability passes when every test tagged with it passed; skipped or fixme tests do not count as proof
        for tag in re.findall(r"\[cap:([^\]]+)\]", c["id"]):
            caps[tag] = "fail" if c["result"] == "fail" or caps.get(tag) == "fail" else c["result"] if caps.get(tag) in (None, c["result"]) else "pass"
    return finish(out, status, checks=checks, pages=pages, plugin_ids=ids, runner=str(runner), caps=caps,
                  note="" if status != "error" else "every check was skipped, so this proves nothing")
def group_problems(pages: list[dict]) -> list[dict]:
    """One entry per distinct problem, with how many pages show it: a problem on every page (a failing API call the admin makes everywhere) is one line, not forty."""
    seen: dict[str, list[str]] = {}
    for p in pages:
        for prob in p.get("problems") or []:
            seen.setdefault(prob, []).append(p["url"])
    return [{"problem": k, "pages": len(v), "examples": v[:3]} for k, v in sorted(seen.items(), key=lambda kv: -len(kv[1]))]
def already_on_pages(after: dict, before: dict) -> list[str]:
    """Page problems present on the base too, one line per problem with how many pages show it."""
    count: dict[str, int] = {}
    for u, probs in after.items():
        for x in probs & before.get(u, set()):
            count[x] = count.get(x, 0) + 1
    return [f"{x} (on {n} page{'s' if n != 1 else ''})" for x, n in sorted(count.items(), key=lambda kv: -kv[1])]
def compare(before: dict, after: dict) -> dict:
    """What got worse between a run on the base and a run on the fixes. A page that already had a problem on the base only counts again for a NEW problem."""
    b = {c["id"]: c["result"] for c in before.get("checks") or []}
    a = {c["id"]: c["result"] for c in after.get("checks") or []}
    bp = {p["url"]: set(p.get("problems") or []) for p in before.get("pages") or []}
    ap = {p["url"]: set(p.get("problems") or []) for p in after.get("pages") or []}
    new_page_problems = [f"page {u}: {x}" for u, probs in ap.items() if u in bp for x in sorted(probs - bp[u])]
    gone_pages = [f"page {u} no longer reachable" for u in bp if u not in ap and not bp[u] and after.get("pages")]
    regressions = [i for i, r in a.items() if r == "fail" and b.get(i) == "pass"] + new_page_problems + gone_pages
    return {"ok": not regressions and after.get("status") in ("pass", "fail"), "regressions": regressions,
            "already_failing": [i for i, r in a.items() if r == "fail" and b.get(i) == "fail"] + already_on_pages(ap, bp),
            "new_checks_failing": [i for i, r in a.items() if r == "fail" and i not in b],
            "fixed": [i for i, r in a.items() if r == "pass" and b.get(i) == "fail"]}
def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--stack", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--plugin-dir", action="append", default=[])
    r.add_argument("--spec", action="append", default=[])
    r.add_argument("--root")
    r.add_argument("--timeout", type=int, default=1800)
    r.add_argument("--suite", help="a plugin's committed suite folder (<plugin>/e2e/kc)")
    r.add_argument("--update-baselines", action="store_true", help="record each page's structure instead of comparing with it")
    c = sub.add_parser("compare")
    c.add_argument("before")
    c.add_argument("after")
    n = sub.add_parser("runner")
    n.add_argument("--root")
    i = sub.add_parser("plugin-id")
    i.add_argument("dir")
    a = ap.parse_args(argv)
    if a.cmd == "plugin-id":
        print(plugin_id(Path(a.dir)))
        return 0
    if a.cmd == "runner":
        found = find_runner(workspace(a.root))
        print(json.dumps({"runner": str(found) if found else None}))
        return 0 if found else 3
    if a.cmd == "compare":
        res = compare(json.loads(Path(a.before).read_text()), json.loads(Path(a.after).read_text()))
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    res = run(a.stack, Path(a.out), [Path(d) for d in a.plugin_dir], [Path(s) for s in a.spec], workspace(a.root), a.timeout,
              Path(a.suite) if a.suite else None, a.update_baselines)
    print(json.dumps({k: res[k] for k in ("status", "note") if res.get(k)} | {"checks": [(c["id"], c["result"]) for c in res["checks"]], "pages_visited": len(res["pages"]),
                      "problems": group_problems(res["pages"])}, indent=2))
    return {"pass": 0, "fail": 1}.get(res["status"], 3)
if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
