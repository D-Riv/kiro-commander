#!/usr/bin/env python3
"""plan.py — post the approval plan for a ticket in one fixed, readable layout.

  plan.py [--config-name N | --config P] post <id> --file <path|-> [--playbook <name>] [--data-source collection|search|filter]
  plan.py check --file <path|->            validate only (exit 2 with what is missing)

The body is the plan's markdown, written by the Build lane with these `##` sections (any emoji
prefix is fine): Summary, Where it goes, Strapi schema, GraphQL contract, Frontend, Versions,
Risks. "Where it goes" must name the Strapi content type (an `api::<name>.<name>` uid) and the
dynamic zone, so the human approves WHERE the component lands, not just what it is. From the
second plan on (after a `not approved: <reason>`), a "What changed" section is also required. A playbook can
add sections (`--playbook`): `multi-tenant-component-update` also needs "What exists now" and "Impact", and an Impact that
says BREAKING needs a "Migration" section too. `multi-tenant-change` replaces the base sections with Summary, Layers,
Impact, Versions and Risks plus one section per layer in `--layers strapi,bff,frontend,storybook` (no "Where it goes" check). `--data-source collection|filter|search` adds a "Data source" section; for `search` the
"Where it goes" names the route instead of a content type.
`post` wraps the body with the plan marker, the revision number and the reply instructions, then
comments it on the ticket through board.py. Refuses after 3 revisions. stdlib only.
"""
from __future__ import annotations
import argparse, re, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import approval  # noqa: E402
import md_lint  # noqa: E402

REQUIRED = ("Summary", "Where it goes", "Strapi schema", "GraphQL contract", "Frontend", "Versions", "Risks")
# Playbooks that need more than the base sections. An update says what exists now and what it touches, and a
# BREAKING one must also say how existing content is migrated.
EXTRA = {"multi-tenant-component-update": ("What exists now", "Impact")}
# A change to only some layers has no component to place, so its own sections replace the base ones.
OWN = {"multi-tenant-change": ("Summary", "Layers", "Impact", "Versions", "Risks")}
LAYER_SECTIONS = {"strapi": "Strapi", "bff": "BFF", "frontend": "Frontend", "storybook": "Storybook"}
# A component whose content comes from a collection (feed, search, filter) also says where the data comes from.
DATA_SOURCES = ("static", "collection", "search", "filter")
UID = re.compile(r"api::[\w-]+\.[\w-]+")


class PlanError(Exception):
    pass


def headings(body: str) -> list[str]:
    return [re.sub(r"^[#\s]+|[^\w\s]", "", ln).strip().lower() for ln in body.splitlines() if ln.lstrip().startswith("#")]


def section(body: str, name: str) -> str:
    lines, out, on = body.splitlines(), [], False
    for ln in lines:
        if ln.lstrip().startswith("#"):
            on = re.sub(r"^[#\s]+|[^\w\s]", "", ln).strip().lower().startswith(name.lower())
            continue
        if on:
            out.append(ln)
    return "\n".join(out)


def parse_layers(text: str | None) -> list[str]:
    layers = [x.strip().lower() for x in (text or "").split(",") if x.strip()]
    bad = [x for x in layers if x not in LAYER_SECTIONS]
    if bad or not layers:
        raise PlanError(f"--layers must list some of {', '.join(LAYER_SECTIONS)}, got {text!r}")
    return layers
def validate(body: str, revision: int, playbook: str | None = None, data_source: str | None = None, layers: str | None = None) -> None:
    broken = md_lint.lint(body)["errors"]
    if broken:
        raise PlanError("the plan would not render on GitHub, so the person could not read it: " + "; ".join(broken))
    have = headings(body)
    if playbook in OWN:
        need = list(OWN[playbook]) + [LAYER_SECTIONS[x] for x in parse_layers(layers)]
    else:
        need = list(REQUIRED) + list(EXTRA.get(playbook or "", ())) + (["Data source"] if data_source in ("collection", "search", "filter") else [])
    need += ["What changed"] if revision > 1 else []
    missing = [n for n in need if not any(h.startswith(n.lower()) for h in have)]
    if missing:
        raise PlanError("plan is missing section(s): " + ", ".join(missing) + ". Add each as a `## <name>` heading.")
    if (playbook in EXTRA or playbook in OWN) and re.search(r"\bBREAKING\b", section(body, "Impact")) and not any(h.startswith("migration") for h in have):
        raise PlanError("the Impact section says BREAKING, so the plan needs a `## Migration` section: how existing content and "
                        "consumers move over, in what order, and how to roll back")
    if playbook in OWN:
        return  # no component to place, so no "Where it goes"
    where = section(body, "Where it goes")
    if data_source == "search":
        if not re.search(r"(^|\s|`)/[a-z][\w/-]*", where):  # a search results page is a route, not a content type
            raise PlanError("for a search page, 'Where it goes' must name the route (for example `/search`)")
        return
    if not UID.search(where):
        raise PlanError("'Where it goes' must name the Strapi content type uid(s), e.g. `api::page.page` "
                        "(or say 'no Strapi change' with the layer that does change, using the uid of the type that holds the zone).")
    if "dynamic zone" not in where.lower() and "no strapi change" not in where.lower():
        raise PlanError("'Where it goes' must name the dynamic zone field the component is added to.")


def wrap(body: str, revision: int) -> str:
    return (f"<!-- kc-plan rev={revision} -->\n# 🛑 APPROVAL NEEDED · Plan, revision {revision}\n\n> **Read the plan below, then reply `approved` or `not approved: <what to change>`.** Nothing is built until you do.\n\n{body.strip()}\n\n---\n"
            "## 👉 Your move\n"
            "Reply on this issue. The run reads your answer while it is waiting; if it has stopped, type `continue` in the `kc` terminal (or run `kc run` again):\n\n"
            "- To approve, reply with the single word `approved` on its own line.\n"
            "- To change the plan, reply starting with `not approved:` and say what to change. The agent posts a revised plan.\n")


def read_body(path: str) -> str:
    return sys.stdin.read() if path == "-" else Path(path).read_text()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config-name")
    ap.add_argument("--config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--file", required=True)
    c.add_argument("--playbook", help="the ticket's playbook, for the sections it adds")
    c.add_argument("--data-source", choices=DATA_SOURCES, help="the ticket's content_source (collection, search and filter add a Data source section)")
    c.add_argument("--layers", help="the ticket's layers (multi-tenant-change): a section is required for each")
    c.add_argument("--revision", type=int, default=1)
    p = sub.add_parser("post")
    p.add_argument("item_id")
    p.add_argument("--file", required=True)
    p.add_argument("--playbook", help="the ticket's playbook (e.g. multi-tenant-component-update), for the sections it adds")
    p.add_argument("--data-source", choices=DATA_SOURCES, help="the ticket's content_source (collection, search and filter add a Data source section)")
    p.add_argument("--layers", help="the ticket's layers (multi-tenant-change): a section is required for each")
    a = ap.parse_args(argv)
    cfg = (["--config-name", a.config_name] if a.config_name else []) + (["--config", a.config] if a.config else [])
    try:
        body = read_body(a.file)
        if a.cmd == "check":
            validate(body, a.revision, a.playbook, a.data_source, a.layers)
            print("plan ok")
            return 0
        revision = approval.decide(approval.fetch(cfg, a.item_id))["revision"] + 1
        if revision > approval.MAX_REVISIONS + 1:
            raise PlanError(f"already {approval.MAX_REVISIONS} revisions: set the ticket Blocked and ask the user in chat")
        validate(body, revision, a.playbook, a.data_source, a.layers)
    except PlanError as e:
        print(f"plan: {e}", file=sys.stderr)
        return 2
    r = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "board.py"), *cfg, "comment", str(a.item_id), wrap(body, revision)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stderr)
        return r.returncode
    print(f"posted plan revision {revision} on #{a.item_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
