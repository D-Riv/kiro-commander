#!/usr/bin/env python3
"""qa_inventory.py — what can this Strapi plugin do? Built from its code and the running Strapi, never from its README, and with no AI.
  qa_inventory.py scan     <plugin dir> [--out F]          static scan: admin pages, injected UI, custom fields, content types, permissions, cron, routes
  qa_inventory.py runtime  <plugin dir> --stack N [--out F] replace the static routes with the real ones from `strapi routes:list` on the stack
  qa_inventory.py probe    <plugin dir> --stack N [--out F] call every route anonymously and as an admin, and record what comes back
  qa_inventory.py status   <plugin dir> [--state DIR]       is the committed inventory (<plugin>/e2e/capabilities.json) still true? what changed since the last run?
  qa_inventory.py coverage <plugin dir>                     which capabilities have a test tagged [cap:<id>] (or a waiver), which do not
Capability ids are stable strings: `page:/admin/plugins/x`, `zone:editView.right-links:ExportButton`, `route:GET /api/x/y`, `content-type:plugin::x.y`,
`permission:plugin::x.import`, `custom-field:plugin::x.url-picker`, `cron:name`, `action:document:Name`. The inventory keeps two fingerprints: `surface`
(the set of ids: a change means tests must be built) and `code` (every source file: a change means tests must be re-run). stdlib only.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
SCHEMA = 1
SRC_EXT = (".ts", ".tsx", ".js", ".jsx", ".json", ".mjs", ".cjs")
SKIP_DIRS = {"node_modules", "dist", "build", ".git", "e2e", "coverage", ".cache"}
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
def sha(text: str | bytes) -> str:
    return hashlib.sha1(text if isinstance(text, bytes) else text.encode()).hexdigest()[:16]
def source_files(plugin_dir: Path) -> list[Path]:
    out = []
    for root, dirs, files in os.walk(plugin_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        out += [Path(root) / f for f in sorted(files) if f.endswith(SRC_EXT) and f != "package-lock.json"]
    return out
def strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(^|[\s;,{(])//[^\n]*", r"\1", text)
def balanced(text: str, start: int) -> str:
    """The text inside the parentheses that open at or after `start` (string-aware, good enough for call arguments)."""
    i = text.find("(", start)
    if i < 0:
        return ""
    depth, quote, j = 0, "", i
    while j < len(text):
        c = text[j]
        if quote:
            if c == "\\":
                j += 1
            elif c == quote:
                quote = ""
        elif c in "'\"`":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return text[i + 1:j]
        j += 1
    return text[i + 1:]
def plugin_meta(plugin_dir: Path) -> dict:
    try:
        pkg = json.loads((plugin_dir / "package.json").read_text())
    except (OSError, json.JSONDecodeError):
        pkg = {}
    pid = (pkg.get("strapi") or {}).get("name") or plugin_dir.name
    for f in plugin_dir.glob("admin/src/pluginId.*"):
        m = re.search(r"PLUGIN_ID\s*=\s*['\"]([^'\"]+)['\"]", f.read_text())
        if m:
            pid = m.group(1)
    return {"id": pid, "version": pkg.get("version", ""), "name": pkg.get("name", plugin_dir.name)}
def cap(kind: str, ident: str, **extra) -> dict:
    return {"id": f"{kind}:{ident}", "kind": kind, **extra}
def admin_caps(plugin_dir: Path, pid: str) -> list[dict]:
    caps: list[dict] = []
    fill = lambda s: re.sub(r"\$\{\s*\w+\s*\}", pid, s)  # noqa: E731 — `${PLUGIN_ID}` is the plugin id
    for f in source_files(plugin_dir / "admin" / "src") if (plugin_dir / "admin" / "src").is_dir() else []:
        if f.suffix == ".json":
            continue
        text, rel = strip_comments(f.read_text(errors="ignore")), str(f.relative_to(plugin_dir))
        for m in re.finditer(r"\.addMenuLink\s*\(", text):
            to = re.search(r"\bto\s*:\s*[`'\"]([^`'\"]+)[`'\"]", balanced(text, m.start()))
            if to:
                path = fill(to.group(1)).lstrip("/")
                caps.append(cap("page", "/admin/" + path, source=rel, label="menu link"))
        for m in re.finditer(r"createSettingSection\s*\(", text):
            block = balanced(text, m.start())
            for to in re.findall(r"\bto\s*:\s*[`'\"]([^`'\"]+)[`'\"]", block):
                to = fill(to)
                caps.append(cap("page", "/admin" + to if to.startswith("/") else "/admin/settings/" + to, source=rel, label="settings page"))
        for m in re.finditer(r"\.addSettingsLink\s*\(", text):
            for to in re.findall(r"\bto\s*:\s*[`'\"]([^`'\"]+)[`'\"]", balanced(text, m.start())):
                to = fill(to)
                caps.append(cap("page", "/admin" + to if to.startswith("/") else "/admin/settings/" + to, source=rel, label="settings page"))
        for m in re.finditer(r"injectComponent\s*\(\s*['\"](\w+)['\"]\s*,\s*['\"]([\w-]+)['\"]\s*,", text):
            block = balanced(text, m.start())
            name = re.search(r"\bname\s*:\s*['\"]([^'\"]+)['\"]", block) or re.search(r"\bComponent\s*:\s*([\w.]+)", block)
            caps.append(cap("zone", f"{m.group(1)}.{m.group(2)}:{name.group(1) if name else rel}", source=rel, view=m.group(1), zone=m.group(2)))
        for kind, rx in (("document", r"addDocumentAction\s*\("), ("bulk", r"addBulkAction\s*\("), ("header", r"addEditViewSidePanel\s*\(")):
            for m in re.finditer(rx, text):
                arg = re.match(r"\s*\(?\s*([A-Za-z_][\w.]*)", balanced(text, m.start()))
                caps.append(cap("action", f"{kind}:{arg.group(1) if arg else rel}", source=rel))
        for m in re.finditer(r"customFields\.register\s*\(", text):
            block = balanced(text, m.start())
            name = re.search(r"\bname\s*:\s*['\"]([^'\"]+)['\"]", block)
            if name:
                owner = re.search(r"\bpluginId\s*:\s*['\"]([^'\"]+)['\"]", block)
                caps.append(cap("custom-field", f"plugin::{owner.group(1) if owner else pid}.{name.group(1)}", source=rel))
        for m in re.finditer(r"registerHook\s*\(\s*['\"]([^'\"]+)['\"]", text):
            caps.append(cap("hook", m.group(1), source=rel))
        if f.name.startswith("App.") or "/pages/" in rel:
            for rp in re.findall(r"<Route\s+[^>]*\bpath\s*=\s*['\"]([^'\"*]+)['\"]", text):
                params = ":" in rp
                caps.append(cap("page", f"/admin/plugins/{pid}/{rp}", source=rel, label="plugin sub-page", needs_params=params))
    return caps
def server_caps(plugin_dir: Path, pid: str) -> list[dict]:
    caps: list[dict] = []
    server = plugin_dir / "server" / "src"
    # Strapi 4 style plugins keep strapi-server.js and its modules at the root: scan everything except the admin side
    files = source_files(server) if server.is_dir() else [f for f in source_files(plugin_dir) if "admin" not in f.relative_to(plugin_dir).parts[:1]]
    for f in files:
        rel, raw = str(f.relative_to(plugin_dir)), f.read_text(errors="ignore")
        text = strip_comments(raw)
        if f.suffix in (".ts", ".js") and f.stem not in ("index",) and not re.search(r"\.(test|spec)\.", f.name):
            if "/policies/" in "/" + rel:
                caps.append(cap("policy", f.stem, source=rel))
            if "/middlewares/" in "/" + rel:
                caps.append(cap("middleware", f.stem, source=rel))
        if re.search(r"strapi\.server\.use\s*\(", text):
            caps.append(cap("middleware", f"global:{rel}", source=rel))
        if "/content-types/" in "/" + rel:
            if f.name == "schema.json":
                try:
                    s = json.loads(raw)
                    sing = (s.get("info") or {}).get("singularName")
                    if sing:
                        caps.append(cap("content-type", f"plugin::{pid}.{sing}", source=rel, kind_of=s.get("kind"), draft=bool(s.get("options", {}).get("draftAndPublish")),
                                        fields=sorted((s.get("attributes") or {}).keys())))
                except json.JSONDecodeError:
                    pass
            elif f.suffix in (".ts", ".js"):
                m = re.search(r"singularName\s*:\s*['\"]([^'\"]+)['\"]", text)
                if m:
                    caps.append(cap("content-type", f"plugin::{pid}.{m.group(1)}", source=rel))
            if "lifecycles" in f.name:
                caps.append(cap("lifecycle", rel, source=rel))
        for obj in re.findall(r"\{[^{}]*\buid\s*:[^{}]*\}", text):
            uid = re.search(r"\buid\s*:\s*['\"]([^'\"]+)['\"]", obj)
            owner = re.search(r"\bpluginName\s*:\s*(?:['\"]([^'\"]+)['\"]|\w+)", obj)
            if uid and "section" in obj and "displayName" in obj:
                caps.append(cap("permission", f"plugin::{(owner.group(1) if owner and owner.group(1) else pid)}.{uid.group(1)}", source=rel))
        for m in re.finditer(r"['\"]?([\w.-]+)['\"]?\s*:\s*\{[^{}]*\btask\s*:", text):
            caps.append(cap("cron", m.group(1), source=rel))
        if re.search(r"strapi\.documents\.use\s*\(", text):
            caps.append(cap("doc-middleware", rel, source=rel))
        if "/routes/" in "/" + rel:
            surface = "content-api" if "content-api" in rel else "admin"
            hits = list(re.finditer(r"\bmethod\s*:\s*['\"](\w+)['\"]", text))
            for k, mt in enumerate(hits):
                start = text.rfind("{", 0, mt.start())
                end = text.rfind("{", 0, hits[k + 1].start()) if k + 1 < len(hits) else len(text)
                pt = re.search(r"\bpath\s*:\s*['\"`]([^'\"`]*)['\"`]", text[max(start, 0):end])
                if pt and mt.group(1).upper() in METHODS:
                    full = (f"/api/{pid}" if surface == "content-api" else f"/{pid}") + ("" if pt.group(1) == "/" else pt.group(1))
                    caps.append(cap("route", f"{mt.group(1).upper()} {full}", source=rel, surface=surface, method=mt.group(1).upper(), path=full, origin="static"))
    return caps
def dedupe(caps: list[dict]) -> list[dict]:
    seen: dict[str, dict] = {}
    for c in caps:
        seen.setdefault(c["id"], c)
    return sorted(seen.values(), key=lambda c: c["id"])
def fingerprints(plugin_dir: Path, caps: list[dict]) -> dict:
    files = {str(f.relative_to(plugin_dir)): sha(f.read_bytes()) for f in source_files(plugin_dir)}
    return {"surface": sha("\n".join(c["id"] for c in caps)), "code": sha(json.dumps(files, sort_keys=True)), "files": files}
def strapi_version(plugin_dir: Path) -> str:
    for base in (plugin_dir, *plugin_dir.parents):
        p = base / "node_modules" / "@strapi" / "strapi" / "package.json"
        if p.is_file():
            try:
                return json.loads(p.read_text()).get("version", "")
            except json.JSONDecodeError:
                return ""
        if base.name == "plugins":
            break
    return ""
def scan(plugin_dir: Path) -> dict:
    meta = plugin_meta(plugin_dir)
    caps = dedupe(admin_caps(plugin_dir, meta["id"]) + server_caps(plugin_dir, meta["id"]))
    fp = fingerprints(plugin_dir, caps)
    return {"schema": SCHEMA, "plugin": {**meta, "strapi_version": strapi_version(plugin_dir)}, "fingerprint": {"surface": fp["surface"], "code": fp["code"]},
            "files": fp["files"], "static_routes": [c["id"] for c in caps if c["kind"] == "route"], "capabilities": caps}
def parse_routes_table(text: str) -> list[tuple[list[str], str]]:
    rows = []
    for line in re.sub(r"\x1b\[[0-9;]*m", "", text).splitlines():  # the CLI colours its table borders
        m = re.match(r"^│\s*([A-Z|…]+?)\s*│\s*(/\S*)\s*│\s*$", line)
        if m and m.group(1) != "Method":
            rows.append(([x for x in m.group(1).split("|") if x in METHODS], m.group(2)))
    return rows
def runtime_routes(stack: str, pid: str) -> list[dict]:
    stack_dir = Path(os.environ.get("KIRO_COMMANDER_HOME") or Path.home() / ".kiro" / "kiro-commander") / "stacks" / stack
    app, env = stack_dir / "app", stack_dir / "strapi.env"
    if not (app.is_dir() and env.is_file()):
        raise SystemExit(f"qa_inventory: no running Strapi-only stack '{stack}' (strapi.env is removed when a stack is stopped)")
    proc = subprocess.Popen([sys.executable, str(HERE / "stack_launch.py"), str(env), "npx", "strapi", "routes:list"], cwd=app, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, env={**os.environ, "NO_COLOR": "1", "FORCE_COLOR": "0"})
    try:
        out, _ = proc.communicate(timeout=240)
    except subprocess.TimeoutExpired:  # stack_launch.py made it a session leader, so its pid is its group: take the whole group down, keep what it printed
        os.killpg(proc.pid, 9)
        out, _ = proc.communicate()
    found = []
    for methods, path in parse_routes_table(out):
        surface = "content-api" if path.startswith(f"/api/{pid}") else "admin" if path == f"/{pid}" or path.startswith(f"/{pid}/") else ""
        if surface:
            found += [cap("route", f"{m} {path}", source="strapi routes:list", surface=surface, method=m, path=path, origin="runtime") for m in methods]
    return found
def with_runtime(inv: dict, routes: list[dict]) -> dict:
    inv = json.loads(json.dumps(inv))
    old = {c["id"]: c for c in inv["capabilities"] if c["kind"] == "route"}
    inv["capabilities"] = dedupe([c for c in inv["capabilities"] if c["kind"] != "route"] + [{**old.get(r["id"], {}), **r} for r in routes])
    inv["fingerprint"]["surface"] = sha("\n".join(c["id"] for c in inv["capabilities"]))
    return inv
def login(base: str, email: str, password: str) -> str | None:
    req = urllib.request.Request(base + "/admin/login", data=json.dumps({"email": email, "password": password}).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = (json.loads(r.read()).get("data") or {})
    except (urllib.error.URLError, ValueError):
        return None
    return data.get("token") or data.get("accessToken")
def call(base: str, method: str, path: str, token: str | None) -> int:
    body = None if method in ("GET", "DELETE") else json.dumps({"__kc_invalid__": True}).encode()
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    req = urllib.request.Request(base + re.sub(r":[A-Za-z0-9_]+\*?", "kc-audit-none", path), data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, OSError):
        return 0
def probe(inv: dict, base: str, email: str, password: str) -> dict:
    """What every route answers to an anonymous caller and to a logged-in admin (mutating routes get an invalid body, so nothing real is written)."""
    token = login(base, email, password)
    if not token:
        raise SystemExit("qa_inventory: could not log in to the stack's admin with STRAPI_LOCAL_EMAIL / STRAPI_LOCAL_PASSWORD")
    inv = json.loads(json.dumps(inv))
    for c in inv["capabilities"]:
        if c["kind"] == "route":
            c["observed"] = {"anonymous": call(base, c["method"], c["path"], None), "admin": call(base, c["method"], c["path"], token)}
            c["public_write"] = c["method"] != "GET" and 200 <= c["observed"]["anonymous"] < 300
    return inv
def committed(plugin_dir: Path) -> dict | None:
    try:
        return json.loads((plugin_dir / "e2e" / "capabilities.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None
def waivers(plugin_dir: Path) -> dict:
    try:
        return json.loads((plugin_dir / "e2e" / "waivers.json").read_text())
    except (OSError, json.JSONDecodeError):
        return {}
def tested_ids(plugin_dir: Path) -> set[str]:
    ids: set[str] = set()
    suite = plugin_dir / "e2e" / "kc"
    for f in suite.rglob("*.spec.ts") if suite.is_dir() else []:
        ids |= set(re.findall(r"\[cap:([^\]]+)\]", f.read_text(errors="ignore")))
    return ids
def coverage(plugin_dir: Path) -> dict:
    inv = committed(plugin_dir) or {"capabilities": []}
    ids, waived, tested = [c["id"] for c in inv["capabilities"]], waivers(plugin_dir), tested_ids(plugin_dir)
    covered = [i for i in ids if i in tested]
    return {"total": len(ids), "covered": len(covered), "waived": sorted(i for i in ids if i in waived and i not in tested),
            "uncovered": sorted(i for i in ids if i not in tested and i not in waived), "stale_tags": sorted(tested - set(ids))}
def status(plugin_dir: Path, state_dir: Path | None = None) -> dict:
    """Is the committed inventory still true, and has the code changed since the last run? `build` = capabilities changed, `run` = code or Strapi changed."""
    now, was = scan(plugin_dir), committed(plugin_dir)
    last = None
    if state_dir and (state_dir / "last-run.json").is_file():
        try:
            last = json.loads((state_dir / "last-run.json").read_text())
        except json.JSONDecodeError:
            pass
    if not was:
        return {"action": "build", "reasons": ["no suite yet: nothing is committed under e2e/"], "last_run": last}
    reasons, action = [], "current"
    # routes in the committed file come from the running Strapi; a static scan is only comparable with the static routes recorded beside them
    a = {c["id"] for c in was["capabilities"] if c["kind"] != "route"} | set(was.get("static_routes") or [])
    b = {c["id"] for c in now["capabilities"]}
    added, removed = sorted(b - a), sorted(a - b)
    if added or removed:
        action = "build"
        reasons += [f"new capability: {i}" for i in added[:10]] + [f"capability gone: {i}" for i in removed[:10]]
    changed = sorted(f for f, h in now["files"].items() if was.get("files", {}).get(f) != h)
    gone = sorted(f for f in was.get("files", {}) if f not in now["files"])
    if (changed or gone) and action == "current":
        action = "run"
    if changed or gone:
        reasons.append(f"code changed since the suite was built: {len(changed)} file(s) changed, {len(gone)} removed" + (f" (e.g. {', '.join(changed[:3])})" if changed else ""))
    if was.get("plugin", {}).get("strapi_version") and now["plugin"]["strapi_version"] and was["plugin"]["strapi_version"] != now["plugin"]["strapi_version"]:
        action = "run" if action == "current" else action
        reasons.append(f"Strapi changed: suite built on {was['plugin']['strapi_version']}, now {now['plugin']['strapi_version']}")
    if last and last.get("code") != now["fingerprint"]["code"] and action == "current":
        action = "run"
        reasons.append("the code is not what the last run tested")
    if not last and action == "current":
        action = "run"
        reasons.append("this machine has never run the suite")
    return {"action": action, "reasons": reasons, "last_run": last, "coverage": coverage(plugin_dir)}
def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("scan", "runtime", "probe", "status", "coverage"))
    ap.add_argument("plugin_dir")
    ap.add_argument("--out")
    ap.add_argument("--stack")
    ap.add_argument("--state")
    a = ap.parse_args(argv)
    d = Path(a.plugin_dir).resolve()
    if a.cmd == "status":
        res = status(d, Path(a.state) if a.state else None)
    elif a.cmd == "coverage":
        res = coverage(d)
    else:
        inv = scan(d)
        if a.cmd in ("runtime", "probe"):
            if not a.stack:
                ap.error("--stack is required")
            inv = with_runtime(inv, runtime_routes(a.stack, inv["plugin"]["id"]))
        if a.cmd == "probe":
            from stack_launch import load
            stack_env = load(str(Path(os.environ.get("KIRO_COMMANDER_HOME") or Path.home() / ".kiro" / "kiro-commander") / "stacks" / a.stack / "stack.env"))
            import audit_smoke
            cr = audit_smoke.creds_for(audit_smoke.workspace(None))
            email, password = cr.get("STRAPI_LOCAL_EMAIL", ""), cr.get("STRAPI_LOCAL_PASSWORD", "")
            inv = probe(inv, stack_env["KC_STRAPI_URL"], email, password)
        res = inv
        if a.out:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(json.dumps(inv, indent=2) + "\n")
    print(json.dumps(res, indent=2) if a.cmd in ("status", "coverage") or not a.out else json.dumps({"plugin": res["plugin"], "capabilities": len(res["capabilities"]),
          "by_kind": {k: sum(1 for c in res["capabilities"] if c["kind"] == k) for k in sorted({c["kind"] for c in res["capabilities"]})}, "written": a.out}, indent=2))
    return 0
if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
