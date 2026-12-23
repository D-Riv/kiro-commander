#!/usr/bin/env python3
"""review_checks.py — the checks a review must report, read from the owner's /self-review and the ticket's playbook.
  review_checks.py list --kind strapi|go|nextjs|storybook|library|other [--playbook <name>] [--json]
The list is never written by hand, so it can't drift from /self-review:
  · the universal dimensions in references/self-review/SKILL.md §5 (Correctness, Security, Tenant isolation, …),
  · every `##` section of the stack checklist(s) for that kind (references/self-review/references/<stack>.md; UI kinds also
    get semantic-html.md), "Verify first" included, so the repo's own checks have to be run and reported,
  · the playbook's "Review checklist" items for that layer (lines starting Strapi:/BFF:/Frontend: go to that layer only).
A review reports every check as pass (with the evidence: a command and its result, or file:line), fail (with the finding id),
or n/a (with the reason). pr_review_comment.py enforces that when the pipeline's Review lane publishes a scored comment.
stdlib only.
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
SELF_REVIEW = PACK / "references" / "self-review"
HOME_SELF_REVIEW = Path.home() / ".kiro" / "skills" / "self-review"  # a newer copy of /self-review wins, as cmdr-review says
STACKS = {"strapi": ["strapi.md"], "go": ["go-bff.md"], "nextjs": ["nextjs.md", "semantic-html.md"],
          "storybook": ["storybook.md", "semantic-html.md"], "library": ["vite-library.md"], "other": []}
LAYER = {"strapi": "strapi", "go": "bff", "nextjs": "frontend"}
KINDS = tuple(STACKS)


class ChecksError(ValueError):
    pass


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _root() -> Path:
    return HOME_SELF_REVIEW if (HOME_SELF_REVIEW / "references").is_dir() else SELF_REVIEW


def universal() -> list[dict]:
    text = (_root() / "SKILL.md").read_text() if (_root() / "SKILL.md").is_file() else (SELF_REVIEW / "SKILL.md").read_text()
    m = re.search(r"^### 5\..*?$(.*?)^### ", text, re.M | re.S)
    out = []
    for name, rest in re.findall(r"^- \*\*([^*]+)\*\*[^:]*:\s*(.+)$", m.group(1) if m else "", re.M):
        out.append({"id": slug(name), "check": name.strip(), "what": rest.strip()[:160], "from": "/self-review §5"})
    return out


def stack(kind: str) -> list[dict]:
    out = []
    for f in STACKS[kind]:
        p = _root() / "references" / f
        if not p.is_file():
            p = SELF_REVIEW / "references" / f
        if not p.is_file():
            continue
        title = re.sub(r"\.md$", "", f)
        for h in re.findall(r"^## (.+)$", p.read_text(), re.M):
            if re.search(r"optional|severity|quick scan", h, re.I):
                continue  # guidance sections, not checks: "Coverage (optional…)", "Severity for semantic findings", "Quick scan…"
            out.append({"id": f"{slug(title)}-{slug(h)}", "check": f"{title}: {h.strip()}", "what": f"every item under '{h.strip()}' in {f}",
                        "from": f"/self-review {f}"})
    return out


def playbook(name: str | None, kind: str) -> list[dict]:
    if not name:
        return []
    import playbooks
    d = playbooks.PLAYBOOKS / playbooks.resolve(name)
    f = d / "PLAYBOOK.md"
    if not f.is_file():
        raise ChecksError(f"no playbook named {name!r}")
    text = f.read_text()
    m = re.search(r"^## Review checklist.*?$(.*?)(?=^## |\Z)", text, re.M | re.S)
    items = re.findall(r"^- \[ \] (.+)$", m.group(1) if m else "", re.M)
    mine = LAYER.get(kind)
    out = []
    for it in items:
        lead = re.match(r"^(Strapi|BFF|Frontend)\b", it)
        layer = {"Strapi": "strapi", "BFF": "bff", "Frontend": "frontend"}.get(lead.group(1)) if lead else None
        if layer and layer != mine:
            continue
        if re.match(r"^QA'?s?\b", it):
            continue  # checked after Review, by QA's own handoff
        short = re.sub(r"[`*]", "", it)
        out.append({"id": "playbook-" + slug(short)[:60].strip("-"), "check": short[:120], "what": short, "from": f"{d.name} review checklist"})
    if d.name != "multi-tenant-component-create" and (playbooks.PLAYBOOKS / "multi-tenant-component-create").is_dir() and d.name.startswith("multi-tenant-component"):
        out += [x for x in playbook("multi-tenant-component-create", kind) if x["id"] not in {y["id"] for y in out}]  # the update playbook adds to the base list
    return out


def required(kind: str, playbook_name: str | None = None) -> list[dict]:
    if kind not in KINDS:
        raise ChecksError(f"kind must be one of {', '.join(KINDS)}, got {kind!r}")
    seen, out = set(), []
    for c in universal() + stack(kind) + playbook(playbook_name, kind):
        if c["id"] not in seen:
            seen.add(c["id"])
            out.append(c)
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("list")
    s.add_argument("--kind", required=True, choices=KINDS)
    s.add_argument("--playbook")
    s.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        items = required(a.kind, a.playbook)
    except ChecksError as e:
        print(f"review_checks: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(items, indent=2))
    else:
        for c in items:
            print(f"{c['id']:<58} {c['check']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
