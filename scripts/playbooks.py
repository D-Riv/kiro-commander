#!/usr/bin/env python3
"""playbooks.py — the catalogue of playbooks, so picking one is a numbered menu and adding one is three files.

  playbooks.py list [--root DIR] [--json]     the menu: numbered, with what each is for, what you give it, and whether
                                              this workspace can use it (a playbook can require a workspace architecture)
  playbooks.py show <name>                    one playbook's manifest and its files
  playbooks.py check <name>                   exit 0 when the playbook exists and is valid (Build calls this on a ticket)
  playbooks.py validate                       every shipped playbook is complete (CI; run it after adding one)
  playbooks.py grade <name>                   the minimum difficulty grade the router gives its tickets

A playbook is a folder `playbooks/<name>/` with PLAYBOOK.md (what the Build lane follows), INTAKE.md (how a ticket for it
is drafted and filed) and playbook.json (the manifest below). Nothing else registers it: add the folder and it appears.
  required: name (= the folder), title, summary, use_when[], input, status (stable|draft), and by runner:
            board (default): spec_fields[] (must include "playbook"), intake (a file in the folder)
            agent:           agent (an agents/<name>.json), command (what the person types, e.g. `kc example`)
  optional: runner (board|agent), requires_architecture[] (multi-tenant|single|shared-board), min_grade (easy|medium|hard),
            plan_gate (true when the playbook stops for the person's `approved` on a posted plan; build_mode.py reads it)
A `board` playbook is a ticket the Build, Review and QA lanes run: it is in the `/kc add` menu. An `agent` playbook is a
workflow with its own agent and no ticket (e.g. a standalone page-builder agent): it needs PLAYBOOK.md only, is listed apart in
`list`, and `check` refuses it so a ticket can never name it.
stdlib only.
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
PLAYBOOKS = HERE.parent / "playbooks"
AGENTS = HERE.parent / "agents"
REQUIRED = ("name", "title", "summary", "use_when", "input", "status")
BY_RUNNER = {"board": ("spec_fields", "intake"), "agent": ("agent", "command")}
STATUSES = ("stable", "draft")
GRADES = ("easy", "medium", "hard")
ARCHITECTURES = ("multi-tenant", "single", "shared-board")
# Old playbook names still found on live tickets (`playbook: multi-tenant-component`) resolve to the current name.
ALIASES = {"multi-tenant-component": "multi-tenant-component-create"}
def resolve(name: str) -> str:
    return ALIASES.get(name, name)


def load(d: Path) -> tuple[dict | None, list[str]]:
    """(manifest, problems) for one playbook folder."""
    f = d / "playbook.json"
    if not f.is_file():
        return None, [f"{d.name}: no playbook.json"]
    try:
        m = json.loads(f.read_text())
    except json.JSONDecodeError as e:
        return None, [f"{d.name}: playbook.json is not valid JSON ({e})"]
    p = []
    runner = m.get("runner", "board")
    if runner not in BY_RUNNER:
        p.append(f"{d.name}: runner must be one of {tuple(BY_RUNNER)}")
        runner = "board"
    for k in REQUIRED + BY_RUNNER[runner]:
        if m.get(k) in (None, "", []):
            p.append(f"{d.name}: playbook.json is missing '{k}'")
    if runner == "agent" and m.get("agent") and not (AGENTS / f"{m['agent']}.json").is_file():
        p.append(f"{d.name}: agent '{m['agent']}' has no agents/{m['agent']}.json")
    if m.get("name") not in (None, d.name):
        p.append(f"{d.name}: name '{m.get('name')}' must equal the folder name")
    for k in ("use_when", "spec_fields"):
        if k in m and not (isinstance(m[k], list) and all(isinstance(x, str) and x for x in m[k])):
            p.append(f"{d.name}: '{k}' must be a list of non-empty strings")
    if isinstance(m.get("spec_fields"), list) and "playbook" not in m["spec_fields"]:
        p.append(f"{d.name}: spec_fields must include 'playbook'")
    if m.get("status") not in (*STATUSES, None, ""):
        p.append(f"{d.name}: status must be one of {STATUSES}")
    if m.get("min_grade") not in (*GRADES, None):
        p.append(f"{d.name}: min_grade must be one of {GRADES}")
    if "plan_gate" in m and not isinstance(m["plan_gate"], bool):
        p.append(f"{d.name}: plan_gate must be true or false")
    arch = m.get("requires_architecture")
    if arch is not None and not (isinstance(arch, list) and arch and all(a in ARCHITECTURES for a in arch)):
        p.append(f"{d.name}: requires_architecture must be a list drawn from {ARCHITECTURES}")
    for fname in ("PLAYBOOK.md",) + (() if runner == "agent" else (m.get("intake") or "INTAKE.md",)):
        if not (d / fname).is_file():
            p.append(f"{d.name}: missing {fname}")
    return m, p


def catalogue(root_dir: Path = PLAYBOOKS) -> list[dict]:
    out = []
    for d in sorted(p for p in root_dir.iterdir() if p.is_dir() and not p.name.startswith(".")) if root_dir.is_dir() else []:
        m, problems = load(d)
        if m is not None:
            out.append({**m, "dir": str(d), "problems": problems})
    return out


def workspace_architecture(root: Path | None) -> str | None:
    import config_paths as reg
    r = root or reg.find_workspace_root()
    return (reg.load_bindings(r) or {}).get("architecture") if r else None


def availability(m: dict, arch: str | None) -> str:
    """'' when usable here, else why not. An unrecorded architecture never blocks (it is only a hint)."""
    need = m.get("requires_architecture")
    if need and arch and arch not in need:
        return f"needs a {' or '.join(need)} workspace; this one is {arch}"
    return ""


def is_agent(m: dict) -> bool:
    return m.get("runner") == "agent"
def menu(items: list[dict], arch: str | None) -> str:
    """The `/kc add` menu: board playbooks only, numbered. Agent playbooks are listed after it, unnumbered."""
    tickets, own = [m for m in items if not is_agent(m)], [m for m in items if is_agent(m)]
    lines = ["Playbooks you can start from (pick a number):", ""]
    for i, m in enumerate(tickets, 1):
        why = availability(m, arch)
        tag = " [draft]" if m.get("status") == "draft" else ""
        lines.append(f"  {i}. {m['name']}{tag}: {m['title']}" + (f"   (not available here: {why})" if why else ""))
        lines.append(f"       {m['summary']}")
        lines.append(f"       use it when: {'; or '.join(m['use_when'])}")
        lines.append(f"       you give it: {m['input']}")
    lines += ["", "  0. Something else: a plain task with no playbook (Build makes the smallest safe change for your acceptance criteria)"]
    if own:
        lines += ["", "Not tickets: these run in their own agent, started from your terminal (not part of the menu above):"]
        for m in own:
            tag = " [draft]" if m.get("status") == "draft" else ""
            lines += [f"  - {m['name']}{tag}: {m['title']}   →  run `{m['command']}`", f"       {m['summary']}", f"       you give it: {m['input']}"]
    return "\n".join(lines)


def grade(name: str, root_dir: Path = PLAYBOOKS) -> str | None:
    m, _ = load(root_dir / resolve(name))
    return (m or {}).get("min_grade")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("list", "show", "check", "validate", "grade"))
    ap.add_argument("name", nargs="?")
    ap.add_argument("--root", help="workspace folder (default: where you are)")
    ap.add_argument("--dir", help="playbooks folder (default: the pack's)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    pdir = Path(a.dir) if a.dir else PLAYBOOKS
    if a.cmd == "list":
        arch = workspace_architecture(Path(a.root).resolve() if a.root else None)
        items = catalogue(pdir)
        if a.json:
            numbers = {m["name"]: i for i, m in enumerate([x for x in items if not is_agent(x)], 1)}
            print(json.dumps([{**{k: v for k, v in m.items() if k != "problems"}, "available": not availability(m, arch),
                               "reason": availability(m, arch), "number": numbers.get(m["name"])} for m in items], indent=2))
        else:
            print(menu(items, arch))
        return 0
    if a.cmd == "validate":
        dirs = sorted(d for d in pdir.iterdir() if d.is_dir() and not d.name.startswith(".")) if pdir.is_dir() else []
        bad = [p for d in dirs for p in load(d)[1]]
        for p in bad:
            print(f"✗ {p}")
        print("all playbooks are valid." if not bad else f"{len(bad)} problem(s).")
        return 1 if bad else 0
    if not a.name:
        ap.error(f"'{a.cmd}' needs a playbook name")
    d = pdir / resolve(a.name)
    names = ", ".join(m["name"] for m in catalogue(pdir)) or "(none)"
    m, problems = load(d) if d.is_dir() else (None, [f"no playbook named '{a.name}'. Available: {names}"])
    if a.cmd == "grade":
        print(m.get("min_grade") or "" if m else "")
        return 0 if m else 1
    if a.cmd == "check":
        for p in problems:
            print(f"✗ {p}", file=sys.stderr)
        if m is not None and is_agent(m):
            print(f"✗ '{m['name']}' is not a ticket playbook: it runs in its own agent. Run `{m['command']}` instead.", file=sys.stderr)
            return 1
        return 0 if m is not None and not problems else 1
    if m is None:
        print(f"✗ {problems[0]}", file=sys.stderr)
        return 1
    files = {"playbook": str(d / "PLAYBOOK.md"), **({"intake": str(d / m["intake"])} if m.get("intake") else {})}
    print(json.dumps({**m, "files": files}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
