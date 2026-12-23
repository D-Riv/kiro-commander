#!/usr/bin/env python3
"""qa.py — what `kc qa` runs: QA for Strapi plugins, from a suite that lives in the plugin's own repo (<plugin>/e2e/).
  qa.py                      list the workspace's plugins with their state, pick one, and do what it needs (build the suite, or run it)
  qa.py status [n|all]       is each plugin's suite current? what changed (new capabilities, changed code, a new Strapi) and what is untested. No Strapi, no tokens
  qa.py run [n] [--stack S] [--update-baselines] [--spec F]...
                             start an isolated Strapi-only stack with the plugin as it is now, replay the committed suite with Playwright (no tokens),
                             stop the stack, print what failed. --stack reuses a stack that is already up (and leaves it up)
  qa.py build [n]            the agent (kc-qa) builds or refreshes the suite: inventory, generated tests, flows for what is left, baselines, a draft PR
  qa.py up|down [n]          start / stop the stack for a plugin (the agent keeps one up while it writes tests)
  qa.py prepare [n] --stack S  inventory from the running stack (real routes, what each answers), write e2e/capabilities.json and the generated specs
  qa.py coverage [n]         which capabilities have a test tagged [cap:<id>] or a waiver
Tests are committed to the plugin repo, so the team shares them and every change, upgrade or fix can re-run them. Nothing re-runs by itself:
`status` tells you when it should, `run` does it. `kc audit` and the board's QA call the same pieces. stdlib only.
"""
from __future__ import annotations
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import audit  # noqa: E402
import audit_smoke  # noqa: E402
import qa_generate  # noqa: E402
import qa_inventory as inv  # noqa: E402
STATE = Path(os.environ.get("KIRO_COMMANDER_HOME") or Path.home() / ".kiro" / "kiro-commander") / "qa"
STACK = HERE / "stack.sh"
def plugin_targets(root: Path) -> list[dict]:
    items = [t for t in audit.targets(root) if t["scope"] == "plugin"]
    for i, t in enumerate(items, 1):
        t["n"] = i
    return items
def state_dir(t: dict) -> Path:
    return STATE / t["slug"]
def stack_name(t: dict) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "-", f"qa-{t['slug']}")[:60]
def stack(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(STACK), *args], text=True)
def up(t: dict, root: Path, name: str | None = None) -> tuple[int, str]:
    name = name or stack_name(t)
    p = stack("up", "--name", name, "--strapi-only", "--strapi", t["app_path"] or t["repo_path"], "--plugin", f"{Path(t['plugin_path']).name}={t['plugin_path']}", "--main", str(root))
    return p.returncode, name
def versions(t: dict) -> dict:
    """The version of the plugin checkout, and of the copy the app actually runs when it installs the plugin from npm (node_modules/<package name>)."""
    def read(f: Path) -> dict:
        try:
            return json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            return {}
    pkg = read(Path(t["plugin_path"]) / "package.json")
    name = pkg.get("name") or ""
    installed = read(Path(t.get("app_path") or t["repo_path"]) / "node_modules" / name / "package.json") if name else {}
    return {"package": name, "checkout": pkg.get("version", ""), "installed": installed.get("version", "") if installed else ""}
def version_note(t: dict) -> str:
    v = versions(t)
    if v["installed"] and v["installed"] != v["checkout"]:
        return (f"the app runs {v['package']} {v['installed']} from npm, but this checkout is {v['checkout']}: kc qa tests the checkout, "
                "so pull the plugin repo (or check out the tag you ship) to test what you deploy")
    return ""
def line(t: dict) -> str:
    s = inv.status(Path(t["plugin_path"]), state_dir(t))
    cov = s.get("coverage")
    cov_text = f"{cov['covered']}/{cov['total']} capabilities tested" if cov else "no suite"
    return f"{s['action']:<8}{cov_text}" + (f" · {s['reasons'][0]}" if s["reasons"] else "")
def cmd_status(items: list[dict], out=print) -> int:
    worst = 0
    for t in items:
        s = inv.status(Path(t["plugin_path"]), state_dir(t))
        out(f"\n{t['n']}. {t['label']}\n   → {s['action']}" + ("".join(f"\n   · {r}" for r in s["reasons"]) or "\n   · up to date"))
        if version_note(t):
            out(f"   ⚠ {version_note(t)}")
        cov = s.get("coverage")
        if cov:
            out(f"   {cov['covered']} of {cov['total']} capabilities have a test, {len(cov['waived'])} waived, {len(cov['uncovered'])} not covered" + (f": {', '.join(cov['uncovered'][:6])}" if cov["uncovered"] else ""))
        worst = max(worst, {"current": 0, "run": 1, "build": 2}[s["action"]])
    return worst
def summarize(res: dict, t: dict, out=print) -> None:
    checks = res.get("checks") or []
    n = {k: sum(1 for c in checks if c["result"] == k) for k in ("pass", "fail", "skip")}
    out(f"\n{t['label']}: {res['status'].upper()}  {n['pass']} passed, {n['fail']} failed, {n['skip']} known problems / skipped, {len(res.get('pages') or [])} pages visited")
    for c in [c for c in checks if c["result"] == "fail"][:15]:
        out(f"  ✗ {c['id'][:150]}\n      {re.sub(r'[ \n]+', ' ', c.get('error') or '')[:200]}")
    if res.get("note"):
        out(f"  {res['note']}")
    cov = inv.coverage(Path(t["plugin_path"]))
    out(f"  capabilities: {cov['covered']}/{cov['total']} tested, {len(cov['waived'])} waived, {len(cov['uncovered'])} uncovered")
def cmd_run(t: dict, root: Path, stack_arg: str | None = None, update: bool = False, specs: list[Path] | None = None, out=print) -> int:
    plugin_dir = Path(t["plugin_path"])
    suite = plugin_dir / "e2e" / "kc"
    if not any(suite.rglob("*.spec.ts")) if suite.is_dir() else True:
        out(f"{t['label']}: no suite yet. Run `kc qa build` to create one.")
        return 3
    if not audit_smoke.find_runner(root):
        out("kc qa: no workspace repo has Playwright installed (@playwright/test and its browsers), so nothing can run.")
        return 3
    if not audit_smoke.creds_for(root).get("STRAPI_LOCAL_PASSWORD"):
        out(f"kc qa: STRAPI_LOCAL_EMAIL and STRAPI_LOCAL_PASSWORD are not set in {root / '.kiro' / '.env.test'}.")
        return 3
    if version_note(t):
        out(f"⚠ {version_note(t)}")
    started = None
    name = stack_arg
    if not name:
        out(f"Starting an isolated Strapi for {t['label']} (the first boot takes a few minutes)…")
        rc, name = up(t, root)
        if rc != 0:
            return 3
        started = name
    try:
        run_dir = STATE / t["slug"] / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        res = audit_smoke.run(name, run_dir, [plugin_dir], specs or [], root, 3000, suite, update)
        if res["status"] in ("pass", "fail"):
            res = surface_check(res, plugin_dir, name, run_dir)
    finally:
        if started:
            stack("down", "--name", started)
    summarize(res, t, out)
    now = inv.scan(plugin_dir)
    if res["status"] in ("pass", "fail"):
        state_dir(t).mkdir(parents=True, exist_ok=True)
        (state_dir(t) / "last-run.json").write_text(json.dumps({"at": res.get("at"), "status": res["status"], "code": now["fingerprint"]["code"],
                                                                 "strapi_version": now["plugin"]["strapi_version"], "out": str(run_dir)}, indent=2))
    out(f"  results: {run_dir}")
    return {"pass": 0, "fail": 1}.get(res["status"], 3)
def surface_check(res: dict, plugin_dir: Path, stack_name_: str, run_dir: Path) -> dict:
    """A route's status code cannot tell "refused" from "gone" (an auth layer may answer before routing), so compare the routes the running Strapi
    registers with the recorded ones: a route that disappeared or appeared is a check of its own."""
    rec = inv.committed(plugin_dir) or {"capabilities": [], "plugin": {"id": plugin_dir.name}}
    want = {c["id"] for c in rec["capabilities"] if c["kind"] == "route"}
    try:
        live = {c["id"] for c in inv.runtime_routes(stack_name_, rec["plugin"]["id"])}
    except (SystemExit, OSError) as e:
        res["checks"].append({"id": "kc qa: the routes Strapi registers match the suite", "result": "skip", "error": f"could not list the routes: {e}"})
        return res
    gone, new = sorted(want - live), sorted(live - want)
    res["checks"].append({"id": "kc qa: the routes Strapi registers match the suite", "result": "fail" if gone or new else "pass",
                          "error": "; ".join([f"route gone: {r[6:]}" for r in gone] + [f"new route with no test: {r[6:]}" for r in new])})
    if gone or new:
        res["status"] = "fail"
    (run_dir / "smoke.json").write_text(json.dumps(res, indent=2))
    return res
def cmd_prepare(t: dict, root: Path, stack_name_: str, out=print) -> int:
    plugin_dir = Path(t["plugin_path"])
    cr = audit_smoke.creds_for(root)
    now = inv.scan(plugin_dir)
    stack_env = audit_smoke.stack_launch.load(str(audit_smoke.stacks_dir() / stack_name_ / "stack.env"))
    now = inv.with_runtime(now, inv.runtime_routes(stack_name_, now["plugin"]["id"]))
    now = inv.probe(now, stack_env["KC_STRAPI_URL"], cr.get("STRAPI_LOCAL_EMAIL", ""), cr.get("STRAPI_LOCAL_PASSWORD", ""))
    (plugin_dir / "e2e").mkdir(exist_ok=True)
    (plugin_dir / "e2e" / "capabilities.json").write_text(json.dumps(now, indent=2) + "\n")
    gen = qa_generate.generate(plugin_dir)
    cov = inv.coverage(plugin_dir)
    risky = [c["id"] for c in now["capabilities"] if c.get("public_write")]
    out(json.dumps({"capabilities": len(now["capabilities"]), "generated_tests": gen["tests"], "known_problems": gen["known_problems"], "covered": cov["covered"],
                    "uncovered": cov["uncovered"], "public_write_routes": risky}, indent=2))
    return 0
def cmd_build(t: dict, root: Path, dry: bool = False, out=print) -> int:
    data = {k: t[k] for k in ("n", "label", "repo", "repo_path", "plugin", "plugin_path", "own_repo", "app_path", "slug")} | {"workspace": str(root), "stack": stack_name(t)}
    base, note = audit.base_branch.resolve(Path(t["repo_path"]))
    data |= {"base": base, "base_note": note, "initials": audit.initials(), "date": dt.date.today().strftime("%Y%m%d")}
    msg = "kc qa build: build or refresh this plugin's QA suite now. Follow your playbook from step 0.\n\n```json\n" + json.dumps(data, indent=2) + "\n```\n"
    if dry:
        out(msg)
        return 0
    try:
        os.execvp("kiro-cli", ["kiro-cli", "chat", "--v3", "--agent", "kc-qa", msg])
    except FileNotFoundError:
        print("kiro-cli is not on your PATH. Install it or open a new terminal.", file=sys.stderr)
        return 1
    return 0
def pick(items: list[dict], arg: str | None, input_fn=input, out=print) -> list[dict] | None:
    """The plugins to act on: the number given, `all`, or the one the person types at the list. None means nothing was chosen."""
    if not arg:
        out("\nWhich plugin?\n")
        w = max(len(t["plugin"]) for t in items)
        for t in items:
            out(f"  {t['n']:>2}.  {t['plugin']:<{w}}  {line(t)}")
        arg = input_fn(f"\nNumber (1-{len(items)}, q to quit): ").strip().lower()
        if arg in ("", "q", "quit"):
            return None
    if arg == "all":
        return items
    if arg.isdigit() and 1 <= int(arg) <= len(items):
        return [items[int(arg) - 1]]
    out(f"kc qa: there is no plugin {arg!r}")
    return None
def main(argv: list[str], input_fn=input, out=print) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("verb", nargs="?", choices=("status", "run", "build", "up", "down", "prepare", "coverage", "list"))
    ap.add_argument("number", nargs="?")
    ap.add_argument("--stack")
    ap.add_argument("--update-baselines", action="store_true")
    ap.add_argument("--spec", action="append", default=[])
    ap.add_argument("--root")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.verb and a.verb.isdigit():
        a.number, a.verb = a.verb, None
    import preflight
    root = audit.workspace_root(a.root)
    items = plugin_targets(root)
    if not items:
        out("kc qa: no Strapi plugins found under src/plugins here. Run it from your workspace folder.")
        return 1
    if a.verb == "list":
        for t in items:
            out(f"{t['n']:>2}. {t['plugin']}  ({t['plugin_path']})")
        return 0
    if a.verb == "status":
        picks = pick(items, a.number or "all", input_fn, out)
        return 2 if picks is None else cmd_status(picks, out)
    chosen = pick(items, a.number, input_fn, out)
    if not chosen:
        return 0
    t = chosen[0]
    if a.verb == "coverage":
        out(json.dumps(inv.coverage(Path(t["plugin_path"])), indent=2))
        return 0
    if a.verb == "up":
        rc, name = up(t, root, a.stack)
        out(f"stack: {name}" if rc == 0 else "stack did not start")
        return rc
    if a.verb == "down":
        return stack("down", "--name", a.stack or stack_name(t)).returncode
    if a.verb == "prepare":
        return cmd_prepare(t, root, a.stack or stack_name(t), out)
    if a.verb == "run":
        return cmd_run(t, root, a.stack, a.update_baselines, [Path(s) for s in a.spec], out)
    if a.verb == "build":
        return cmd_build(t, root, a.dry_run, out)
    s = inv.status(Path(t["plugin_path"]), state_dir(t))  # no verb: do what the plugin needs
    out(f"\n{t['label']}: {s['action']}" + "".join(f"\n  · {r}" for r in s["reasons"]))
    if s["action"] == "build":
        return cmd_build(t, root, a.dry_run, out) if input_fn("\nBuild the suite now with the agent? [y/N]: ").strip().lower() in ("y", "yes") else 0
    return cmd_run(t, root, None, False, [], out)
if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
