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
  required: name (= the folder), title, summary, use_when[], input, spec_fields[] (must include "playbook"), intake
            (a file in the folder), status (stable|draft)
  optional: requires_architecture[] (multi-tenant|single|shared-board), min_grade (easy|medium|hard),
            plan_gate (true when the playbook stops for the person's `approved` on a posted plan; build_mode.py reads it)
stdlib only.
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
PLAYBOOKS = HERE.parent / "playbooks"
REQUIRED = ("name", "title", "summary", "use_when", "input", "spec_fields", "intake", "status")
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
    for k in REQUIRED:
        if m.get(k) in (None, "", []):
            p.append(f"{d.name}: playbook.json is missing '{k}'")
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
    for fname in ("PLAYBOOK.md", m.get("intake") or "INTAKE.md"):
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


def menu(items: list[dict], arch: str | None) -> str:
    lines = ["Playbooks you can start from (pick a number):", ""]
    for i, m in enumerate(items, 1):
        why = availability(m, arch)
        tag = " [draft]" if m.get("status") == "draft" else ""
        lines.append(f"  {i}. {m['name']}{tag}: {m['title']}" + (f"   (not available here: {why})" if why else ""))
        lines.append(f"       {m['summary']}")
        lines.append(f"       use it when: {'; or '.join(m['use_when'])}")
        lines.append(f"       you give it: {m['input']}")
    lines += ["", "  0. Something else: a plain task with no playbook (Build makes the smallest safe change for your acceptance criteria)"]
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
            print(json.dumps([{**{k: v for k, v in m.items() if k != "problems"}, "available": not availability(m, arch),
                               "reason": availability(m, arch), "number": i} for i, m in enumerate(items, 1)], indent=2))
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
        return 0 if m is not None and not problems else 1
    if m is None:
        print(f"✗ {problems[0]}", file=sys.stderr)
        return 1
    print(json.dumps({**m, "files": {"playbook": str(d / "PLAYBOOK.md"), "intake": str(d / m["intake"])}}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
